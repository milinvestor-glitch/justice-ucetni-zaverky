"""Závěr výsledovky z PDF: řádky 48–55 (finanční VH, VH před zdaněním, daň, VH po zdanění, převod podílu, VH za období).

Katalog 134–138 (2026-12-24: u 362 z 756 výsledovek z PDF chyběl VH). Popisek řádku 55 je v tiskopisu
MF zalomený na dva řádky, řádek 50 nese vzorec „Součet L.1. až L.2.“ a závěr bývá na další straně, kde jsou sloupce jinde
než na první. Řádky se proto hledají v pořadí tiskopisu (popisek, pak číslo řádku) a sloupce se určují pro každou stranu
zvlášť. Vydá se jen to, co projde řetězem PRED = P + FIN, PO = PRED − DAN, VH = PO − ROZD (±2) od ověřeného provozního VH
téhož období; bez převodu podílu musí být VH = PO přesně (dvakrát vytištěné totéž číslo, zaokrouhlení tu nevzniká)."""
import re
from itertools import product
from .text import radky, cisla
from .sablony import TOLERANCE
from .cteni import lab_vzz, _smeti, _sloupce, _uriznute

PORADI = ['FIN', 'PRED', 'DAN', 'L1', 'L2', 'PO', 'ROZD', 'VH']
CISLO_RADKU = dict(FIN=48, PRED=49, DAN=50, L1=51, L2=52, PO=53, ROZD=54, VH=55)
_KOD = {v: k for k, v in CISLO_RADKU.items()}
_KR = r'(?:[a-z]{1,4} )*'  # označení řádku, zbytky vzorce
_ZNAMENKO = re.compile(r'^[„“”"\'=~+»«—]+(\d[\d.,]*)$')


def popisek(t, posl):
    """Klíč řádku závěru podle textu (LET). posl = index posledního nalezeného řádku v PORADI (−1 = žádný)."""
    ix = PORADI.index
    if re.search(r'f[il]nan[\w ]{0,8}\w*sledek', t): return 'FIN'
    if re.search(r'hospoda\w* (?:\w )?po zdan|hospoda\w* zdan', t): return 'PO'
    if re.search(r'p\wed zdan', t): return 'PRED'
    if re.search(r'prevod podil\w* (?:na )?v', t): return 'ROZD'
    if re.search(r'hospoda\w* za ucet\w* obdob', t): return 'VH'
    if posl >= ix('PRED') and re.match(_KR + r'(?:\w{0,2}dan ?(?:z ?)?p\wi|da z p\wij)', t) and len(t.split()) <= 14:
        if 'splatn' in t: return 'L1'
        if 'odloz' in t: return 'L2'
        if not re.search(r'domer|naklad|zavaz|sazb', t): return 'DAN'
    # řádek 55 zalomený: „*** Výsledek hospodaření ** (ř. 53) - M.“ | „za účetní období (+/-)“ – jen za řádkem 53
    if posl >= ix('PO') and re.fullmatch(_KR + r'\w*sledek hospoda\w*(?: [a-z]{1,4})*', t): return 'VH'
    return None


def _podle_cisla(l):
    """Řádek bez čitelného popisku podle čísla řádku tiskopisu (48–55); za ním už jen čísla nebo smetí bez slov."""
    for i, w in enumerate(l['w']):
        t = w[3].strip().strip('|[]')
        if re.fullmatch(r'0?(?:4\d|5\d)', t) and not any(re.search(r'[^\W\d_]{3,}', v[3]) for v in l['w'][i + 1:]):
            return _KOD.get(int(t), 'jiný'), w[2]
    return None


def _cisla(l, k, gap, xmin):
    """[(x, hodnota, znaménko nejisté)] bez čísla řádku. „„774“, „=33“, „+17“ = OCR znaménka mínus (nebo +): zapíše se jako
    záporné s příznakem a znaménko rozhodne až součet (katalog 137)."""
    ws, nej = [], []
    for w in l['w']:
        m = _ZNAMENKO.match(w[3].strip())
        if m and w[0] > xmin: ws.append((w[0], w[1], w[2], '-' + m.group(1))); nej.append(w[0])
        else: ws.append(w)
    ns = [n for n in cisla(dict(l, w=ws), gap) if n[0] > xmin]
    if ns and ns[0][1] == CISLO_RADKU[k]: ns = ns[1:]
    riz = _uriznute(dict(l, w=ws), gap)  # katalog 139: uříznutá tisícovka je nečitelná buňka, ne číslo
    out, pred = [], xmin
    for n in ns:
        out.append((n[0], n[1], n[1] < 0 and any(pred < x < n[0] for x in nej))); pred = n[0]
    out = [n for n in out if n[0] not in riz]
    sm = riz + [x for x in _smeti(dict(l, w=ws), xmin) if not any(abs(x - n[0]) < 1 for n in ns)]
    return out, sm


def _cti_radek(L, i, k, gap, dy, xmin):
    """Čísla řádku i; prázdný řádek je může mít na sousedním řádku bez textu, řádek 55 i na druhé půlce popisku."""
    ns, sm = _cisla(L[i], k, gap, xmin)
    if ns: return ns, sm
    for j in (i + 1, i - 1, i + 2):
        if not 0 <= j < len(L) or abs(L[j]['y'] - L[i]['y']) > dy * 2: continue
        t = L[j]['t']
        if (_podle_cisla(L[j]) or (k,))[0] != k: continue  # sousední řádek tiskopisu má vlastní číslo
        if len(t.replace(' ', '')) <= 3 or (k == 'VH' and re.match(_KR + r'za ucet\w* obdob', t) and 'obrat' not in t):
            n2, s2 = _cisla(L[j], k, gap, xmin)
            if n2: return n2, s2
    return ns, sm


def najdi(pages, PP, strana):
    """strana = 0-based strana s provozním VH. Vrací {klíč: (strana, čísla, smetí)}; závěr může přecházet na další stranu."""
    R, posl = {}, -1
    # číslo řádku nahrazuje jen popisek, který na stranách nikde není („Výnosové úroky 48 48“ jsou částky, příklad)
    s_popiskem = {popisek(l['t'], 9) for s in (strana, strana + 1) if s < len(pages) and pages[s] for l in radky(pages[s], PP[s][0])}
    for s in (strana, strana + 1):
        if s >= len(pages) or not pages[s]: continue
        tol, gap, dy = PP[s]; ws = pages[s]; L = radky(ws, tol); xmin = 0.4 * max(w[2] for w in ws)
        od = next((i + 1 for i, l in enumerate(L) if lab_vzz(l['t']) == 'P'), 0)
        for i in range(od, len(L)):
            t = L[i]['t']
            if posl >= 1 and re.search(r'obrat za', t): return R
            k = popisek(t, posl)
            if k is None:
                pc = _podle_cisla(L[i])
                if pc and (posl >= 0 or pc[0] == 'FIN') and pc[0] in PORADI and pc[0] not in s_popiskem and pc[1] > 0.3 * max(w[2] for w in ws): k = pc[0]
            if k is None or PORADI.index(k) <= posl: continue
            if posl < 0 and k not in ('FIN', 'PRED'): continue  # závěr začíná řádkem 48 / 49
            ns, sm = _cti_radek(L, i, k, gap, dy, xmin)
            R[k] = (s, ns, sm); posl = PORADI.index(k)
            if k == 'VH': return R
    return R


def _krok(cil, scitance, h, nej):
    """Σ znaménko·hodnota = cíl (±2)? Nejistá znaménka se zkusí obě; vyhoví-li víc možností, nerozhodnuto. Vrací úpravy."""
    kl = [k for k in dict.fromkeys([cil] + [k for k, _ in scitance]) if k in nej and h.get(k)]
    vyh = []
    for zn in product((1, -1), repeat=len(kl)):
        u = {k: z * h[k] for k, z in zip(kl, zn)}; g = {**h, **u}
        if abs(g[cil] - sum(z * g.get(k, 0) for k, z in scitance)) <= TOLERANCE: vyh.append(u)
    return vyh[0] if len(vyh) == 1 else None


def retez(h, neznam, nej, p):
    """Ověřené řádky závěru pro provozní VH p. h = přečtené hodnoty (prázdná buňka 0), neznam = nečitelné buňky, nej =
    klíče s nejistým znaménkem. Vrací {klíč: hodnota} ověřených (postupně 49, 53, 55)."""
    h = dict(h, P=p); nej = set(nej); ok = {}

    def dal(cil, scit, vydat):
        if cil not in h or any(k in neznam for k, _ in scit): return False
        u = _krok(cil, scit, h, nej)
        if u is None: return False
        h.update(u); nej.difference_update(u)
        # katalog 150: tolerance ±2 nesmí schovat ztracené minus (příklad: 165 a −1 → 164, OCR četlo 1) ani nepřečtené
        # malé číslo vydané jako 0 (příklad: 53 a 0 → 51)
        (a, za), (b, zb) = (scit + [(None, 0)])[:2]; preskoc = set()
        if len(scit) == 2 and b in h and h.get(a, 0) + zb * h[b] != h[cil]:
            if h[b] and h.get(a, 0) - zb * h[b] == h[cil]: h[b] = -h[b]
            elif not h[b]: preskoc.add(b)
        ok.update({k: h[k] for k in vydat if k in h and k not in preskoc}); return True
    if not dal('PRED', [('P', 1), ('FIN', 1)], ('PRED', 'FIN')): return ok
    dane = [('DAN', 1)] if 'DAN' in h else []
    if not ((dane or not ({'DAN', 'L1', 'L2'} & neznam)) and dal('PO', [('PRED', 1)] + [(k, -1) for k, _ in dane], ('PO', 'DAN')) and
            (dane or not (h.get('L1') or h.get('L2')))):
        ok.pop('PO', None); ok.pop('DAN', None)
        # řádek 50 nečitelný → daň jako součet 51 + 52 (příklad); vychází-li přesně, vydá se jako dopočtená (katalog 295)
        if 'DAN' in h and h['DAN'] or not dal('PO', [('PRED', 1), ('L1', -1), ('L2', -1)], ('PO',)): return ok
        ok.pop('DAN', None)
        if h['PRED'] - h.get('L1', 0) - h.get('L2', 0) == h['PO']: ok['DAN_DOPOCET'] = h['PRED'] - h['PO']
    if 'VH' in nej and abs(h['VH']) == abs(h['PO']) and not h.get('ROZD'): h['VH'] = h['PO']; nej.discard('VH')
    if 'ROZD' not in neznam and 'VH' in h and (h.get('ROZD') or h['VH'] == h['PO']):
        dal('VH', [('PO', 1), ('ROZD', -1)], ('VH', 'ROZD'))
    return ok


def _hodnoty(R, i, sl, dys):
    """i-té období: na každé straně i-tý sloupec."""
    h, neznam, nej = {}, set(), set()
    for k, (s, ns, sm) in R.items():
        if i >= len(sl[s]): neznam.add(k); continue
        c, dy = sl[s][i], dys[s]
        if c < 0: neznam.add(k); continue
        v = next((n for n in ns if abs(n[0] - c) <= dy * 0.9), None)
        if v: h[k] = v[1]; nej |= {k} if v[2] else set()
        elif any(abs(x - c) <= dy * 1.5 for x in sm): neznam.add(k)
        else: h[k] = 0
    return h, neznam, nej


def _poloha_p(pages, PP, strana, p):
    """x sloupce s ověřeným provozním VH p na jeho straně (None = nenalezen nebo nejednoznačný)."""
    tol, gap, dy = PP[strana]; ws = pages[strana]
    if not ws or not p: return None
    L = radky(ws, tol)
    x = [n[0] for l in L if lab_vzz(l['t']) == 'P' for n in cisla(l, gap) if n[1] == p]
    return x[0] if len(x) == 1 else None


def _sloupec_kodu(S_i):
    """Sloupec čísel řádků nebo vzorců v popisku (20–26, 48–56, „(ř. 30 + 48)“), ne částek."""
    v = [abs(S_i[0][k]) for k in PORADI if S_i[0].get(k)]
    return bool(v) and all(x in (10, 30) or 20 <= x <= 26 or 48 <= x <= 56 for x in v)


def cti_zaver(pages, PP, strana, p_cur, p_pri):
    """dict(cur={…}, pri={…} – jen ověřené řádky, kand={'cur': VH …} – VH jen přečtený (ověří ho až rozvaha, řádek P.22),
    duvod={'cur': proč VH období chybí, …})"""
    out = dict(cur={}, pri={}, kand={}, duvod={})
    R = najdi(pages, PP, strana)
    if not {'PRED', 'PO', 'VH'} & set(R):
        out['duvod'] = dict.fromkeys(('cur', 'pri'), 'řádky 49–55 na straně výkazu ani na další nenalezeny'); return out
    strany = sorted({r[0] for r in R.values()}); dys = {s: PP[s][2] for s in strany}; sl = {}
    for s in strany:
        ends = [n[0] for q, ns, _ in R.values() if q == s for n in ns]
        n_r = sum(1 for q, ns, _ in R.values() if q == s and ns)
        sl[s] = _sloupce(ends, dys[s], 2 if n_r >= 3 else 1)
    # různý počet sloupců na stranách (příklad: „−30“ | „515 0“): období se páruje polohou sloupce, jinak se řádky
    # vedlejší strany nepoužijí
    if len({len(x) for x in sl.values()}) > 1:
        m = max(strany, key=lambda s: len([1 for r in R.values() if r[0] == s and r[1]]))
        for s in strany:
            if s != m: sl[s] = [min((x for x in sl[s] if abs(x - c) <= 3 * dys[s]), key=lambda x: abs(x - c), default=-1e6) for c in sl[m]]
    n = len(next(iter(sl.values()))) if sl else 0
    S = [_hodnoty(R, i, sl, dys) for i in range(n)]
    # katalog 142: řetěz nesmí sednout na sousední období (příklad: běžný FIN se nepřečetl, 540 − 536 ≈ 2 z loňska)
    kody = max((i for i in range(n) if _sloupec_kodu(S[i])), default=-1)  # vlevo od čísel řádků částky nejsou
    castky = [i for i in range(kody + 1, n) if any(S[i][0].get(k) for k in ('PRED', 'DAN', 'PO', 'VH'))]
    px = {'cur': _poloha_p(pages, PP, strana, p_cur), 'pri': _poloha_p(pages, PP, strana, p_pri)}
    if p_cur == p_pri: px = {'cur': None, 'pri': None}

    def smi(per, i):
        if strana in sl and px[per] is not None: return abs(sl[strana][i] - px[per]) <= 2 * dys[strana]
        vlevo = sum(1 for j in castky if j < i)
        return vlevo == 0 if per == 'cur' else vlevo >= 1 or 'cur' in sloupec_ok or len(castky) <= 1
    sloupec_ok = set()
    zac = 0; sloupec = {'cur': 0, 'pri': 1} if n <= 2 else {}  # víc sloupců (čísla řádků) → období určí jen ověřený řádek 49
    for per, p in (('cur', p_cur), ('pri', p_pri)):
        if p is None: continue
        best = None
        for i in range(zac, n):
            if not smi(per, i): continue
            ok = retez(*S[i], p)
            if any(ok.values()) and (best is None or len(ok) > len(best[1])): best = (i, ok)
        if best is None: continue
        # jediný sloupec, který sedí k oběma obdobím: nelze rozhodnout, komu patří
        if per == 'cur' and len(castky) <= 1 and n == 1 and p_pri is not None and any(retez(*S[0], p_pri).values()): continue
        out[per] = best[1]; zac = best[0] + 1; sloupec[per] = best[0]; sloupec_ok.add(per)
    for per, i in sloupec.items():
        if 'VH' in out[per] or i >= n: continue
        h, _, nej = S[i]
        if h.get('VH') and h['VH'] == h.get('PO') and 'VH' not in nej: out['kand'][per] = h['VH']
    for per in ('cur', 'pri'):
        if 'VH' in out[per]: continue
        chybi = [k for k in ('PRED', 'PO', 'VH') if k not in R]
        prazdne = [k for k in ('PRED', 'PO', 'VH') if k in R and not R[k][1]]
        ozn = lambda K: ('řádek ' if len(K) == 1 else 'řádky ') + ', '.join(str(CISLO_RADKU[k]) for k in K)
        out['duvod'][per] = (ozn(chybi) + ' nenalezen' + ('y' if len(chybi) > 1 else '') if chybi else ozn(prazdne) + ' bez čitelného čísla' if prazdne
                        else 'součty řádků 48–55 nesedí (nečitelné číslo)')
    return out
