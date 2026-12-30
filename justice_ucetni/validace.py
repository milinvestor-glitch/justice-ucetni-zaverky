"""Validace společná pro všechny zdroje (XML, text, OCR, vision). Počítá ji vždy skript, nikdy model (chyba 21)."""
from .sablony import VZZ_IDENTITY, VZZ_C_VOLNE_ZNAMENKO, ROZ_IDENTITY, TOLERANCE, VZZ_RADKY, ROZ_A, ROZ_P, VZZ_U_IDENTITY
from .cteni import ident_ok, opacna_zmena_zasob


def identity_xml(x, obdobi='cur'):
    """Projde všechny identity šablony nad řádky XML. Vrací (prošlo [..], neprošlo [..]).
    Identita se počítá jen když je vykázán výsledný řádek a aspoň jedna složka (zkrácený rozsah nemá podřádky)."""
    ok, bad = [], []
    ub = x['UB'][obdobi]
    for tot, parts in VZZ_IDENTITY:
        if tot not in ub or not any(p in ub for p in parts): continue
        s = sum(k * ub.get(p, 0) for p, k in parts.items())
        alt = s + 2 * ub.get(VZZ_C_VOLNE_ZNAMENKO, 0) if VZZ_C_VOLNE_ZNAMENKO in parts else s
        (ok if min(abs(ub[tot] - s), abs(ub[tot] - alt)) <= TOLERANCE else bad).append(f'VZZ {tot}')
    for tag, tot, parts in ROZ_IDENTITY:
        d = x[tag][obdobi]
        if tot not in d or not any(p in d for p in parts): continue
        (ok if abs(d[tot] - sum(d.get(p, 0) for p in parts)) <= TOLERANCE else bad).append(f'{"A" if tag == "UA" else "P"} {tot}')
    ue = x.get('UE', {}).get(obdobi, {})
    for tot, parts in VZZ_U_IDENTITY:  # účelové členění (VetaUE)
        if tot not in ue or not any(p in ue for p in parts): continue
        (ok if abs(ue[tot] - sum(k * ue.get(p, 0) for p, k in parts.items())) <= TOLERANCE else bad).append(f'VZZU {tot}')
    ua, ud = x['UA'][obdobi], x['UD'][obdobi]
    if 1 in ua and 1 in ud:
        (ok if abs(ua[1] - ud[1]) <= TOLERANCE else bad).append('aktiva = pasiva')
    return ok, bad


def validuj_vzz(v):
    """v = {I, II, A, …, P}. Vrací (ok, popis). Prázdný/nulový výkaz: 0 = 0 NENÍ ověření (chyba 7)."""
    if all(not v.get(k) for k in ('I', 'II', 'A', 'D', 'P')):
        return False, 'nulový výkaz (identita 0 = 0 nic neověřuje)'
    full = {k: v.get(k, 0) for k in ('I', 'II', 'A', 'B', 'C', 'D', 'E', 'E1', 'III', 'F', 'P')}
    if opacna_zmena_zasob(full): return True, 'provozní VH = identita (změna stavu zásob je ve výkazu s opačným znaménkem)'
    return (True, 'provozní VH = identita') if ident_ok(full) else (False, 'provozní VH ≠ součet položek')


def validuj_roz(r, zaokr=False):
    """r = {AKT, PAS, VK?, CIZ?}. Vrací (ok_celkem, ok_struktura, popis)."""
    if r.get('AKT') == r.get('PAS') == 0 and r.get('VK') and r.get('VK') == -r.get('CIZ', 0):  # katalog 185
        return True, True, 'nulová bilance: VK + cizí zdroje = 0 přesně'
    if zaokr and r.get('AKT') and abs(r['AKT'] - (r.get('PAS') or 0)) == 1: r = {**r, 'AKT': r['PAS']}  # katalog 206
    if not r.get('AKT') or r.get('AKT') != r.get('PAS'):
        return False, False, 'aktiva ≠ pasiva'
    if 'VK' in r and 'CIZ' in r:
        ok = abs(r['VK'] + r['CIZ'] - r['PAS']) <= max(5, 0.05 * abs(r['PAS']))  # rozdíl = časové rozlišení pasiv
        return True, ok, 'VK + cizí zdroje ≈ pasiva' if ok else 'VK + cizí zdroje ≠ pasiva'
    return True, False, 'jen aktiva = pasiva'


def navaznost(bezne_t1, minule_t, klice):
    """Běžné období výkazu t−1 vs sloupec minulého období výkazu t. 'shoda' | 'rozpor' | None (nelze porovnat)."""
    spol = [k for k in klice if k in bezne_t1 and k in minule_t and (bezne_t1[k] or minule_t[k])]
    if len(spol) < 2: return None
    return 'shoda' if all(abs(bezne_t1[k] - minule_t[k]) <= TOLERANCE for k in spol) else 'rozpor'


RADEK = {**{('VZZ', k): n for k, n in VZZ_RADKY.items()},
         **{('ROZ', k): n for k, n in ROZ_A.items()}, **{('ROZ', k): n for k, n in ROZ_P.items()}}


def strom(hod, nalezene, pravidla, jiste, tol=TOLERANCE):
    """Ověří další řádky stromem součtů. hod = {klíč: hodnota} (jen nalezené nebo ověřené), nalezene = klíče s popiskem
    na straně, jiste = klíče ověřené jinak (aktiva = pasiva, provozní identita). Vrací množinu klíčů, které se smí vydat.
    Identita (součet = Σ ± složky; nenalezená složka = 0) ověří všechny své NALEZENÉ členy, když sedí (±tol) a aspoň jeden
    člen už je ověřený. Nulu a složku s možným ztraceným minusem ověří jen přesný součet (katalog 150). Chyba jednoho čísla by musela přesně vyrovnat chybu jiného. Iteruje se do ustálení
    (ověřené složky ověřují další patro stromu)."""
    ok = set(k for k in jiste if k in hod)
    zmena = True
    while zmena:
        zmena = False
        for tot, parts in pravidla:
            if tot not in hod: continue
            pk = [(p.lstrip('-'), -1 if p.startswith('-') else 1) for p in parts]
            cleny = [tot] + [k for k, _ in pk]
            if not any(k in ok for k in cleny): continue
            nove = {k for k in cleny if k in nalezene and k not in ok}
            if not nove: continue
            d = hod[tot] - sum(z * hod.get(k, 0) for k, z in pk)
            if d and abs(d) <= tol:  # katalog 150: v nepřesném součtu může být nula nepřečtené malé číslo a složka mít ztracené minus
                nove = {k for k in nove if hod[k] and not any(k == q and d == -2 * z * hod[k] for q, z in pk)}
            if nove and abs(d) <= tol:
                ok |= nove; zmena = True
    return ok
