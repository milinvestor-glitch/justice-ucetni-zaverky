"""Čtečky výkazů ze souřadnic slov (text PDF i OCR). Bez oborových specifik.

Dvě nezávislé cesty pro VZZ:
  read_vzz        – podle popisků řádků (tolerantní k OCR: jen písmena bez diakritiky, kořeny slov)
  read_vzz_rowno  – podle sloupce čísel řádků vzoru (01–30), nezávislé na popiscích (chyba 1, 14)
Rozvaha: read_roz – AKTIVA CELKEM = PASIVA CELKEM, přes více stran (chyba 11), aktiva|pasiva vedle sebe (chyba 13).
Všechny vracejí dict(stav='ok'|'nesedí …', cur={…}, pri={…}) nebo None (výkaz na straně není).
Validace identit je tady jen jako filtr kandidátních sloupců; finální kontrola je ve validace.py.
"""
import os, re
from .text import radky, cisla, linka_jako_1, LET, NUMTOK, OCR_ZAMENA
from .sablony import TOLERANCE, VZZ_RADKY


def lab_vzz(t):
    # katalog 254: OCR „Trby“, „Tr2by“ (číslice v popisku zmizí → „tr by“) – bez řádku II nesedí součet celé výsledovky
    if re.search(r'(?:trzb|\btr ?b)\w* z(?:a\w?)? \w*rode\w* zbo', t) and not re.search(r'vyrob|sluz|naklad|prodan', t): return 'II'
    if re.search(r'trzb|\btr ?by z', t) and re.search(r'sluz|vyrob|obk', t) and not re.search(r'dlouhodob|materi', t): return 'I'
    if 'konov' in t and 'spot' in t or re.search(r'\bv\w* konov', t): return 'A'
    if re.search(r'zmen\w* stav', t) and 'zas' in t: return 'B'
    if 'aktivac' in t: return 'C'
    if re.search(r'osobn\w* \w*naklad', t): return 'D'
    if 'hodnot' in t and ('dlouhodob' in t or re.search(r'\bdnm\b.*\bdhm\b', t)) and not re.search(r'trval|docas|financ', t): return 'E1'
    if 'hodnot' in t and re.search(r'oblast|cinnost', t) and 'ovozn' in t: return 'E'  # katalog 210: „v provozní činnosti“
    if re.search(r'ostatn\w* \w*ovozn\w* (?:\w )?\w*nos', t): return 'III'
    if re.search(r'ostatn\w* \w*ovozn\w* \w*naklad', t): return 'F'
    if re.search(r'ovozn\w* (?:\w )?\w*sledek', t) and 'financ' not in t: return 'P'  # OCR: „v sledek“
    if re.search(r'provozni vysled\w* ho', t): return 'P'  # katalog 220: zkratka „Provozní výsled. hospod.“
    return None


ROWNO = dict(I=1, II=2, A=3, B=7, C=8, D=9, E=14, E1=15, III=20, F=24, P=30)

_PRE = r'(?:[a-z]{1,4} )*'  # označení řádku („c i“, „a iv“, „l“) před názvem
_SUF = r'(?: (?:[a-z]{1,4}|soucet|celkem|az))*$'  # přívěsek „(D.1. + D.2.)“, „součet C.I. až C.IV.“ (po LET jen krátká slova)


def lab_vzz_plus(t):
    """Další řádky VZZ (plná šíře). Vydají se jen přes strom součtů (validace.strom)."""
    if 'naklad' in t and re.search(r'prodan\w* zbo', t): return 'A1'
    if re.search(r'spotreb\w* materialu', t): return 'A2'
    if re.fullmatch(_PRE + r'sluzby', t): return 'A3'
    if re.search(r'mzdov\w* naklad', t): return 'D1'
    if re.search(r'naklad\w* na socialn\w* zabezpec', t): return 'D2'
    if re.search(r'financn\w* (?:\w )?\w*sledek', t): return 'FIN'
    if re.search(r'hospodar\w* pred zdan', t): return 'PRED'
    if re.fullmatch(_PRE + r'dan z prijmu(?: celkem)?', t): return 'DAN'
    if re.search(r'hospodar\w* po zdan', t): return 'PO'
    if re.search(r'prevod podilu na v', t): return 'ROZD'
    if re.search(r'hospodar\w* za ucetni obdobi', t): return 'VH'
    return None


ROZ_PLUS_A = [('A_POHL_ZK', r'pohledavky za upsan'), ('B_STALA', r'stala aktiva|^' + _PRE + r'dlouhodoby majetek' + _SUF), ('B_DNM', r'dlouhodoby nehmotny majetek'),
              ('B_DHM', r'dlouhodoby hmotny majetek'), ('B_DFM', r'dlouhodoby financni majetek'), ('C_OBEZNA', r'obezna aktiva'),
              ('ZASOBY', '^' + _PRE + r'zasoby' + _SUF), ('POHLEDAVKY', '^' + _PRE + r'pohledavky' + _SUF),
              ('POHL_DL', '^' + _PRE + r'dlouhodobe pohledavky' + _SUF), ('POHL_KR', '^' + _PRE + r'kratkodobe pohledavky' + _SUF),
              ('KFM', r'kratkodoby financni majetek'), ('PENIZE', '^' + _PRE + r'penezni prostredky' + _SUF),
              ('D_CAS_ROZL', '^' + _PRE + r'casove rozliseni(?: aktiv)?' + _SUF)]
ROZ_PLUS_P = [('ZK', '^' + _PRE + r'zakladni kapital' + _SUF), ('AZIO_KF', r'azio a kapitalove fondy'), ('FONDY_ZISK', r'fondy ze zisku'),
              ('VH_MIN', r'hospodar\w* minulych let'), ('VH_BEZ', r'hospodar\w* bezneho ucetniho obdobi'),
              ('ZALOHY_PODIL', r'rozhodnuto o zalohach'), ('REZ', '^' + _PRE + r'rezervy' + _SUF),
              ('ZAV_DL', '^' + _PRE + r'dlouhodobe zavazky' + _SUF), ('ZAV_KR', '^' + _PRE + r'kratkodobe zavazky' + _SUF),
              ('CAS_ROZL_P', '^' + _PRE + r'casove rozliseni(?: pasiv)?' + _SUF)]


def cti_pokracovani(L, rows, plus, gap, dy, xmin, pasiva):
    """Katalog 147: rozpad rozvahy na stranách bez řádku AKTIVA / PASIVA CELKEM (příklad: oběžná aktiva a peníze na 2.–3. straně aktiv).
    Doplní do plus jen řádky, které na hlavní straně nejsou; vydá je až strom součtů (validace.strom)."""
    for i, l in enumerate(L):
        k = lab_roz(l['t'])
        if pasiva and k in ('VK', 'CIZ', 'ZAV'):
            if not rows.get(k) and k not in plus: plus[k] = row_nums(L, i, gap, dy, xmin)
        elif not k: _pridej_plus(plus, l['t'], L, i, gap, dy, xmin, pasiva)


def _pridej_plus(plus, t, L, i, gap, dy, xmin, pasiva):
    kp = lab_roz_plus(t, pasiva)
    if kp in ('D_CAS_ROZL', 'CAS_ROZL_P'):
        # katalog 147: „Časové rozlišení“ je v tiskopisu dvakrát – C.II.3 / C.III (součást pohledávek / závazků) a až potom D
        # (příklad: C.II.3 prázdné, D 42). Druhý výskyt = D; jediný výskyt s označením C je součást pohledávek / závazků.
        v = 'POHL_CAS' if kp == 'D_CAS_ROZL' else 'ZAV_CAS'
        if kp in plus and v not in plus: plus[v] = plus.pop(kp)
        elif kp not in plus and v not in plus and re.match(r'c ', t): kp = v
    if kp and kp not in plus: plus[kp] = row_nums(L, i, gap, dy, xmin)


def lab_roz_plus(t, pasiva):
    for k, p in (ROZ_PLUS_P if pasiva else ROZ_PLUS_A):
        if re.search(p, t): return k
    return None


def obracene_sloupce(L):
    """Rozvaha neziskových (504/2002): sloupce „stav k prvnímu dni“ | „stav k poslednímu dni“ = minulé | běžné (obráceně).
    True když je v hlavičce „prvnímu/počátku“ vlevo od „poslednímu/konci“; None bez hlavičky."""
    zac, kon = [], []
    for l in L:
        for w in l['w']:
            t = LET(w[3])
            if t.startswith(('prvnim', 'pocatk')): zac.append(w[0])
            elif t.startswith(('posled', 'konc')): kon.append(w[0])  # i zkratka „posled. dni“
    if not zac or not kon: return None
    return min(zac) < min(kon)


V8 = not os.environ.get('JU_BEZ_V8')


def _pasmo_hlavicky(L, y_ref, dy):
    """Řádky hlavičky sloupců: do 8 výšek řádku nad první řádkou výkazu (y_ref), bez popisků „VH minulých let“ /
    „VH běžného období“ a bez dlouhých vět přílohy (> 12 slov)."""
    if y_ref is None: return []
    return [l for l in L if y_ref - 8 * dy <= l['y'] < y_ref and len(l['w']) <= 12 and not re.search(r'hospodar|vysled', l['t'])]


def _zacatek_sloupce(x, starty, spany):
    """Katalog 123 (příklad, opis z daňového portálu): čísla jsou zarovnaná doprava pod nadpisem sloupce, nadpisy
    „běžné | minulé“ začínají u levého okraje svých sloupců. Číslo (pravý okraj x) patří ke sloupci, jehož nadpis začíná
    nejvíc vpravo a přitom vlevo od x; dřív rozhodovala vzdálenost od rozpětí nadpisu (pravý okraj 1 359 byl blíž začátku
    „minulé“ 1 387 než konci „běžné“ 1 268 → chybně minulé). Číslo uvnitř rozpětí nadpisu patří tomu nadpisu. None =
    nerozhodnuto (x vlevo od všech nadpisů)."""
    for (x0, x1), (_, druh) in zip(spany, starty):
        if x0 <= x <= x1: return druh
    vlevo = [(x0, druh) for x0, druh in starty if x0 <= x]
    if not vlevo: return None
    return max(vlevo)[1]


def obdobi_sloupce(L, x):
    """V8: období sloupce (pravý okraj x) podle hlavičky. Hlavička = fráze od slova „běžn…/sledovan…“ resp. „minul…“
    do konce řádku nebo dalšího klíčového slova (např. „Běžné účetní období“). Vzdálenost x od rozpětí fráze (0 uvnitř).
    True = minulé, False = běžné, None = bez hlavičky nebo nerozhodně (rozdíl < 2×)."""
    b, m = [], []
    for l in L:
        ws = l['w']
        for i, w in enumerate(ws):
            t = LET(w[3])
            druh = 'b' if t.startswith(('bezn', 'sledovan')) else ('m' if t.startswith('minul') else None)
            if not druh: continue
            x0, x1 = w[0], w[2]
            for v in ws[i + 1:]:
                tv = LET(v[3])
                if tv.startswith(('bezn', 'sledovan', 'minul')) or not tv or v[0] - x1 > 3 * max(1.0, (w[2] - w[0]) / max(1, len(w[3]))) * 2: break
                x1 = v[2]
            (b if druh == 'b' else m).append((x0, x1))
    if not b or not m: return None
    z = _zacatek_sloupce(x, [(sp[0], 'b') for sp in b] + [(sp[0], 'm') for sp in m], b + m)
    if z is not None: return z == 'm'
    d = lambda sp: 0.0 if sp[0] <= x <= sp[1] else min(abs(x - sp[0]), abs(x - sp[1]))
    db, dm = min(map(d, b)), min(map(d, m))
    if dm * 2 < db or (dm == 0 and db > 0): return True
    if db * 2 < dm or (db == 0 and dm > 0): return False
    return None


def sloupec_je_minule(L, x):
    """Chyba 10 (OCR ztratí celý sloupec běžného období, příklad): hlavička sloupců „běžném / minulém“
    („sledovaném“) – leží zvolený sloupec (pravý okraj x) blíž slovu „minul…“ než „běžn…“/„sledovan…“? Bez hlavičky None."""
    b, m = [], []
    for l in L:
        for w in l['w']:
            t = LET(w[3])
            if t.startswith(('bezn', 'sledovan')): b.append((w[0], w[2]))
            elif t.startswith('minul'): m.append((w[0], w[2]))
    if not b or not m: return None
    z = _zacatek_sloupce(x, [(v[0], 'b') for v in b] + [(v[0], 'm') for v in m], b + m)
    if z is not None: return z == 'm'
    db = min(abs(v[1] - x) for v in b); dm = min(abs(v[1] - x) for v in m)
    return dm < db


def _u_x(ns, x, dy):
    """Hodnota ve sloupci x (prázdná buňka = 0)."""
    return next((n[1] for n in ns if abs(n[0] - x) <= dy * 0.9), 0)


def lab_roz(t):
    if re.search(r'aktiva celk', t): return 'AKT'
    if re.search(r'pasiva celk', t): return 'PAS'
    # OCR překlepy („aktlva cllkem“, „pas|va“) a „celkem“ na dalším řádku (chyba 14)
    if re.search(r'\ba?k?t\s?[il1|!]?\s?v[ai]\w?\s+c\w{0,2}lk', t) or t == 'aktiva': return 'AKT'
    if re.search(r'\bp?a[s5]\s?[il1|!]?\s?v[ai]\w?\s+c\w{0,2}lk', t) or t == 'pasiva': return 'PAS'
    if re.search(r'\bv[li]astn\w* kapit|vlastn\w* kapit|^(a )?v[lh]( |(?=kap))kap\b', t) and 'jin' not in t: return 'VK'  # katalog 234: „Vl.kap. (A.I. + …)“
    if re.search(r'ciz\w* zdroj', t): return 'CIZ'
    if re.fullmatch(r'(c )?zavazk\w*( soucet.*)?', t): return 'ZAV'
    return None


def ident_ok(v, tol=TOLERANCE):
    """Provozní VH = I+II−A−B∓C−D−E+III−F (C s oběma znaménky)."""
    base = v['I'] + v['II'] - v['A'] - v['B'] - v['D'] - (v['E'] if v.get('E') else v.get('E1', 0)) + v['III'] - v['F']
    if min(abs(base - v['C'] - v['P']), abs(base + v['C'] - v['P'])) <= tol: return True
    return opacna_zmena_zasob(v)


def opacna_zmena_zasob(v):
    """Katalog 208 (příklad: změna stavu zásob vytištěná 84 352, firma ji do součtu přičítá): provozní VH vychází PŘESNĚ jen s opačným
    znaménkem B. Jen u velkého čísla – u malého by rozdíl 2 × B mohl být chyba čtení."""
    base = v['I'] + v['II'] - v['A'] - v['D'] - (v['E'] if v.get('E') else v.get('E1', 0)) + v['III'] - v['F'] - v['P']
    return abs(v.get('B') or 0) >= 100 and any(base + v['B'] - s * v['C'] == 0 != base - v['B'] - s * v['C'] for s in (1, -1))


PRAH_NULY = 10


def skoro_nuly(v):
    """Katalog 162 (příklad: −2, −3 z čísel řádků a samé nuly): jsou-li všechny částky nejvýš 10, identitu v toleranci ±2 splní
    i šum OCR. Potvrzuje jen přesný součet s nenulovým provozním VH."""
    if max((abs(x) for x in v.values() if isinstance(x, int)), default=0) > PRAH_NULY: return False
    return not v.get('P') or not ident_ok({k: v.get(k, 0) for k in ROWNO}, 0)


def _sloupec_cisel_radku(L, gap):
    """Vodorovné rozpětí sloupce „číslo řádku“ na straně (od, do), nebo None: malá čísla pod sebou, která shora dolů rostou aspoň v 5 řádcích.
    Popisek podřádku se čte jako jeho nadřazený řádek (D.2.1 → D.2), číslo řádku 12 pak vypadalo jako částka (příklad);
    čísla vlevo od sloupce jsou ze vzorců tiskopisu („ř. 30 + ř. 48“)."""
    b = sorted((l['y'], n[0], n[1]) for l in L for n in cisla(l, l.get('gap', gap)) if 1 <= n[1] <= 99)
    if not b: return None
    tol = 0.012 * max(w[2] for l in L for w in l['w'])
    nej = (0, None)
    for x in {round(x) for _, x, _ in b}:
        v = [n for _, q, n in b if abs(q - x) <= tol]; d = []
        for i, n in enumerate(v): d.append(1 + max((d[j] for j in range(i) if v[j] < n), default=0))
        if d and max(d) > nej[0]: nej = (max(d), x)
    return (nej[1] - tol, nej[1] + tol) if nej[0] >= 5 else None


def nenulove_radky(L, gap, xmin):
    """Katalog 163: vyplněné řádky výsledovky na straně podle popisku (i finanční část 31–56) → ({klíč: [čísla v řádku bez čísla řádku]}).
    Důkaz pro stavy „nulový výkaz“ a „prázdný výkaz“; řádek bez čísla má prázdný seznam."""
    R = {}; cr = _sloupec_cisel_radku(L, gap)
    for l in L:
        k = lab_vzz(l['t']) or lab_vzz_plus(l['t']) or ('ostatni' if _FIN_RADEK.search(l['t']) else None)
        # dvouřádkový popisek „Výsledek hospodaření  ** (ř. 53) - M.  55 / za účetní období“ (příklad): řádek určí číslo 55
        if not k and re.search(r'vysledek hospod', l['t']) and any(w[3].strip('|[]() ') in ('55', '055') for w in l['w']): k = 'VH'
        if not k: continue
        ns = [n[1] for n in cisla(l, l.get('gap', gap)) if n[0] > l.get('xmin', xmin) and not (cr and n[0] <= cr[1])]
        if ns and 1 <= ns[0] <= 56 and (ns[0] == VZZ_RADKY.get(k) or k == 'ostatni' and ns[0] >= 31): ns = ns[1:]
        R.setdefault(k, []).extend(ns)
    return R


_FIN_RADEK = re.compile(r'vynos\w* z (?:dlouhodob|ostatniho dlouhodob|podil)|(?:vynosov|nakladov)\w* uroky|ostatni financni (?:vynos|naklad)|cisty obrat')


def row_nums(L, i, gap, dy, xmin):
    xmin = L[i].get('xmin', xmin)  # vlastní hranice strany / poloviny strany (aktiva|pasiva vedle sebe, smíšené PDF)
    gap = L[i].get('gap', gap)
    ns = [n for n in cisla(L[i], gap) if n[0] > xmin]
    for j in (i + 1, i - 1, i + 2):  # sousední řádek bez písmen (OCR rozdělí řádek tabulky)
        if 0 <= j < len(L) and abs(L[j]['y'] - L[i]['y']) <= dy * 2 and len(L[j]['t'].replace(' ', '')) <= 3 and not lab_vzz(L[j]['t']):
            nb = [n for n in cisla(L[j], gap) if n[0] > xmin]
            # ne řádek s čísly sloupců (1 2 3 4); malá čísla jen s číslem řádku vzoru („024 | 4 4“, příklad)
            cr = VZZ_RADKY.get(lab_vzz(L[i]['t']))
            if nb and (not all(0 <= n[1] <= 12 for n in nb) or cr and any(re.fullmatch(r'0?%02d' % cr, w[3].strip('|[]() ')) for w in L[j]['w'])): ns += nb
    return sorted(ns)


def _smeti(l, xmin, nula_s_linkou=False):
    """Pravé okraje nečíselných tokenů s písmeny/číslicemi v datové části řádku (OCR smetí místo čísla).
    nula_s_linkou (katalog 255): „ol“ = nula a svislá linka tabulky; jen pro součet výsledovky – v rozpadu by zmizel důvod číst dalším OCR (příklad)."""
    out = []
    for w in l['w']:
        if w[0] <= xmin: continue
        t = w[3].strip().strip('|[]!:;.,()—–-_"\'*')
        if not t or not re.search(r'\w', t) or t in ('o', 'O') or nula_s_linkou and t in ('ol', 'Ol', 'oI', 'OI'): continue
        if OCR_ZAMENA.fullmatch(t) and re.search(r'\d', t): continue
        if NUMTOK.match(t) or re.fullmatch(r'[\d .,]+', t): continue
        out.append(w[2])
    return out


def _uriznute(l, gap):
    """Katalog 139 (příklad): OCR „+1 05:“ místo „1 053“ → číslo by se přečetlo jako 1. Pravé okraje čísel, za kterými do
    mezery tisíců stojí token s číslicí, který číslem není („05:“, „93,:“) = uříznutá hodnota, ne číslo."""
    out = []
    for a, b in zip(l['w'], l['w'][1:]):
        ta, tb = a[3].strip(), b[3].strip()
        if (re.fullmatch(r'\(?[-–−+]?\d{1,3}', ta) and b[0] - a[2] <= gap and re.fullmatch(r'\d{1,2}[^\w\s)|\]]|\d[^\w\s)|\]]\d', tb)):
            out.append(a[2])
        if b[0] - a[2] <= gap and linka_jako_1(ta, tb.strip('|[]!')): out.append(b[2])  # katalog 203
    return out


def _sloupce(ends, dy, minn):
    cl = []
    for e in sorted(ends):
        if cl and e - cl[-1][-1] <= dy * 0.9: cl[-1].append(e)
        else: cl.append([e])
    return [sum(c) / len(c) for c in cl if len(c) >= minn]


def read_vzz(L, gap, dy, xmin):
    got = {}; plus = {}; y0 = None; smeti = {}; riz = {}; crad = []
    for i, l in enumerate(L):
        k = lab_vzz(l['t'])
        if k and y0 is None: y0 = l['y']
        if k and not got.get(k):
            got[k] = row_nums(L, i, gap, dy, xmin)
            crad += [w[2] for w in l['w'] if re.fullmatch(r'0?%02d' % ROWNO[k], w[3].strip('|[]() '))] if k in ROWNO else []
            smeti[k] = _smeti(L[i], L[i].get('xmin', xmin), True); riz[k] = _uriznute(L[i], L[i].get('gap', gap))
        elif not k:
            kp = lab_vzz_plus(l['t'])
            # katalog 258 (příklad, zpřeházený tisk z daňového portálu): D.2.1 stojí před D.2 → D2 = až další řádek téhož popisku
            d21 = lambda m: m['w'] and re.match(r'D\.? ?2\.1', m['w'][0][3])
            if kp == 'D2' and d21(l) and any(lab_vzz_plus(m['t']) == 'D2' and not d21(m) for m in L[i + 1:i + 6]): continue
            if kp and kp not in plus: plus[kp] = row_nums(L, i, gap, dy, xmin)
    # bez řádku tržeb jen s ≥ 5 popisky včetně A (sken bez prázdných řádků I/II, příklad); identita pak rozhoduje
    if len(got) < 4 or 'P' not in got or not ({'I', 'II'} & set(got) or (len(got) >= 5 and 'A' in got)): return None
    # katalog 257 (příklad: „účty 604“ v popisku → sloupec 604/604/0 prošel jako běžné období a rok 2023 se vydal za 2022): co končí
    # nejdál u pravého okraje sloupce čísel řádků (≥ 3 pod sebou), nejsou data; i slité „604 002“
    xc = next((x for x in crad if sum(1 for z in crad if abs(z - x) <= dy) >= 3), None)
    if xc is not None and sum(1 for ns in got.values() if any(n[0] > xc + dy for n in ns)) >= 3:
        got = {k: [n for n in ns if n[0] > xc + dy / 2] for k, ns in got.items()}
    cols = _sloupce([n[0] for v in got.values() for n in v], dy, 2)

    def take(c):
        v = {k: next((n[1] for n in ns if abs(n[0] - c) <= dy * 0.9), 0) for k, ns in got.items()}
        for k in ROWNO: v.setdefault(k, 0)
        return v
    cand = []
    for ci, c in enumerate(cols):
        v = take(c)
        # sloupec čísel řádků (chyba 5): jen PŘED prvním datovým sloupcem, jinak by se tiše posunulo období
        if not cand and sum(1 for k in ROWNO if v.get(k) and v[k] == ROWNO[k]) >= 2: continue
        nn = [x for x in v.values() if x]  # katalog 257: čísla účtů z popisků (účty 601, 602 / 604), i když čísla řádků nejdou přečíst
        if not cand and len(cols) > ci + 1 and len(nn) >= 2 and all(501 <= x <= 699 for x in nn) and (v.get('II') == 604 or v.get('I') in (601, 602)): continue
        seq = [v[k] for k in sorted(got, key=lambda k: ROWNO[k])]
        if not cand and len(seq) >= 4 and all(0 < x <= 99 for x in seq) and all(a < b for a, b in zip(seq, seq[1:])): continue
        nz = sum(1 for k in ('I', 'II', 'A', 'D', 'P') if v[k])
        # nečitelná buňka (OCR „V“, „es“ ve sloupci) = hodnota neznámá; identita by prošla vyrovnanou chybou (příklad:
        # E „65“ místo 66 a III „V“ místo 1) → sloupec se nevydá
        necit = [k for k, xs in smeti.items() if any(abs(x - c) <= dy * 0.9 for x in xs)
                 and not any(abs(n[0] - c) <= dy * 0.9 for n in got.get(k, []))]
        necit += [k for k, xs in riz.items() if k not in necit and any(abs(x - c) <= dy * 0.9 for x in xs)]  # katalog 139
        if nz >= 2: cand.append(dict(v=v, ok=ident_ok(v) and not necit, ci=ci, necit=necit))
    for cd in cand[:2]:  # chyba 8: tisícovka rozdělená OCR – dopočet z identity jen když přečtený úlomek = prefix výsledku
        if cd['ok'] or cd['necit']: continue
        oprava = oprav_tisicovku(cd['v'], got)
        if oprava: cd['ok'] = True; cd['oprava'] = oprava
    if not cand:  # katalog 186 (příklad: jen daně a poplatky 1 a provozní VH −1): dvě čísla stačí, když je celý sloupec vyplněný, hlavička ho značí jako běžné a součet je přesný
        for ci, c in enumerate(cols):
            v = take(c)
            if v.get('P') and ident_ok(v, 0) and len(got) >= 8 and all(any(abs(n[0] - c) <= dy * 0.9 for n in ns) for ns in got.values()) \
                    and obdobi_sloupce(_pasmo_hlavicky(L, y0, dy), c) is False:
                cand.append(dict(v=v, ok=True, ci=ci, necit=[], drobna=True)); break
    # chyba 7: podaná nulová VZZ (všechny hodnoty 0) – samostatný stav, ne „nesedí“
    if not cand and len(got) >= 6 and all(n[1] == 0 for ns in got.values() for n in ns if n[1] not in ROWNO.values()) \
            and sum(1 for ns in got.values() if any(n[1] == 0 for n in ns)) >= 6:
        return dict(stav='ok', cur={k: 0 for k in ROWNO}, pri=None, nulova=True, metoda='popisky')
    # katalog 106: formulář VZZ s popisky, ale bez hodnot (v řádcích jen čísla řádků, prázdno, nebo i nuly) – příklad
    # prázdný tiskopis; dřív „nesedí identita“. O stavu rozhoduje pipeline podle vrstvy (text × OCR).
    if not cand and len(got) >= 6:
        hodn = [n[1] for k, ns in got.items() for n in ns if n[1] != ROWNO[k]]
        if all(h == 0 for h in hodn):
            return dict(stav='nesedí – výkaz bez čísel', metoda='popisky', bez_cisel=True, nul=len(hodn))
    if not cand or not cand[0]['ok']:  # běžné období = PRVNÍ datový sloupec; nesedí-li, NEBERE se minulé (chyba 10)
        return dict(stav='nesedí identita', metoda='popisky', bunky=_bunky(got, cols, cand, smeti, riz, dy, obdobi_sloupce(_pasmo_hlavicky(L, y0, dy), cols[cand[0]['ci']])) if cand else None)
    ci = cand[0]['ci']; xm = cols[ci]; minule = len(cand) == 1 and sloupec_je_minule(L, xm)
    if minule or obdobi_sloupce(_pasmo_hlavicky(L, y0, dy), xm) is not False:
        # katalog 106 (ověření oboru: příklad): běžné období = sloupec vlevo s VÝSLOVNOU nulou v každém řádku, kde má
        # minulé období číslo (≥ 4 řádky) → nulový výkaz běžného období, ne chyba čtení.
        # Katalog 153 (příklad: hlavička z OCR nečitelná, vydán minulý sloupec): sloupec nul vlevo od prvního sloupce s čísly
        # je sám důkaz, že první datový sloupec není běžné období – hlavička není potřeba, stačí, že mu výslovně neodporuje.
        rr = [k for k, ns in got.items() if any(abs(n[0] - xm) <= dy * 0.9 and n[1] for n in ns)]
        for c0 in cols[:ci]:
            vl = {k: next((n[1] for n in got[k] if abs(n[0] - c0) <= dy * 0.9), None) for k in rr}
            nul = sum(v == 0 for v in vl.values())
            if len(rr) >= 4 and nul == len(rr):
                vh = next((n[1] for n in plus.get('VH', []) if abs(n[0] - c0) <= dy * 0.9), None)  # „nulový“ jen při VH 0
                return dict(stav='nesedí – běžné období celé nulové', metoda='popisky', nulove_bezne=True, vh_bezne=vh)
            cely = [next((n[1] for n in ns if abs(n[0] - c0) <= dy * 0.9), None) for ns in got.values()]
            if len(got) >= 8 and all(x == 0 for x in cely) and obdobi_sloupce(_pasmo_hlavicky(L, y0, dy), c0) is False and obdobi_sloupce(_pasmo_hlavicky(L, y0, dy), xm) is True:
                # katalog 187 (příklad): celý sloupec „běžné období“ jsou vytištěné nuly, i když minulé období má čísla jen ve dvou řádcích
                vh = next((n[1] for n in plus.get('VH', []) if abs(n[0] - c0) <= dy * 0.9), None)
                return dict(stav='nesedí – běžné období celé nulové', metoda='popisky', nulove_bezne=True, vh_bezne=vh)
            if nul >= 2 and nul == sum(v is not None for v in vl.values()):  # část nul OCR ztratilo: nulovost netvrdíme, čísla nevydáme
                return dict(stav='nesedí – vlevo od čísel je sloupec nul (běžné období), čísla jsou minulé období', metoda='popisky')
        if minule: return dict(stav='nesedí – přečten jen sloupec minulého období', metoda='popisky')
    hl = obdobi_sloupce(_pasmo_hlavicky(L, y0, dy), cols[cand[0]['ci']]) if V8 else None
    if hl:  # V8 (research 4.2): identity projdou i s prohozenými sloupci; hlavička říká, že první sloupec je minulé období
        return dict(stav='nesedí – podle hlavičky je první sloupec minulé období (V8)', metoda='popisky')
    r = dict(stav='ok', cur=cand[0]['v'], pri=cand[1]['v'] if len(cand) > 1 and cand[1]['ok'] else None, metoda='popisky',
             radky=_bez_nejistych(_bez_nejistych(sorted(got), cand[0]['v']), cand[1]['v'] if len(cand) > 1 and cand[1]['ok'] else {}))
    # plná šíře: další řádky ve stejném sloupci (validuje je až strom součtů v pipeline)
    if hl is False: r['obdobi_hlavicka'] = True
    if plus:
        xc = cols[cand[0]['ci']]; xp = cols[cand[1]['ci']] if r['pri'] else None
        r['navic'] = {'cur': {k: _u_x(ns, xc, dy) for k, ns in plus.items()}}
        if xp is not None: r['navic']['pri'] = {k: _u_x(ns, xp, dy) for k, ns in plus.items()}
    if cand[0].get('drobna'): r['drobna_cisla'] = True
    if cand[0].get('oprava'): r['oprava_tisicovky'] = cand[0]['oprava']
    return r


def _bunky(got, cols, cand, smeti, riz, dy, hlavicka):
    """Katalog 221: co neúspěšné čtení vidělo v buňkách běžného a minulého sloupce → {'cur': {klíč: {hodnoty}}, 'pri': …, 'hlavicka': …}.
    Číslo rozdělené za tisíci („3 665“ a „213“) dá i spojenou hodnotu. Řádek bez čísla má prázdnou množinu."""
    out = {'hlavicka': hlavicka}
    for per, cd in zip(('cur', 'pri'), cand):
        c = cols[cd['ci']]; out[per] = {}
        for k, ns in got.items():
            h = {n[1] for n in ns if abs(n[0] - c) <= dy * 0.9}
            for a, b in zip(ns, ns[1:]):
                if abs(b[0] - c) <= dy * 0.9 and 0 < b[0] - a[0] <= dy * 1.6 and len(b) > 2 and re.fullmatch(r'\d{3}', b[2].strip()) and a[1]:
                    h.add(int(f'{a[1]}{b[2].strip()}'))
            if any(abs(x - c) <= dy * 0.9 for x in (*smeti.get(k, ()), *riz.get(k, ()))) and not h: h = {None}  # nečitelná buňka není nula
            out[per][k] = h
    return out


def sloz_vzz(cteni):
    """Katalog 221 (velká pekárna 2021: každé OCR pokazilo jiný řádek): výsledovka složená z buněk více čtení téže strany. Vydá se, jen když
    provozní VH vychází PŘESNĚ právě jednou kombinací přečtených hodnot; nic se nedopočítává."""
    import itertools
    cteni = [b for b in cteni if b]
    if not cteni or any(b.get('hlavicka') for b in cteni): return None

    def obdobi(per):
        H = {}
        for b in cteni:
            for k, h in b.get(per, {}).items(): H.setdefault(k, set()).update(h)
        # řádek v jednom čtení prázdný a v jiném s číslem, které patří sousednímu řádku (tam se jeho popisek nepřečetl) → číslo je sousedovo
        for k, dalsi in zip(ROWNO, list(ROWNO)[1:]):
            if H.get(k) and H.get(dalsi) and any(b.get(per, {}).get(k) == set() and b[per].get(dalsi) for b in cteni):
                H[k] -= {x for b in cteni if b.get(per, {}).get(k) == set() for x in b[per].get(dalsi, ())}
        if not {'P', 'A', 'D'} <= set(H) or not {'I', 'II'} & set(H) or len(H) < 7: return None
        n = 1
        for k, h in H.items():
            if len(h) > 1: h.discard(None)
            if None in h or not h and k in ('P', 'A', 'D', 'E'): return None  # číslo na řádku stojí, žádné OCR ho nepřečetlo
            H[k] = h or {0}; n *= len(H[k])
        if n > 300: return None
        ks = sorted(H); vyslo = {}
        for x in itertools.product(*(sorted(H[k]) for k in ks)):
            v = {**{k: 0 for k in ROWNO}, **dict(zip(ks, x))}
            if ident_ok(v, 0): vyslo[tuple(v[k] for k in ROWNO if k != 'E1' or 'E' not in H)] = v
        if len(vyslo) != 1: return None
        v = next(iter(vyslo.values()))
        if abs(v['P']) < 100 or max(map(abs, v.values())) < 1000: return None  # malá čísla vyjdou i náhodou
        return v, [k for k in ks if k != 'E1' or 'E' not in H or len(H['E1']) == 1]
    c = obdobi('cur')
    if not c: return None
    m = obdobi('pri')
    r = dict(stav='ok', cur=c[0], pri=m[0] if m else None, metoda='popisky (složeno z více čtení OCR)',
             radky=_bez_nejistych(_bez_nejistych([k for k in c[1] if not m or k in m[1]], c[0]), m[0] if m else {}))
    if all(b.get('hlavicka') is False for b in cteni): r['obdobi_hlavicka'] = True
    return r


def srovnej_sloupce(L, Ln, gap, dy, xmin):
    """Katalog 222: druhá strana výkazu naskenovaná s posunem (výkaz přes dva listy, sloupce o 44 bodů vedle) → řádky druhé strany posunuté tak,
    aby pravé okraje sloupců seděly na první. None, když sloupce nejde jednoznačně přiřadit nebo posun není."""
    def sl(R):
        k = [(i, lab_vzz(l['t']) or lab_vzz_plus(l['t'])) for i, l in enumerate(R)]
        ns = [n[0] for i, q in k if q for n in row_nums(R, i, gap, dy, xmin)]
        return _sloupce(ns, dy, 2)
    a, b = sl(L), sl(Ln)
    if len(a) < 2 or len(b) < 2: return None
    d = [x - y for x, y in zip(a[-2:], b[-2:])]
    if abs(d[0] - d[1]) > dy * 0.6 or abs(sum(d) / 2) <= dy * 0.4 or abs(sum(d) / 2) > dy * 6: return None
    p = sum(d) / 2
    return [dict(l, w=[(w[0] + p, w[1], w[2] + p, *w[3:]) for w in l['w']], xmin=l.get('xmin', xmin) + p) for l in Ln]


def _bez_nejistych(radky, v):
    """E přečteno jako 0, ale E1 ≠ 0: identita prošla přes E1, hodnota E je nejistá (číslo E bývá na druhém řádku
    popisku) → E se nevydá (příklad: E = −46 čteno jako 0)."""
    if 'E' in radky and not v.get('E') and v.get('E1'): radky = [k for k in radky if k != 'E']
    # obráceně: E1 přečteno 0, E ≠ 0 → číslo E1 nejspíš na jiném řádku (příklad: E1 = 1 088 čteno jako 0)
    if 'E1' in radky and not v.get('E1') and v.get('E'): radky = [k for k in radky if k != 'E1']
    return radky


def _ulomek(t, zbytek):
    """Zbylé číslice stojí v řádku, nejvýš s jednou přilepenou navíc („0514“ místo „051“, příklad)."""
    d = re.sub(r'\D', '', t)
    return d == zbytek or len(d) == len(zbytek) + 1 and (d.startswith(zbytek) or d.endswith(zbytek))


def oprav_tisicovku(v, got):
    """Chyba 8: OCR rozdělí „8 664 074“ na „8 664“ a „074“. Dopočte jedinou položku z identity, jen když přečtený
    úlomek je prefixem dopočtu a liší se o 3 nebo 6 číslic. Vrací klíč opravené položky (příznak), jinak None."""
    Ek = 'E' if 'E' in got else 'E1'
    f = dict(I=1, II=1, A=-1, B=-1, D=-1, III=1, F=-1); f[Ek] = -1
    for k in list(f) + ['P']:
        rest = sum(f[j] * v[j] for j in f if j != k) - v['C']
        need = (v['P'] - rest) * f[k] if k != 'P' else rest
        b = str(abs(need))
        for x in ([v[k]] + [n[1] for n in got.get(k, [])]):
            a = str(abs(x))
            # katalog 152: i zbylé číslice musí v řádku stát (úlomek „074“); identita sama může být o 1–2 vedle zaokrouhlením
            if x and need and (need > 0) == (x > 0) and len(a) >= 2 and (len(b) - len(a)) in (3, 6) and b.startswith(a) \
                    and any(_ulomek(n[2], b[len(a):]) for n in got.get(k, []) if len(n) > 2):
                v[k] = need
                return k
    return None


RMAP = {1: 'I', 2: 'II', 3: 'A', 7: 'B', 8: 'C', 9: 'D', 14: 'E', 15: 'E1', 20: 'III', 24: 'F', 30: 'P'}


def read_vzz_vyplnene(L, gap, dy, xmin):
    """Katalog 159 (příklad, tisk ABRA Flexi): výsledovka tiskne jen řádky s hodnotou, popisků je na běžné čtení málo.
    Čte se, jen když ≥ 4 řádky včetně provozního VH a VH za období nesou číslo řádku vzoru (pod sebou) a hodnotu, žádný řádek
    s číslem řádku nezůstal bez popisku a sedí provozní identita, P → VH před zdaněním → po zdanění → za období. Jinak None."""
    R = {}; xs = []; prvni = None
    for i, l in enumerate(L):
        k = lab_vzz(l['t']) or lab_vzz_plus(l['t'])
        ns = [n for n in cisla(l, l.get('gap', gap)) if n[0] > l.get('xmin', xmin)]
        # katalog 237: „Výsledek hospodaření … ** (ř. 53) - M. | za účetní období“ na dvou řádcích; čísla ve vzorci stojí před číslem řádku
        if k is None and re.search(r'vysledek hospodareni\b', l['t']) and i + 1 < len(L) and re.match(r'za ucetni obdobi', L[i + 1]['t']): k = 'VH'
        if k in VZZ_RADKY: ns = next((ns[j:] for j, n in enumerate(ns[:-1]) if n[1] == VZZ_RADKY[k] and (not xs or abs(n[0] - xs[0]) <= dy * 1.5)), ns)
        if k is None or k not in VZZ_RADKY:
            if R and xs and ns and abs(ns[0][0] - xs[0]) <= dy * 1.5: return None
            continue
        if k in R or len(ns) < 2 or ns[0][1] != VZZ_RADKY[k] or _smeti(l, ns[0][0] + 1): return None
        R[k] = ns[1:]; xs.append(ns[0][0]); prvni = l['y'] if prvni is None else prvni
    if len(R) < 4 or not {'P', 'PRED', 'PO', 'VH'} <= set(R) or max(xs) - min(xs) > dy * 1.5: return None
    m = {len(ns) for ns in R.values()}
    if m not in ({1}, {2}): return None
    if any(max(ns[j][0] for ns in R.values()) - min(ns[j][0] for ns in R.values()) > dy * 1.5 for j in range(m.pop())): return None

    def sloupec(j):
        v = {k: ns[j][1] for k, ns in R.items()}; z = {k: v.get(k, 0) for k in ROWNO}
        ok = (ident_ok(z, 0) and v['P'] + v.get('FIN', 0) == v['PRED'] and v['PRED'] - v.get('DAN', 0) == v['PO'] and v['PO'] - v.get('ROZD', 0) == v['VH'])
        return v, z, ok
    v, z, ok = sloupec(0)
    if not ok or sum(1 for k in ('I', 'II', 'A', 'D', 'P') if z[k]) < 2: return None
    if obdobi_sloupce(_pasmo_hlavicky(L, prvni, dy), R['P'][0][0]): return None
    r = dict(stav='ok', cur=z, pri=None, metoda='popisky + čísla řádků (jen vyplněné řádky)', radky=sorted(set(R) & set(ROWNO)),
             navic={'cur': {k: x for k, x in v.items() if k not in ROWNO}})
    if len(R['P']) == 2:
        v2, z2, ok2 = sloupec(1)
        if ok2 and any(v2.values()): r['pri'] = z2; r['navic']['pri'] = {k: x for k, x in v2.items() if k not in ROWNO}
    return r


def read_vzz_bez_cisel(L, gap, dy, xmin):
    """Katalog 240: tisk z portálu finanční správy u firem s málo řádky – jen vyplněné řádky, bez čísel řádků, nad sloupci čísla „1  2“.
    Jen skutečný text (ne OCR). Sloupec určuje číslo v hlavičce; provozní identita i P → před zdaněním → po zdanění → za období musí sedět
    přesně. Jinak None."""
    hl = next(((i, ns) for i, l in enumerate(L) if not re.search('[a-z]', l['t'])
               for ns in [[n for n in cisla(l, gap) if n[0] > xmin]] if [n[1] for n in ns] == [1, 2]), None)
    if hl is None: return None
    i0, h = hl; R = {}
    for l in L[i0 + 1:]:
        k = lab_vzz(l['t']) or lab_vzz_plus(l['t'])
        ns = [n for n in cisla(l, gap) if n[0] > h[0][0] - dy]
        if k is None or not ns: continue
        if _smeti(l, h[0][0] - dy): return None
        d = {int(n[0] >= h[1][0] - dy): n for n in ns}
        if k in R or len(d) != len(ns): return None
        R[k] = d
    if not {'P', 'PRED', 'PO', 'VH'} <= set(R): return None
    for j in (0, 1):
        x = [d[j][0] for d in R.values() if j in d]
        if x and max(x) - min(x) > dy * 1.5: return None
    if obdobi_sloupce(_pasmo_hlavicky(L, L[i0 + 1]['y'], dy), h[0][0]): return None

    def sloupec(j):
        v = {k: d[j][1] if j in d else 0 for k, d in R.items()}; z = {k: v.get(k, 0) for k in ROWNO}
        ok = (all(j in R[k] for k in ('P', 'PRED', 'PO', 'VH')) and ident_ok(z, 0) and v['P'] + v.get('FIN', 0) == v['PRED']
              and v['PRED'] - v.get('DAN', 0) == v['PO'] and v['PO'] - v.get('ROZD', 0) == v['VH']
              and any(v.values()) and (v['P'] or v['VH']))
        return v, z, ok
    v, z, ok = sloupec(0)
    if not ok: return None
    r = dict(stav='ok', cur=z, pri=None, metoda='popisky (jen vyplněné řádky, bez čísel řádků)', radky=sorted(set(R) & set(ROWNO)),
             navic={'cur': {k: x for k, x in v.items() if k not in ROWNO}})
    v2, z2, ok2 = sloupec(1)
    if ok2: r['pri'] = z2; r['navic']['pri'] = {k: x for k, x in v2.items() if k not in ROWNO}
    return r


def read_vzz_rowno(ws, gap, dy):
    """Kotva = sloupec čísel řádků vzoru (1–30); součtové řádky bez čísla „(A.1 až A.3)“ dostanou syntetické (chyba 6)."""
    cand = [(w[0], w[1], w[2], int(w[3])) for w in ws if re.fullmatch(r'0?\d{1,2}', w[3]) and 1 <= int(w[3]) <= 56]
    best = None
    for x0, y0, x1, v in cand:
        col = [c for c in cand if abs(c[2] - x1) <= dy * 1.5]
        byv = {}
        for c in sorted(col, key=lambda c: c[1]):
            if c[3] <= 30 and c[3] not in byv: byv[c[3]] = c
        ys = [byv[k][1] for k in sorted(byv)]
        mono = sum(1 for a, b in zip(ys, ys[1:]) if b > a) >= 0.9 * max(1, len(ys) - 1)
        if 1 in byv and 30 in byv and len(byv) >= 8 and mono and (best is None or len(byv) > len(best[1])): best = (x1, byv)
    if not best: return None
    rx, byv = best
    SUM = {'A': 3, 'B': 7, 'D': 9, 'E': 14, 'F': 24}
    for i, w in enumerate(ws):
        if w[3] == 'až' and i and w[0] < rx:
            m = re.search(r'([ABDEF])\.1$', ws[i - 1][3])
            if m and SUM[m.group(1)] not in byv: byv[SUM[m.group(1)]] = (ws[i - 1][0], w[1], rx, SUM[m.group(1)])
    rows = sorted(byv.items())
    band = {}
    for i, (k, c) in enumerate(rows):
        lo = (rows[i - 1][1][1] + c[1]) / 2 if i else c[1] - dy * 2
        hi = (rows[i + 1][1][1] + c[1]) / 2 if i + 1 < len(rows) else c[1] + dy * 2
        band[k] = (lo, hi)
    L = radky([w for w in ws if w[0] > rx + 2], dy * 0.45)
    vals = {}; smeti = {}
    for l in L:
        sm = _smeti(l, rx + 2)
        for k, (lo, hi) in band.items():
            if lo <= l['y'] < hi:
                vals.setdefault(k, []).extend(cisla(l, gap)); smeti.setdefault(k, []).extend(sm); break
    cols = _sloupce([n[0] for v in vals.values() for n in v], dy, 3)
    res = []
    for c in cols:
        v = {RMAP[k]: next((n[1] for n in vals.get(k, []) if abs(n[0] - c) <= dy * 0.9), 0) for k in RMAP}
        ok = ident_ok(v) and sum(1 for k in ('I', 'II', 'A', 'D', 'P') if v[k]) >= 2
        necit = [k for k, xs in smeti.items() if k in RMAP and any(abs(x - c) <= dy * 0.9 for x in xs)
                 and not any(abs(n[0] - c) <= dy * 0.9 for n in vals.get(k, []))]  # nečitelná buňka (příklad)
        res.append(dict(v=v, ok=ok and not necit))
    if not res or not res[0]['ok']: return dict(stav='nesedí identita', metoda='čísla řádků')
    if len(res) == 1 and sloupec_je_minule(radky(ws, dy * 0.45), cols[0]):
        return dict(stav='nesedí – přečten jen sloupec minulého období', metoda='čísla řádků')
    return dict(stav='ok', cur=res[0]['v'], pri=res[1]['v'] if len(res) > 1 and res[1]['ok'] else None, metoda='čísla řádků',
                radky=_bez_nejistych(_bez_nejistych([RMAP[k] for k in byv if k in RMAP], res[0]['v']), res[1]['v'] if len(res) > 1 and res[1]['ok'] else {}))


def rozdel_vedle_sebe(L):
    """Chyba 13: aktiva a pasiva vedle sebe (řádek „AKTIVA CELKEM … PASIVA CELKEM …“). Rozdělí všechny řádky strany
    v x slova „pasiva“ a pravou polovinu přesune pod levou (jako další stranu). Jinak vrátí L beze změny."""
    for l in L:
        if re.search(r'aktiva celk', l['t']) and re.search(r'pasiva celk', l['t']):
            xs = [w[0] for w in l['w'] if re.match(r'pasiv', LET(w[3]))]
            if not xs: return L
            xs = xs[0]
            mx = max(w[2] for m in L for w in m['w'])
            out = []
            for m in L:
                lw = [w for w in m['w'] if w[0] < xs - 2]; pw = [w for w in m['w'] if w[0] >= xs - 2]
                if lw: out.append(dict(y=m['y'], w=lw, xmin=0.4 * xs, t=LET(' '.join(w[3] for w in lw if not NUMTOK.match(w[3].strip())))))
                if pw: out.append(dict(y=m['y'] + 5e4, w=pw, xmin=xs + 0.4 * (mx - xs), t=LET(' '.join(w[3] for w in pw if not NUMTOK.match(w[3].strip())))))
            return sorted(out, key=lambda m: m['y'])
    return L


ROZD_TIS = re.compile(r'^\(?-?[1-9]\d{0,2}$')


def _rozdelene_tisice(ns):
    """Chyba 8 v rozvaze: OCR rozdělí „3 082“ na „3“ a „082“/„082“ s velkou mezerou. Podezření = token 1–3 číslice
    hned následovaný tokenem s přesně 3 číslicemi začínajícím nulou, nebo ≥ 2 dvojice (1 číslice, 3 číslice)."""
    t = [n[2].replace(' ', '') for n in ns]
    if any(re.fullmatch(r'0\d\d\)?', b) and ROZD_TIS.match(a) for a, b in zip(t, t[1:])): return True
    return sum(1 for a, b in zip(t, t[1:]) if re.fullmatch(r'-?[1-9]', a) and re.fullmatch(r'\d{3}', b)) >= 2


def _bkn_ok(a):
    """Tři čísla v AKTIVA CELKEM = brutto | korekce | netto jen když brutto − |korekce| = netto (±2). Jinak jde o
    brutto | korekce | MINULÉ netto se ztraceným běžným (OCR, příklad: 4 793 | 169 | 1 049, chybí 4 624)."""
    if len(a) != 3: return True
    return abs(abs(a[0]) - abs(a[1]) - a[2]) <= 2


def _tri_obdobi(L, y_pas, gap, dy, xmin, klicove, akt):
    """Katalog 143 (příklad: „běžné | minulé | předminulé“ 1 655 | 1 221 | 901 → vydáno 1 221): pasiva mají víc než dva
    sloupce částek. Pozná se podle hlavičky „předminulé“ nebo podle ≥ 3 sloupců částek vpravo od čísel řádků, z nichž
    každý má číslo aspoň ve dvou řádcích z pasiv celkem, VK, cizích zdrojů a závazků (klicove = čísla těch řádků)."""
    S = [l for l in L if l['y'] // 1e5 == y_pas // 1e5]  # jen strana s pasivy (dokument.py skládá strany po 1e5)
    if any(re.search(r'p\w?edminul', l['t']) for l in S if len(l['w']) <= 25): return True
    sl = []  # [pravý okraj, [hodnoty shora dolů]]
    for l in S:
        if l['y'] < y_pas - 1: continue
        for x, v, *_ in cisla(l, l.get('gap', gap)):
            if x <= l.get('xmin', xmin): continue
            c = next((c for c in sl if abs(c[0] - x) <= dy), None)
            if c: c[1].append(v)
            else: sl.append([x, [v]])
    sl = sorted(c for c in sl if len(c[1]) >= 3 and sum(any(abs(n[0] - c[0]) <= dy * 1.5 for n in ns) for ns in klicove) >= 2)
    if len(sl) < 3: return False
    # Třetí sloupec zprava je období, jen když nese částky: jeho pasiva celkem stojí i v řádku AKTIVA CELKEM, nebo v něm sedí
    # VK + cizí zdroje. Čísla řádků (i zkomolená z OCR: 78 79 800 81; 82083 86087) to nesplní. Stejný sloupec dvakrát
    # (příklad: pasiva „brutto | korekce | netto | minulé“) není další období.
    v = lambda ns, x: next((n[1] for n in ns if abs(n[0] - x) <= dy * 1.5), None)
    (p, q), vk, cz = [v(klicove[0], c[0]) for c in sl[-3:-1]], v(klicove[1], sl[-3][0]), v(klicove[2], sl[-3][0])
    if p is None or abs(p) < 10 or p == q: return False
    return p in akt or (vk is not None and cz is not None and abs(vk + cz - p) <= max(5, 0.05 * abs(p)))


def _letopocty(p, m):
    """Katalog 144 (příklady: „2019 | 2018“ z hlavičky sloupců přečteno jako aktiva i pasiva celkem)."""
    return 1990 <= p <= 2035 and (m is None or p - m == 1)


def _bez_cisel_radku(rows, plus, dy):
    """Katalog 156 (příklad: „AKTIVA CELKEM 1 | 938 | 17 | 921“, „PASIVA CELKEM 6 | 921“, první rok bez minulého sloupce):
    sloupec čísel řádků se od dat odliší jen důkazem – PASIVA, VK a cizí zdroje začínají čísly p, p + 1, c známého číslování
    (ROZ_SCHEMATA) pod sebou a AKTIVA jedničkou nad rostoucími čísly dalších řádků aktiv. Vrací upravené (rows, plus) nebo None."""
    prvni = lambda ns: ns[0] if ns else None
    p, v, c = (prvni(rows.get(k)) for k in ('PAS', 'VK', 'CIZ'))
    if not (p and v and c) or len(rows['PAS']) < 2 or len(rows['VK']) < 2: return None
    if p[1] not in ROZ_SCHEMATA or v[1] != p[1] + 1 or c[1] not in ROZ_SCHEMATA[p[1]][0]: return None
    if max(abs(v[0] - p[0]), abs(c[0] - p[0])) > dy * 1.5: return None
    akt_k = {k for k, _ in ROZ_PLUS_A} | {'POHL_CAS'}; a = prvni(rows.get('AKT')); xa = None
    if a and a[1] == 1 and len(rows['AKT']) >= 2:
        d = [ns[0] for k, ns in plus.items() if k in akt_k and ns and abs(ns[0][0] - a[0]) <= dy * 1.5]
        if len(d) >= 2 and len({n[1] for n in d}) == len(d) and all(1 < n[1] < p[1] or p[1] == 1 and 1 < n[1] <= 99 for n in d): xa = a[0]
    bez = lambda ns, x: [n for i, n in enumerate(ns) if i or x is None or abs(n[0] - x) > dy * 1.5]
    return ({k: bez(ns, xa if k == 'AKT' else p[0]) for k, ns in rows.items()},
            {k: bez(ns, xa if k in akt_k else p[0]) for k, ns in plus.items()})


def read_roz(L, gap, dy, xmin, _znovu=True, pokr=()):
    """Rozvaha podle popisků; když nevyjde, znovu bez prokázaného sloupce čísel řádků (katalog 156)."""
    r = _read_roz(L, gap, dy, xmin, _znovu, pokr)
    if r is None or r['stav'] not in ('ok', 'nesedí aktiva = pasiva') or r['stav'] == 'ok' and not r.get('jen_pasiva'): return r
    r2 = _read_roz(L, gap, dy, xmin, _znovu, pokr, bez_cisel=True)
    return r2 if r2 and r2['stav'] == 'ok' and not r2.get('jen_pasiva') else r


def _read_roz(L, gap, dy, xmin, _znovu=True, pokr=(), bez_cisel=False):
    """pokr = [(řádky strany, pasiva?)] – pokračování rozvahy bez řádku AKTIVA / PASIVA CELKEM (katalog 147)"""
    L = rozdel_vedle_sebe(L)
    rows = {}; plus = {}; y_pas = None
    for i, l in enumerate(L):
        k = lab_roz(l['t'])
        if k and not rows.get(k):
            if k in ('VK', 'CIZ', 'ZAV') and 'PAS' not in rows: continue  # pasivní strana až po PASIVA CELKEM
            if k == 'PAS': y_pas = l['y']
            rows[k] = row_nums(L, i, gap, dy, xmin)
        elif not k and 'AKT' in rows:
            _pridej_plus(plus, l['t'], L, i, gap, dy, xmin, 'PAS' in rows)
    if 'PAS' not in rows: return None
    # katalog 270 (tisk z daňového portálu, řádky na přeskáčku): vlastní kapitál nebo cizí zdroje stojí na téže straně NAD pasivy celkem. Vezmou se, jen
    # když s nimi vlastní kapitál + cizí zdroje = pasiva celkem přesně v každém sloupci
    if not (rows.get('VK') and rows.get('CIZ')) and rows['PAS']:
        n0 = {}; od = 0
        for i, l in enumerate(L):
            if lab_roz(l['t']) == 'AKT': od = i + 1
            if l['y'] == y_pas: break
        for i, l in enumerate(L[od:], od):
            if l['y'] == y_pas: break
            k = lab_roz(l['t'])
            if k in ('VK', 'CIZ', 'ZAV') and not rows.get(k) and not n0.get(k) and y_pas - l['y'] < 5e4: n0[k] = row_nums(L, i, gap, dy, xmin)
        h = {**rows, **n0}; u = lambda k, x: next((n[1] for n in h.get(k) or [] if abs(n[0] - x) <= dy * 1.5), None)
        d = [n for n in rows['PAS'] if len(rows['PAS']) <= 2 or abs(n[1]) > 99]
        if n0 and d and all(u('VK', n[0]) is not None and u('CIZ', n[0]) is not None and u('VK', n[0]) + u('CIZ', n[0]) == n[1] for n in d): rows.update(n0)
    for Lp, pas in pokr: cti_pokracovani(rozdel_vedle_sebe(Lp), rows, plus, gap, dy, xmin, pas)
    if bez_cisel:
        z = _bez_cisel_radku(rows, plus, dy)
        if z is None: return None
        rows, plus = z
    # katalog 106 i pro rozvahu (ověření oboru: příklady): tiskopis s popisky bez jediného
    # čísla (nebo jen nuly) v řádcích aktiva, pasiva, VK, CZ → stav „prázdný výkaz“ (rozhoduje pipeline podle vrstvy)
    hl = [k for k in ('AKT', 'PAS', 'VK', 'CIZ') if k in rows]
    # katalog 160 (příklad: „Cizí zdroje 23 | 0 | 0“): číslo řádku před samými nulami není hodnota
    kod_ = lambda ns: 1 if len(ns) >= 2 and ns[0][1] in KODY_ROZ and all(n[1] == 0 for n in ns[1:]) else 0
    if len(hl) >= 3 and 'AKT' in rows and all(n[1] == 0 for k in hl for n in rows[k][kod_(rows[k]):]):
        # katalog 263 (příklad: bilance 0 = 0, ale kapitál 102 a ztráta minulých let −102): výkaz není prázdný
        if sum(1 for ns in plus.values() if any(n[1] for n in ns[kod_(ns):])) >= 2: return dict(stav='nesedí aktiva = pasiva', metoda='popisky')
        return dict(stav='nesedí – výkaz bez čísel', metoda='popisky', bez_cisel=True,
                    nul=sum(1 for k in hl for n in rows[k] if n[1] == 0))
    rozd = [k for k in ('AKT', 'PAS', 'VK', 'CIZ') if _rozdelene_tisice(rows.get(k, []))]
    if rozd:
        if _znovu:  # zkusit sloučit tisíce s širší mezerou; když to nepomůže, nečíst
            r = read_roz(L, gap * 3, dy, xmin, _znovu=False, pokr=pokr)
            if r and r['stav'] == 'ok':
                if not r.get('jen_pasiva'): r['metoda'] += ' (sloučené tisíce)'; r['oprava_tisicovky'] = 'rozvaha'
                return r
        if rozd != ['AKT']: return dict(stav='nesedí – rozdělené tisíce (OCR)', metoda='popisky')
    bez_akt = 'AKT' not in rows
    rows.setdefault('AKT', [])
    av = [n[1] for n in rows['AKT']]; pv = rows['PAS']; pvals = [n[1] for n in pv]
    if _tri_obdobi(L, y_pas, gap, dy, xmin, [rows.get(k, []) for k in ('PAS', 'VK', 'CIZ', 'ZAV')], av):
        if not (len(pv) >= 3 and len(av) >= 3 and pvals[-3:] == av[-3:] and abs(pvals[-3]) >= 10):
            return dict(stav='nesedí – víc než dva sloupce období (předminulé), běžné nelze určit', metoda='popisky', tri_obdobi=True)
        # předminulé období pryč; dál platí běžný postup se dvěma sloupci netto
        x_a, x_p = rows['AKT'][-1][0], pv[-1][0]
        rows = {k: [n for n in ns if n[0] < (x_a if k == 'AKT' else x_p) - dy * 1.5] for k, ns in rows.items()}
        av = [n[1] for n in rows['AKT']]; pv = rows['PAS']; pvals = [n[1] for n in pv]
    near = lambda k, x: next((n[1] for n in rows.get(k, []) if abs(n[0] - x) <= dy * 1.5), None)

    obr = obracene_sloupce(L)
    Lhl = _pasmo_hlavicky(L, y_pas, dy)  # hlavička sloupců pasiv pro V8

    def vysledek(ic, ip, metoda):
        if obr:  # 504/2002: první sloupec = začátek období (minulé), druhý = konec (běžné) – chyba 72
            if ip is None: return dict(stav='nesedí – jediný sloupec v obráceném pořadí (504/2002)', metoda=metoda)
            ic, ip = ip, ic
        x = pv[ic][0]; cur = dict(AKT=pvals[ic], PAS=pvals[ic]); pri = None; znam = []
        hl = None if obr or not V8 else obdobi_sloupce(Lhl, x)
        if hl:  # V8: sloupec běžného období leží podle hlavičky pod „minulém“ → prohozené sloupce, nečíst
            return dict(stav='nesedí – podle hlavičky je zvolený sloupec minulé období (V8)', metoda=metoda)
        for k in ('VK', 'CIZ', 'ZAV'):
            v = near(k, x)
            if v is not None: cur[k] = v
        if ip is not None:
            pri = dict(AKT=pvals[ip], PAS=pvals[ip])
            for k in ('VK', 'CIZ', 'ZAV'):
                v = near(k, pv[ip][0])
                if v is not None: pri[k] = v
        # katalog 157 (příklad): OCR ztratilo mínus u VK (452 místo −452); −VK + CZ + čas. rozlišení = pasiva PŘESNĚ, +VK ne
        for per, i_ in ((cur, ic), (pri, ip)):
            if per and per.get('VK', 0) >= 10 and 'CIZ' in per:
                c_ = _u_x(plus.get('CAS_ROZL_P', []), pv[i_][0], dy); z_ = per['CIZ'] + c_ - per['PAS']
                if abs(z_ + per['VK']) > 2 and z_ == per['VK']:
                    per['VK'] = -per['VK']; znam.append('běžné' if per is cur else 'minulé')
        # jen zaokrouhlení ±2 (s časovým rozlišením): příklad má 1 653 + 396 = 2 049, letopočet 2018 by tolerancí 5 % prošel
        cas = _u_x(plus.get('CAS_ROZL_P', []), x, dy)
        if _letopocty(cur['PAS'], pri and pri['PAS']) and not ('VK' in cur and 'CIZ' in cur and abs(cur['VK'] + cur['CIZ'] + cas - cur['PAS']) <= 2):
            return dict(stav='nesedí – letopočet z hlavičky místo aktiv celkem', metoda=metoda)
        # katalog 122b i pro PDF (příklad: opis z daňového portálu, řádky CZ / závazky prázdné nebo neuvedené):
        # VK = PAS PŘESNĚ a CZ bez čísla → CZ = ZAV = 0, v auditu jako odvozené (out['odvozene'] → sloupec vzorec)
        odv = {}
        for per in (cur, pri):
            if per and 'VK' in per and 'CIZ' not in per and per['VK'] == per['PAS'] and not per.get('ZAV'):
                per['CIZ'] = 0; per['ZAV'] = 0
                x_ = dict(CIZ='odvozeno (katalog 122b): VK = PAS přesně → CZ = ZAV = 0 (PAS = VK + CZ + čas. rozlišení, vše ≥ 0); v dokumentu prázdné / neuvedené', ZAV='odvozeno (katalog 122b): VK = PAS přesně → CZ = ZAV = 0 (PAS = VK + CZ + čas. rozlišení, vše ≥ 0); v dokumentu prázdné / neuvedené')
                odv['odvozene' if per is cur else 'odvozene_pri'] = x_
        out = dict(stav='ok', cur=cur, pri=pri, metoda=metoda, **odv)
        if hl is False: out['obdobi_hlavicka'] = True
        if znam: out['oprava_znamenka'] = znam
        # nezávislé potvrzení běžného netto z řádku aktiv: brutto − |korekce| = netto (4 sloupce)
        if len(av) >= 4 and abs(abs(av[-4]) - abs(av[-3]) - cur['AKT']) <= 2 and av[-2] == cur['AKT']: out['bkn_ok'] = True
        if plus and rows['AKT']:  # plná šíře: aktiva ve sloupcích netto řádku AKTIVA CELKEM, pasiva ve sloupcích PASIVA CELKEM
            ax = [n[0] for n in rows['AKT']]
            axc = ax[-2] if ip is not None and len(ax) >= 2 else ax[-1]
            # katalog 292: minulé období pasiv se nepřečetlo (ip None), aktiva ale mají i sloupec minulého období → poslední sloupec není běžný
            if ip is None and len(ax) >= 2 and (av[-2] == cur['AKT'] != av[-1] or out.get('bkn_ok')
                                                or len(av) >= 4 and abs(av[-4]) - abs(av[-3]) == cur['AKT'] != av[-1]): axc = ax[-2]; out['minule_chybi'] = True
            axp = ax[-1] if ip is not None else None
            if obr and axp is not None: axc, axp = axp, axc
            akt_k = {k for k, _ in ROZ_PLUS_A} | {'POHL_CAS'}
            out['navic'] = {'cur': {k: _u_x(ns, axc if k in akt_k else pv[ic][0], dy) for k, ns in plus.items()}}
            if ip is not None:
                out['navic']['pri'] = {k: _u_x(ns, axp if k in akt_k else pv[ip][0], dy) for k, ns in plus.items()}
        return out

    def soucet_ok(r):
        if r.get('stav') != 'ok': return False
        c = r['cur']
        # katalog 122b i pro PDF (příklad: opis z daňového portálu, řádky CZ / závazky prázdné nebo neuvedené):
        # VK = PAS PŘESNĚ a CZ / ZAV bez čísla → CZ = ZAV = 0, v auditu označené jako odvozené (r['odvozene'])
        cas = (r.get('navic') or {}).get('cur', {}).get('CAS_ROZL_P', 0) if r.get('oprava_znamenka') else 0
        return 'VK' in c and 'CIZ' in c and abs(c['VK'] + c['CIZ'] + cas - c['PAS']) <= max(5, 0.05 * abs(c['PAS']))

    def jen_pasiva(duvod):
        """Katalog 100: řádek AKTIVA CELKEM chybí / je zkomolený (příklad: „1 420 -7 453 594“), pasiva čitelná.
        Vydají se jen pasiva, když VK + cizí zdroje = pasiva PŘESNĚ (bez tolerance) a PASIVA CELKEM má právě dva datové
        sloupce (běžné | minulé; jediný sloupec bez aktiv nelze přiřadit období). Aktiva = „nepřečteno – důvod“."""
        if rozd and rozd != ['AKT']: return None
        k0 = 0
        while k0 < len(pv) and (abs(pvals[k0]) <= 99 or pvals[k0] in (78, 82, 101, 200)): k0 += 1
        if len(pv) - k0 != 2 or abs(pvals[k0]) < 100: return None

        def ok(p):
            return (p and 'VK' in p and 'CIZ' in p and p['VK'] + p['CIZ'] == p['PAS'] and p['VK'] != p['PAS']
                    and p['CIZ'] != p['PAS'])
        r = vysledek(k0, k0 + 1, 'popisky (jen pasiva)')
        if r.get('stav') != 'ok' or not ok(r['cur']): return None
        if not ok(r.get('pri')): r['pri'] = None
        for p in (r['cur'], r['pri']):
            if p: p.pop('AKT', None)
        r.pop('bkn_ok', None)
        akt_k = {k for k, _ in ROZ_PLUS_A} | {'POHL_CAS'}
        for per in (r.get('navic') or {}).values():
            for k in akt_k & set(per): per.pop(k)
        r['jen_pasiva'] = duvod
        return r
    if bez_akt: return jen_pasiva('řádek AKTIVA CELKEM nenalezen')  # dřív None (rozvaha na straně nenalezena)
    if rozd == ['AKT']:
        return (jen_pasiva('řádek AKTIVA CELKEM zkomolený (rozdělené tisíce, OCR)')
                or dict(stav='nesedí – rozdělené tisíce (OCR)', metoda='popisky'))
    # 1) přísně: poslední dva sloupce PASIVA CELKEM = poslední dva sloupce AKTIVA CELKEM (netto běžné, netto minulé);
    #    brutto/korekce a čísla řádků jsou vlevo (chyba 30, 5)
    if len(pv) >= 2 and len(av) >= 2 and pvals[-2] == av[-2] and pvals[-1] == av[-1] and abs(pvals[-2]) >= 2:
        r = vysledek(len(pv) - 2, len(pv) - 1, 'popisky')
        if abs(pvals[-2]) >= 10 or soucet_ok(r): return r
    # katalog 206 (příklad: aktiva 92 832, pasiva 92 833, minulé období shodné): zaokrouhlení ve výkazu. Jen když každá strana přesně
    # sedí na své vlastní složky: B + C + D = aktiva a VK + cizí zdroje + časové rozlišení = pasiva
    if len(pv) >= 2 and len(av) >= 2 and pvals[-1] == av[-1] and abs(pvals[-2] - av[-2]) == 1 and pvals[-2] >= 1000:
        r = vysledek(len(pv) - 2, len(pv) - 1, 'popisky (aktiva a pasiva se ve výkazu liší o 1)')
        c = r.get('cur') or {}; h = (r.get('navic') or {}).get('cur') or {}
        if r['stav'] == 'ok' and 'VK' in c and 'CIZ' in c and c['VK'] + c['CIZ'] + h.get('CAS_ROZL_P', 0) == pvals[-2] \
                and 'B_STALA' in h and 'C_OBEZNA' in h and sum(h.get(k, 0) for k in ('A_POHL_ZK', 'B_STALA', 'C_OBEZNA', 'D_CAS_ROZL')) == av[-2]:
            c['AKT'] = av[-2]; r['zaokrouhleni'] = True; return r
    # katalog 158 (příklad: aktiva 1 = pasiva 1, VK −6 050, cizí zdroje 6 051): částka 1 tis. sama může být číslo řádku nebo
    # sloupce → jen když ji přesně dává součet dvou velkých čísel
    if len(pv) >= 2 and len(av) >= 2 and pvals[-2] == av[-2] and pvals[-1] == av[-1] and abs(pvals[-2]) == 1:
        r = vysledek(len(pv) - 2, len(pv) - 1, 'popisky'); c = r.get('cur') or {}
        if r['stav'] == 'ok' and abs(c.get('VK', 0)) >= 10 and 'CIZ' in c and c['VK'] + c['CIZ'] == c['PAS']: return r
    # katalog 158 (příklad, založená firma: aktiva 1 | 1, pasiva 1, VK 1, zbytek prázdný): brutto = netto = pasiva = VK, cizí
    # zdroje bez čísla a hlavička říká, že sloupec pasiv je běžné období
    if len(pv) == 1 and len(av) == 2 and av[0] == av[1] == pvals[0] >= 1 and not rows.get('CIZ') and not rows.get('ZAV') \
            and [n[1] for n in rows.get('VK', [])] == pvals:
        r = vysledek(0, None, 'popisky (brutto = netto, jen vlastní kapitál)')
        if r['stav'] == 'ok' and r.get('obdobi_hlavicka') and soucet_ok(r): return r
    # jediné číslo v PASIVA CELKEM: jen když aktiva mají 1 sloupec nebo brutto|korekce|netto (první rok firmy);
    # 2 nebo 4 čísla v aktivech = v pasivech chybí sloupec → nečíst (příklad: OCR ztratilo běžné období)
    if len(pv) == 1 and av and pvals[0] == av[-1] and abs(pvals[0]) >= 2 and len(av) in (1, 3) and _bkn_ok(av):
        r = vysledek(0, None, 'popisky')
        if abs(pvals[0]) >= 10 or soucet_ok(r): return r
    # katalog 112: první rok (jediný sloupec pasiv), aktiva brutto | netto s prázdnou korekcí a rozdílem zaokrouhlení ±2
    # (příklad: 1 366 | 1 367, pasiva 1 367). Dvě čísla v aktivech jinak = běžné | minulé; proti záměně (pasivům chybí
    # sloupec běžného období) musí mít i VK a cizí zdroje jediné datové číslo; hlavičku sloupce hlídá V8 ve vysledek().
    # (příklad mikro: 1 | 3 701 | 3 701, pasiva 6 | 3 701 – čísla řádků vlevo se přeskočí, brutto = netto je také první rok)
    pd_ = [n for n in pv if abs(n[1]) > 99]; ad_ = [x for x in av if abs(x) > 99]
    if len(pd_) == 1 and len(ad_) == 2 and pd_[0][1] == ad_[1] and abs(ad_[0] - ad_[1]) <= 2 and abs(pd_[0][1]) >= 100:
        # žádné číslo VK / CZ vpravo od sloupce pasiv (= sloupec minulého období); čísla řádků vlevo nevadí
        jeden = lambda k: not any(n[0] > pd_[0][0] + 2 * dy for n in rows.get(k, []))
        if jeden('VK') and jeden('CIZ'):
            r = vysledek(pv.index(pd_[0]), None, 'popisky (brutto | netto, prázdná korekce)')
            if soucet_ok(r): return r
    # 2) záloha: první datové číslo řádku PASIVA CELKEM (úvodní čísla řádků/sloupců ≤ 99 se přeskočí), musí být i mezi
    #    aktivy a VK + cizí zdroje ≈ pasiva. Nikdy se nebere pozdější číslo – to by tiše prohodilo období (příklad).
    j = 0
    while len(pv) - j > 2 and abs(pvals[j]) <= 99: j += 1
    ad = list(av)
    while len(ad) > 2 and abs(ad[0]) <= 99: ad = ad[1:]
    # pozice v aktivech: běžné netto = předposlední ze 2/4 sloupců, poslední z 1/3 sloupců (brutto|korekce|netto)
    pozice_ok = j < len(pv) and ((len(ad) in (2, 4) and pvals[j] == ad[-2]) or (len(ad) in (1, 3) and pvals[j] == ad[-1] and _bkn_ok(ad)))
    if j < len(pv) and abs(pvals[j]) >= 2 and pozice_ok:
        ip = next((i for i in range(j + 1, len(pv)) if pvals[i] in av), None)
        r = vysledek(j, ip, 'popisky (záloha)')
        if soucet_ok(r): return r
    # 3) OCR zkomolilo jen netto aktiv (příklad: „1 158“ místo 1 188; příklad: 2 324 místo 3 324).
    #    Aktiva celkem se vezmou z nezávislého čtení téhož řádku: brutto − |korekce| = pasiva přesně (4 sloupce),
    #    nebo 3 sloupce s prázdnou korekcí: brutto = pasiva = VK + cizí zdroje přesně. Pasiva ≥ 100 (náhodná shoda).
    jj = j  # číslo řádku PASIVA CELKEM ze známých schémat (101, 78, 82, 200) před daty
    while len(pv) - jj > 2 and (abs(pvals[jj]) <= 99 or pvals[jj] in (78, 82, 101, 200)): jj += 1
    if jj < len(pv) and abs(pvals[jj]) >= 100 and len(ad) in (3, 4):
        P = pvals[jj]
        ip = next((i for i in range(jj + 1, len(pv)) if pvals[i] == ad[-1]), None)
        r = vysledek(jj, ip, 'popisky (aktiva z brutto − korekce)')
        c = r.get('cur') or {}
        if len(ad) == 4 and abs(ad[-4]) - abs(ad[-3]) == P and ad[-2] != P and soucet_ok(r):
            r['bkn_ok'] = True; return r
        if len(ad) == 3 and ad[0] == P and ad[1] != P and 'VK' in c and 'CIZ' in c and c['VK'] + c['CIZ'] == P:
            return r
    # katalog 185 (příklad: aktiva 0 | 0, pasiva 0 | 0, VK −65, cizí zdroje 65): nulová bilance. Samotné 0 = 0 nic neověřuje (chyba 7),
    # ale VK a cizí zdroje jsou nenulová opačná čísla a dávají 0 PŘESNĚ; stejně musí vyjít každé období, které se vydá
    if len(pv) >= 2 and len(av) >= 2 and pvals[-2:] == [0, 0] == av[-2:] and not obr:
        r = vysledek(len(pv) - 2, len(pv) - 1, 'popisky (nulová bilance)')

        def nula(p, i): return bool(p) and abs(p.get('VK', 0)) >= 2 and 'CIZ' in p and p['VK'] + p['CIZ'] + _u_x(plus.get('CAS_ROZL_P', []), pv[i][0], dy) == 0
        if r['stav'] == 'ok' and nula(r['cur'], len(pv) - 2):
            if not nula(r['pri'], len(pv) - 1): r['pri'] = None; (r.get('navic') or {}).pop('pri', None)
            r['nulova_bilance'] = True; return r
    return jen_pasiva('řádek AKTIVA CELKEM nečitelný (≠ pasiva)') or dict(stav='nesedí aktiva = pasiva', metoda='popisky')


# ---------- rozvaha podle čísel řádků (kotva nezávislá na popiscích) ----------
# Schémata číslování z průzkumu korpusu (2026-12-22): kód PASIVA CELKEM → (kódy CZ, kódy závazků).
# Invariant: VK = PAS + 1, AKTIVA CELKEM = 1.
ROZ_SCHEMATA = {1: ((23, 24), (29, 30)), 6: ((8,), (10,)), 15: ((23,), (25,)), 16: ((24,), (26,)),
                78: ((100, 101), (106, 107)), 82: ((104,), (110,)), 101: ((124,), (130,)), 200: ((), ())}
KODY_ROZ = {1, 2, 3, 37, 66, 74, 78} | {x for p, (c, z) in ROZ_SCHEMATA.items() for x in (p, p + 1, *c, *z)}  # hlavní řádky v tiskopisech
KOD = re.compile(r'^0{0,2}\d{1,3}$')


def kody_strany(ws, tol, gap, dy):
    """Řádky strany se sloupcem čísel řádků: [(kód, y, [hodnoty (x1, v, text)])] nebo []."""
    L = radky(ws, tol)
    first = []
    for l in L:
        w = next((w for w in l['w'] if NUMTOK.match(w[3].strip())), None)
        if w and KOD.match(w[3]) and int(w[3]) <= 250: first.append((w, l))
    best = []
    for w, _ in first:
        col = [(v, l) for v, l in first if abs(v[2] - w[2]) <= dy * 1.5]
        if len(col) > len(best): best = col
    if len(best) < 5: return []
    vals = [int(v[3]) for v, _ in best]
    if sum(1 for a, b in zip(vals, vals[1:]) if b > a) < 0.8 * (len(vals) - 1): return []
    out = []
    for v, l in best:
        rest = dict(l, w=[x for x in l['w'] if x[0] > v[2] + 1])
        out.append((int(v[3]), l['y'], cisla(rest, gap)))
    return out


def _cur_pri(pv, av):
    """Pozice běžného a minulého období (indexy v pv) podle počtu sloupců; pasiva musí sedět s aktivy."""
    p = [n[1] for n in pv]; a = [n[1] for n in av]
    # katalog 143: běžné | minulé | předminulé
    if len(p) >= 3 and len(a) >= 3 and p[-3:] == a[-3:] and abs(p[-3]) >= 10: return len(p) - 3, len(p) - 2
    if len(p) >= 3 and abs(p[-3]) >= 100: return None  # třetí částka, která s aktivy nesedí: běžné nelze určit
    if len(p) >= 2 and len(a) >= 2 and p[-2] == a[-2] and p[-1] == a[-1]: return len(p) - 2, len(p) - 1
    if len(p) == 1 and len(a) in (1, 3) and p[0] == a[-1] and _bkn_ok(a): return 0, None
    return None


def read_roz_rowno(stranky):
    """stranky: [(slova, (tol, gap, dy))] v pořadí. Vrací dict jako read_roz (metoda 'čísla řádků') nebo None."""
    R = []
    for ws, (tol, gap, dy) in stranky:
        R += kody_strany(ws, tol, gap, dy)
    if not R: return None
    ia = next((i for i, r in enumerate(R) if r[0] == 1 and r[2]), None)
    if ia is None: return None
    av = R[ia][2]
    for pk, (cz_k, zav_k) in ROZ_SCHEMATA.items():
        for ip in range(ia + 1, len(R) - 1):
            if R[ip][0] != pk or R[ip + 1][0] != pk + 1: continue
            pos = _cur_pri(R[ip][2], av)
            if not pos: continue
            ic, ipr = pos; pv = R[ip][2]
            if abs(pv[ic][1]) < 2: continue
            rows_after = R[ip + 1:]

            def hod(kody, idx):
                for kod, _, ns in rows_after:
                    if kod in kody and len(ns) == len(pv): return ns[idx][1]
                return None
            res = {}
            for nm, idx in (('cur', ic), ('pri', ipr)):
                if idx is None: continue
                v = dict(AKT=pv[idx][1], PAS=pv[idx][1])
                vk = R[ip + 1][2]
                if len(vk) == len(pv): v['VK'] = vk[idx][1]
                cz = hod(cz_k, idx)
                if cz is not None and 'VK' in v and abs(v['VK'] + cz - v['PAS']) <= max(5, 0.05 * abs(v['PAS'])):
                    v['CIZ'] = cz
                    zv = hod(zav_k, idx)
                    if zv is not None and abs(zv) <= abs(cz) + 2: v['ZAV'] = zv
                else:
                    # VK bez potvrzení součtem se nevydá: falešný řádek „PAS“ (mezisoučet aktiv = aktiva celkem) by dal
                    # za VK hodnotu dalšího řádku aktiv
                    v.pop('VK', None)
                res[nm] = v
            c = res['cur']
            if _letopocty(c['PAS'], res.get('pri') and res['pri']['PAS']) and not ('CIZ' in c and abs(c['VK'] + c['CIZ'] - c['PAS']) <= 2): continue  # katalog 144
            tri = ic == len(pv) - 3
            # katalog 143: tři sloupce jen s potvrzením VK + CZ aspoň v jednom období – účetní deník příklad má na řádcích
            # 1, 6, 7 „701 | 0 | 0“ (číslo účtu) a vyšel by jako rozvaha s aktivy 701
            if tri and 'CIZ' not in c and not ('CIZ' in (res.get('pri') or {}) and abs(res['pri']['PAS']) >= 10): continue
            # malá aktiva jen s potvrzením VK + CZ (jako u popisků)
            if abs(c['AKT']) < 10 and 'CIZ' not in c: continue
            return dict(stav='ok', cur=c, pri=res.get('pri'), metoda='čísla řádků', schema=pk, tri_obdobi=tri)
    return dict(stav='nesedí aktiva = pasiva', metoda='čísla řádků')
