"""Podrobné řádky výkazu z PDF (katalog 154): celá osnova vyhlášky, ne jen řádky se zkratkou.

Vstup = strany přečteného výkazu a jeho už ověřené hlavní hodnoty. Postup:
 1. řádky strany se přiřadí k osnově (osnova.OSNOVA) zarovnáním, které drží pořadí tiskopisu: podobnost popisku + označení
    (B.II.2.) + číslo řádku; stejné popisky (Pohledávky z obchodních vztahů 48 × 58) rozliší pořadí a označení;
 2. sloupec běžného / minulého období se na každé straně určí podle toho, kde stojí už ověřená hlavní čísla – ne odhadem;
 3. hodnoty ověřují součty stromu (strom_xml.STROM): podřádky musí dát nadřazený řádek.
Stav hodnoty: 'soucet' (součet sedí přesně), 'soucet±' (sedí do ±2), 'neovereno' (řádek i sloupec jednoznačné, součet nejde
spočítat), jinak se číslo nevydá a stav nese důvod. Co je v dokumentu vyplněné a nevydalo se, je vždy v seznamu nepřečtených."""
import re
from collections import Counter
from functools import lru_cache
from difflib import SequenceMatcher
from .text import radky, cisla, LET, ND, NUMTOK
from .cteni import _smeti, _uriznute, _sloupce, rozdel_vedle_sebe, lab_vzz, _sloupec_cisel_radku, obdobi_sloupce, _pasmo_hlavicky
from .osnova import OSNOVA, POPIS, OZNACENI, JINAK
from .strom_xml import STROM
from .sablony import VZZ_RADKY, ROZ_A, ROZ_P, TOLERANCE

VYDAT = ('soucet', 'soucet±', 'dvojí čtení', 'neovereno')
KLIC = {('UB', n): k for k, n in VZZ_RADKY.items()} | {('UA', n): k for k, n in ROZ_A.items()} | {('UD', n): k for k, n in ROZ_P.items()}
RADEK = {k: r for r, k in KLIC.items()}
OBRAT = (56, {1: 1, 2: 1, 20: 1, 31: 1, 35: 1, 39: 1, 46: 1})
_OZN = re.compile(r'^(?:\*{1,3}|(?:[A-M]|[IVX]{1,4}|\d)(?:[.,](?:[IVX]{1,4}|\d{1,2}))*[.,]?|\+|[A-C]\.?\+[A-C]\.?)$')
_KRATKE = {'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm', 'ii', 'iii', 'iv', 'v', 'vi', 'vii', 'r', 'az', 'x', 'n', 's'}
_VZOREC = re.compile(r'\s*\((?:sou[cč]et|[řr]\.|[A-M*IVX]+\.|\+/|[-–+]\)).*$', re.I)


def _norm(p): return LET(p).replace(' ', '')


_PORADI = {(t, n): o.split('.')[-1] for t, R in OSNOVA.items() for n, o, _ in R}  # poslední část označení řádku
_POP = {t: [(n, tuple(o.split('.')) if o and o[0] != '*' else (o,), (_norm(p),) + tuple(_norm(x) for x in JINAK.get((t, n), ()))) for n, o, p in R] for t, R in OSNOVA.items()}


def _popisek(l):
    """(označení jako n-tice, popisek bez mezer a bez vzorce). Před prvním slovem (≥ 3 písmena) stojí jen označení a smetí OCR
    („[8.1I. 1.2. Stavby“, „(B. (Stálá aktiva (ř. 4 + 14)“)."""
    # katalog 241 (tisk MC-EKON): „A K T I V A   C E L K E M“ – bez kotvy celkového součtu by na straně nešel určit sloupec
    p = re.match(r'(?:aktiva|pasiva)celkem', ''.join(w[3].strip() if len(w[3].strip()) == 1 else ' ' for w in l['w']).lower())
    if p: return (), p[0]
    ozn, slova = [], []
    for w in l['w']:
        t = w[3].strip(); c = t.strip('|[](){}!:;„“"\' ')
        if not slova:
            if re.search(r'[^\W\d_]{3,}', c) and not re.fullmatch(r'[IVXl]+[.,]*', c) and not _OZN.match(c): slova.append(re.sub(r'^(?:[A-Z](?:[.,][\dIVXl]+)*[.,]*)[|\[\]/j(]+', '', c))
            elif _OZN.match(c) and len(ozn) < 6: ozn.append(c)
            continue
        if NUMTOK.match(t) or re.match(r'\((?:sou|ř|r\.|[A-M]\.|[IVX]+\.|\d)', t, re.I): break
        if re.search(r'[^\W\d_]', t): slova.append(t)
    s = LET(' '.join(slova)).split()
    while s and (s[-1] in _KRATKE or s[-1] == 'soucet'): s = s[:-1]
    if 'soucet' in s and s.index('soucet') > 0: s = s[:s.index('soucet')]
    if re.match(r'v[lh] ?kap( |$)', ' '.join(s)): s = ['vlastnikapital']  # katalog 234: „Vl.kap.(A.I.+A.II.+…)“
    o = re.sub(r'[.,]+', '.', '.'.join(ozn)).strip('.')
    return tuple(x for x in o.split('.') if x), ''.join(s)


@lru_cache(maxsize=20000)
def _znaky(a): return Counter(a), {a[i:i + 2] for i in range(len(a) - 1)}


def _pomer(a, b):
    """SequenceMatcher.ratio s levnou horní mezí (stejné znaky bez pořadí, společné dvojice znaků): zjevně jiné popisky se přesně nepočítají."""
    (p, da), (q, db) = _znaky(a), _znaky(b)
    if len(da & db) < 0.3 * min(len(da), len(db)) or 2 * sum(min(c, q[z]) for z, c in p.items() if z in q) < 0.68 * (len(a) + len(b)): return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


@lru_cache(maxsize=200000)
def _podob(a, b):
    if not a: return 0.0
    if a == b: return 1.0
    la, lb = len(a), len(b)
    r = _pomer(a, b) if min(la, lb) / max(la, lb) > 0.5 else 0.0
    if lb > la + 3 and la >= 12: r = max(r, 0.97 * _pomer(a, b[:la]))  # zalomený popisek
    if la > lb + 3 and lb >= 8: r = max(r, 0.9 * _pomer(a[:lb], b))   # zbytek vzorce za popiskem
    return r


def _ozn_body(oz, kod):
    if not oz or not kod or not kod[0]: return 0.0
    if oz == kod: return 0.35
    if len(oz) < len(kod) and kod[-len(oz):] == oz: return 0.22
    if kod[0].startswith('*'): return 0.2 if oz[0].startswith('*') else -0.1
    return -0.15


def _spoj_zalomene(L, osn):
    """Katalog 231 (tisk z daňového portálu, 11 pekáren z 48): dlouhý popisek je zalomený na tři řádky a označení s čísly stojí uprostřed
    („Úpravy hodnot dlouhodobého nehmotného a hmotného | E.1.1. … 370 353 | majetku - trvalé“). Spojí se, jen když okolní řádky nemají označení ani
    číslo, leží stejně daleko a spojený popisek odpovídá řádku osnovy s přesně stejným označením."""
    holy = lambda l: not _popisek(l)[0] and not any(NUMTOK.match(w[3].strip()) for w in l['w'])
    out = []; i = 0
    while i < len(L):
        a, m, b = (L[i:i + 3] + [None] * 3)[:3]
        if b and a['s'] == m['s'] == b['s'] and holy(a) and (holy(b) or '=' in [w[3].strip() for w in a['w']] and not _popisek(b)[1]) and abs((m['y'] - a['y']) - (b['y'] - m['y'])) <= 0.3 * m['dy']:
            W = m['w']; n = next((k for k, w in enumerate(W) if not (_OZN.match(w[3].strip()) and re.search(r'[A-Z.]', w[3]))), len(W))
            k = next((k for k in range(n, len(W)) if NUMTOK.match(W[k][3].strip())), len(W))
            w = W[:n] + a['w'] + W[n:k] + b['w']; oz, tx = _popisek(dict(w=w))
            if oz and any(x[2] == oz and max(_podob(tx, q) for q in x[3]) >= 0.9 for x in osn):
                w += W[k:]; out.append(dict(m, w=w, t=LET(' '.join(q[3] for q in w if not NUMTOK.match(q[3].strip()))))); i += 3; continue
        out.append(L[i]); i += 1
    return out


def _zarovnej(L, osn, cislo=None):
    """[(index řádku strany, index řádku osnovy, podobnost, jednoznačné)] – nejlepší přiřazení, které drží pořadí tiskopisu."""
    P = [_popisek(l) for l in L]
    S = []
    for i, (oz, tx) in enumerate(P):
        r = {}
        if len(tx) >= 4:
            for j, (tag, n, kod, pop) in enumerate(osn):
                s = max(_podob(tx, q) for q in pop)
                if s < 0.68: continue
                b = s - 0.55 + _ozn_body(oz, kod)
                if cislo and cislo(L[i], tag, n): b += 0.25
                if b > 0.05: r[j] = (b, s)
        S.append(r)
    N = len(osn); D = [[0.0] * (N + 1)]; Z = []
    for i in range(len(L)):
        p = D[-1]; d = [0.0] * (N + 1); z = [0] * (N + 1); r = S[i]
        for j in range(1, N + 1):
            a, b = p[j], d[j - 1]
            c = p[j - 1] + r[j - 1][0] if j - 1 in r else -1
            m = max(a, b, c); d[j] = m; z[j] = 2 if m == c else (0 if m == a else 1)
        D.append(d); Z.append(z)
    out = []; i, j = len(L), N
    while i and j:
        k = Z[i - 1][j]
        if k == 2: out.append((i - 1, j - 1)); i -= 1; j -= 1
        elif k == 0: i -= 1
        else: j -= 1
    out.reverse(); res = []
    for q, (i, j) in enumerate(out):
        lo = out[q - 1][1] if q else -1; hi = out[q + 1][1] if q + 1 < len(out) else N
        # součet a jeho podřádek se stejným popiskem (A.I. a A.I.1. Základní kapitál), na straně jen jeden: je to součet
        t0 = osn[j]; pr = next((k for k in range(lo + 1, j) if k in S[i] and osn[k][3][0] == t0[3][0] and t0[1] in dict(STROM[t0[0]]).get(osn[k][1], ())), None)
        if pr is not None: j, dite = pr, j
        else: dite = next((k for k in S[i] if j < k < hi and osn[k][3][0] == t0[3][0] and osn[k][1] in dict(STROM[t0[0]]).get(t0[1], ())), None)
        b, s = S[i][j]
        silne = _ozn_body(P[i][0], osn[j][2]) if dite is not None else 0
        if dite is not None and _ozn_body(P[i][0], osn[dite][2]) > max(silne, 0): j, dite = dite, None; b, s = S[i][j]
        jine = [S[i][k][0] for k in S[i] if lo < k < hi and k not in (j, dite) and not (s == 1 > S[i][k][1])]  # přesný popisek × jen podobný
        res.append((i, j, s, b >= 0.25 and not any(x > b - 0.12 for x in jine)))
    return res


def _sloupec(body, dy, vzor=None):
    """Nejčastější x (pravý okraj) z hlasů; None když hlas chybí. Při rovnosti ten nejblíž sloupci z jiné strany výkazu (vzor), bez vzoru ten
    víc vpravo (brutto | netto s prázdnou korekcí)."""
    cl = _shluky(body, dy)
    if not cl: return None, 0
    n = max(map(len, cl)); m = min((c for c in cl if len(c) == n), key=lambda c: -c[-1] if vzor is None else abs(sum(c) / n - vzor))
    return sum(m) / n, n


def _shluky(body, dy):
    cl = []
    for x in sorted(body):
        if cl and x - cl[-1][-1] <= dy * 0.9: cl[-1].append(x)
        else: cl.append([x])
    return cl


def _nerozhodne(body, dy):
    """Katalog 233: hlasy pro sloupec jsou nerozhodné (stejný nejvyšší počet pro víc sloupců)."""
    n = [len(c) for c in _shluky(body, dy)]
    return n.count(max(n, default=0)) > 1


def _posunuta_strana(X, vzor, s, cast, xs, dy, cisla_radku=None):
    """Katalog 242 (příklad: pokračování pasiv naskenované o 95 bodů vedle): strana bez ověřeného čísla má právě dva sloupce a jejich
    rozestup je stejný jako na straně, kde jsou sloupce jisté → běžné | minulé. Jinak beze změny."""
    v = {per: {q[0]: q for q in vzor.get((cast, per), ()) if q[3]} for per in ('cur', 'pri')}
    spol = set(v['cur']) & set(v['pri']); sl = sorted(c for c in _sloupce(xs, dy, 3) if cisla_radku is None or c > cisla_radku[1] + dy)
    if not spol or len(sl) != 2: return X
    k = min(spol, key=lambda q: abs(q - s[0])); m = v['cur'][k]
    if abs((sl[1] - sl[0]) - (v['pri'][k][1] - m[1])) > dy * 0.5: return X
    return {'cur': (sl[0], 0), 'pri': (sl[1], 0)}


def _bezny_sloupec(ix, L, zn, dy, hlavicka, cast):
    """Katalog 183 (příklad: pasiva 34 | 34, vlastní kapitál 34 | 34): ověřená čísla obou období jsou stejná a sedí do dvou sloupců → počet
    hlasů neříká, který je běžný; rovnost hlasů dřív vybrala pravý = minulý (VH minulých let −9 místo −16, součet to nepozná).
    Rozhodne číslo, které je v obou obdobích jiné, pak hlavička sloupce, pak pořadí běžné | minulé. Vrací None (hlasy stačí),
    jinak (x běžného sloupce | None = nejde určit, x sloupce minulého období | None)."""
    H = [(n[0], zn['cur'][r] == zn['pri'].get(r), i) for i, r in ix for n in L[i]['n'] if zn['cur'].get(r) and n[1] == zn['cur'][r]]
    if not H or not zn['pri'] or not all(st for _, st, _ in H): return None
    cl = []
    for x, _, i in sorted(H):
        if cl and x - cl[-1][-1][0] <= dy * 0.9: cl[-1].append((x, i))
        else: cl.append([(x, i)])
    xs = [sum(x for x, _ in c) / len(c) for c in cl]
    # čísla, která jsou v obou obdobích jiná a hlavní čtečka je zná jen neověřená (−16 × −9)
    ruzne = [(n[0], per) for i, r in ix for per, jine in (('cur', 'pri'), ('pri', 'cur')) for n in L[i]['n']
             if zn[per + ' neověřené'].get(r) and n[1] == zn[per + ' neověřené'][r] and sum(q[1] == n[1] for q in L[i]['n']) == 1 and n[1] != {**zn[jine + ' neověřené'], **zn[jine]}.get(r)]
    druh = lambda x: {per for y, per in ruzne if abs(y - x) <= dy * 0.9}
    hl = [obdobi_sloupce(hlavicka, x) for x in xs]
    if any(h is False for h in hl): b = max(i for i, h in enumerate(hl) if h is False)            # brutto | netto pod „běžné“: netto je vpravo
    elif any(h is True for h in hl): b = max((i for i, h in enumerate(hl) if h is None and i < hl.index(True)), default=None)
    elif len(xs) >= 2: b = len(xs) - 2                                                             # … běžné | minulé
    else: b = None
    if b is None or druh(xs[b]) == {'pri'}: return None, None
    m = next((x for x in xs[b + 1:]), None)
    return xs[b], m


def _sleduj(body, kotvy, x, dy):
    """Zkosený sken (příklad: sloupec se cestou dolů posune o 37 bodů): od ověřených čísel se jde po řádcích a sloupec se posouvá
    s posledním přijatým číslem. body = [(y, x)] čísel na přiřazených řádcích; vrací funkci y → x sloupce."""
    P = sorted(kotvy) or [(min((y for y, _ in body), default=0), x)]
    for smer in (1, -1):
        y0, x0 = P[-1] if smer == 1 else P[0]
        for y in sorted({y for y, _ in body if (y - y0) * smer > 0}, reverse=smer < 0):
            k = min((b for yy, b in body if yy == y), key=lambda b: abs(b - x0))
            if abs(k - x0) <= dy * 0.6 and abs(k - x) <= dy * 3: P.append((y, k)); x0 = k
    return lambda y: min(P, key=lambda p: abs(p[0] - y))[1]


def _cislo_radku(L, prir, osn):
    """Číslo řádku na tiskopisu = číslo XML (nebo pořadí) + posun; posun rozhodne většina jistých přiřazení každé části výkazu."""
    H = {}
    poradi = {(t, n): i + 1 for t, R in OSNOVA.items() for i, (n, _, _) in enumerate(R)}
    for i, j, s, jed in prir:
        if s < 0.85: continue
        tag, n = osn[j][:2]
        for w in L[i]['w']:
            t = w[3].strip('|[]. ')
            if re.fullmatch(r'0{0,2}\d{1,3}', t):
                H.setdefault((tag, 'n'), Counter())[int(t) - n] += 1; H.setdefault((tag, 'p'), Counter())[int(t) - poradi[tag, n]] += 1
    vyb = {}
    for tag in {k[0] for k in H}:
        k, (d, c) = max(((k, H[tag, k].most_common(1)[0]) for k in 'np' if (tag, k) in H), key=lambda x: x[1][1])
        if c >= 5: vyb[tag] = (k, d)

    def shoda(l, tag, n):
        if tag not in vyb: return False
        k, d = vyb[tag]; c = (n if k == 'n' else poradi[tag, n]) + d
        return any(re.fullmatch(r'0{0,2}%d' % c, w[3].strip('|[]. ')) for w in l['w'])
    return shoda if vyb else None


def precti(vyk, strany, zname):
    """vyk 'ROZ' | 'VZZ'; strany = [(slova, (tol, gap, dy))] v pořadí; zname = {'cur': {klíč balíčku: hodnota}, 'pri': …} ověřené hlavní
    hodnoty v jednotkách výkazu. Vrací čtení bez ověření {'cur': {(část, řádek): (hodnota | None, stav)}, 'pri': …, 'neurcene': počty, 'sloupce'}; ověřuje spoj()."""
    osn = [(t, n, k, p) for t in (('UA', 'UD') if vyk == 'ROZ' else ('UB',)) for n, k, p in _POP[t]]
    L = []
    for s, (ws, (tol, gap, dy)) in enumerate(strany):
        xm = 0.3 * max(w[2] for w in ws)
        for l in rozdel_vedle_sebe(radky(ws, tol)):
            L.append(dict(l, s=(s, l['y'] >= 5e4), gap=gap, dy=dy, xm=l.get('xmin', xm)))
    L = _spoj_zalomene(L, osn)
    pr = _zarovnej(L, osn); c = _cislo_radku(L, pr, osn)
    if c: pr = _zarovnej(L, osn, c)
    prir = {i: (osn[j][:2], s, jed) for i, j, s, jed in pr}
    # katalog 204 (příklad: popisek na dvou řádcích „Nerozdělený zisk minulých let nebo | neuhrazená ztráta minulých let 69 055“):
    # číslo patří řádku A.IV.1, ne samostatné neuhrazené ztrátě tiskopisu před rokem 2018
    for i in [i for i, x in prir.items() if x[0] == ('UD', 20)]:
        t = LET(' '.join(w[3] for w in L[i - 1]['w'])).replace(' ', '') if i and L[i - 1]['s'] == L[i]['s'] else ''
        if 'nerozdelenyzisk' in t and t.endswith('nebo'):
            prir.pop(i - 1, None)
            if not any(x[0] == ('UD', 19) for x in prir.values()): prir[i] = (('UD', 19), *prir[i][1:])
    # katalog 218 (příklady: tisk z portálu má řádky v náhodném pořadí, C.I.3, C.IV., C.II.2.1. …): řádek, který zarovnání podle
    # pořadí vynechalo, se přiřadí, jen když přesně sedí celé vytištěné označení i popisek (bez označení: popisek, který osnova má jen jednou)
    dalsi = {}; pocet = Counter(q for x in osn for q in set(x[3])); popisky = [_popisek(l) for l in L]
    for i, (r, sim, jed) in list(prir.items()):
        oz, tx = popisky[i]
        if sim < 1 and r[0] != 'UB' and r[1] == 1 and pocet[tx] == 1: prir.pop(i)  # „Aktiva celkem“ až za dalšími řádky se podobá i „Pasiva celkem“
        elif sim == 1 and len(oz) >= 2 and '.'.join(oz) == OZNACENI[r]: prir[i] = (r, sim, True)
        elif sim < 1 and oz and '.'.join(oz) != OZNACENI[r] and any(x[2] == oz and tx in x[3] for x in osn): prir.pop(i)  # katalog 232: přesně sedí na jiný řádek
    obs = {x[0] for x in prir.values()}
    for i, l in enumerate(L):
        if i in prir: continue
        oz, tx = popisky[i]
        k = [x[:2] for x in osn if tx in x[3] and x[:2] not in obs and (x[2] == oz if oz and oz[0][0] != '*' else len(tx) >= 10 and pocet[tx] == 1)]
        if len(k) == 1: dalsi.setdefault(k[0], []).append(i)
    for r, i in dalsi.items():
        if len(i) == 1: prir[i[0]] = (r, 1.0, True)
    # katalog 216 (příklad: přeházené řádky, „C.II.2.1. Pohledávky z obchodních vztahů“ před „C.II.2.“): dva řádky osnovy se stejným popiskem
    # rozliší celé vytištěné označení, ne pořadí na straně
    obs = {x[0] for x in prir.values()}
    for i, (r, sim, jed) in list(prir.items()):
        oz = _popisek(L[i])[0]; pop = POPIS[r]
        if len(oz) < 3 or '.'.join(oz) == OZNACENI[r]: continue
        dv = [x[:2] for x in osn if x[0] == r[0] and x[2] == oz and POPIS[x[:2]] == pop]
        if dv: prir[i] = (dv[0], sim, jed) if dv[0] not in obs else (r, sim, False); obs = {x[0] for x in prir.values()}
    # katalog 217 (příklad: „Poskytnuté zálohy na dl. nehmotný majetek | a nedokončený dl. nehmotný majetek“ = B.I.5, ne B.I.5.1): první půlka
    # dvouřádkového popisku součtu zní jako jeho první podřádek; bez označení a bez nadřazeného řádku na straně je to součet, nebo se neví
    for i, (r, sim, jed) in list(prir.items()):
        if r not in (('UA', 12), ('UA', 25)) or _popisek(L[i])[0][-2:] == ('5', '1') or (c and c(L[i], *r)): continue
        n = ('UA', r[1] - 1)
        if n in obs: continue
        t = LET(' '.join(w[3] for w in L[i + 1]['w'])) if i + 1 < len(L) and L[i + 1]['s'] == L[i]['s'] else ''
        prir[i] = (n, sim, jed) if re.search(r'\ba nedokon', t) else (r, sim, False)
    zn = {per: {RADEK[k]: v for k, v in (zname.get(per) or {}).items() if RADEK.get(k) and isinstance(v, int)} for per in ('cur', 'pri', 'cur neověřené', 'pri neověřené')}
    for i, l in enumerate(L): l['n'] = [n for n in cisla(l, l['gap']) if n[0] > l['xm']]
    # řádek jen s čísly (OCR / dvouřádkový popisek): patří k nejbližšímu přiřazenému řádku bez čísel, jen když je jediný
    # a jen když stojí blíž než půl řádku (příklad: číslo řádku s nečitelným popiskem „C. Závazky“ se přilepilo k rezervám)
    neurc = []; volne = set()
    odst = {s: sorted(b - a for a, b in zip(y, y[1:]) if b > a) for s, y in ((s, [L[i]['y'] for i in sorted(prir) if L[i]['s'] == s]) for s in {l['s'] for l in L})}
    roztec = {s: d[len(d) // 2] for s, d in odst.items() if d}
    for i, l in enumerate(L):
        if i in prir or not l['n']: continue
        bl = [j for j in (i - 1, i + 1) if j in prir and L[j]['s'] == l['s'] and abs(L[j]['y'] - l['y']) <= l['dy'] * 1.6
              and not any(abs(a[0] - b[0]) <= l['dy'] * 0.9 for a in L[j]['n'] for b in l['n'])]  # katalog 230: „účty 331“ u popisku není číslo ve sloupci
        # „2. 9 896“ pod dvouřádkovým popiskem řádku D.2: rozhodne pořadové číslo (příklad)
        m = re.fullmatch(r'(?:\d\.)*(\d)[.,]', l['w'][0][3]); vlastni = [j for j in bl if m and prir[j][1] >= 0.8 and _PORADI[prir[j][0]] == m[1]]
        if vlastni == [i - 1]: L[i - 1]['n'] = sorted(L[i - 1]['n'] + l['n']); L[i - 1]['w2'] = l['w']; continue
        bl = [j for j in bl if abs(L[j]['y'] - l['y']) <= 0.6 * roztec.get(l['s'], 1e9)]
        if len(bl) == 2:  # číslo o kousek výš / níž než popisek: jasně bližší řádek (příklad, textová vrstva z OCR)
            bl.sort(key=lambda j: abs(L[j]['y'] - l['y']))
            if abs(L[bl[0]]['y'] - l['y']) <= 0.45 * abs(L[bl[1]]['y'] - l['y']): bl = bl[:1]
        if len(bl) == 1 and (len(l['t'].replace(' ', '')) <= 3 or bl[0] == i - 1): L[bl[0]]['n'] = sorted(L[bl[0]]['n'] + l['n']); L[bl[0]]['w2'] = l['w']; volne.add(bl[0])
        else: neurc.append(i)
    # katalog 209 (příklad: „Poskytnuté zálohy na DHM a nedokončený | B.II.5. DHM 7 701“; 7 firem z 60): číslo bez určeného popisku mezi dvěma
    # určenými řádky, mezi nimiž v osnově řádek chybí → kandidát 'mezera'; vydá se, jen když s ním nadřazený součet vyjde přesně (_over)
    por = {x[:2]: j for j, x in enumerate(osn)}; mezera = {}
    for i in neurc:
        p = next((k for k in range(i - 1, -1, -1) if k in prir), None); q = next((k for k in range(i + 1, len(L)) if k in prir), None)
        if p is None or q is None or not L[p]['s'] == L[i]['s'] == L[q]['s'] or any(k in neurc for k in range(p + 1, q) if k != i): continue
        a, b = por[prir[p][0]], por[prir[q][0]]; mezi = osn[a + 1:b]
        r = [x[:2] for x in mezi if prir[q][0][0] == x[0] and prir[q][0][1] in dict(STROM[x[0]]).get(x[1], ())] or [x[:2] for x in mezi if len(mezi) == 1]
        if r and r[-1][0] == prir[p][0][0]: mezera[i] = r[-1]
    out = {'cur': {}, 'pri': {}, 'neurcene': {'cur': 0, 'pri': 0}, 'sloupce': {}}
    # strany s ověřeným číslem napřed: pokračování výkazu bez hlavních řádků převezme jejich sloupce (stejný tiskopis)
    kde = [(s, cast) for s in sorted({l['s'] for l in L}) for cast in (('UA', 'UD') if vyk == 'ROZ' else ('UB',))]
    kotv = lambda s, cast: any(L[i]['s'] == s and prir[i][0][0] == cast and zn['cur'].get(prir[i][0]) for i in prir)
    vzor = {}
    # katalog 233 (3 stejná čísla v jediném ověřeném řádku strany, „11 | 0 | 11 | 11“): strana s nerozhodnými hlasy až po stranách, kde je sloupec jistý
    hlasy = lambda s, cast, per: [n[0] for i in sorted(prir) if L[i]['s'] == s and prir[i][0][0] == cast and zn[per].get(prir[i][0])
                                  for n in L[i]['n'] if n[1] == zn[per][prir[i][0]]]
    dy_ = {l['s']: l['dy'] for l in L}
    for s, cast in sorted(kde, key=lambda k: (not kotv(*k), _nerozhodne(hlasy(*k, 'cur'), dy_[k[0]]))):
            idx = [i for i in range(len(L)) if L[i]['s'] == s]; dy = L[idx[0]]['dy']
            ix = [i for i in idx if i in prir and prir[i][0][0] == cast]
            if not ix: continue
            X = {}; sirka = max(w[2] for i in idx for w in L[i]['w'])
            for per in ('cur', 'pri'):
                vz = [v for v in vzor.get((cast, per), ()) if v[3]]
                vz = min(vz, key=lambda v: abs(v[0] - s[0])) if vz else None
                X[per] = _sloupec(hlasy(s, cast, per), dy, vz and vz[1] * (1 if 0.9 <= sirka / vz[2] <= 1.1 else sirka / vz[2]))
            y0 = min(L[i]['y'] for i in ix)
            bez = _bezny_sloupec([(i, prir[i][0]) for i in ix], L, zn, dy, _pasmo_hlavicky([L[i] for i in idx], y0, dy), cast)
            if bez: X = {'cur': (bez[0], len(X['cur']) if bez[0] is not None else 0), 'pri': (bez[1], 1 if bez[1] is not None else 0)}
            for per in ('cur', 'pri'):
                if X[per][0] is not None: vzor.setdefault((cast, per), []).append((s[0], X[per][0], sirka, not _nerozhodne(hlasy(s, cast, per), dy)))
                elif (cast, per) in vzor:
                    _, x0, s0, _ = min(vzor[cast, per], key=lambda v: abs(v[0] - s[0]))
                    if not 0.9 <= sirka / s0 <= 1.1: x0 *= sirka / s0  # strana v jiném měřítku (příklad)
                    sl = [c for c in _sloupce([n[0] for i in ix for n in L[i]['n']], dy, 2) if abs(c - x0) <= dy * 2.5]
                    if sl: X[per] = (min(sl, key=lambda c: abs(c - x0)), 0)
                if X[per][0] is None and zn[per + ' neověřené']:  # katalog 164: sloupec podle neověřených čísel, jen když mu žádné ověřené neodporuje
                    x = _sloupec([n[0] for i in ix for n in L[i]['n'] if zn[per + ' neověřené'].get(prir[i][0]) and n[1] == zn[per + ' neověřené'][prir[i][0]]], dy)
                    if x[0] is not None and not any(n[1] == zn[per][prir[i][0]] and abs(n[0] - x[0]) > dy * 0.9 for i in ix if zn[per].get(prir[i][0])
                                                    and not any(q[1] == zn[per][prir[i][0]] and abs(q[0] - x[0]) <= dy * 0.9 for q in L[i]['n']) for n in L[i]['n']): X[per] = (x[0], 0)
            if cast != 'UA' and X['cur'][0] is None and X['pri'][0] is None: X = _posunuta_strana(X, vzor, s, cast, [n[0] for i in ix for n in L[i]['n']], dy, _sloupec_cisel_radku([L[i] for i in idx], L[idx[0]]['gap']))
            xc, xp = X['cur'], X['pri']; cr = _sloupec_cisel_radku([L[i] for i in idx], L[idx[0]]['gap']) if cast == 'UA' else None
            if xc[0] is None:  # vyplněné řádky se nesmí tiše ztratit
                for i in ix:
                    if any(n[1] for n in L[i]['n']): out['cur'].setdefault(prir[i][0], (None, 'sloupec období nejde určit'))
                continue
            if xp[0] is not None and abs(xp[0] - xc[0]) <= dy * 0.9:  # obě období mají stejná čísla: pořadí sloupců běžné | minulé
                xp = (None, 0)
            for per, (x, hl) in (('cur', xc), ('pri', xp)):
                if x is None: continue
                H = out[per]; out['sloupce'][s, cast, per] = (x, hl)
                xy = _sleduj([(L[i]['y'], n[0]) for i in ix for n in L[i]['n']],
                             [(L[i]['y'], n[0]) for i in ix for n in L[i]['n'] if hl and zn[per].get(prir[i][0]) and n[1] == zn[per][prir[i][0]] and abs(n[0] - x) <= dy * 0.9], x, dy)
                for i in ix:
                    r, sim, jed = prir[i]; l = L[i]; x = xy(l['y'])
                    v = next((n[1] for n in l['n'] if abs(n[0] - x) <= dy * 0.9), None)
                    if v is None:
                        ww = dict(l, w=l['w'] + l.get('w2', []))
                        vad = any(abs(e - x) <= dy * 0.9 for e in _smeti(ww, l['xm'])) or any(abs(e - x) <= dy * 0.9 for e in _uriznute(ww, l['gap']))
                        # aktiva: brutto (a korekce) vyplněné, netto prázdné → netto se nepřečetlo (příklad: textová vrstva skenu ho nemá);
                        # prázdné smí být, jen když brutto − korekce = 0
                        lev = [n[1] for n in l['n'] if n[0] < x - dy * 0.9 and n[1] and abs(n[1]) != r[1] and not (cr and n[0] <= cr[1])] if cast == 'UA' and per == 'cur' else []
                        if lev and not (len(lev) >= 2 and abs(lev[-2]) == abs(lev[-1])): vad = True
                        st = 'nečitelná buňka' if vad else 'prazdne'
                    else: st = 'nejednoznačný řádek' if not jed else 'ctene' if sim >= 0.8 and i not in volne else 'nejistý popisek řádku'
                    if r not in H or H[r][1] == 'prazdne': H[r] = (v, st)
                for i, r in mezera.items():
                    if L[i]['s'] != s or r[0] != cast or r in H: continue
                    v = next((n[1] for n in L[i]['n'] if abs(n[0] - xy(L[i]['y'])) <= dy * 0.9), None)
                    if v: H[r] = (v, 'mezera')
                out['neurcene'][per] += sum(1 for i in neurc if L[i]['s'] == s and ix[0] < i < ix[-1]
                                            and any(abs(n[0] - x) <= dy * 0.9 and n[1] for n in L[i]['n']))
    return out


def strany_vykazu(vyk, r, pages, PP):
    """Strany, na kterých výkaz stojí: nalezené + pokračování (VZZ další strana, rozvaha strany bez řádků výsledovky)."""
    s = [int(x) - 1 for x in str(r.get('strana') or '').split(',') if x]
    if not s: return []
    prazdna = vyk == 'VZZ' and max(s) + 2 < len(pages) and len(pages[max(s) + 1]) < 10 <= len(pages[max(s) + 2])  # katalog 210: rub listu
    return [i for i in range(min(s), min(len(pages), max(s) + (2 + prazdna if vyk == 'VZZ' else 3))) if pages[i]
            and (i in s or vyk == 'VZZ' or len({lab_vzz(l['t']) for l in radky(pages[i], PP[i][0])} - {None}) < 3)]


def spoj(vyk, cteni, zname, ocr=False):
    """Jedno období: cteni = [H z prvního zdroje, H z dalších OCR]; zname = {klíč balíčku: ověřená hodnota}.
    Vrací {(část, řádek): (hodnota | None, stav)}; hodnota s jiným stavem než VYDAT je jen čtení (nevydá se, čeká na potvrzení z t+1).
    Pořadí: součet v prvním čtení → součet v dalším čtení → součet po doplnění čtení → dvě shodná čtení → neověřeno (jen text)."""
    zn = {RADEK[k]: v for k, v in zname.items() if k in RADEK and isinstance(v, int)}
    cteni = [H for H in cteni if H]
    if not cteni: return {}
    O = [_over(vyk, H, zn) for H in cteni]; out = dict(O[0]); dobre = ('hlavní', 'soucet')
    for H, o in zip(cteni[1:], O[1:]):
        M = {r: H[r] if r in H and out.get(r, (None, ''))[1] not in dobre and H[r][0] is not None and not (H[r][1] == 'mezera' and r in cteni[0]) else cteni[0].get(r) or H[r] for r in set(H) | set(cteni[0])}
        m = _over(vyk, M, zn)
        for r in set(o) | set(m):
            a = out.get(r, (None, 'řádek nenalezen')); b = o.get(r, (None, '')); c = m.get(r, (None, ''))
            if a[1] == 'hlavní': continue
            if a[1] == 'soucet':
                if b[1] == 'soucet' and b[0] != a[0]: out[r] = (None, 'dvě čtení se liší')
            elif b[1] == 'soucet': out[r] = b
            elif c[1] == 'soucet': out[r] = c
            elif a[0] is None and (b[0] is not None or r not in out and b[1] not in ('', 'prazdne')): out[r] = b  # vyplněný řádek se nesmí tiše ztratit
            elif a[0] is not None and b[0] is not None and a[1] != 'nejednoznačný řádek' != b[1]:
                if a[0] == b[0] and 'součet s podřádky nesedí' not in (a[1], b[1]): out[r] = (a[0], 'dvojí čtení')
                elif a[0] != b[0]: out[r] = (a[0], 'dvě čtení se liší')
    # katalog 213 (příklad, šikmý sken: 12 031 mezi popisky „C.I. Dlouhodobé závazky“ a „C.I.1. Vydané dluhopisy“ připadlo podřádku):
    # vyplněný podřádek pod prázdným nadřazeným řádkem si odporuje, dvě čtení nestačí
    for r, (v, st) in list(out.items()):
        if st == 'dvojí čtení' and v and any(r[1] in sl and out.get((r[0], tot), (None, ''))[1] == 'prazdne' for tot, sl in STROM[r[0]]): out[r] = (v, 'nadřazený řádek je prázdný')
    if ocr: out = {r: (v, 'z OCR nejde ověřit součtem ani druhým čtením' if st == 'neovereno' else st) for r, (v, st) in out.items()}
    return out


def _over(vyk, H, zn):
    """Ověření součty. zn = už ověřené hlavní hodnoty (kotvy)."""
    if not H: return {}
    mez = {r: v for r, (v, st) in H.items() if st == 'mezera' and r not in zn}; H = {r: x for r, x in H.items() if x[1] != 'mezera' or r in zn}
    if not H: return {}
    val = {r: v for r, (v, st) in H.items() if v is not None}; val.update({r: v for r, v in zn.items()})
    nejiste = {r for r, (v, st) in H.items() if st == 'nečitelná buňka' and r not in zn}
    ok = {r: 'hlavní' for r in zn}; spor = set(); dvoj = {r for r, (v, st) in H.items() if st == 'nejednoznačný řádek' and r not in zn}
    rov = [(t, tot, sl) for t in (('UA', 'UD') if vyk == 'ROZ' else ('UB',)) for tot, sl in STROM[t]]
    # katalog 215 (příklad: dvouřádkový popisek B.II.5 OCR vynechalo, sousedé B.II.1–4 se proto nevydali): řádek, který se nenašel, se
    # zkusí jako součet svých přečtených podřádků; když jím nadřazený součet vyjde přesně, sousedé jsou ověření, řádek sám se jen ohlásí
    dop = {}
    for t, tot, sl in rov:
        T = (t, tot); C = [(t, k) for k in sl]
        if T in H or T in zn or T in mez or any(c in nejiste or c in dvoj for c in C): continue
        x = sum(z * val.get((t, k), 0) for k, z in sl.items())
        if x and not any((t, tot) in [(u, k) for k in s2] and any((u, k) in mez or (u, k) in dop for k in s2) for u, _, s2 in rov): dop[T] = x
    mez.update(dop); dopocet = {}
    zmena = True
    while zmena:
        zmena = False
        for t, tot, sl in rov:
            T = (t, tot); C = [(t, k) for k in sl]
            if T not in val or T in nejiste or any(c in nejiste for c in C) or not any(c in H for c in C): continue
            nove = [r for r in [T] + C if r in val and r not in ok]
            if not nove: continue
            d = val[T] - sum(z * val.get((t, k), 0) for k, z in sl.items())
            nenul = sum(1 for c in C if val.get(c))
            kotva = T in ok or (nenul >= 2 and d == 0)
            if not kotva: continue
            if d == 0:
                for r in nove: ok[r] = 'soucet'
                zmena = True
            elif abs(d) <= TOLERANCE and nenul >= 2:
                nn = [r for r in nove if val[r]]
                nn = [r for r in nn if abs(val[r]) > TOLERANCE]  # číslo 1–2 rozdíl samo vysvětluje (příklad: OCR 2 místo 0)
                for r in nn: ok[r] = 'soucet±'
                zmena = zmena or bool(nn)
        if not zmena and mez:  # katalog 209: jediný chybějící podřádek ověřeného součtu, rozdíl = přesně jeho číslo
            for t, tot, sl in rov:
                T = (t, tot); C = [(t, k) for k in sl]; m = [c for c in C if c in mez]
                if T not in ok or T not in val or len(m) != 1 or any(c in nejiste or c in dvoj for c in C) or not any(val.get(c) for c in C if c != m[0]) and len(C) > 1 and any(c not in H for c in C if c != m[0]): continue
                if val[T] - sum(z * val.get((t, k), 0) for k, z in sl.items()) == sl[m[0][1]] * mez[m[0]]:
                    val[m[0]] = mez.pop(m[0]); zmena = True
                    if m[0] in dop: dopocet[m[0]] = val[m[0]]
                    else: H[m[0]] = (val[m[0]], 'ctene')
    for t, tot, sl in rov:  # součet, který jde spočítat a nesedí → podřádky bez jiného ověření se nevydají
        T = (t, tot); C = [(t, k) for k in sl]
        if T not in val or not any(c in H for c in C) or T in nejiste or any(c in nejiste for c in C): continue
        d = val[T] - sum(z * val.get((t, k), 0) for k, z in sl.items())
        if abs(d) > TOLERANCE or (d and any(val.get(c) == 0 for c in C)):
            spor |= {r for r in [T] + C if r not in ok and (abs(d) > TOLERANCE or not val.get(r))}
    if vyk == 'VZZ' and ('UB', 56) in val and all(('UB', k) in ok or ('UB', k) not in val for k in OBRAT[1]):
        if val['UB', 56] == sum(val.get(('UB', k), 0) for k in OBRAT[1]): ok['UB', 56] = 'soucet'
    out = {}
    for r, (v, st) in H.items():
        if r in zn: out[r] = (zn[r], 'hlavní')
        elif v is None: out[r] = (None, st)
        elif r in ok and r not in dvoj: out[r] = (v, ok[r])
        elif st != 'ctene': out[r] = (v, st)
        elif r in spor: out[r] = (v, 'součet s podřádky nesedí')
        else: out[r] = (v, 'neovereno')
    out.update({r: (None, f'popisek řádku se nenašel, podle součtů by tu mělo být {v}') for r, v in dopocet.items()})
    return out
