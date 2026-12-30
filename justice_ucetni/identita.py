"""Identita firmy na straně výkazu (katalog 126): ve sbírce listin bývá omylem založený výkaz jiné firmy
(rozvaha s aktivy 136 001 místo 830). Strana s výkazem, která nese IČO jiné firmy a nikde IČO naší, se nečte.

IČO se bere jen s popiskem (IČO / IČ / DIČ CZ) a s platným kontrolním součtem mod 11; liší-li se od našeho nejvýš ve dvou
číslicích, jde nejspíš o chybu OCR → nerozhodnuto (strana se čte dál)."""
import re
from .text import ND, radky

POPISEK = re.compile(r'^\W*(?:[i1l|]c[o0]?|identifikacni|d[i1l|]c)\W*(?:cislo)?\W*$')
_ICO_TXT = re.compile(r'(?<![a-z0-9])(?:[i1l]c[o0]?|identifikacni\s+cislo(?:\s+osoby)?|d[i1l]c)(?![a-z])[\W_]{0,6}(?:cz)?[\W_]{0,3}((?:\d[ .|\[\]]{0,3}){6,7}\d)(?![\d,])')


_AUDITOR = re.compile(r'auditorsk\w*\s+(?:spolecnost|firm)|\bauditor(?:a|em|ka|ky)?\b\W*(?::|jmen|ing\b|c\W?\s*opravn|razitk)|(?:jmeno|nazev|podpis|razitko|udaje)\s+(?:\w+\s+){0,2}auditor'
                      r'|\baudit\w{0,3}\W+(?:\w+\W+)?(?:spol\b|s\W{0,2}r\W{0,2}o\b|a\W{0,2}s\b)')  # katalog 219: razítko „XY audit spol. s r.o.“


def platne_ico(s):
    """Kontrolní součet IČO (váhy 8…2, mod 11)."""
    if not re.fullmatch(r'\d{8}', s) or s == '00000000': return False
    return (11 - sum(int(c) * v for c, v in zip(s, range(8, 1, -1))) % 11) % 10 == int(s[7])


def _datum(d):
    """Číslice jsou datum bez teček („IČ … 14.03.2023“, „19.5.2021“) – součet mod 11 mu vyjde každému jedenáctému."""
    d = d.lstrip('0')
    return re.fullmatch(r'(?:[1-9]|[12]\d|3[01])(?:0?[1-9]|1[0-2])(?:19[89]\d|20[0-4]\d)', d) is not None


def _cislice(s): return re.sub(r'\D', '', s)


def ico_strany(ws, tol):
    """Platná IČO s popiskem na straně: na témže řádku, nebo v buňce pod popiskem (tiskopis s rámečky)."""
    L = radky(ws, tol); out = set()
    # katalog 202 (příklad): IČO auditora v podpisové části výkazu není IČO jiné firmy → řádky od zmínky o auditorovi se neberou
    k = next((i for i, l in enumerate(L) if _AUDITOR.search(ND(' '.join(w[3] for w in l['w'])))), None)
    if k is not None: L = L[:k]; ws = [w for l in L for w in l['w']]
    for t in [' '.join(w[3] for w in l['w']) for l in L] + [' '.join(w[3] for w in ws)]:
        for m in _ICO_TXT.finditer(ND(t)):
            d = _cislice(m.group(1)).zfill(8)
            if platne_ico(d) and not _datum(d): out.add(d)
    for i, l in enumerate(L):
        for w in l['w']:
            if not POPISEK.match(ND(w[3])): continue
            sirka = max(w[2] - w[0], 1)
            for l2 in L[i + 1:i + 4]:  # číslice pod popiskem, po rámečcích i vcelku
                d = _cislice(''.join(v[3] for v in l2['w'] if re.fullmatch(r'[\d|\[\] .]+', v[3]) and w[0] - 5 * sirka <= v[0] <= w[2] + 8 * sirka))
                if len(d) in (7, 8) and platne_ico(d.zfill(8)) and not _datum(d): out.add(d.zfill(8)); break
    return out


def ma_ico(ws, ico):
    """Naše IČO kdekoli na straně (i bez popisku, s mezerami nebo v rámečcích, i bez úvodních nul)."""
    t = ' '.join(w[3] for w in ws); jadro = ico.lstrip('0')
    vzor = r'[\s.|\[\]]{0,3}'.join(jadro)
    return re.search(r'(?<!\d)0{0,3}[\s.|]{0,3}' + vzor + r'(?!\d)', t) is not None


def podobne(a, b):
    """Nejspíš totéž IČO s chybou OCR: nejvýš dvě jiné číslice, nebo jedna chybějící / přebývající."""
    if sum(x != y for x, y in zip(a, b)) <= 2: return True
    a, b = a.lstrip('0'), b.lstrip('0')
    bez = lambda x: {x[:i] + x[i + 1:] for i in range(len(x))}
    return a in bez(b) or b in bez(a) or bool(bez(a) & bez(b))


def firma_strany(verze, ico):
    """verze = [(slova, tolerance řádku)] téže strany (text, jednotlivá OCR). Vrací 'nase' | IČO jiné firmy | None (neuvedeno
    / nerozhodnuto). Naše IČO v kterékoli verzi rozhoduje."""
    cizi = set()
    for ws, tol in verze:
        if not ws: continue
        if ma_ico(ws, ico): return 'nase'
        cizi |= ico_strany(ws, tol)
    if not cizi: return None
    if any(podobne(c, ico) for c in cizi): return None
    return sorted(cizi)[0]
