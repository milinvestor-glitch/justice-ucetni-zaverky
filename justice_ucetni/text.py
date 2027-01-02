"""Normalizace textu, řádky ze souřadnic slov, čísla na řádku, skóre kvality textové vrstvy."""
import re, unicodedata

# katalog 148: PDF s posunutou znakovou sadou písma (příklad: „ObǔžnÁ aktiva“, „Ǝasové“, „ǲádku“, „OznaǏení“); čeština tyto znaky nemá
_PISMO = str.maketrans({'ǔ': 'e', 'ǐ': 'c', 'ǝ': 'c', 'ǳ': 'r', 'ǿ': 'u'})
ND = lambda s: ''.join(c for c in unicodedata.normalize('NFKD', s.lower().translate(_PISMO)) if not unicodedata.combining(c))
LET = lambda s: re.sub(r'\s+', ' ', re.sub(r'[^a-z]+', ' ', ND(s))).strip()
NUMTOK = re.compile(r'^\(?[-–−+]?\d[\d.,]*\)?$')

OCR_ZAMENA = re.compile(r'[\dlIt|oO]{2,7}')
_ZAMENA = str.maketrans('lIt|oO', '111100')

# Parametry podle zdroje slov: (tolerance y pro řádek, max mezera ve skupině tisíců, výška řádku)
PARAM_TEXT = (3.0, 7.5, 7.0)
PARAM_OCR = (17, 22, 26)


def narovnej(ws, max_sklon=0.08):
    """Deskew v prostoru slov (chyba 24): sken natočený o 1–4° rozbije seskupení do řádků (posun y přes šířku strany
    > tolerance). Sklon = medián dy/dx mezi sousedními slovy na stejném řádku; y' = y − x·sklon.
    Vrací (slova, sklon). Sklon pod 0,003 (~0,2°) se ignoruje."""
    if len(ws) < 20: return ws, 0.0
    srt = sorted(ws, key=lambda w: w[0])
    h = sorted(abs(w[2] - w[0]) / max(1, len(w[3])) for w in ws)[len(ws) // 2] * 2.2  # ~výška znaku
    sl = []
    for w in srt:
        best = None
        for v in srt:
            dx = v[0] - w[2]
            if dx <= 0: continue
            if dx > 12 * h: break
            dy = v[1] - w[1]
            if abs(dy) <= max(h, dx * max_sklon) and (best is None or dx < best[0]): best = (dx, dy, v[0] - w[0])
        if best and best[2] > 0: sl.append(best[1] / best[2])
    if len(sl) < 10: return ws, 0.0
    s = sorted(sl)[len(sl) // 2]
    if abs(s) < 0.003: return ws, 0.0
    return [(w[0], w[1] - w[0] * s, w[2], w[3]) for w in ws], s


def radky(ws, tol):
    """Seskupí slova do řádků podle y. Každý řádek: dict(y, w=[slova], t=písmena bez diakritiky)."""
    L = []
    for w in sorted(ws, key=lambda w: w[1]):
        if L and abs(L[-1]['y'] - w[1]) <= tol:
            L[-1]['w'].append(w)
        else:
            L.append(dict(y=w[1], w=[w]))
    for l in L:
        l['w'].sort(key=lambda w: w[0])
        l['t'] = LET(' '.join(w[3] for w in l['w'] if not NUMTOK.match(w[3].strip())))
    return L


def linka_jako_1(a, b): return bool(re.fullmatch(r'\(?-?[1-9]\d{0,2}(?: \d{3})*', a) and re.fullmatch(r'\d{3}1', b))


def cisla(l, gap):
    """Čísla na řádku jako (x1, hodnota, text).

    - slučuje oddělovač tisíců mezerou („8 664 074“ ve třech tokenech),
    - samostatné mínus / závorky = záporné,
    - desetinnou část „,00“ / „.12“ zaokrouhlí půl nahoru (katalog 113: 1104,56 → 1105, dřív ořez na 1104; jednotky
      řeší jednotky.py),
    - čísla řádků s úvodní nulou (01, 001) vynechá (chyba 5), i se zbytkem linky tabulky přečteným jako závorka: „(002“ není −2
      (katalog 162, příklad),
    - interpunkci přilepenou za číslem o ≥ 3 číslicích („5150,“ „3866.“ = linka tabulky z OCR) zahodí; dřív se buňka četla jako prázdná.
    """
    out = []; cur = None; minus = None
    ws = [w[3].strip() for w in l['w']]
    # katalog 119: číslo v hranatých závorkách z OBOU stran („[1 234]“, „[56]“) = OCR kulatých závorek
    # = záporné; jednostranná hranatá závorka je dál linka tabulky (v OCR cache 1 300× „0]“, „[0“ apod.)
    for i, t in enumerate(ws):
        if re.fullmatch(r'\[\d[\d.,]*\]?', t) and not re.fullmatch(r'\[0\d{1,2}\]', t):
            for j in range(i, min(i + 4, len(ws))):
                if j > i and not re.fullmatch(r'\d[\d.,]*\]?', ws[j]): break
                if ws[j].endswith(']'):
                    ws[i] = '(' + ws[i][1:]; ws[j] = ws[j][:-1] + ')'; break
    # katalog 253: linka tabulky, která leží uvnitř rámečku čísla („67 597|“, okraj o 27 bodů vedle sloupce) → číslo končí před linkou
    W = [(w[0], w[1], n[0], w[3]) if n is not None and n[3].strip() in ('|', '||') and w[0] < n[0] < w[2] <= n[2] and n[0] >= w[2] - gap and re.fullmatch(r'\(?-?\d[\d.,]*\)?', w[3].strip()) else w
         for w, n in zip(l['w'], [*l['w'][1:], None])]
    for w, t0 in zip(W, ws):
        frac = 0; des = False
        t = t0.replace('−', '-').replace('–', '-').lstrip('+')
        # katalog 119: svislá čára MEZI číslicemi („12|345“, IČO v rámečcích „0|5|7|9“) = hranice buněk, ne číslice 1 →
        # token se nečte jako číslo (dřív „12|345“ → 121345)
        if re.search(r'\d\|+\d', t):
            if cur: out.append(cur); cur = None
            minus = None; continue
        if len(t) > 1: t = t.strip('|[]!')  # OCR přilepí linku tabulky („950|“, „[001]“, příklad)
        if OCR_ZAMENA.fullmatch(t) and re.search(r'\d', t):  # OCR: „l4“, „t4“, „1O3“ → 14, 14, 103 (identita pak rozhoduje)
            t = t.translate(_ZAMENA)
        if re.fullmatch(r'[(-]?[1-9]\d{0,2}:\d{3}\)?', t): t = t.replace(':', '.')  # katalog 252: OCR čte mezeru tisíců jako dvojtečku („35:117“)
        if t == '-':
            # katalog 253: „-|“ = čárka před linkou patří do buňky vlevo, ne k číslu za linkou (39 054 čtené jako −39 054)
            if re.fullmatch(r'[-–−]\|', t0):
                if cur: out.append(cur); cur = None
                minus = None; continue
            if cur: out.append(cur); cur = None
            minus = w[2] + (6 * gap if '|' in t0 else 0); continue  # katalog 207: „|- 41“ = linka a mínus u levého okraje buňky
        if re.search(r'\d[.,]\d{1,2}\)?$', t) and not re.fullmatch(r'\d{1,3}\.\d{3}', t):
            des = bool(re.search(r'[.,]\d\d\)?$', t))
            frac = int(re.search(r'[.,](\d{1,2})\)?$', t).group(1).ljust(2, '0'))
            t = re.sub(r'(?<=\d)[.,]\d{1,2}(?=\)?$)', '', t)
        t = re.sub(r'(?<=\d{3})[.,](?=\)?$)', '', t)
        core = t.strip('()-')
        if not NUMTOK.match(t) or ('.' in core and not re.fullmatch(r'\d{1,3}(\.\d{3})+', core)) or ',' in core:
            if cur: out.append(cur); cur = None
            minus = None; continue
        # katalog 203 (příklad: „5 206|“ → „5 2061“ → 2 061): za číslem v mezeře tisíců čtyři číslice s jedničkou na konci = linka tabulky
        # přečtená jako 1; číslo není jisté → buňka nečitelná (cteni._uriznute ji hlásí)
        if cur and w[0] - cur[1] <= gap and linka_jako_1(cur[2], t): cur = None; minus = None; continue
        if cur and w[0] - cur[1] <= gap and re.fullmatch(r'\d{3}\)?', t.replace('.', '')) and re.fullmatch(r'\(?-?\d{1,3}(?:[ ]\d{3})*', cur[2]):
            cur = [cur[0], w[2], cur[2] + ' ' + t, frac, des]
        # katalog 238: „4718 158.00“ = 4 718 158,00; OCR slilo miliony s tisíci, haléře má jen poslední část
        elif cur and des and not cur[4] and w[0] - cur[1] <= gap and re.fullmatch(r'\d{3}\)?', t) and re.fullmatch(r'\(?-?[1-9]\d{3,5}', cur[2]):
            cur = [cur[0], w[2], cur[2] + ' ' + t, frac, des]
        else:
            if cur: out.append(cur)
            if minus is not None and w[0] - minus <= gap * 2 and not t.startswith('-'): t = '-' + t
            cur = [w[0], w[2], t, frac, des]
        minus = None
    if cur: out.append(cur)
    res = []
    for x0, x1, t, frac, _ in out:
        if re.fullmatch(r'\(?0\d{1,2}\)?', t): continue
        neg = t.startswith('(') or t.startswith('-')
        d = re.sub(r'[^\d]', '', t)
        if d and len(d) <= 12:
            v = int(d) + (1 if frac >= 50 else 0)
            res.append((x1, -v if neg else v, t))
    return res


# ---------- skóre kvality textové vrstvy (chyba 4) ----------
_SLOVNIK = set('''aktiva pasiva celkem rozvaha vykaz zisku ztraty trzby prodej vyrobku sluzeb zbozi vykonova spotreba
materialu energie osobni naklady mzdove socialni zabezpeceni upravy hodnot provozni oblasti ostatni vynosy vysledek
hospodareni financni dan prijmu obdobi ucetni beznem minulem vlastni kapital cizi zdroje zavazky rezervy pohledavky
dlouhodoby kratkodoby majetek obezna stala casove rozliseni zakladni fondy zasoby penezni prostredky netto brutto
korekce oznaceni polozka radku cislo spolecnost sidlo ico mikro mala stredni velka rozvahovy den tisicich'''.split())
_DIAKR = re.compile(r'[áčďéěíňóřšťúůýž]', re.I)


def skore_kvality(ws):
    """Odhad spolehlivosti textové vrstvy strany 0–1 a důvody.

    Signály: (a) slova ze slovníku výkazů, (b) podíl slov s diakritikou (OCR podavatele ji často ztrácí),
    (c) tokeny míchající číslice a písmena („í55“, „1O3“), (d) čistě písmenné tokeny tam, kde mají být čísla („zzzs“
    na konci řádku s čísly), (e) smetí znaky | ! ~ ^.
    Strana bez slov → 0 (nutné OCR).
    """
    toks = [w[3] for w in ws]
    if len(toks) < 15:
        return 0.0, ['bez textu']
    alfa = [t for t in toks if re.search(r'[^\W\d_]{3,}', t)]
    nalfa = max(1, len(alfa))
    slov = sum(1 for t in alfa if LET(t) in _SLOVNIK) / nalfa
    diakr = sum(1 for t in alfa if _DIAKR.search(t)) / nalfa
    mix = sum(1 for t in toks if re.search(r'\d', t) and re.search(r'[^\W\d_]', t)
              and not re.fullmatch(r'(?:[A-Za-z]{1,3}\.)*[A-Za-z]{0,3}\.?\d{1,3}\.?|\d{1,2}\.\d{1,2}\.\d{2,4}|č\.\d*|\d+[a-z]?\)?', t))
    smeti = sum(1 for t in toks if re.search(r'[|!~^]', t))
    pmix = (mix + smeti) / len(toks)
    duvody = []
    s = 1.0
    if slov < 0.08: s -= 0.35; duvody.append(f'málo slov výkazu ({slov:.0%})')
    if diakr < 0.05 and len(alfa) > 30: s -= 0.25; duvody.append('chybí diakritika')
    if pmix > 0.03: s -= min(0.5, pmix * 6); duvody.append(f'zkomolené tokeny {pmix:.1%}')
    # katalog 244 (příklad): textová vrstva ze skeneru má popisky výsledovky, ale ani čísla řádků, ani částky → číst z obrázku
    pul = 0.5 * max(w[2] for w in ws); hlava = 0.25 * max(w[1] for w in ws)
    if sum(1 for w in ws if w[0] > pul and w[1] > hlava and re.fullmatch(r'[-+(]?\d[\d.,]*\)?', w[3])) < 3:
        t = ND(' '.join(toks)); r = sum(bool(re.search(x, t)) for x in _RADKY_VZZ)
        if r >= 6: s -= 0.5; duvody.append('řádky výsledovky bez čísel')
    return round(max(0.0, s), 2), duvody


_RADKY_VZZ = [r'z prodeje vyrobku', r'za prodej zbozi', r'prodane zbozi', r'zasob vlastni cinnosti', r'na soc\W', r'hodnot v provozni', r'jine provozni', r'prodan\w+ materialu?', r'a poplatky', r'materialu a energie', r'mzdove naklady']
PRAH_KVALITY = 0.6  # pod prahem se textové vrstvě nevěří → OCR/vision
