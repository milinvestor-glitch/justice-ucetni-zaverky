"""Zpracování firmy: podání → kandidáti (XML, PDF běžné, PDF minulé) → jednotky → výběr → kontroly → dlouhý výstup + úplnost.

Zásady:
- Čte jen vstupy (PDF, XML, OCR cache), nikdy vlastní výstupy (chyba 18) → opakovaný běh = stejný výsledek.
- Nikdy „chybí“ ani vymyšlená nula: rok s dokumentem bez přečteného výkazu má stav „nepřečteno – důvod“.
- Každá hodnota nese soubor, stranu, metodu, zdroj, jistotu a provedené kontroly.
- Konsolidovaná závěrka je jiná entita (skupina) → vlastní sloupec entita, nemíchá se s jednotlivou.
"""
import os, re, tempfile, zipfile, datetime as _dt
from collections import defaultdict
from . import xml_fs, dokument, obdobi, rozpad
from .text import ND
from .identita import platne_ico
from .sablony import VZZ_RADKY, VZZ_POPIS, ROZ_A, ROZ_P, ROZ_POPIS, STROM_ROZ, STROM_VZZ, VZZ_U_RADKY
from .validace import identity_xml, validuj_vzz, validuj_roz, navaznost, strom
from .rozpad import OBRAT
from .dokument import _ztracena_cislice
from .cteni import skoro_nuly
from .strom_xml import STROM as STROM_XML, ZAPORNE_POVOLENO_UA, ZAPORNE_PRAH
from .sablony import TOLERANCE
from .osnova import POPIS as OSNOVA_POPIS
from .jednotky import FAKTOR, pomer_k_referenci, skok

PODPOROVANE_VZZ = {'podnikatel_2016'}
VZZ_INV = {v: k for k, v in VZZ_RADKY.items()}
UA_INV = {v: k for k, v in ROZ_A.items()}
UD_INV = {v: k for k, v in ROZ_P.items()}
UE_INV = {v: k for k, v in VZZ_U_RADKY.items()}
KLICE_VZZ = ['I', 'II', 'A', 'B', 'C', 'D', 'E', 'E1', 'III', 'F', 'P']
ZAVER_VZZ = {'FIN', 'PRED', 'DAN', 'PO', 'ROZD', 'VH'}
KLICE_ROZ = ['AKT', 'PAS', 'VK', 'CIZ', 'ZAV']
_JIST = ['', 'nizka', 'stredni', 'vysoka'].index
PORADI = {'XML-bezne': 0, 'PDF-bezne': 1, 'XML-minule': 2, 'PDF-minule': 3}


def _rel(p, koren):
    try: return os.path.relpath(p, koren).replace('\\', '/')
    except ValueError: return p.replace('\\', '/')


JEDNOTKY_UZ_RAD = {'T': 'tis', '': 'tis', 'K': 'kc', 'J': 'kc', 'M': 'mil'}  # '' = verze 06.02 bez atributu: tis. (ověřeno 570/570)
_TAG_PREF = {'UA': 'A', 'UD': 'P', 'UB': 'VZZ', 'UE': 'VZZU'}  # VZZU = VZZ v účelovém členění (VetaUE)


def _datum(s):
    m = re.match(r'\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})', s or '')
    try: return _dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except ValueError: return None


def _kopie_bezneho(x):
    """Minulý sloupec XML = kopie běžného (katalog 114): VZZ nebo rozvaha PŘESNĚ shodná ve všech nenulových řádcích, aspoň 3 nenulové řádky.
    Platí pro celý soubor (příklad: VZZ přesná kopie, rozvaha o 1 jinak). Tolerance ±2 u rozvahy zamítla malým firmám skutečné minulé
    období (katalog 177, příklad: aktiva 5 a 4, vlastní kapitál −67 a −68)."""
    def shoda(tagy):
        nz = {(t, n): v for t in tagy for n, v in x[t]['pri'].items() if v}
        return len(nz) >= 3 and all((x[t]['cur'].get(n) or 0) == v for (t, n), v in nz.items())
    return shoda(('UB', 'UE')) or shoda(('UA', 'UD'))


CASOVE = 'VK + cizí zdroje + časové rozlišení = pasiva přesně'


def _nevyplneny(c, K):
    """Katalog 178 (příklad: běžné období samé nuly, minulý sloupec aktiva 5, závazky 72; výkaz t+1 uvádí za rok 5 a 72): všechna čísla
    běžného období jsou 0 a minulý sloupec téhož výkazu čísla má → výkaz je nejspíš nevyplněný, nula není přečtené číslo."""
    if not c['druh'].endswith('bezne') or not c['hodnoty'] or any(v for v, _ in c['hodnoty'].values()) or any(x[0] for x in (c.get('podrobne') or {}).values()): return False
    return any(d['druh'].endswith('minule') and (d['soubor'], d['vykaz'], d['entita'], d['rok']) == (c['soubor'], c['vykaz'], c['entita'], c['rok'] - 1)
               and any(v for v, _ in d['hodnoty'].values()) for d in K)


def _kopie_proti_vlastnimu(best, d):
    """Katalog 180 (příklad: tržby 1 134, výkaz t+1 má v obou sloupcích 392): kopie běžného sloupce t+1 vlastní výkaz neopravuje, ale když
    se od něj liší, výstup to přizná a číslo z t+1 zůstává jako varianta. Jistota vlastního čísla se nemění (katalog 46: kopie
    nic nedokládá ani nevyvrací, jako by t+1 minulý sloupec nemělo). Vrací odlišné řádky."""
    O, N = _radky_vykazu(best), _radky_vykazu(d)
    return [(r, O[r][1], N[r][1]) for r in sorted((r for r in O if r in N and O[r][1] != N[r][1]), key=_rad)]


def _kopie_vzz_castecna(x):
    for tag, klic in (('UB', (1, 3, 55)), ('UE', (1, 2, 33))):
        pri, cur = x[tag]['pri'], x[tag]['cur']
        nz = {n: v for n, v in pri.items() if v}
        if len(nz) < 3: continue
        shod = sum(1 for n, v in nz.items() if cur.get(n) == v)
        if shod >= 0.8 * len(nz) and all(n in pri and pri[n] == cur.get(n) for n in klic): return True
    return False


def _minule_platne(konec_min, od, duv, rok):
    """Sloupec minulého období = skutečné účetní období končící v roce `rok` (katalog 109): konec = poslední den měsíce
    (zahajovací rozvaha k založení končí uprostřed měsíce: příklad 28. 9. 2022, příklad 9. 12. 2024) a běžné období
    nejvýš 12 měsíců (prodloužené první období 10. 12. 2024 – 31. 12. 2025 má v minulém sloupci zahajovací rozvahu)."""
    if konec_min.year != rok or (konec_min + _dt.timedelta(days=1)).day != 1: return False
    return not (duv and od and (duv - od).days > 366)


def _den(x):
    try: return _dt.date(*x)
    except (TypeError, ValueError): return None


def _za_mezilehlou(K, docs):
    """Katalog 189 (příklad: výsledovka ke dni 11. 11. 2022 a před ní závěrka k 28. 2. 2022): mezi koncem roku t a dnem výkazu t+1 leží
    jiná závěrka téže firmy → minulý sloupec PDF je období do ní, ne rok t. Nepoužije se; minulý sloupec mezilehlé závěrky ano. Neplatí, když
    začátek období uvádí XML podání (`konec`, katalog 109) nebo tentýž sloupec potvrzuje vlastní výkaz roku t nebo mezilehlá závěrka
    (mezitímní závěrka období nedělí). Vrací vyřazené [(kandidát, den mezilehlé závěrky)]."""
    dny = {(d['soubor'], d['ke_dni']) for d in docs if d.get('ke_dni') and (d.get('obdobi') or (0, None))[1]} \
        | {(c['soubor'], c['konec']) for c in K if c['druh'].endswith('bezne') and c.get('konec')}
    ke = {d['soubor']: d['ke_dni'] for d in docs if d.get('ke_dni')}; out = []
    H = lambda c: {k: v for k, (v, _) in c['hodnoty'].items()}
    for c in K:
        e = ke.get(c['soubor'])
        if c['druh'] != 'PDF-minule' or c.get('konec') or not e or e.year != c['rok'] + 1: continue
        mezi = {(f, d) for f, d in dny if f != c['soubor'] and d.year == e.year and d < e}
        if not mezi: continue
        svedci = [x for x in K if x['soubor'] != c['soubor'] and (x['rok'], x['vykaz'], x['entita']) == (c['rok'], c['vykaz'], c['entita'])
                  and (x['druh'].endswith('bezne') or x['soubor'] in {f for f, _ in mezi})]
        if any(navaznost(H(x), H(c), KLICE_VZZ if c['vykaz'] == 'VZZ' else KLICE_ROZ) == 'shoda' for x in svedci): continue
        out.append((c, max(d for _, d in mezi)))
    return out


def _stary_sloupec(d, predchozi, klice):
    """Katalog 129: sloupec minulého období výkazu t+1 nese čísla roku t−1, ne t (příklad: XML k 31. 3. 2022 má v minulém
    období aktiva 3 740 = stav k 31. 3. 2020; vlastní závěrka k 31. 3. 2021 má 6 186) → není to oprava roku t.
    Aspoň 3 nenulové klíčové řádky a všechny společné shodné s rokem t−1 z jiného souboru (±2)."""
    a = {k: v for k, (v, _) in d['hodnoty'].items() if k in klice}
    for p in predchozi:
        if p['soubor'] == d['soubor']: continue
        b = {k: v for k, (v, _) in p['hodnoty'].items() if k in a}
        if sum(1 for k in b if b[k] and a[k]) >= 3 and all(abs(a[k] - v) <= TOLERANCE for k, v in b.items()): return True
    return False


def _oprava_proti_vysledovce(best, d, vzz):
    """Katalog 130: minulý sloupec rozvahy t+1 odporuje výsledovce → není to oprava roku t (příklad: VH ve sloupci −743,
    výsledovka 630, vlastní rozvaha 628; výsledovka t+1 rok 2019 nezměnila). Všechny podmínky najednou:
    VH vlastní rozvahy = VH vlastní výsledovky (±5); výsledovka t+1 opakuje provozní řádky roku t beze změny a její VH (když ho má)
    sloupec rozvahy nepotvrzuje (katalog 149: výsledovka 2020 uvádí za 2019 VH 501, rozvaha 2020 −743 → odporuje i jí);
    rozdíl VH > |provozní VH|, takže ho nevysvětlí doměrek daně (příklad: 8 278 → 6 650 je oprava o daň a platí)."""
    h = lambda c, k: c['hodnoty'].get(k, (None,))[0]
    a, b = h(best, 'VH_BEZ'), h(d, 'VH_BEZ')
    vl = next((c for c in vzz if c['druh'].endswith('bezne') and h(c, 'VH') is not None), None)
    if None in (a, b) or not vl or abs(a - h(vl, 'VH')) > 5: return False
    for n in vzz:
        if not n['druh'].endswith('minule') or n.get('kopie'): continue
        if h(n, 'VH') is not None and abs(h(n, 'VH') - b) <= 5: continue  # výsledovka t+1 sloupec potvrzuje = skutečná oprava
        if navaznost({k: v for k, (v, _) in vl['hodnoty'].items()}, {k: v for k, (v, _) in n['hodnoty'].items()}, KLICE_VZZ) == 'shoda' \
                and h(vl, 'P') is not None and abs(b - a) > max(abs(h(vl, 'P')), 50): return True
    return False


def _datum_ord(s):
    """Datum podání „D.M.YYYY“ → YYYYMMDD (0 = neznámé). Novější verze listiny za týž rok vyhrává (N4)."""
    m = re.match(r'\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})', s or '')
    return int(m.group(3)) * 10000 + int(m.group(2)) * 100 + int(m.group(1)) if m else 0


def kontroly_xml(x, obd):
    """Kontroly XML výkazu nad hodnotami ve zdrojových jednotkách.
    Vrací (nizke {(tag, řádek)}, popisy [..]). Strom: rovnice s nenulovými složkami, která nesedí (±2) → nízká jistota
    součtu i složek; VH P.22 ≠ VZZ 55 → obě čísla; záporné netto aktivum (kromě A.19) → to číslo."""
    nizke, pop = set(), []
    for tag, pravidla in STROM_XML.items():
        d = x[tag][obd]
        for tot, parts in pravidla:
            pk = [p for p in parts if p in d]
            if tot not in d or not pk or all(d[p] == 0 for p in pk): continue  # nevyplněné podřádky = nelze ověřit
            s = sum(k * d.get(p, 0) for p, k in parts.items())
            alt = s + 2 * d.get(8, 0) if tag == 'UB' and 8 in parts else s
            if min(abs(d[tot] - s), abs(d[tot] - alt)) > TOLERANCE:
                nizke |= {(tag, tot)} | {(tag, p) for p in pk}
                pop.append(f'XML STROM NESEDÍ: {_TAG_PREF[tag]}.{tot} = {d[tot]}, součet složek {s}')
    for tag, r in (('UB', 55), ('UE', 33)):  # VH za období: druhové ř. 55, účelové ř. 33
        a, b = x['UD'][obd].get(22), x[tag][obd].get(r)
        if a is not None and b is not None and abs(a - b) > TOLERANCE:
            nizke |= {('UD', 22), (tag, r)}
            if tag == 'UE':  # vnitřní identity účelové VZZ sedí → chyba může být v kterékoli položce řetězce (příklad)
                nizke |= {('UE', n) for n in x['UE'][obd]}
            pop.append(f'XML NESEDÍ: VH v rozvaze P.22 = {a} ≠ VH za období {_TAG_PREF[tag]}.{r} = {b}')
    for r, v in x['UA'][obd].items():
        if v < ZAPORNE_PRAH and r not in ZAPORNE_POVOLENO_UA:
            nizke.add(('UA', r))
            pop.append(f'XML ZÁPORNÉ AKTIVUM: A.{r} = {v}')
    return nizke, pop


def _vykaz_xml_v_kc(x):
    """Katalog 247 (XML 2025: uz_rad „T“, rozvaha v tisících, celá výsledovka v Kč – VH 250 259 proti P.22 = 250): 'VZZ' / 'ROZ' = výkaz, jehož
    čísla jsou tisíckrát větší než druhý výkaz téhož souboru, nebo ''. Rozhoduje jen VH: v žádném období nesmí souhlasit přímo a aspoň v jednom
    musí po vydělení tisícem vyjít přesně (menší číslo aspoň 10, jinak je shoda náhodná)."""
    hlasy = set()
    for obd in ('cur', 'pri'):
        a, b = x['UD'][obd].get(22), x['UB'][obd].get(55, x['UE'][obd].get(33))
        if not a or not b: continue
        if abs(a - b) <= TOLERANCE: return ''
        for v, m, d in (('VZZ', a, b), ('ROZ', b, a)):
            if abs(m) >= 10 and abs(d - 1000 * m) <= 1000: hlasy.add(v)
    return hlasy.pop() if len(hlasy) == 1 else ''


def _kandidati_xml(ico, pod, cesta, koren, popisek=None):
    x = xml_fs.nacti(cesta)
    if not x or not x['rok']: return []
    jedn = JEDNOTKY_UZ_RAD.get(x.get('uz_rad', ''))
    if jedn is None: return []  # neznámá jednotka → stav s důvodem (zpracuj_firmu)
    out = []
    v_kc = _vykaz_xml_v_kc(x) if jedn == 'tis' else ''
    if v_kc:
        for tag in ('UB', 'UE') if v_kc == 'VZZ' else ('UA', 'UD'):
            for obd in ('cur', 'pri'): x[tag][obd] = {n: round(v / 1000) for n, v in x[tag][obd].items()}
    od, duv = _datum(x.get('obdobi_od')), _datum(x.get('d_uv'))
    # katalog 109 (ověření oboru, příčina A): sloupec minulého období = období končící den před začátkem běžného (zdobd_od).
    # Když nekončí v roce t−1 (příklad: zdobd_od 1. 9. 2025 → minulé = I–VIII/2025, ne rok 2024), minulé se nevydá.
    konec_min = od - _dt.timedelta(days=1) if od else None
    for obd, rok, druh in (('cur', x['rok'], 'bezne'), ('pri', x['rok'] - 1, 'minule')):
        if druh == 'minule' and konec_min and not _minule_platne(konec_min, od, duv, rok): continue
        ok, bad = identity_xml(x, obd)
        kontroly = ['XML: ' + ', '.join(ok)] if ok else []
        if bad: kontroly.append('XML NESEDÍ: ' + ', '.join(bad))
        nizke, pop = kontroly_xml(x, obd)
        kontroly += pop
        jist = 'nizka' if bad else ('vysoka' if ok else 'stredni')  # bez spočitatelné identity není „vysoká“
        if jedn != 'tis' and jist == 'vysoka': jist = 'stredni'  # jednotka K/M v korpusu nebyla, převod neověřen
        # VZZ: druhové členění (VetaUB), nebo účelové (VetaUE, katalog 101); obojí v jednom XML v korpusu není → přednost druhové
        vzz = [(n, v, 'UB') for n, v in x['UB'][obd].items()] or [(n, v, 'UE') for n, v in x['UE'][obd].items()]
        for vyk, rows in (('VZZ', vzz),
                          ('ROZ', [(n, v, 'UA') for n, v in x['UA'][obd].items()] + [(n, v, 'UD') for n, v in x['UD'][obd].items()])):
            if not rows: continue
            # katalog 110 (příčina B): prázdný / celý nulový sloupec minulého období se nikdy nevydá ani jím neopravuje
            # (první účetní období od poloviny roku: fantomový rok t−1 z nul; příklad přepsáno nulami)
            if druh == 'minule' and all(v == 0 for _, v, _ in rows): continue
            # katalog 114 (ověření oboru H): minulý sloupec = kopie běžného ve všech nenulových řádcích (příklad → 2024)
            kopie = druh == 'minule' and _kopie_bezneho(x)
            # rozhodnutí 2026-12-23 (příklad): VZZ minulého sloupce shodná s běžným v ≥ 80 % nenulových řádků a v I, A
            # a VH → jen nízká jistota + „možná kopie“, neopravuje vlastní výkaz; rozvaha se posuzuje dál samostatně
            if druh == 'minule' and vyk == 'VZZ' and not kopie and _kopie_vzz_castecna(x): kopie = True
            hod, jk = {}, {}
            for n, v, tag in rows:
                k = {'UB': VZZ_INV, 'UE': UE_INV, 'UA': UA_INV, 'UD': UD_INV}[tag].get(n, f'{tag}{n}')
                v = v if jedn == 'tis' else (round(v / 1000) if jedn == 'kc' else v * 1000)
                hod[k] = (v, f'{_TAG_PREF[tag]}.{n}')
                jk[k] = 'nizka' if (tag, n) in nizke else jist
            pozn = [] if jedn == 'tis' else [f'jednotky XML uz_rad="{x["uz_rad"]}" ({jedn}) → převedeno na tis. Kč']
            if vyk == v_kc:
                jk = {k: 'nizka' if j == 'nizka' else 'stredni' for k, j in jk.items()}
                pozn.append('jednotky XML: výkaz je v Kč, i když soubor uvádí tisíce (VH je přesně tisíckrát větší než ve druhém výkazu) → tis. Kč')
            if kopie:
                jk = {k: 'nizka' for k in jk}
                pozn.append('minulé = běžné (možná kopie běžného sloupce) – nepoužije se jako oprava vlastního výkazu roku')
            if vyk == 'VZZ' and rows[0][2] == 'UE': pozn.append('VZZ v účelovém členění (řádky VZZU.n; tržby U_I, provozní VH P)')
            out.append(dict(ico=ico, rok=rok, vykaz=vyk, druh='XML-' + druh, entita='jednotlivá', hodnoty=hod, datum=pod.get('datum', ''),
                            konec=duv if druh == 'bezne' else konec_min, kopie=kopie if druh == 'minule' else False,
                            zdroj='XML', soubor=popisek or _rel(cesta, koren), strana='', metoda='XML FS', jednotky='tis',
                            jistota=jk, kontroly=list(kontroly), poznamky=pozn))
    return out


def _roky_stran(tr, strana):
    """Rozvahové dny uvedené přímo na stranách výkazu (stejný filtr jako třídění: konec čtvrtletí nebo den 30/31)."""
    st = {int(x) for x in str(strana or '').split(',') if x.strip().isdigit()}
    return sorted({d[0] for s in tr.get('strany') or [] if s.get('strana') in st for d in s.get('data') or []
                   if d[1] in (12, 6, 3, 9) or d[2] in (30, 31)})


def _ico_kw(ico):
    """Kontrola firmy na straně výkazu (katalog 126) jen s platným IČO."""
    i = str(ico).zfill(8)
    return dict(ico=i) if platne_ico(i) else {}


def _kandidati_pdf(ico, pod, cesta, koren, ocr, popisek=None, r=None, s_xml=False):
    """s_xml: k podání patří XML s obdobím (určuje rok, katalog 109); r: úsek víceletého PDF (rok už určen, katalog 121)."""
    usek = r is not None
    r = r or dokument.cti(cesta, ocr, **_ico_kw(ico))
    tr = r['trideni']
    info = dict(soubor=popisek or _rel(cesta, koren), trideni=tr, vzz=r['vzz'], rozv=r['rozv'], rok=pod['rok'],
                popis=pod.get('popis', ''), duvody={}, rok_podani=pod['rok'])
    out = []
    if tr.get('stav_souboru') != 'ok': return out, info
    rok = pod['rok']; pozn_rok = []
    roky = tr.get('roky_vykazu') or []
    # katalog 223 (výroční zpráva 2024, graf „k 31. 12. 2016“ na jiné straně): den vytištěný přímo na stranách přečtených výkazů má přednost
    vl = {y for x in (r['vzz'], r['rozv']) if x and x.get('stav') == 'ok' for y in _roky_stran(tr, x.get('strana'))}
    if not usek and vl == {rok}: roky = [rok]
    # katalog 128: rok výkazu = rok konce účetního období (jako u XML), je-li uvedený ve výkazu nebo v popisu podání
    od, konec = (None, None) if usek else (tr.get('obdobi_vykazu') or (None, None))
    kp = None if usek else obdobi.z_popisu(pod.get('popis'))
    rozpor_obd = ''
    if konec and kp and konec != kp: rozpor_obd = f'ROZPOR OBDOBÍ: výkaz končí {konec:%d.%m.%Y}, popis podání {kp:%d.%m.%Y}'
    # katalog 194 (příklad): podání [2021], hlavička rozvahy k 31. 12. 2020, jiná strana výkazu 31. 12. 2021 (překlep) → rok není jistý
    if konec and not kp and konec.year == rok - 1 and rok in roky:
        rozpor_obd = f'ROZPOR OBDOBÍ: hlavička výkazu {konec:%d.%m.%Y}, podání a jiná strana výkazu uvádějí rok {rok}'
    kr = None if konec or kp or usek or s_xml else pod.get('konec_rejstrik')  # katalog 198
    konec = konec or kp or kr
    if konec and ((roky and konec.year not in roky) or not -2 <= konec.year - rok <= 1):  # jiná data na stranách / nevěrohodný rok
        rozpor_obd = rozpor_obd or f'ROZPOR OBDOBÍ: konec období {konec:%d.%m.%Y} neodpovídá datům na stranách výkazu / roku podání'
        od = konec = None
    info['obdobi'] = (od, konec)
    dny = set() if usek else {_den(x) for s in tr.get('strany') or [] if s['strana'] in {*(tr.get('strany_vzz') or []), *(tr.get('strany_rozv') or [])} for x in s.get('data') or []} - {None}
    info['ke_dni'] = konec or (min(dny) if len(dny) == 1 else None)  # katalog 189: i den uvnitř měsíce (likvidace k 11. 11. 2022)
    zac = tr.get('zacatek_obdobi') if konec and not s_xml and not usek else None  # XML téhož podání období určuje samo
    info['konec_overen'] = bool(usek or s_xml or konec or (roky and not tr.get('roky_z_ocr')))
    if konec and not s_xml and konec.year != rok:
        pozn_rok.append(f'účetní období končí {konec:%d.%m.%Y} → rok {konec.year} (podání vedené jako {rok})'
                        + ('; konec podle data listiny v rejstříku, shodně s ostatními závěrkami firmy' if kr else ''))
        rok = info['rok'] = konec.year
    # rok výkazu: podání vedené jako rok t, rozvahové dny jen t−1 / t−2 (běžné + minulé období)
    # → výkaz za max(roky); jediné datum → ten rok; jiné kombinace (např. 2019 + 2024 u podání 2023) → nevydat (rok nejasný)
    if roky and rok not in roky:
        if len(roky) == 1 or set(roky) <= {rok - 1, rok - 2}:
            pozn_rok.append(f'výkaz za rok {max(roky)} (podání vedené jako {rok})'); rok = max(roky)
        else:
            info['duvod'] = f'nepřečteno – rok výkazu nejasný (rozvahové dny {", ".join(map(str, roky))}, podání {rok})'
            return out, info
    # entita PŘED čtením výkazů (nález 7): konsolidace podle titulku na stranách výkazu kteréhokoli z výkazů
    entita = 'konsolidovaná' if (any(x and x.get('stav') == 'ok' and x.get('sablona') == 'konsolidace' for x in (r['vzz'], r['rozv']))
                                 or tr.get('sablona') == 'konsolidace') else 'jednotlivá'
    for vyk, res, klice in (('VZZ', r['vzz'], KLICE_VZZ), ('ROZ', r['rozv'], KLICE_ROZ)):
        if not res or res.get('stav') != 'ok': continue
        if vyk == 'VZZ' and res.get('sablona') not in PODPOROVANE_VZZ: continue  # → status „nepřečteno – šablona“
        if res.get('nulova'):  # katalog 163: nulový výkaz jen s výslovnou nulou v řádku 55 a bez jediného čísla ve finanční části
            if res.get('vh_dukaz') == 0: info['nulova_vzz'] = True
            else: info['duvody'][vyk] = 'nepřečteno – provozní část výsledovky nulová, ' + _proc_neni_nulova(res)
            continue
        # víc závěrek v jednom PDF (nález 6): vydat jen výkaz, jehož VLASTNÍ strana nese rozvahový den roku t
        if tr.get('vice_zaverek'):
            rs = _roky_stran(tr, res.get('strana'))
            if not rs or max(rs) != rok:
                info['duvody'][vyk] = (f'nepřečteno – PDF obsahuje víc závěrek a strana výkazu ({res.get("strana")}) '
                                       f'nenese rozvahový den roku {rok}'); continue
        f = FAKTOR.get(res.get('jednotky') or 'tis', 1)
        # věrohodnost jednotek (chyba 73): po převodu na tis. Kč nesmí aktiva / tržby přesáhnout 1e10 tis. (10 bilionů Kč,
        # víc než HDP ČR) – „v mil. Kč“ z textu strany u výkazu v tis. Kč (pojišťovna příklad: 23 bil. Kč)
        hl = max([abs(v) for v in (res.get('cur') or {}).values() if isinstance(v, int)] or [0])
        if f != 1 and hl / f > 1e10:
            info.setdefault('nevěrohodné jednotky', []).append(vyk)
            info['duvody'][vyk] = f"nepřečteno – nevěrohodné jednotky („{res.get('jednotky')}“ dává přes 10 bilionů Kč)"; continue
        nalezene = set(res.get('radky') or klice) | ({'PAS'} if vyk == 'ROZ' else set())
        vydano = False
        for druh, per, r_ in (('PDF-bezne', res.get('cur'), rok), ('PDF-minule', res.get('pri'), rok - 1)):
            if not per: continue
            if druh == 'PDF-minule' and all(v == 0 for v in per.values() if isinstance(v, (int, float))): continue  # katalog 110
            if druh == 'PDF-minule' and zac and not _minule_platne(zac - _dt.timedelta(days=1), zac, konec, r_):  # katalog 193, stejně jako u XML (109)
                info.setdefault('minule_mimo', []).append((dict(rok=r_, vykaz=vyk, entita=entita, soubor=info['soubor']), zac - _dt.timedelta(days=1)))
                continue
            hod, nejisty_radek = {}, {}
            for k in klice:
                if k in per and (vyk == 'ROZ' or k in nalezene):
                    v = per[k]
                    v = round(v / f) if f != 1 else v
                    radek = VZZ_RADKY.get(k) if vyk == 'VZZ' else (ROZ_A.get(k) or ROZ_P.get(k))
                    hod[k] = (v, f'{"VZZ" if vyk == "VZZ" else ("A" if k in ROZ_A else "P")}.{radek}')
            if vyk == 'VZZ':
                ok, popis = validuj_vzz({k: hod[k][0] for k in hod})
                if ok and res.get('zdroj') != 'text' and _maly_rozdil({k: hod[k][0] for k in hod}):  # katalog 265
                    ok, popis = False, 'součet malých čísel z OCR nevychází přesně'
                if not ok and res.get('zdroj') == 'text' and _jen_financni(per, (res.get('navic') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') or {}):
                    ok, popis = True, 'provozní část nulová, finanční VH → VH za období vychází přesně'  # katalog 259
                if not ok: continue
                # katalog 170 (příklad: aktivace 29 417 = osobní náklady): OCR nenašlo číslo řádku 9, jeho hodnota spadla do řádku 8.
                # Provozní VH to nepozná (B, C i D se odečítají) → hodnota B / C bez nalezeného následujícího řádku nemá jistý řádek
                if 'čísla řádků' in str(res.get('metoda')):
                    for k, dalsi in (('B', 'C'), ('C', 'D')):
                        if k in hod and hod[k][0] and dalsi not in nalezene: nejisty_radek[k] = (hod[k][1], f'OCR nenašlo číslo řádku {VZZ_RADKY[dalsi]}, číslo může patřit jemu', hod.pop(k)[0])
                kontroly = [popis]
                jist = {k: 'stredni' for k in hod}
            else:
                if res.get('jen_pasiva'):  # katalog 100: aktiva nečitelná, pasiva jen s přesnou identitou VK + CZ = PAS
                    okc = oks = all(k in per for k in ('PAS', 'VK', 'CIZ')) and per['VK'] + per['CIZ'] == per['PAS']
                    popis = 'jen pasiva: VK + cizí zdroje = pasiva přesně'
                else:
                    okc, oks, popis = validuj_roz({k: hod[k][0] for k in hod}, bool(res.get('zaokrouhleni')))
                    # katalog 182 (příklad: 23 + 593 + časové rozlišení 156 = 772): vysoké časové rozlišení není nesoulad, součet tří přečtených čísel vychází přesně
                    cas_ = ((res.get('navic') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') or {}).get('CAS_ROZL_P')
                    if okc and not oks and cas_ and cas_ > 0 and all(per.get(k) for k in ('VK', 'CIZ', 'PAS')) and per['VK'] + per['CIZ'] + cas_ == per['PAS'] \
                            and not (set((res.get('odvozene' if druh == 'PDF-bezne' else 'odvozene_pri') or {})) & {'VK', 'CIZ'}):
                        oks = True; popis = CASOVE
                if not okc: continue
                if not oks and _ztracene_tisice({k: x[0] for k, x in hod.items()}):  # katalog 250
                    info['duvody'].setdefault(vyk, 'nepřečteno – u aktiv i pasiv celkem chybí číslice tisíců (vlastní kapitál + závazky vycházejí o celé tisíce víc)'); continue
                kontroly = [popis]
                jist = {k: ('stredni' if k in ('AKT', 'PAS') or oks else 'nizka') for k in hod}
                if res.get('metoda') == 'čísla řádků': jist = {k: 'stredni' for k in hod}  # VK/CZ vydány jen se součtem
                # VK / cizí zdroje / závazky bez potvrzení součtem se NEVYDAJÍ (dřív s nízkou jistotou; měření s Tesseractem
                # 2026-12-22: VK 449 100 místo 449 – sloučené sousední číslo); totéž pro rozvahu z OCR bez jakéhokoli potvrzení
                if not oks and not res.get('shoda_metod'):
                    for k in ('VK', 'CIZ', 'ZAV'): hod.pop(k, None); jist.pop(k, None)
                # z OCR jen PŘESNĚ: VK + CZ (+ přečtené časové rozlišení pasiv) = pasiva ±2; 5% tolerance (časové rozlišení)
                # pustila OCR chybu číslice (příklad: CZ 167 místo 157, tessdata_fast) – chyba 74
                if _z_ocr(res) and 'VK' in hod and 'CIZ' in hod and not res.get('shoda_metod'):
                    nv_ = (res.get('navic') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') or {}
                    cas = nv_.get('CAS_ROZL_P', 0); cas = round(cas / f) if f != 1 else cas
                    if abs(hod['VK'][0] + hod['CIZ'][0] + cas - hod['PAS'][0]) > 2:
                        for k in ('VK', 'CIZ', 'ZAV'): hod.pop(k, None); jist.pop(k, None)
                # závazky jen když cizí zdroje = rezervy + závazky (±2); OCR vložená číslice (příklad: 15 327 místo 1 327)
                if 'ZAV' in hod:
                    rez = ((res.get('navic') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') or {}).get('REZ', 0)
                    rez = round(rez / f) if f != 1 else rez
                    if 'CIZ' not in hod or abs(hod['CIZ'][0] - rez - hod['ZAV'][0]) > 2:
                        hod.pop('ZAV'); jist.pop('ZAV', None)
                ocr_zdroj = _z_ocr(res)
                # aktiva = pasiva z OCR samo nestačí (příklad: shodná, ale chybná dvojice čísel) – platí i pro čtení
                # podle čísel řádků, které AKT/PAS ověřuje stejnou dvojicí sloupců
                if ocr_zdroj and not oks and not res.get('shoda_metod') and not res.get('bkn_ok'):
                    info['duvody'].setdefault(vyk, 'nepřečteno – rozvaha z OCR bez potvrzení (aktiva = pasiva samo nestačí)')
                    continue
                # katalog 267: dvojí čtení je totéž OCR; přečtený vlastní kapitál + cizí zdroje, které pasiva nedávají, usvědčí i shodnou dvojici
                if ocr_zdroj and not oks and not res.get('bkn_ok') and all(k in per for k in ('PAS', 'VK', 'CIZ')):
                    info['duvody'].setdefault(vyk, 'nepřečteno – z OCR aktiva = pasiva, ale vlastní kapitál + cizí zdroje nevycházejí'); continue
                if res.get('shoda_metod'):
                    kontroly.append('dvojí čtení: popisky = čísla řádků')
                    jist = {k: ('stredni' if j == 'nizka' else j) for k, j in jist.items()}
                if res.get('rozpor_metod'): kontroly.append('popisky × čísla řádků se liší (nevydáno): ' + ', '.join(res['rozpor_metod']))
                if res.get('jen_pasiva') and not ('VK' in hod and 'CIZ' in hod):  # identitu zrušila jiná kontrola
                    info['duvody'].setdefault(vyk, 'nepřečteno – aktiva nečitelná a pasiva bez potvrzení'); continue
            # plná šíře: další řádky jen když projdou stromem součtů (validace.strom), ověřené součty jsou kotva
            navic = (res.get('navic') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') or {}
            if navic:
                nv = {k: (round(v / f) if f != 1 else v) for k, v in navic.items()}
                vse = {k: x[0] for k, x in hod.items()}; vse.update({k: v for k, v in nv.items() if k not in vse})
                if vyk == 'VZZ':
                    jiste = set(hod)
                else:
                    jiste = {'AKT', 'PAS'} | ({k for k in ('VK', 'CIZ', 'ZAV') if k in hod} if oks else set())
                # katalog 294: řádek 50 je nečitelný a VH po zdanění ověřily řádky 51 + 52 (zaver_vzz.retez) → daň ve stromu není nula, jen se nevydá
                if vyk == 'VZZ': _dan_do_stromu(vse, (res.get('zaver_ok') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') or {})
                ok_k = strom(vse, set(nv) | set(hod), STROM_VZZ if vyk == 'VZZ' else STROM_ROZ, jiste)
                for k in sorted(set(nv) & ok_k):
                    radek = VZZ_RADKY.get(k) if vyk == 'VZZ' else (ROZ_A.get(k) or ROZ_P.get(k))
                    if radek is None or k in hod: continue
                    hod[k] = (nv[k], f'{"VZZ" if vyk == "VZZ" else ("A" if k in ROZ_A else "P")}.{radek}')
                    jist[k] = 'stredni'
                if vyk == 'ROZ':  # VK/CZ/závazky potvrzené stromem (např. PAS = VK + CZ + čas. rozlišení přesně)
                    for k in ('VK', 'CIZ', 'ZAV'):
                        if k in hod and k in ok_k and jist.get(k) == 'nizka': jist[k] = 'stredni'
            podr, nepr, neurc, prazdne = _podrobne_radky(vyk, res, 'cur' if druh == 'PDF-bezne' else 'pri', hod, f)
            for k, x in nejisty_radek.items():
                if k not in podr: nepr[k] = x
            pozn = list(pozn_rok)
            zo = (res.get('zaver_ocr') or {}).get('cur' if druh == 'PDF-bezne' else 'pri') if vyk == 'VZZ' else None
            if zo and 'VH' in hod: pozn.append(f'řádky 48–55 z jiného OCR ({zo})')
            if rozpor_obd: kontroly.append(rozpor_obd); jist = {k: 'nizka' for k in jist}
            if vyk == 'ROZ' and res.get('jen_pasiva'): pozn.append(f"aktiva nepřečtena – {res['jen_pasiva']}")
            if druh == 'PDF-bezne':  # V8: období sloupce doložené hlavičkou (jinak jen pořadím; vysoká jistota až shodou s t+1)
                kontroly.append('období: hlavička sloupce' if res.get('obdobi_hlavicka') else 'období: jen pořadí sloupců')
            if ('běžné' if druh == 'PDF-bezne' else 'minulé') in (res.get('oprava_znamenka') or ()) and 'VK' in hod:  # katalog 157
                pozn.append('VK: mínus v OCR chybí, doplněno – pasiva vycházejí přesně jen se záporným VK')
            if res.get('oprava_tisicovky'):
                pozn.append(f"OCR tisícovka dopočtena z identity ({res['oprava_tisicovky']})"); jist = {k: 'nizka' for k in jist}
            if res.get('kvalita_textu_nizka'):
                pozn.append('nekvalitní textová vrstva'); jist = {k: 'nizka' for k in jist}
            if res.get('zaokrouhleni') and druh == 'PDF-bezne': pozn.append('aktiva a pasiva se ve výkazu liší o 1 (zaokrouhlení firmy)')  # katalog 206
            if res.get('jednotky_zmena'): pozn.append(res['jednotky_zmena']); jist = {k: ('stredni' if j == 'vysoka' else j) for k, j in jist.items()}
            if res.get('pokracovani_neprecteno'): kontroly.append(f"POKRAČOVÁNÍ PASIV nepřečteno: konec pasiv na přečtených stranách není, strana {res['pokracovani_neprecteno']} nemá čitelný text")  # katalog 184
            if res.get('jednotky_halere') and f == 1: kontroly.append(ROZPOR_HALERE)  # katalog 179, rozhodne _rozhodni_halere
            if res.get('jednotky_rozpor'):  # katalog 145
                kontroly.append(f"ROZPOR JEDNOTEK v dokumentu: {res['jednotky_rozpor']}, VH výkazů to nerozhodl"); jist = {k: 'nizka' for k in jist}
            if f != 1: pozn.append(f"výkaz v {res['jednotky']} → tis. Kč ({res.get('jednotky_zdroj')})")
            if f != 1 and res.get('jednotky_zdroj') not in ('hlavička strany', 'hlavička druhého výkazu, VH souhlasí'):
                jist = {k: 'nizka' for k in jist}  # převod podle jiné strany výkazu, ne vlastní hlavičky (nález 3)
            if tr.get('vice_zaverek'): pozn.append('PDF obsahuje víc závěrek / let – ověř rok'); jist = {k: 'nizka' for k in jist}
            zdroj = {'text': 'PDF-text', 'ocr': 'PDF-OCR', 'text+ocr': 'PDF-text+OCR'}[res.get('zdroj', 'text')]
            # N3 + katalog 122b: odvozené hodnoty, za každé období zvlášť (152: minulé dřív neslo označení běžného)
            vzorce = {k: v for k, v in (res.get('odvozene' if druh == 'PDF-bezne' else 'odvozene_pri') or {}).items() if k in hod}
            if vyk == 'ROZ' and 'aktiva z brutto' in (res.get('metoda') or '') and druh == 'PDF-bezne' and 'AKT' in hod:
                vzorce['AKT'] = 'dopočteno: brutto − korekce řádku AKTIVA CELKEM (netto zkomolené; = pasiva)'
            out.append(dict(ico=ico, rok=r_, vykaz=vyk, druh=druh, entita=entita, hodnoty=hod, zdroj=zdroj, soubor=info['soubor'],
                            strana=str(res.get('strana') or ''), metoda=res.get('metoda', '') + (f" / OCR: {res['ocr']}" if res.get('ocr') else ''),
                            jednotky=res.get('jednotky') or 'tis',
                            jistota=jist, kontroly=kontroly, poznamky=pozn, _jednotky_puvodni=f, vzorce=vzorce,
                            podrobne=podr, neprectene=nepr, neurcene=neurc, prazdne=prazdne,
                            vh_kand=[round(v / f) if f != 1 else v for v in (res.get('vh_kand') or {}).get('cur' if druh == 'PDF-bezne' else 'pri', [])] if vyk == 'VZZ' else [],
                            vh_duvod=(res.get('vh_duvod') or {}).get('cur' if druh == 'PDF-bezne' else 'pri'),
                            konec=konec if druh == 'PDF-bezne' else (od - _dt.timedelta(days=1) if od and konec else None)))
            if druh == 'PDF-bezne' and not res.get('pri') and not res.get('obdobi_hlavicka'): out[-1]['jediny_sloupec'] = True
            if druh == 'PDF-minule':  # katalog 114 i pro PDF: minulý sloupec = běžný ve všech nenulových řádcích
                cur_ = res.get('cur') or {}
                nz = {k: v for k, v in per.items() if isinstance(v, int) and v}
                bezny = next((c for c in out if c['druh'] == 'PDF-bezne' and c['vykaz'] == vyk), None)  # stejné součty, jiné podřádky = není kopie
                podr_b = _radky_vykazu(bezny) if bezny else {}; jine_podr = any(r in podr_b and podr_b[r][1] != x[1] for r, x in _radky_vykazu(out[-1]).items())
                if len(nz) >= 3 and not jine_podr and all(isinstance(cur_.get(k), int) and cur_[k] == v for k, v in nz.items()):  # přesně (katalog 177)
                    out[-1]['kopie'] = True; out[-1]['jistota'] = {k: 'nizka' for k in jist}
                    out[-1]['poznamky'].append('minulé = běžné (možná kopie běžného sloupce) – nepoužije se jako oprava vlastního výkazu roku')
            _dvoji_casove_rozliseni(out[-1]); _odporuje_podradkum(out[-1]); _cislo_sousedniho_radku(out[-1]); _prazdne_s_duvodem(out[-1]); vydano = True
        if not vydano: info['duvody'].setdefault(vyk, 'nepřečteno – výkaz přečten, ale neprošel validací')
    return out, info


DUVOD_NEPRECTENO = {'nečitelná buňka': 'číslo v buňce je nečitelné', 'součet s podřádky nesedí': 'součet s podřádky nesedí',
                    'nejednoznačný řádek': 'řádek nelze jednoznačně určit', 'nejistý popisek řádku': 'popisek nebo poloha čísla nejisté a součet je nepotvrdil'}


def _ztracene_tisice(h):
    """Katalog 250 (textová vrstva ze skeneru, 8 408 čtené jako 408 u aktiv i pasiv): vlastní kapitál i závazky jsou kladné a jejich součet je
    větší než pasiva přesně o násobek tisíce → součtům chybí první číslice; shoda aktiv s pasivy tu nic nedokazuje."""
    vk, z, p = h.get('VK'), h.get('CIZ', h.get('ZAV')), h.get('PAS')
    return bool(vk and z and p and vk > 0 and z > 0 and 0 < p < 1000 and vk + z > p and (vk + z - p) % 1000 == 0)


def _dan_do_stromu(vse, zaver):
    """Katalog 294: závěr výsledovky ověřil VH po zdanění přes daň splatnou a odloženou, součtový řádek 50 je nečitelný → pro strom je daň rozdíl."""
    if 'DAN' not in vse and {'PRED', 'PO'} <= set(zaver) & set(vse): vse['DAN'] = vse['PRED'] - vse['PO']


def _z_ocr(res): return res.get('zdroj') in ('ocr', 'text+ocr') or bool(res.get('text_ze_skenu'))  # katalog 201


def _podrobne_radky(vyk, res, per, hod, f):
    """Katalog 154: podrobné řádky (osnova vyhlášky) jednoho období. Kotvy = jen hodnoty, které výkaz opravdu vydává.
    Vrací ({klíč: (tis. Kč, řádek, jistota, poznámka)}, {klíč: (řádek, důvod, čtená hodnota)}, počet řádků s číslem bez určeného popisku | None, řádky bez čísla)."""
    cteni = res.get('podrobne') or []
    if not cteni: return {}, {}, None, set()
    ocr_ = _z_ocr(res); syr = {**((res.get('navic') or {}).get(per) or {}), **(res.get(per) or {})}
    H = rozpad.spoj(vyk, [x[per] for x in cteni], {k: syr[k] for k in hod if isinstance(syr.get(k), int)}, ocr_)
    if not H: return {}, {}, None, set()
    podr, nepr = {}, {}
    for r, (v, st) in H.items():
        k = rozpad.KLIC.get(r); hlavni = k is not None; k = k or f'{r[0]}{r[1]}'; radek = f'{_TAG_PREF[r[0]]}.{r[1]}'
        if k in hod or st in ('prazdne', 'hlavní'): continue
        t = None if v is None else round(v / f) if f != 1 else v
        if hlavni and (st != 'soucet' or r[0] == 'UB' and r[1] >= 48):  # hlavní řádek jen přesným součtem; závěr VZZ řeší zaver_vzz
            if v or v is None: nepr[k] = (radek, DUVOD_NEPRECTENO.get(st, st if st not in rozpad.VYDAT else 'součet nejde přesně ověřit'), t)
        elif st == 'soucet': podr[k] = (t, radek, 'stredni', '')
        elif st in rozpad.VYDAT and v:
            podr[k] = (t, radek, 'stredni' if st == 'soucet±' and not ocr_ else 'nizka',
                       {'soucet±': 'součet s podřádky sedí do ±2', 'dvojí čtení': 'shodně ze dvou OCR, součtem neověřeno'}.get(st, 'součtem nelze ověřit'))
        elif v or v is None: nepr[k] = (radek, DUVOD_NEPRECTENO.get(st, st), t)
    if vyk == 'ROZ':  # hlavní řádek přečtený jen souhrnnou čtečkou se nesmí ztratit bez důvodu (příklad pohledávky 37)
        for k, v in syr.items():
            if v and isinstance(v, int) and k in ROZ_A | ROZ_P and not {k} & {*hod, *podr, *nepr}:
                nepr[k] = (f'A.{ROZ_A[k]}' if k in ROZ_A else f'P.{ROZ_P[k]}', 'součet nejde přesně ověřit', round(v / f) if f != 1 else v)
    # shodné čtení ze dvou OCR, ale součet přesně vychází bez něj (příklad: úroky 45 v řádku 44, čtené i v prázdném řádku 45)
    R = {_rad(x[1]): x[0] for x in (*hod.values(), *podr.values())}
    N_ = {_rad(x[0]): x[2] for x in nepr.values()}
    for k, (v, radek, j, _) in list(podr.items()):
        p, n = _rad(radek)
        # katalog 283: na řádek zbývá ze součtu přesně totéž číslo s opačným znaménkem (A.IV −382, A.IV.1 „382“) → OCR ztratilo minus
        if abs(v) >= 10 and j == 'nizka' and ocr_ and any(n in sl and R.get((p, s)) and R[p, s] - sum(z * R.get((p, m), 0) for m, z in sl.items() if m != n) == -v * sl[n]
                                                         and not any(m != n and (p, m) in N_ for m in sl) for s, sl in STROM_XML[_PREF_XML[p]]):
            podr[k] = (-v, radek, 'nizka', 'OCR ztratilo minus, znaménko podle součtu'); R[p, n] = -v; continue
        if abs(v) > TOLERANCE and j == 'nizka' and any(n in sl and R.get((p, s)) and R[p, s] == sum(z * R.get((p, m), 0) for m, z in sl.items() if m != n) for s, sl in STROM_XML[_PREF_XML[p]]):
            nepr[k] = (radek, 'součet s podřádky vychází bez tohoto čísla', v); del podr[k]
        # katalog 272: součtem neověřené číslo je zbytkem čísla, které na řádek podle součtu zbývá (2 místo 22) → OCR ztratilo číslici
        elif v and j == 'nizka' and ocr_ and any(n in sl and R.get((p, s)) and _ztracena_cislice(v, (R[p, s] - sum(z * R.get((p, m), 0) for m, z in sl.items() if m != n)) * sl[n]) for s, sl in STROM_XML[_PREF_XML[p]]):
            nepr[k] = (radek, 'podle součtu číslu chybí číslice', v); del podr[k]
        # katalog 277: celý součet stojí v sousedním (nevydaném) řádku, neověřené číslo vedle něj je tedy špatně přečtená nula (E.1 = E.1.1 = 135, E.1.2 „9“)
        elif v and j == 'nizka' and ocr_ and any(n in sl and R.get((p, s)) and any(m != n and m in sl and N_.get((p, m)) == R[p, s] * sl[m] for m in sl) for s, sl in STROM_XML[_PREF_XML[p]]):
            nepr[k] = (radek, 'součet stojí celý v sousedním řádku', v); del podr[k]
    prazdne = {(_TAG_PREF[r[0]], r[1]) for r, (v, st) in H.items() if st in ('prazdne', 'hlavní') and not v}
    return podr, nepr, min(x['neurcene'][per] for x in cteni), prazdne


def _prazdne_s_duvodem(c):
    """Řádek přečtený jako prázdný, ale součet bez něj nevychází (příklad: výrobky a zboží 900, zboží prázdné) → nepřečteno, ne prázdno."""
    if not c.get('prazdne'): return
    R = {_rad(ra): v for ra, (_, v, _) in _radky_vykazu(c).items()}; nepr = c.setdefault('neprectene', {})
    N = {_rad(x[0]): x[2] for x in nepr.values()}; dalsi = {}
    for t in (('UA', 'UD') if c['vykaz'] == 'ROZ' else ('UB',)):
        p = _TAG_PREF[t]
        for tot, sl in rozpad.STROM[t]:
            if not R.get((p, tot)) or any(N.get((p, n), 0) is None for n in sl): continue
            if abs(R[p, tot] - sum(z * (R.get((p, n)) or N.get((p, n)) or 0) for n, z in sl.items())) <= TOLERANCE: continue
            for n in sl:
                if (p, n) in c['prazdne'] and (p, n) not in R and (p, n) not in N and not (t == 'UB' and n >= 48):
                    dalsi[rozpad.KLIC.get((t, n)) or f'{t}{n}'] = (f'{p}.{n}', 'číslo se nenašlo, součet bez tohoto řádku nevychází', None)
    if c['vykaz'] == 'ROZ':  # katalog 192
        D = {_rad(x[0]) for x in dalsi.values()}
        for t in ('UA', 'UD'):
            p = _TAG_PREF[t]
            for tot, sl in rozpad.STROM[t]:
                volne = [n for n in sl if (p, n) not in R and (p, n) not in N]
                if (p, tot) in D:  # příklad: nepřečtený A.III., jeho A.III.1 čtený jako prázdný
                    duv = f'číslo se nenašlo a nepřečtený je i nadřazený řádek {tot}'; volne = [n for n in volne if (p, n) in c['prazdne']]
                elif c.get('neurcene') and R.get((p, tot)) and len(volne) == len(sl) and any((p, n) not in c['prazdne'] for n in sl):  # příklad
                    duv = f'součet řádku {tot} = {R[p, tot]}, ale žádný jeho podřádek se nepřečetl; na straně je číslo u řádku s neurčeným popiskem (může jít i o prázdný řádek)'
                else: continue
                for n in volne: dalsi.setdefault(rozpad.KLIC.get((t, n)) or f'{t}{n}', (f'{p}.{n}', duv, None))
    for k, x in dalsi.items(): nepr.setdefault(k, x)


def _cislo_sousedniho_radku(c):
    """Katalog 170: součet nevychází a vyjde, když se vynechá řádek se stejným číslem jako řádek vedle nebo v témže součtu → číslo je
    přečtené dvakrát (příklad: 471 v řádcích 21 i 23).
    Zůstane u řádku, který potvrzují jeho podřádky; nepotvrzují-li je u žádného, nevydá se ani jedno."""
    if c['zdroj'] == 'XML': return
    nepr = c.setdefault('neprectene', {}); podr = c.setdefault('podrobne', {})
    for t in (('UA', 'UD') if c['vykaz'] == 'ROZ' else ('UB',)):
        p = _TAG_PREF[t]; strom_ = dict(rozpad.STROM[t])
        for tot, sl in rozpad.STROM[t]:
            R = {_rad(ra): (k, v) for ra, (k, v, _) in _radky_vykazu(c).items()}; h = lambda n: R[p, n][1] if (p, n) in R else 0
            d = h(tot) - sum(z * h(n) for n, z in sl.items())
            if (p, tot) not in R or min(abs(d), abs(d - 2 * h(8)) if (t, tot) == ('UB', 30) else abs(d)) <= TOLERANCE: continue  # aktivace: obě znaménka
            potvrzeny = lambda n: n in strom_ and any(h(m) for m in strom_[n]) and abs(h(n) - sum(z * h(m) for m, z in strom_[n].items())) <= TOLERANCE
            for n in sl if h(tot) == 0 else ():  # příklad: výdaje příštích období 25 patří do C.III.1, ne pod D. = 0
                if h(n) and not potvrzeny(n):
                    k, v = R[p, n]; c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); podr.pop(k, None); nepr[k] = (f'{p}.{n}', f'nadřazený řádek {tot} je 0', v)
            for n in sl if h(tot) else ():
                m = next((m for m in (n + 1, n - 1, *sl) if m not in (n, tot) and m not in strom_.get(n, ()) and abs(h(n)) > TOLERANCE and h(m) == h(n)), None)
                if m is None or potvrzeny(n) or abs(d + sl[n] * h(n)) > TOLERANCE: continue
                for q, jiny in ((n, m), (m, n)) if m in sl and not potvrzeny(m) else ((n, m),):
                    k, v = R[p, q]; c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); podr.pop(k, None); (c.get('vzorce') or {}).pop(k, None)
                    nepr[k] = (f'{p}.{q}', f'stejné číslo stojí i v řádku {jiny} a součet s oběma nevychází', v)
                break


def _dvoji_casove_rozliseni(c):
    """Katalog 228 (dvě pekárny 2022, 2023): časové rozlišení pasiv má v tiskopisu dvě místa se stejnými popisky (C.III. uvnitř závazků a D.),
    vyplněné je jedno. Stejné číslo v obou: rozhodne součet pasiv, druhé místo se vyprázdní."""
    if c['vykaz'] != 'ROZ' or c['zdroj'] == 'XML': return
    X = {_rad(ra): (k, v) for ra, (k, v, _) in _radky_vykazu(c).items()}; h = lambda n: X['P', n][1] if ('P', n) in X else None
    if not h(64) or h(64) != h(67) or None in (h(1), h(2), h(24)): return
    uvnitr = h(2) + h(24) == h(1); vedle = h(2) + h(24) + h(64) == h(1)
    for n in ((64, 65, 66) if uvnitr else (67, 68, 69) if vedle else ()):
        if ('P', n) in X:
            k = X['P', n][0]; c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); c['podrobne'].pop(k, None); (c.get('vzorce') or {}).pop(k, None)


def _odporuje_podradkum(c):
    """Katalog 229: číslo z OCR, kterému odporují jeho podřádky, se nevydá.
    - E.1 (741 místo 7 411) provozní VH nehlídá, počítá s E.; když E = E.1 + E.2 + E.3 nevyjde a podřádky zůstaly neověřené, není jisté.
    - Číslo o 2 jiné, než dávají jeho podřádky I nadřazený součet (79 338 místo 79 336), prošlo jen tolerancí; oba součty říkají totéž."""
    if c['zdroj'] == 'XML': return
    X = {_rad(ra): (k, v) for ra, (k, v, _) in _radky_vykazu(c).items()}; N = {_rad(x[0]): x[2] for x in c.get('neprectene', {}).values()}
    if c['vykaz'] == 'VZZ' and {('VZZ', 14), ('VZZ', 15)} <= set(X) and ('VZZ', 16) in N and (('VZZ', 18) in N or ('VZZ', 19) in N) \
            and N['VZZ', 16] not in (None, X['VZZ', 15][1]) and abs(X['VZZ', 14][1] - X['VZZ', 15][1]) > TOLERANCE:
        _nevydej(c, X['VZZ', 15][0], 'součet s podřádky nesedí'); X.pop(('VZZ', 15))
    for t in (('UA', 'UD') if c['vykaz'] == 'ROZ' else ('UB',)):
        p = _TAG_PREF[t]; h = lambda n: X[p, n][1] if (p, n) in X else 0
        for r, sl in rozpad.STROM[t]:
            if (p, r) not in X or not all((p, n) in X for n in sl if (p, n) in N or h(n)) or sum(bool(h(n)) for n in sl) < 2: continue
            d = sum(z * h(n) for n, z in sl.items()) - h(r)
            if abs(d) != 2: continue
            for s, sn in rozpad.STROM[t]:
                if r not in sn or (p, s) not in X or any((p, n) in N for n in sn): continue
                e = h(s) - sum(z * h(n) for n, z in sn.items()); e2 = e + 2 * h(8) if (t, s) == ('UB', 30) else e
                if sn[r] * d in (e, e2): _nevydej(c, X[p, r][0], 'liší se o 2 od součtu podřádků i od nadřazeného součtu'); X.pop((p, r)); break


def _nevydej(c, k, duv):
    """Řádek k se nevydá: číslo zůstane jen u nepřečteného řádku, kde ho může potvrdit výkaz t+1."""
    r, v = (c['hodnoty'][k][1], c['hodnoty'][k][0]) if k in c['hodnoty'] else (c['podrobne'][k][1], c['podrobne'][k][0])
    c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); c['podrobne'].pop(k, None); (c.get('vzorce') or {}).pop(k, None)
    c['neprectene'][k] = (r, duv, v)


def _rozpor_s_nadrazenym(c):
    """Katalog 173 a 174, jen čtení z PDF: podrobné číslo odporuje nadřazenému řádku.
    173 (příklad: výrobky a zboží 6, zboží 63, zásoby 494 = 431 + 63): složka rozvahy je větší než její součet a žádná jiná složka není
    záporná. Nevydá se ten z obou řádků, který vyvrací součet o úroveň výš; když nerozhodne, ani jeden. Vlastní kapitál a výsledovka mají
    záporné složky běžně, tam to rozpor není. Potvrzují-li větší složku její vlastní podřádky (příklad: peníze 2 039 = 281 + 1 758, oběžná
    aktiva 929 místo 2 617, časové rozlišení 1 758 místo 69, dohromady náhodou aktiva celkem ±2), je špatně součet: nevydá se on ani řádky
    vedle něj, které vlastní podřádky nepotvrzují.
    174 (příklad: zboží 9, zásoby nenalezené, oběžná aktiva 463 = peníze 463): nenulový řádek bez nadřazeného, a součet o úroveň výš
    vychází i bez toho nadřazeného → nadřazený je 0 a číslo pod něj nepatří."""
    if c['zdroj'] == 'XML': return
    podr = c.setdefault('podrobne', {}); c.setdefault('neprectene', {})
    N = {_rad(x[0]): x[2] or 0 for x in c['neprectene'].values()}; z_xml = lambda k: (c.get('z_t1') or {}).get(k, c)['zdroj'] == 'XML'
    dolozeno = lambda k: k in (c.get('z_t1') or {}) or 'shoda' in (c.get('t1') or {}).get(k, '') or k in podr and 'potvrzeno' in podr[k][3]
    for t in (('UA', 'UD') if c['vykaz'] == 'ROZ' else ('UB',)):
        p = _TAG_PREF[t]; strom_ = dict(rozpad.STROM[t]); nad = {n: s for s, sl in rozpad.STROM[t] for n in sl}

        def stav():
            R = {_rad(ra): (k, v) for ra, (k, v, _) in _radky_vykazu(c).items()}
            return {n: k for (q, n), (k, _) in R.items() if q == p}, lambda n: R[p, n][1] if (p, n) in R else 0

        def prokazane(K, h, n):  # aspoň dvě nenulové složky, nebo jedna sama prokázaná
            sl = [m for m in strom_.get(n, ()) if h(m)]
            return bool(sl) and n in K and h(n) == sum(strom_[n][m] * h(m) for m in sl) and (len(sl) > 1 or prokazane(K, h, sl[0]))
        roz = lambda h, s, zmena=(): h(s) - sum(z * dict(zmena).get(m, h(m)) for m, z in strom_[s].items())
        for s, sl in rozpad.STROM[t] if t != 'UB' else ():
            K, h = stav()
            if s not in K or t == 'UD' and s <= 23: continue
            vetsi = [n for n in sl if n in K and h(n) > h(s) + TOLERANCE]
            if not vetsi or h(s) < 0 or abs(roz(h, s)) <= TOLERANCE or any(h(m) < 0 or N.get((p, m), 0) < 0 for m in sl): continue
            if z_xml(K[s]) and all(z_xml(K[n]) for n in vetsi): continue  # příklad: pokladna -2 537 podaná v XML výkazu t+1
            u = nad.get(s); deti = sum(h(m) for m in sl)
            jiste = [n for n in vetsi if prokazane(K, h, n)]
            if jiste and not prokazane(K, h, s):
                duv = f'ř. {jiste[0]} = {h(jiste[0])} potvrzují jeho podřádky a je větší než součet ř. {s} = {h(s)}'
                vedle = [n for n in strom_.get(u, ()) if n != s and n in K and h(n) and not prokazane(K, h, n)]
                _nevydej(c, K[s], duv)
                for n in vedle: _nevydej(c, K[n], f'ověřoval ho jen součet s vadným ř. {s} ({duv})')
                continue
            if dolozeno(K[s]) or K[s] in c['hodnoty'] or u in K and abs(roz(h, u)) <= TOLERANCE: pryc = vetsi
            elif u in K and abs(roz(h, u, {s: deti})) <= TOLERANCE: pryc = [s]
            else: pryc = [s, *vetsi]
            for n in pryc:
                if K[n] in podr and not (n != s and dolozeno(K[n])): _nevydej(c, K[n], f'složka je větší než součet ({", ".join(f"ř. {m} = {h(m)}" for m in vetsi)} > ř. {s} = {h(s)})')
        for n in sorted(nad):
            K, h = stav()
            if n not in K or abs(h(n)) <= TOLERANCE or K[n] not in podr or dolozeno(K[n]) or nad[n] in K: continue
            m = nad[n]
            while m in nad and nad[m] not in K: m = nad[m]
            if m not in nad: continue
            u = nad[m]
            if abs(roz(h, u)) > TOLERANCE or not any(h(q) for q in strom_[u]): continue
            # peníze a účty pod krátkodobým finančním majetkem (vzor do 2015, příklad): dohromady dávají sousední řádek
            if any(h(q) and h(q) == sum(z * h(x) for x, z in strom_[nad[n]].items()) and any(h(x) for x in strom_[nad[n]] if x != n) for q in strom_[u]): continue
            _nevydej(c, K[n], f'nadřazený řádek {nad[n]} není přečtený a součet řádku {u} vychází i bez něj')


def nesouctene(radky):
    """Trvalá kontrola hotového výstupu: součty osnovy, které z hlavních řádků výkazu nevycházejí a žádný jejich řádek nemá důvod.
    → [(skupina, tabulka, součtový řádek, rozdíl, chybějící řádky)]; prázdné chybějící = vydané je všechno, a přesto to nesedí."""
    H, D = {}, set()
    for r in radky:
        if '.' not in (r['radek'] or ''): continue
        p, n = _rad(r['radek']); s = (r['ico'], r['rok'], r['entita'], r['vykaz'])
        if r['varianta'] == 'hlavní' and r['hodnota_tis'] is not None: H.setdefault(s, {})[p, n] = r
        elif r['varianta'] == 'nepřečteno': D.add((s, p, n))
    out = []
    for s, h in H.items():
        for p in {p for p, _ in h}:
            v = lambda n: h[p, n]['hodnota_tis'] if (p, n) in h else 0
            for tot, sl in rozpad.STROM.get(_PREF_XML.get(p), ()):
                if (p, tot) not in h or not any(v(n) for n in sl) or any((s, p, n) in D for n in sl): continue
                d = v(tot) - sum(z * v(n) for n, z in sl.items())
                if (p, tot) == ('VZZ', 30) and abs(d - 2 * v(8)) <= TOLERANCE: continue  # aktivace zapsaná s opačným znaménkem
                if abs(d) > TOLERANCE: out.append((s, p, tot, d, [n for n in sl if (p, n) not in h], h))
    return out


def duvody_nesouctu(radky):
    """Katalog 171: poslední krok nad hotovým výstupem (i po doplnění z t+1). Součet nevychází a některý jeho řádek ve výstupu není →
    řádek „nepřečteno“ s rozdílem. Je-li všechno z jednoho podaného XML, nesedí samotný podaný výkaz."""
    out, hotove = [], set()
    for s, p, tot, d, chybi, h in nesouctene(radky):
        zdroje = {(h[p, n]['zdroj'], h[p, n]['soubor']) for n in (tot, *dict(rozpad.STROM[_PREF_XML[p]])[tot]) if (p, n) in h}
        for n in chybi:
            if (s, p, n) in hotove: continue
            hotove.add((s, p, n)); k = rozpad.KLIC.get((_PREF_XML[p], n)) or f'{_PREF_XML[p]}{n}'
            if len(zdroje) == 1 and min(zdroje)[0] == 'XML': duv = f'součet řádku {tot} nevychází o {d} už v podaném XML a tento řádek v něm vyplněný není'
            else: duv = f'součet řádku {tot} nevychází o {d}, řádek nenalezen' + (' (chybí i ř. ' + ', '.join(str(m) for m in chybi if m != n) + '; může jít i o prázdný řádek)' if len(chybi) > 1 else '')
            out.append(dict(h[p, tot], varianta='nepřečteno', radek=f'{p}.{n}', klic=k, popis=_popis(s[3], k), hodnota_tis=None, vzorec='', jistota='',
                            kontroly='', poznamka=f'řádek nepřečten – {duv}'))
    return out


_PREF_XML = {'A': 'UA', 'P': 'UD', 'VZZ': 'UB', 'VZZU': 'UE'}
_ROVNICE = {t: STROM_XML[t] + ([OBRAT] if t == 'UB' else []) for t in STROM_XML}


def _rad(radek): return radek.split('.')[0], int(radek.split('.')[1])


def _radky_vykazu(c):
    """{řádek: (klíč, hodnota, jistota)} hlavních i podrobných řádků jednoho čtení výkazu."""
    r = {ra: (k, v, (c.get('jistota') or {}).get(k, '')) for k, (v, ra) in c['hodnoty'].items()}
    for k, x in (c.get('podrobne') or {}).items(): r.setdefault(x[1], (k, x[0], x[2]))
    return r


def _posunute_radky(O, N):
    """Katalog 168 (příklad: vlastní kapitál 72, rezervy 0 × sloupec minulého období v t+1 0 a 72): číslo řádku stojí v t+1 v jiném
    řádku a na jeho místě je nula, a přitom oba řádky nepatří pod tentýž součet (tam jde o přeskupení dlouhodobé × krátkodobé).
    Přeskupení je i podřádek výsledovky, jehož nadřazený řádek nese totéž číslo a pod tentýž součet patří
    (katalog 199, příklad: VII 140 → VI a VI.2 140).
    → {řádek}: čísla zapsaná o řádek vedle."""
    vadne = set()
    nadr = {(t, n): (t, s) for t in _ROVNICE for s, sl in STROM_XML[t] for n in sl}
    h = lambda R, r: R[r][1] if r in R else 0
    for r, (_, v, _) in O.items():
        if abs(v or 0) <= TOLERANCE or r not in N or N[r][1]: continue
        t, n = _rad(r); u = _PREF_XML[t]
        for q, (_, w, _) in N.items():
            tq, m = _rad(q)
            if tq != t or q == r or w != v or h(O, q): continue
            if nadr.get((u, n)) == nadr.get((u, m)) or (u, m) == nadr.get((u, n)) or (u, n) == nadr.get((u, m)): continue
            o = nadr.get((u, m))
            if t == 'VZZ' and o and nadr.get(o) == nadr.get((u, n)) and h(N, f'{t}.{o[1]}') == v: continue
            vadne |= {r, q}
    return vadne


def _vadny_sloupec_t1(best, d):
    """Katalog 168: vnitřní kontrola sloupce minulého období v XML t+1, než jím přepíše vlastní výkaz. '' = v pořádku, jinak důvod:
    čísla o řádek vedle, nebo v něm nevychází součet, který ve vlastním výkazu vychází."""
    O, N = _radky_vykazu(best), _radky_vykazu(d)
    if d['zdroj'] != 'XML':
        v = _vyvraceny_soucet(O, N)
        return 'nevychází součet ' + ', '.join(sorted(v, key=_rad)) + ', ve vlastním výkazu vychází' if v else ''
    p = _posunute_radky(O, N)
    if p: return 'čísla stojí o řádek vedle (' + ', '.join(sorted(p, key=_rad)) + ')'

    def nesedi(R):
        out = set()
        for t in {_rad(r)[0] for r in R}:
            h = lambda m: R[f'{t}.{m}'][1] if f'{t}.{m}' in R else 0
            for s, sl in STROM_XML[_PREF_XML[t]]:
                if f'{t}.{s}' not in R or not any(h(m) for m in sl): continue
                x = h(s) - sum(z * h(m) for m, z in sl.items())
                if min(abs(x), abs(x - 2 * h(8)) if (t, s) == ('VZZ', 30) else abs(x)) > TOLERANCE: out.add(f'{t}.{s}')
        return out
    v = nesedi(N) - nesedi(O)
    return 'nevychází součet ' + ', '.join(sorted(v, key=_rad)) if v else ''


def _vyvraceny_soucet(O, N):
    """Katalog 172 (příklad: OCR přečetlo v t+1 pasiva 1 319 místo 1 379, vlastní kapitál 1 093 a cizí zdroje 286 stejné): součet, který ve
    vlastním čtení O vychází a v novějším N ne, přestože N má přečtené všechny jeho nenulové složky. Skutečná oprava změní součet i složky."""
    out = set()
    for t in {_rad(r)[0] for r in O}:
        for s, sl in STROM_XML[_PREF_XML[t]]:
            slozky = [f'{t}.{m}' for m in sl if f'{t}.{m}' in O and O[f'{t}.{m}'][1]]
            if not slozky or f'{t}.{s}' not in O or any(r not in N for r in (f'{t}.{s}', *slozky)): continue

            def roz(X):
                h = lambda m: X[f'{t}.{m}'][1] if f'{t}.{m}' in X else 0
                x = h(s) - sum(z * h(m) for m, z in sl.items()); return min(abs(x), abs(x - 2 * h(8))) if (t, s) == ('VZZ', 30) else abs(x)
            if roz(O) <= TOLERANCE < roz(N): out.add(f'{t}.{s}')
    return out


def _overeno_v_t1(d, N, r):
    """Číslo řádku r ve sloupci minulého období t+1 stojí v součtu, který v tomtéž sloupci vychází (±2). Nula, pod jejímž vyplněným
    součtem není vyplněný žádný podřádek, je nevyplněná buňka, ne oprava (katalog 110 po řádcích)."""
    if N[r][2] in ('', 'nizka'): return False
    if d['zdroj'] != 'XML': return True  # PDF: střední jistota = číslo prošlo součtem už při čtení
    t, n = _rad(r); h = lambda m: N[f'{t}.{m}'][1] if f'{t}.{m}' in N else None
    # katalog 191 (příklad: 11 038 × 10 996): od 2024 je čistý obrat jen z prodeje výrobků, zboží a služeb (I. + II.), ne součet všech výnosů
    if r == 'VZZ.56' and h(56) and (h(1) or h(2)) and abs(h(56) - (h(1) or 0) - (h(2) or 0)) <= TOLERANCE: return True
    for s, sl in _ROVNICE[_PREF_XML[t]]:
        if n != s and n not in sl or h(s) is None: continue
        slozky = [h(m) for m in sl if h(m) is not None]
        if not slozky or not any(slozky) and h(s): continue
        soucet = sum(z * (h(m) or 0) for m, z in sl.items())
        if min(abs(h(s) - soucet), abs(h(s) - soucet - 2 * (h(8) or 0)) if (t, s) == ('VZZ', 30) else 1e9) <= TOLERANCE and (h(n) or any(slozky)): return True
    return False


def _vyvraci_vh(O, N, vyk, druhy_vl, druhy_t1):
    """Katalog 130 / 149 po řádcích: VH roku podle t+1 (N) je jiný než vlastní (O), ale druhý vlastní výkaz roku (druhy_vl) potvrzuje vlastní VH
    a druhý výkaz v t+1 (druhy_t1) taky, nebo tam není → t+1 si odporuje, VH se nepřebírá."""
    r, q = ('P.22', 'VZZ.55') if vyk == 'ROZ' else ('VZZ.55', 'P.22')
    if r not in O or r not in N or abs(O[r][1] - N[r][1]) <= TOLERANCE or not druhy_vl: return False
    vl = _radky_vykazu(druhy_vl).get(q); t1 = _radky_vykazu(druhy_t1).get(q) if druhy_t1 else None
    return bool(vl) and abs(vl[1] - O[r][1]) <= TOLERANCE and (t1 is None or abs(t1[1] - O[r][1]) <= TOLERANCE)


def _novejsi_radky(c, d, druhy_vl=None, druhy_t1=None):
    """Katalog 165 (příklad: dlouhodobé závazky 7 620 → 17 394, krátkodobé 12 106 → 2 333; součty obou závěrek stejné): hlavní součty
    výkazu c souhlasí s minulým obdobím výkazu t+1 (d), porovná se ale každý řádek. Pravidlo: „je-li novější číslo jiné, platí novější,
    staré se nezahazuje“ →
    - stejné číslo: potvrzeno (střední → vysoká),
    - jiné, v t+1 ověřené součtem: hlavní je číslo z t+1 (jeho soubor a jistota), vlastní zůstane jako varianta „původní (před opravou)“,
    - jiné, ale t+1 je neověřené, prázdné, posunuté nebo si odporuje: zůstává vlastní s nejvýš střední jistotou a příznakem ROZPOR;
      vlastní neověřené číslo se nevydá vůbec,
    - řádek, který t+1 nemá: beze změny a bez slova „shoda“.
    c['t1'] = {klíč: poznámka ke kontrolám řádku}, c['z_t1'] = {klíč: kandidát, ze kterého číslo je}, c['pred_opravou'] = {klíč: původní řádek}."""
    O, N = _radky_vykazu(c), _radky_vykazu(d)
    c['t1'], c['z_t1'], c['pred_opravou'], c['rozpor_t1'] = {}, {}, {}, {}
    podr, nepr = c.setdefault('podrobne', {}), c.setdefault('neprectene', {})
    posun = _posunute_radky(O, N); vh = _vyvraci_vh(O, N, c['vykaz'], druhy_vl, druhy_t1)
    vh_r = {'P.18', 'P.19', 'P.20', 'P.21', 'P.22'} if c['vykaz'] == 'ROZ' else {f'VZZ.{n}' for n in range(48, 56)}
    odv = {k for k, x in (c.get('vzorce') or {}).items() if x.startswith(('dopočteno: P.', 'odvozeno')) and (k not in d['hodnoty'] or k in (d.get('vzorce') or {}))}
    zmenene = set()

    def prevezmi(k, r, puv):
        if puv: c['pred_opravou'][k] = puv
        v, j = N[r][1], N[r][2]
        if k in c['hodnoty'] or k not in podr and k in d['hodnoty']: c['hodnoty'][k] = (v, r); c['jistota'][k] = j; podr.pop(k, None)
        else: podr[k] = (v, r, j, '')
        (c.get('vzorce') or {}).pop(k, None); nepr.pop(k, None); c['z_t1'][k] = d; zmenene.add(r)
    for r, (k, v, j) in O.items():
        if r not in N: continue
        w = N[r][1]; p = podr[k][3] if k in podr else ''; hl = k in c['hodnoty']
        if v == w:
            c['t1'][k] = f'shoda s minulým obdobím v {d["soubor"]}'
            if c['zdroj'] == 'XML' or k in odv: continue
            nj = 'vysoka' if j == 'stredni' else 'stredni' if j == 'nizka' and not hl else j
            if hl: c['jistota'][k] = nj
            else: podr[k] = (v, r, nj, (p + ', ' if p else '') + 'potvrzeno minulým obdobím výkazu t+1')
            continue
        duv = ('čísla v t+1 stojí o řádek vedle' if r in posun else 'VH v t+1 odporuje druhému výkazu' if vh and r in vh_r
               else '' if _overeno_v_t1(d, N, r) else 'číslo v t+1 není ověřené součtem')
        if not duv:
            c['t1'][k] = (f'NOVĚJŠÍ ČÍSLO z minulého období v {d["soubor"]}; původní {v} v {c["soubor"]} (varianta „původní“)'
                          + (', rozdíl 1 tis. = zaokrouhlení' if abs(v - w) == 1 else ''))
            prevezmi(k, r, (v, r, j, p, (c.get('vzorce') or {}).get(k, '')))
        elif j == 'nizka' and not hl:
            nepr[k] = (r, f'čtení {v} nejde ověřit a výkaz t+1 uvádí {w}', v); del podr[k]
        else:
            c['t1'][k] = f'ROZPOR s minulým obdobím v {d["soubor"]}: tam {w}, nepoužito – {duv}'; c['rozpor_t1'][k] = (w, r)
            if hl: c['jistota'][k] = min(j, 'stredni', key=_JIST)
            else: podr[k] = (v, r, min(j, 'stredni', key=_JIST), p)
    # řádky, které vlastní čtení nemá: potvrzené dřívější čtení; jinak číslo z t+1 (nepřečtený řádek, nebo druhá strana přeskupení)
    for r, (k, w, j) in N.items():
        if r in O or not w or k in ZAVER_VZZ and c['zdroj'] != 'XML' and k not in nepr: continue
        if k in nepr and nepr[k][2] == w and k not in ZAVER_VZZ:
            podr[k] = (w, r, 'stredni', 'potvrzeno minulým obdobím výkazu t+1'); c['t1'][k] = f'shoda s minulým obdobím v {d["soubor"]}'; del nepr[k]
        elif (k in nepr or _soused_zmenen(r, zmenene)) and r not in posun and _overeno_v_t1(d, N, r):
            c['t1'][k] = (f'z minulého období v {d["soubor"]}; ' + ('ve vlastním výkazu nepřečteno' if k in nepr else f'vlastní výkaz {c["soubor"]} řádek nevyplňuje'))
            prevezmi(k, r, None)
    # řádek vlastního výkazu, který t+1 po přeskupení už neuvádí (XML, nebo PDF, kde bez něj součet vychází: příklad závazky 2 491
    # přesunuté do rezerv), by k novým součtům nepatřil a částka by byla v rozvaze dvakrát
    if zmenene:
        pryc = set()
        for r, (k, v, j) in O.items():
            if r in N or not v or k in c['z_t1'] or not _soused_zmenen(r, zmenene) or d['zdroj'] != 'XML' and not _soucet_bez(N, r): continue
            if d['zdroj'] == 'XML' and _soucet_s(_radky_vykazu(c), r): continue  # zkrácený výkaz t+1 podřádky neuvádí, nový součet s nimi vychází (katalog 181)
            p = podr[k][3] if k in podr else ''
            c['pred_opravou'][k] = (v, r, j, p, (c.get('vzorce') or {}).pop(k, ''))
            c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); podr.pop(k, None)
            nepr[k] = (r, f've sloupci minulého období výkazu t+1 řádek není; původní závěrka (před přeskupením) uvádí {v}', None)
            pryc.add(r)
        # katalog 175 (příklad: kapitálové fondy 750 přesunuté do základního kapitálu): s řádkem odcházejí i jeho podřádky
        dal = True
        while dal:
            dal = False
            for r, (k, v, j) in O.items():
                t, n = _rad(r)
                if r in pryc or not v or k in c['z_t1'] or r in N and N[r][1] or not any(n in sl and f'{t}.{s}' in pryc for s, sl in STROM_XML[_PREF_XML[t]]): continue
                p = podr[k][3] if k in podr else ''
                c['pred_opravou'][k] = (v, r, j, p, (c.get('vzorce') or {}).pop(k, ''))
                c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); podr.pop(k, None); pryc.add(r); dal = True
                nepr[k] = (r, f'nadřazený řádek ve sloupci minulého období výkazu t+1 není (částka je tam jinde); původní závěrka (před přeskupením) uvádí {v}', None)
    # pojistka: součet, který ve vlastním výkazu vychází, musí vycházet i po převzetí; jinak zůstávají vlastní čísla a rozdíl je příznak
    while True:
        R = _radky_vykazu(c); zpet = _rozbite_soucty(O, R)
        # podřádek stažený jen kvůli nadřazenému řádku se vrací s ním, i když se rozdíl vejde do ±2 (příklad: 1 v ř. 61 i 64)
        zpet |= {x[1] for k, x in c['pred_opravou'].items() if k in nepr and nepr[k][1].startswith('nadřazený řádek ve sloupci')
                 and any(_rad(x[1])[1] in sl and f'{_rad(x[1])[0]}.{m}' in R for m, sl in STROM_XML[_PREF_XML[_rad(x[1])[0]]])}
        nove = [k for k in c['z_t1'] if k not in c['pred_opravou'] and _radek_klice(c, k) in zpet]
        if not zpet & {x[1] for x in c['pred_opravou'].values()}:
            for k in nove:  # řádek doplněný z t+1 nesmí zůstat vedle vlastních čísel, se kterými součet nevychází
                r = _radek_klice(c, k); w = R[r][1]; c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); podr.pop(k, None); del c['z_t1'][k]; c['t1'].pop(k, None)
                nepr[k] = (r, f've sloupci minulého období v {d["soubor"]} je {w}, s vlastními čísly by nevycházel součet', None)
            if not nove: break
            continue
        for k, (v, r, j, p, vz) in list(c['pred_opravou'].items()):
            if r not in zpet: continue
            w = N[r][1] if r in N else None; j2 = min(j, 'stredni', key=_JIST) if j in ('vysoka', 'stredni', 'nizka') else j
            if k in d['hodnoty'] and k in c['hodnoty'] or p == '' and k not in podr and _hlavni_klic(c['vykaz'], k): c['hodnoty'][k] = (v, r); c['jistota'][k] = j2; podr.pop(k, None)
            else: podr[k] = (v, r, j2, p); c['hodnoty'].pop(k, None); c['jistota'].pop(k, None)
            if vz: c.setdefault('vzorce', {})[k] = vz
            c['z_t1'].pop(k, None); nepr.pop(k, None); del c['pred_opravou'][k]
            c['t1'][k] = f'ROZPOR s minulým obdobím v {d["soubor"]}: tam {"řádek není" if w is None else w}, nepoužito – s čísly t+1 by nevycházel součet'
            if w is not None: c['rozpor_t1'][k] = (w, r)


def _radek_klice(c, k): return c['hodnoty'][k][1] if k in c['hodnoty'] else (c.get('podrobne') or {}).get(k, (None, None))[1]


def _hlavni_klic(vyk, k): return not re.fullmatch(r'U[A-Z]\d+', k)


def _soucet_bez(N, r):
    """V t+1 vychází přesně součet, do kterého řádek r patří, i když řádek r není vyplněný → v t+1 je prázdný, ne nepřečtený."""
    t, n = _rad(r)
    for s, sl in STROM_XML[_PREF_XML[t]]:
        if n in sl and f'{t}.{s}' in N and N[f'{t}.{s}'][1] and N[f'{t}.{s}'][1] == sum(z * N[f'{t}.{m}'][1] for m, z in sl.items() if f'{t}.{m}' in N): return True
    return False


def _soucet_s(R, r):
    """Součet, do kterého nenulový řádek r patří, vychází s ním přesně."""
    t, n = _rad(r)
    return any(n in sl and f'{t}.{s}' in R and R[f'{t}.{s}'][1] == sum(z * R[f'{t}.{m}'][1] for m, z in sl.items() if f'{t}.{m}' in R) for s, sl in STROM_XML[_PREF_XML[t]])


def _rozbite_soucty(O, R):
    """{řádek} součtů, které v původním čtení O vycházely (±2) a v R už ne (řádek, který v O nebo R chybí, se bere jako 0)."""
    out = set()
    for t in {_rad(r)[0] for r in O}:
        for s, sl in STROM_XML[_PREF_XML[t]]:
            if f'{t}.{s}' not in O or f'{t}.{s}' not in R: continue
            def roz(X):
                h = lambda m: X[f'{t}.{m}'][1] if f'{t}.{m}' in X else 0
                x = h(s) - sum(z * h(m) for m, z in sl.items()); return min(abs(x), abs(x - 2 * h(8))) if (t, s) == ('VZZ', 30) else abs(x)
            if any(f'{t}.{m}' in O and O[f'{t}.{m}'][1] for m in sl) and roz(O) <= TOLERANCE < roz(R): out |= {f'{t}.{m}' for m in (s, *sl)}
    return out


def _soused_zmenen(r, zmenene):
    """Řádek r je složkou součtu, ve kterém se číslo převzalo z t+1 – u jiné složky, nebo u součtu samého (příklad: krátkodobé
    závazky 945 → 666, úvěr 279 přesunutý do dlouhodobých)."""
    t, n = _rad(r)
    return any(n in sl and any(f'{t}.{m}' in zmenene for m in (s, *sl)) for s, sl in STROM_XML[_PREF_XML[t]])


def _kontrola_aktiv(c):
    """Katalog 164 (příklad: aktiva z minulého sloupce 38 760 + 38 434 + 91 ≠ 79 507; seděla jen pasiva): vydané řádky A., B., C., D.
    se musí sečíst na aktiva celkem (±2). Když ne, řádky aktiv se nevydají – zůstanou jako čtení, které může potvrdit výkaz t+1."""
    h = c['hodnoty']; podr = c.get('podrobne') or {}
    if c['vykaz'] != 'ROZ' or c['zdroj'] == 'XML' or 'AKT' not in h: return
    R = _radky_vykazu(c); casti = {n: R[f'A.{n}'][1] for n in (2, 3, 37, 74) if f'A.{n}' in R}
    akt = [k for k in list(h) + list(podr) if k != 'AKT' and (h[k][1] if k in h else podr[k][1]).startswith('A.')]
    s = sum(casti.values())
    # součet bez chybějícího hlavního řádku nevychází → řádek je vyplněný a nepřečtený, ne prázdný
    nepr = c.setdefault('neprectene', {})
    for t, cel, slozky, klice in (('A', 'AKT', (2, 3, 37, 74), {'B_STALA': 3, 'C_OBEZNA': 37}), ('P', 'PAS', (2, 24, 64), {'VK': 2, 'CIZ': 24})):
        if cel not in h or abs(sum(R[f'{t}.{n}'][1] for n in slozky if f'{t}.{n}' in R) - h[cel][0]) <= TOLERANCE: continue
        for k, n in klice.items():
            if f'{t}.{n}' not in R and k not in nepr: nepr[k] = (f'{t}.{n}', 'číslo se nenašlo, součet bez tohoto řádku nevychází', None)
    if not akt or casti and abs(s - h['AKT'][0]) <= TOLERANCE: return
    # chybějící složka je přečtená, jen sama neověřená (příklad: 1 384 + 3 210 + 159 = 4 753): přesný součet ji potvrzuje
    N = {k: x for k, x in (c.get('neprectene') or {}).items() if x[0] in ('A.2', 'A.3', 'A.37', 'A.74') and x[2] and int(x[0][2:]) not in casti}
    if casti and N and s + sum(x[2] for x in N.values()) == h['AKT'][0]:
        for k, x in N.items(): podr[k] = (x[2], x[0], 'stredni', 'ověřeno součtem A. až D. = aktiva celkem'); del c['neprectene'][k]
        c['podrobne'] = podr; return
    duv = f'součet vydaných aktiv {s} nedává aktiva celkem {h["AKT"][0]}' if casti else 'chybí A. až D., součet na aktiva celkem nejde ověřit'
    for k in akt:
        v, r = h.pop(k) if k in h else podr.pop(k)[:2]
        c['jistota'].pop(k, None); podr.pop(k, None); (c.get('vzorce') or {}).pop(k, None)
        if v or r in ('A.3', 'A.37'): c.setdefault('neprectene', {})[k] = (r, duv, v)
    c['kontroly'].append('AKTIVA NEOVĚŘENA: ' + duv + ' – řádky aktiv z tohoto čtení nevydány')


def _dopln_z_puvodni(c, o):
    """Katalog 155 (příklad: t+1 opravilo součet 247 → 265, přečtené byly jen součty a 13 řádků vlastní závěrky z hlavní varianty
    zmizelo). c = platná oprava ze sloupce minulého období, o = vlastní výkaz. Řádek, který oprava nemá přečtený, se
    - převezme (nízká jistota, soubor původní závěrky), když se jeho nadřazený součet ani přečtené sousední složky opravou nezměnily,
    - jinak se jen přizná jako nepřečtený s původním číslem v poznámce: patří k jinému součtu, do opravených čísel se nemíchá.
    XML oprava: co v ní chybí, je nulové, jen když její vlastní řádky součet vysvětlí; jinak je zkrácená (katalog 181)."""
    if c['zdroj'] == 'XML': return _dopln_zkracene_xml(c, o)
    cis = lambda d: {x[1]: (k, x[0]) for k, x in {**(d.get('podrobne') or {}), **d['hodnoty']}.items()}
    H, O = cis(c), cis(o); pref = {'A': 'UA', 'P': 'UD', 'VZZ': 'UB'}; prevzato = {}
    nad = {(t, n): (s, sl) for t in pref for s, sl in STROM_XML[pref[t]] for n in sl}
    klic = lambda r: (r.split('.')[0], int(r.split('.')[1]))
    stejne = lambda r: r in prevzato or r in H and r in O and H[r][1] == O[r][1]
    chybi = [r for r in O if r not in H and O[r][1] and klic(r)[0] in pref]
    zmena = True
    while zmena:
        zmena = False
        for r in chybi:
            t, n = klic(r)
            if r in prevzato or (t, n) not in nad: continue
            s, sl = nad[(t, n)]
            if stejne(f'{t}.{s}') and all(stejne(f'{t}.{m}') or f'{t}.{m}' not in H or f'{t}.{m}' not in O and not H[f'{t}.{m}'][1] for m in sl):
                prevzato[r] = f'{t}.{s}'; zmena = True
    nepr = c.setdefault('neprectene', {}); c['z_puvodni'] = {}
    for r in chybi:
        k, v = O[r]
        if r in prevzato:
            c['z_puvodni'][k] = (v, r, o, f'podle původní závěrky; oprava ve výkazu t+1 řádek nemá přečtený, nadřazený součet {prevzato[r]} se nezměnil', 'nizka')
            nepr.pop(k, None)
        else:
            duv = nepr[k][1] + '; ' if k in nepr else ''
            nepr[k] = (r, duv + f've sloupci minulého období výkazu t+1 nepřečten; původní závěrka (před opravou) uvádí {v}', None)


def _dopln_zkracene_xml(c, o):
    """Katalog 181 (příklad: výkaz t+1 za mikro jednotku má 9 řádků a nahradil celou podrobnou rozvahu, 11 čísel zmizelo): řádky vlastního
    výkazu o, které XML t+1 (c) neuvádí. Od součtu k podřádkům:
    - s vlastními řádky vychází nový součet přesně, nebo se součet ani uvedené složky nezměnily → vlastní číslo zůstává (nejvýš střední jistota),
    - vychází až bez jednoho z nich → ten jeden je v t+1 přeskupený jinam a nevydá se, ostatní zůstávají,
    - vychází samotné řádky z t+1 → výkaz t+1 je úplný a chybějící řádek je v něm nulový,
    - jinak se řádky přiznají jako nepřečtené s původním číslem."""
    H, O = _radky_vykazu(c), _radky_vykazu(o); nepr = c.setdefault('neprectene', {}); c['z_puvodni'] = {}
    X = {r: x[1] for r, x in H.items()}; hotove, nulove = set(), set(); zmena = True

    def odmitni(r, duv):
        hotove.add(r); nepr[O[r][0]] = (r, f'{duv}; původní závěrka (před opravou) uvádí {O[r][1]}', None)
    while zmena:
        zmena = False
        for t in {_rad(r)[0] for r in O}:
            for s, sl in STROM_XML[_PREF_XML[t]]:
                chybi = [f'{t}.{m}' for m in sl if f'{t}.{m}' not in X and f'{t}.{m}' not in hotove | nulove and f'{t}.{m}' in O and O[f'{t}.{m}'][1]]
                if not chybi or f'{t}.{s}' not in X: continue
                zmena = True; w = X[f'{t}.{s}']

                def soucet(bez=(), vlastni=True): return sum(z * X.get(f'{t}.{m}', O[f'{t}.{m}'][1] if vlastni and f'{t}.{m}' in chybi and f'{t}.{m}' not in bez else 0) for m, z in sl.items())
                stejne = f'{t}.{s}' in O and O[f'{t}.{s}'][1] == w and all(f'{t}.{m}' not in X or X[f'{t}.{m}'] == (O[f'{t}.{m}'][1] if f'{t}.{m}' in O else 0) for m in sl)
                jeden = [r for r in chybi if soucet((r,)) == w]
                if soucet() == w or stejne and abs(soucet() - w) <= TOLERANCE: beru = chybi
                elif soucet(vlastni=False) == w: nulove |= set(chybi); continue
                elif len(jeden) == 1 and len(chybi) > 1: beru = [r for r in chybi if r != jeden[0]]
                else: beru = []
                for r in chybi:
                    if r not in beru: odmitni(r, f'výkaz t+1 řádek neuvádí a s ním jeho součet ř. {s} = {w} nevychází'); continue
                    k, v, j = O[r]; X[r] = v
                    c['z_puvodni'][k] = (v, r, o, f'podle původní závěrky; zkrácený výkaz t+1 řádek neuvádí, součet ř. {s} = {w} s ním vychází', min(j or 'nizka', 'stredni', key=_JIST))
        if not zmena: break
    for _ in range(4):  # podřádky řádku, který je v t+1 nulový
        nulove |= {r for r in O if r not in X and any(_rad(r)[1] in sl and f'{_rad(r)[0]}.{s}' in nulove for s, sl in STROM_XML[_PREF_XML[_rad(r)[0]]])}
    for r, (k, v, _) in O.items():  # podřádky odmítnutého řádku a řádky bez nadřazeného součtu v t+1
        if r in X or r in hotove | nulove or not v: continue
        if any(_rad(r)[1] in sl for s, sl in STROM_XML[_PREF_XML[_rad(r)[0]]]): odmitni(r, 'výkaz t+1 řádek ani jeho součet neuvádí')


def _dopocti(c):
    """N3 – přepočitatelný výstup: časové rozlišení pasiv a rezervy se vydají vždy, když jsou vydány řádky, ze kterých
    plynou: P.64 = P.1 − P.2 − P.24 (pasiva − VK − CZ), P.25 = P.24 − P.30 (CZ − závazky); nepřečtené se dopočtou se vzorcem
    (sloupec `vzorec`), jistota nejvýš „střední“. Záporný zbytek pasiv (VK + CZ > pasiva) → VK a CZ nízká jistota.
    Katalog 152: zbytek ±1 až ±2 může být jen zaokrouhlení tří čísel (příklad: vytištěno 0, dopočet 1) → nevydá se."""
    h = c['hodnoty']
    if c['vykaz'] != 'ROZ': return

    def dopocet(k, v, vzorec, z):
        if 0 < abs(v) <= TOLERANCE:
            c['kontroly'].append(f'{k} nepřečteno: dopočet {v:+d} je v mezích zaokrouhlení, nevydáno'); return
        h[k] = (v, f'P.{ROZ_P[k]}')
        c.setdefault('vzorce', {})[k] = vzorec
        c['jistota'][k] = 'nizka' if 'nizka' in [c['jistota'].get(x, 'nizka') for x in z] else 'stredni'
    if 'CAS_ROZL_P' not in h and 'CAS_ROZL_P' not in (c.get('podrobne') or {}) and all(k in h for k in ('PAS', 'VK', 'CIZ')):
        zb = h['PAS'][0] - h['VK'][0] - h['CIZ'][0]
        if zb < -TOLERANCE:
            for k in ('VK', 'CIZ'): c['jistota'][k] = 'nizka'
            c['kontroly'].append(f'VK + cizí zdroje převyšují pasiva o {-zb}')
        else:
            dopocet('CAS_ROZL_P', zb, 'dopočteno: P.1 − P.2 − P.24 (pasiva − VK − cizí zdroje)', ('PAS', 'VK', 'CIZ'))
    if 'REZ' not in h and 'REZ' not in (c.get('podrobne') or {}) and 'CIZ' in h and 'ZAV' in h and h['CIZ'][0] - h['ZAV'][0] >= -TOLERANCE:
        dopocet('REZ', h['CIZ'][0] - h['ZAV'][0], 'dopočteno: P.24 − P.30 (cizí zdroje − závazky)', ('CIZ', 'ZAV'))


def _opraveny_zaver(best, d):
    """Katalog 146 (příklad: vlastní výkaz VH 8 278 bez daně, výkaz t+1 daň 1 628 a VH 6 650): novější závěr výsledovky platí,
    jen když sám sedí na součty PRED − DAN = PO a PO − ROZD = VH; jinak zůstává vlastní výkaz a příznak rozporu (katalog 140)."""
    a, b = ({k: c['hodnoty'][k][0] for k in ('PRED', 'DAN', 'PO', 'VH', 'ROZD') if k in c['hodnoty']} for c in (best, d))
    if not all(k in b for k in ('PRED', 'DAN', 'PO', 'VH')) or 'VH' not in a or not b['VH']: return False
    if best['zdroj'] == 'XML' and d['zdroj'] != 'XML': return False
    return (abs(a['VH'] - b['VH']) > TOLERANCE and abs(b['PRED'] - b['DAN'] - b['PO']) <= TOLERANCE
            and abs(b['PO'] - b.get('ROZD', 0) - b['VH']) <= TOLERANCE)


def _posun_sloupce(K):
    """Katalog 143, pojistka mezi roky: běžné sloupce rozvahy t = běžné sloupce vlastní rozvahy t−1 a přitom sloupec
    minulého období v t uvádí něco jiného → čte se nejspíš posunutý sloupec. Firma beze změny (minulé = běžné) se nehlásí."""
    kl = ('AKT', 'VK', 'CIZ'); h = lambda c: {k: c['hodnoty'][k][0] for k in kl if k in c['hodnoty']}
    for c in K:
        if c['druh'] != 'PDF-bezne' or c['vykaz'] != 'ROZ': continue
        a = h(c)
        if abs(a.get('AKT', 0)) < 10 or len(a) < 2: continue
        m = next((h(d) for d in K if d['druh'] == 'PDF-minule' and d['vykaz'] == 'ROZ' and d['soubor'] == c['soubor'] and d['rok'] == c['rok'] - 1), None)
        if not m or m.get('AKT') == a['AKT']: continue
        for d in K:
            if (d['vykaz'], d['rok'], d['entita']) == ('ROZ', c['rok'] - 1, c['entita']) and d['druh'].endswith('bezne') and d['soubor'] != c['soubor'] and h(d) == a:
                c['kontroly'].append(f'ROZPOR: běžné období = běžné období rozvahy {d["rok"]} ({d["soubor"]}), minulé je jiné – posun sloupce?')
                c['jistota'] = {k: 'nizka' for k in c['jistota']}
                break


def _chybny_rok(K, docs=()):
    """Katalog 169 (příklad): dvě podání za týž rok r a minulý sloupec podání A = běžný sloupec podání B → A je ve skutečnosti rok r+1
    (chybně nadepsané), nebo je B rok r−1. Rozhodne až jiný dokument; bez důkazu se výkaz roku r nevydá.
    Opravná závěrka (minulé sloupce obou podání stejné) a firma beze změny mezi roky (běžné A = běžné B) se nemění.
    Vrací (vyřazené kandidáty pro variantu {klíč: [c]}, {klíč: důvod nevydání})."""
    kl = {'ROZ': {'A.1', 'A.3', 'A.37', 'P.2', 'P.24'}, 'VZZ': {f'VZZ.{VZZ_RADKY[k]}' for k in ('I', 'II', 'A', 'D', 'P', 'VH')}}
    def h(c):  # hlavní řádky i z podrobných: VK a cizí zdroje tam jsou, když se kvůli časovému rozlišení nesečtou přesně na pasiva
        return {x[1]: x[0] for x in [*(c.get('podrobne') or {}).values(), *c['hodnoty'].values()] if x[1] in kl[c['vykaz']] and x[0]} if c else {}
    def stejne(x, y):  # přesně, aspoň dva nenulové součty, žádný společný se neliší; u rozvahy vždy i aktiva
        sp = set(x) & set(y); return len(sp) >= 2 and all(x[k] == y[k] for k in sp) and max(abs(x[k]) for k in sp) >= 10 and ('A.1' in sp or 'A.1' not in {*x, *y})
    def ruzne(x, y): return any(x[k] != y[k] for k in set(x) & set(y))
    vse, K = K, [c for c in K if not c.get('kopie')]
    bezne = [c for c in K if c['druh'].endswith('bezne')]
    minule = lambda c: next((d for d in vse if d['druh'].endswith('minule') and (d['soubor'], d['vykaz'], d['entita'], d['rok']) == (c['soubor'], c['vykaz'], c['entita'], c['rok'] - 1)), None)
    posun, nejiste = {}, {}
    for a in bezne:
        m = h(minule(a))
        for b in bezne:
            if (b['rok'], b['vykaz'], b['entita']) != (a['rok'], a['vykaz'], a['entita']) or b['soubor'] == a['soubor']: continue
            if not stejne(m, h(b)) or not ruzne(h(a), h(b)): continue
            mb = h(minule(b)); r = a['rok']
            # opravná závěrka nebo rok beze změny (i „možná kopie“: příklad – prosincová závěrka = rok 2021, únorová ji opravila)
            if not mb or not ruzne(m, mb): continue
            # druhé vydání téhož výkazu (PDF vedle XML) není nezávislý dokument
            tez = {c['soubor'] for c in bezne if (c['rok'], c['vykaz'], c['entita']) == (r, a['vykaz'], a['entita']) and (stejne(h(c), h(a)) or stejne(h(c), h(b)))} | {a['soubor'], b['soubor']}
            jine = [c for c in K if (c['vykaz'], c['entita']) == (a['vykaz'], a['entita']) and c['soubor'] not in tez]
            ma = lambda rok, x, druh='': any(c['rok'] == rok and c['druh'].endswith(druh) and stejne(h(c), x) for c in jine)
            # B je opravdu rok r: r−1 má podle jiného dokumentu čísla minulého sloupce B, nebo r+1 čísla A, nebo je t+1 uvádí jako minulé období
            pro_b = ma(r - 1, mb) or ma(r + 1, h(a)) or ma(r, h(b), 'minule')
            # A je opravdu rok r: r−1 má čísla B, nebo t+1 uvádí jako minulé období čísla A
            pro_a = ma(r - 1, h(b)) or ma(r, h(a), 'minule')
            if not pro_a and not pro_b:  # katalog 235: Sbírka vede obě podání pod dvěma po sobě jdoucími roky ve stejném pořadí jako jejich čísla
                pa, pb = (next((d.get('rok_podani') for d in docs if d and d['soubor'] == x['soubor']), None) for x in (a, b))
                pro_b, pro_a = (pa, pb) == (r + 1, r), (pa, pb) == (r, r - 1)
            if pro_b and not pro_a: posun[(a['soubor'], r)] = (1, b['soubor'])
            elif pro_a and not pro_b: posun[(b['soubor'], r)] = (-1, a['soubor'])
            else: nejiste[(r, a['vykaz'], a['entita'])] = (f'nepřečteno – dvě podání nadepsaná rokem {r} na sebe navazují (minulé období {a["soubor"]} = běžné období '
                                                           f'{b["soubor"]}), rok jednoho z nich je chybný a jiný dokument nerozhodne, kterého')
    vyrazene = defaultdict(list)
    for c in vse:  # týká se celého dokumentu (rozvaha i výsledovka mají stejnou hlavičku)
        r = c['rok'] + (0 if c['druh'].endswith('bezne') else 1)
        if (c['soubor'], r) not in posun: continue
        o, jiny = posun[(c['soubor'], r)]
        t = f'ROK V HLAVIČCE CHYBNÝ: {c["soubor"]} uvádí {r}, podle návaznosti na {jiny} a další dokumenty jde o rok {r + o}'
        if c['druh'].endswith('bezne'):
            vyrazene[(r, c['vykaz'], c['entita'])].append(dict(c, kontroly=c['kontroly'] + [t], jistota={k: 'nizka' for k in c['jistota']}, neprectene={}))
        c['rok'] += o; c['kontroly'].append(t); c['rok_opraven'] = o
        c['jistota'] = {k: ('stredni' if j == 'vysoka' else j) for k, j in c['jistota'].items()}
        if c.get('konec'): c['konec'] = _o_rok(c['konec'], o)
    return vyrazene, nejiste


def _o_rok(d, o):
    try: return d.replace(year=d.year + o)
    except ValueError: return d.replace(year=d.year + o, day=28)


def _vh_z_rozvahy(K):
    """Katalog 138: řetěz 48–55 nevyšel (nečitelný finanční VH nebo daň), ale řádky 53 a 55 výsledovky nesou totéž číslo a stejné
    číslo má rozvaha téhož roku v řádku P.22 ověřeném součtem vlastního kapitálu (P.22 = VZZ 55 platí v 866/866 XML) → VH se vydá."""
    for c in K:
        if c['vykaz'] != 'VZZ' or 'VH' in c['hodnoty'] or not c.get('vh_kand'): continue
        for d in K:
            if (d['vykaz'], d['rok'], d['entita']) != ('ROZ', c['rok'], c['entita']) or 'VH_BEZ' not in d['hodnoty']: continue
            v = d['hodnoty']['VH_BEZ'][0]
            if abs(v) > TOLERANCE and v in c['vh_kand']:
                c['hodnoty']['VH'] = (v, f"VZZ.{VZZ_RADKY['VH']}"); c['hodnoty'].setdefault('PO', (v, f"VZZ.{VZZ_RADKY['PO']}"))
                nej = min(c['jistota'].values(), key=['nizka', 'stredni', 'vysoka'].index)
                for k in ('VH', 'PO'): c['jistota'].setdefault(k, 'nizka' if nej == 'nizka' else 'stredni')
                c['kontroly'].append(f'VH ověřen rozvahou (řádek P.22 v {d["soubor"]})')
                break


def _presny_soucet(c):
    """Rozvaha: přečtené A až D i VK + cizí zdroje + časové rozlišení dávají přesně aktiva = pasiva a období určuje hlavička sloupce."""
    h = {k: v for k, (v, _) in c['hodnoty'].items()}
    if 'období: hlavička sloupce' not in c['kontroly'] or not h.get('AKT') or h['AKT'] != h.get('PAS'): return False
    # dopočtené řádky součet nepotvrzují (P.64 = P.1 − P.2 − P.24), přečtené se musí sejít i bez nich
    dop = {k for k, x in (c.get('vzorce') or {}).items() if 'dopočteno' in x}
    R = {r: x for r, x in _radky_vykazu(c).items() if x[0] not in dop}
    a, p = ([R[f'{t}.{n}'][1] for n in nn if f'{t}.{n}' in R] for t, nn in (('A', (2, 3, 37, 74)), ('P', (2, 24, 64))))
    return bool(a) and sum(a) == h['AKT'] == sum(p) and not dop & {'AKT', 'PAS'} and ('VK' in h or 'CIZ' in h or sum(1 for x in p if x) >= 2)


def _presna_vzz(h):
    """Provozní VH i řetěz k VH za účetní období vycházejí bez jakéhokoli rozdílu."""
    g = lambda k: h.get(k) or 0
    return all(k in h for k in ('P', 'FIN', 'PRED', 'VH')) and g('P') == g('I') + g('II') - g('A') - g('B') - g('C') - g('D') - g('E') + g('III') - g('F') \
        and g('PRED') == g('P') + g('FIN') and g('VH') == g('PRED') - g('DAN') - g('ROZD')


def _potvrzeno_jinak(c, skup, vybrane, key):
    """Katalog 166: důvod, proč skok > 50× není chyba čtení (začínající firma: příklad aktiva 10, 2020 1 878), nebo ''.
    1. druhý sloupec téhož výkazu souhlasí s jiným dokumentem → jednotky i sloupce jsou přečtené správně,
    2. rozvaha: aktiva A až D i VK + cizí zdroje dávají přesně tentýž součet a období určuje hlavička sloupce,
    3. výsledovka: VH = řádek P.22 rozvahy téhož roku."""
    rok, vyk, ent = key; hod = lambda x: {k: v for k, (v, _) in x['hodnoty'].items()}
    for r in (rok - 1, rok + 1):
        cs = skup.get((r, vyk, ent), [])
        for d in cs:
            if d['soubor'] != c['soubor'] or d.get('_jednotky_puvodni') != c.get('_jednotky_puvodni') or skoro_nuly(hod(d)): continue
            for x in cs:
                if x['soubor'] != d['soubor'] and navaznost(hod(d), hod(x), set(hod(d)) & set(hod(x))) == 'shoda':
                    return f'rok {r} v témže výkazu souhlasí s {x["soubor"]}'
    h = hod(c)
    if vyk == 'ROZ':
        if _presny_soucet(c): return 'aktiva A až D i pasiva dávají přesně tentýž součet'
        # druhý sloupec téže rozvahy je takto potvrzený → jednotky i sloupce sedí i tady (příklad: založení, aktiva 10)
        if h.get('AKT') and h['AKT'] == h.get('PAS') and any(d['soubor'] == c['soubor'] and _presny_soucet(d) for r in (rok - 1, rok + 1) for d in skup.get((r, vyk, ent), [])):
            return 'druhý sloupec téže rozvahy dává přesně tentýž součet aktiv i pasiv'
        # katalog 271 (útlum firmy: aktiva 239, minulý rok 71 849 v téže rozvaze): jiný dokument k porovnání není, jednotky jsou v obou sloupcích tytéž a
        # vlastní kapitál + cizí zdroje dávají pasiva přesně v obou obdobích, pokaždé ze dvou nenulových čísel
        pr = lambda g: bool(g.get('PAS') and g.get('AKT') == g['PAS'] and g.get('VK') and g.get('CIZ')) and g['VK'] + g['CIZ'] == g['PAS']
        jine = [d for (r_, v_, e_), ds in skup.items() if v_ == vyk and r_ != rok for d in ds if d['soubor'] != c['soubor'] and _klic_soucet(d)]
        if not jine and pr(h) and any(d['soubor'] == c['soubor'] and pr(hod(d)) for r in (rok - 1, rok + 1) for d in skup.get((r, vyk, ent), [])):
            return 'obě období téže rozvahy vycházejí přesně, jiný dokument k porovnání není'
    if vyk == 'VZZ':
        o = vybrane.get((rok, 'ROZ', ent)); vh = h.get('VH')
        r = o and _radky_vykazu(o).get('P.22')
        if r and vh and abs(vh) > 10 and r[1] == vh: return f'VH {vh} souhlasí s rozvahou'
        # katalog 264 (příklad: tržby 970, minulý rok 5 v témže výkazu): jiný dokument k porovnání není, jednotky jsou v obou sloupcích tytéž
        # a celá výsledovka od tržeb po VH za období vychází přesně → začínající firma, ne chyba čtení
        jine = [d for (r_, v_, e_), ds in skup.items() if v_ == vyk and r_ != rok for d in ds if d['soubor'] != c['soubor'] and _klic_soucet(d)]
        if not jine and sum(1 for k in ('I', 'II', 'A', 'D', 'E', 'III', 'F') if h.get(k)) >= 3 and _presna_vzz(h): return 'celá výsledovka vychází přesně, minulé období je z téhož výkazu'
    return ''


def _skok_nevydat(c, ostatni, jinak=''):
    """Katalog 166: částky z PDF > 50× jiné než ostatní roky. Důvod, proč výkaz nevydat, nebo '' (jen příznak a nízká jistota):
    - převod jednotek podle hlavičky dal čísla 300–3000× menší než ostatní roky (příklad: hlavička „v jednotkách Kč“, příloha a čísla
      v tisících); shoda s t+1 nepomáhá, má tutéž hlavičku,
    - čtení z OCR nebo s nízkou jistotou, které nepotvrdil žádný jiný dokument (příklad)."""
    if c['zdroj'] == 'XML': return ''
    v = _klic_soucet(c); o = sorted(abs(x) for x in ostatni if x); med = o[len(o) // 2]
    if c.get('_jednotky_puvodni', 1) != 1 and v and 300 <= med / abs(v) <= 3000:
        return f'nepřečteno – jednotky výkazu nejasné (hlavička uvádí {c["jednotky"]}, ostatní roky jsou {med / abs(v):.0f}× větší)'
    if jinak or c.get('shoda_t1') or any(t.startswith('shoda s ') for t in c['kontroly']): return ''
    if 'OCR' not in c['zdroj'] and 'nizka' not in c['jistota'].values(): return ''
    return f'nepřečteno – čtená čísla se > 50× liší od ostatních roků a žádný jiný dokument je nepotvrzuje ({v} × {med} tis. Kč)'


def _klic_soucet(c):
    h = c['hodnoty']
    if c['vykaz'] == 'VZZ': return (h.get('I', (0,))[0] or 0) + (h.get('II', (0,))[0] or 0) + (h.get('U_I', (0,))[0] or 0)
    return h.get('AKT', h.get('PAS', (0,)))[0]  # jen pasiva (katalog 100): aktiva = pasiva


ROZPOR_HALERE = 'ROZPOR JEDNOTEK: hlavička uvádí tis. Kč, čísla jsou vytištěná s haléři'


TISICE_MZDY = ROZPOR_HALERE + '; tisíce podle osobních nákladů'


def _v_kc_nesmysl(c):
    """Katalog 179, důkaz z téže výsledovky (příklad: tržby 793,00, mzdy 110,00): kdyby čísla byla v Kč, měla by firma za rok tržby nejvýš
    9 999 Kč, a přitom na mzdách zaplatila 1–999 Kč. Hranice mezd je pod 1 000 schválně: dohoda za pár tisíc Kč ročně u drobné firmy existuje.
    Bez řádku mezd nestačí osobní náklady 100–400, tolik v Kč dělá samotné zákonné pojištění odpovědnosti (100 Kč za čtvrtletí). Vrací popis důkazu nebo ''."""
    if c['vykaz'] != 'VZZ': return ''
    R = {r: x[1] for r, x in _radky_vykazu(c).items()}; trzby = (R.get('VZZ.1') or 0) + (R.get('VZZ.2') or 0); mzdy, oso = R.get('VZZ.10'), R.get('VZZ.9')
    if not 1 <= trzby <= 9999: return ''
    if mzdy: return f'mzdové náklady {mzdy} a tržby {trzby} by v Kč za rok nedávaly smysl' if 1 <= mzdy <= 999 else ''
    return f'osobní náklady {oso} a tržby {trzby} by v Kč za rok nedávaly smysl' if oso and 1 <= oso <= 999 and not 100 <= oso <= 400 else ''


def _tisice_podle_mezd(sporni):
    """Katalog 179: sporní = kandidáti nerozhodnutých dokumentů. Výsledovku rozhodne _v_kc_nesmysl, další roky přesně shodný výkaz téhož roku
    v už rozhodnuté výsledovce (příklad → 2024 → 2025). Rozvahu téhož souboru jen přesně shodný nenulový VH běžného období v obou
    výkazech; rozvaha už další dokument nerozhoduje. Vrací {(soubor, výkaz): důkaz}."""
    ok = {}
    for c in sporni:
        if (t := _v_kc_nesmysl(c)): ok.setdefault((c['soubor'], 'VZZ'), t)
    cisla = lambda c: {k: v for k, (v, _) in c['hodnoty'].items()}
    zmena = bool(ok)
    while zmena:
        zmena = False
        for c in sporni:
            if c['vykaz'] != 'VZZ' or (c['soubor'], 'VZZ') in ok: continue
            for d in sporni:
                if (d['soubor'], 'VZZ') not in ok or (d['rok'], d['vykaz'], d['entita']) != (c['rok'], 'VZZ', c['entita']): continue
                a, b = cisla(c), cisla(d); spol = [k for k in a if k in b]
                if sum(1 for k in spol if a[k]) >= 3 and all(a[k] == b[k] for k in spol):
                    ok[c['soubor'], 'VZZ'] = f'stejný rok {c["rok"]} je v {d["soubor"]}, kde {ok[d["soubor"], "VZZ"]}'; zmena = True; break
    vh = lambda s, vyk, k: next((c['hodnoty'][k][0] for c in sporni if c['soubor'] == s and c['vykaz'] == vyk and c['druh'].endswith('bezne') and k in c['hodnoty']), None)
    for s, _ in list(ok):
        a, b = vh(s, 'VZZ', 'VH'), vh(s, 'ROZ', 'VH_BEZ')
        if a and a == b: ok[s, 'ROZ'] = f'VH {a} se shoduje s výsledovkou téhož souboru, kde {ok[s, "VZZ"]}'
    return ok


def _na_tisice(c):
    c['hodnoty'] = {k: (round(v / 1000), r) for k, (v, r) in c['hodnoty'].items()}
    c['podrobne'] = {k: (round(x[0] / 1000),) + x[1:] for k, x in (c.get('podrobne') or {}).items()}
    c['neprectene'] = {k: (r, t, v if v is None else round(v / 1000)) for k, (r, t, v) in (c.get('neprectene') or {}).items()}


def _rozhodni_halere(K, docs):
    """Katalog 179 (příklad: hlavička „v tisících“, vytištěno 10 000,00 a základní kapitál je 10 000 Kč → vydáno 10 000 tis.): jednotky
    dokumentu rozhodne jiný dokument téže firmy – tentýž rok a výkaz (poměr ≈ 1000 = čísla jsou v Kč, ≈ 1 = v tisících), nebo základní kapitál
    v kterémkoli roce. Stejný základní kapitál od 10 000 výš tisíce nedokazuje (10 000 Kč i 200 000 Kč jsou běžné kapitály a firma může mít
    tutéž chybu ve všech závěrkách) – takový výkaz dostane upozornění a nízkou jistotu; menší číslo by v Kč nebyl skutečný kapitál.
    Rozhodnutý dokument smí rozhodnout další. Bez důkazu, nebo když si důkazy odporují, se výkaz nevydá. Vrací upravený seznam kandidátů."""
    sporne = {c['soubor'] for c in K if ROZPOR_HALERE in c['kontroly']}
    podr = lambda c, k: (c.get('podrobne') or {}).get(k, (None,))[0]
    zk = lambda c: c['hodnoty'].get('ZK', (None,))[0] or podr(c, 'ZK') or podr(c, 'UD4')
    vh = lambda c: (_radky_vykazu(c).get('P.22' if c['vykaz'] == 'ROZ' else 'VZZ.55') or (None, None))[1]
    vlastni = lambda s: [c for c in K if c['soubor'] == s and ROZPOR_HALERE in c['kontroly']]

    def dukazy(s):
        hlasy, stejny = {}, set()
        for c in vlastni(s):
            for d in K:
                if d['soubor'] in sporne or d['entita'] != c['entita']: continue
                if (d['rok'], d['vykaz']) == (c['rok'], c['vykaz']):
                    v, r = _klic_soucet(c), _klic_soucet(d)
                    if v and r and (v == r or abs(v) > 20 and 0.8 <= v / r <= 1.25): hlasy['tis'] = d['soubor']
                    elif v and r and (round(v / 1000) == r or 300 <= v / r <= 3000): hlasy['kc'] = d['soubor']
                elif c['vykaz'] == d['vykaz'] == 'ROZ' and abs(d['rok'] - c['rok']) <= 2:  # příklad: 249,00 a 2020 v XML 229; celá bilance pod 1 000 Kč by v tis. byla nula
                    v, r = _klic_soucet(c), _klic_soucet(d)
                    if v and r and 100 <= v < 1000 and 0.5 <= v / r <= 2: hlasy['tis'] = d['soubor']
                if d['rok'] == c['rok'] and {c['vykaz'], d['vykaz']} == {'ROZ', 'VZZ'} and c['druh'].endswith('bezne') and d['druh'].endswith('bezne'):
                    v, r = vh(c), vh(d)  # katalog 236: výsledovka 889,98 a VH 890 v rozvaze téhož roku, u které jednotky sporné nejsou
                    if v and r and abs(r) >= 10 and v == r: hlasy['tis'] = d['soubor']
                    elif v and r and abs(r) >= 10 and round(v / 1000) == r: hlasy['kc'] = d['soubor']
                if c['vykaz'] == d['vykaz'] == 'ROZ' and zk(c) and zk(d):
                    v, r = zk(c), zk(d)
                    if v == r and v < 10000: hlasy['tis'] = d['soubor']
                    elif v == r: stejny.add(d['soubor'])
                    elif v == 1000 * r: hlasy['kc'] = d['soubor']
        return hlasy, stejny
    zmena = True
    while zmena:
        zmena = False
        for s in sorted(sporne):
            hlasy, _ = dukazy(s)
            if len(hlasy) != 1: continue
            (j, zdroj), = hlasy.items(); sporne.discard(s); zmena = True
            for c in vlastni(s):
                c['kontroly'].remove(ROZPOR_HALERE)
                if j == 'kc': _na_tisice(c)
                c['kontroly'].append(ROZPOR_HALERE + (f'; převedeno z Kč podle {zdroj}' if j == 'kc' else f'; tisíce potvrzuje {zdroj}'))
                c['jistota'] = {k: 'nizka' if j == 'kc' else 'stredni' if x == 'vysoka' else x for k, x in c['jistota'].items()}
    mzdy = _tisice_podle_mezd([c for s in sorted(sporne) for c in vlastni(s)])
    for c in K:
        t = mzdy.get((c['soubor'], c['vykaz']))
        if t and ROZPOR_HALERE in c['kontroly']:
            c['kontroly'][c['kontroly'].index(ROZPOR_HALERE)] = f'{TISICE_MZDY}: {t}'
            c['jistota'] = {k: 'stredni' if x == 'vysoka' else x for k, x in c['jistota'].items()}
    for s in sorted(sporne):
        _, stejny = dukazy(s); cs = vlastni(s)
        K = [c for c in K if not any(c is x for x in cs)]
        for d in K:
            if d['soubor'] in stejny and not any(t.startswith('JEDNOTKY K OVĚŘENÍ') for t in d['kontroly']):
                d['kontroly'].append(f'JEDNOTKY K OVĚŘENÍ: stejný základní kapitál je v {s} vytištěný s haléři (možná jde o Kč, ne tis. Kč)')
                d['jistota'] = {k: 'nizka' for k in d['jistota']}
        for d in docs:
            for v in {c['vykaz'] for c in cs} if d['soubor'] == s else ():
                d.setdefault('duvody', {})[v] = 'nepřečteno – jednotky výkazu nejasné (hlavička uvádí tis. Kč, čísla jsou vytištěná s haléři a jiný dokument je nerozhodne)'
    return K


def _kapital_v_kc(K):
    """Katalog 248 (příklad: hlavička „v celých tisících Kč“, čísla v Kč): dokument je v Kč, když jeho základní kapitál je přesně
    tisíckrát větší než v jiném dokumentu téže firmy (200 000 × 200) a aktiva jsou proti dokumentům s tím menším kapitálem > 50× větší. Žádné XML
    nesmí mít ten větší kapitál. Výsledovka téhož souboru se převede, jen když její VH řádově odpovídá VH v rozvaze (P.22)."""
    zk = lambda c: (c['hodnoty'].get('ZK') or (c.get('podrobne') or {}).get('ZK') or (c.get('podrobne') or {}).get('UD4') or (0,))[0]
    roz = [c for c in K if c['vykaz'] == 'ROZ' and c['entita'] == 'jednotlivá' and zk(c)]
    v_xml = {zk(c) for c in roz if c['zdroj'] == 'XML'}; prevod = {}
    for c in roz:
        z = zk(c)
        if not c['druh'].startswith('PDF') or c.get('_jednotky_puvodni', 1) != 1 or c['jednotky'] != 'tis' or z % 1000 or z < 1000 or z in v_xml: continue
        ref = sorted(_klic_soucet(d) for d in roz if zk(d) * 1000 == z and d['soubor'] != c['soubor'] and _klic_soucet(d))
        if ref and _klic_soucet(c) > 50 * ref[len(ref) // 2]: prevod.setdefault(c['soubor'], []).append(c)
    vh = lambda c, r: (_radky_vykazu(c).get(r) or (0, 0))[1]
    for s, cs in prevod.items():
        # všechny sloupce rozvahy souboru, ne jen ten, u kterého se našla dvojice
        cs = [c for c in roz if c['soubor'] == s]
        vz = [c for c in K if c['soubor'] == s and c['vykaz'] == 'VZZ' and c['entita'] == 'jednotlivá']
        if any(vh(c, 'P.22') and vh(o, 'VZZ.55') and 0.5 <= vh(o, 'VZZ.55') / vh(c, 'P.22') <= 2 for c in cs for o in vz if o['rok'] == c['rok']): cs = cs + vz
        for c in cs:
            _na_tisice(c)
            c['poznamky'].append('jednotky: hodnoty v Kč, základní kapitál je přesně tisíckrát větší než v jiném dokumentu firmy (hlavička uvádí tis.) → tis. Kč')
            c['jistota'] = {k: 'nizka' for k in c['jistota']}


def _oprav_jednotky(K):
    """Chyba 9: hlavička „v tisících“, hodnoty v Kč. Reference = jiný soubor, STEJNÝ rok (XML t, minulé období XML/PDF t+1);
    nikdy stejný dokument ani sousední rok (rychle rostoucí firma by se „převedla“). Rozhoduje se nad snímkem původních
    hodnot (pořadí kandidátů nesmí hrát roli); když některá reference sedí poměrem ≈ 1, nepřevádí se; převod na mil.
    podle reference se nedělá vůbec."""
    puvodni = {id(c): _klic_soucet(c) for c in K}
    rozhodnuti = []
    for c in K:
        if not c['druh'].startswith('PDF') or c['entita'] != 'jednotlivá' or any(t.startswith(ROZPOR_HALERE) for t in c['kontroly']): continue
        val = puvodni[id(c)]
        refs = [puvodni[id(d)] for d in K if d is not c and d['vykaz'] == c['vykaz'] and d['entita'] == c['entita']
                and d['soubor'] != c['soubor'] and d['rok'] == c['rok']]
        refs = [r for r in refs if r]
        if not val or not refs: continue
        if any(0.8 <= val / r <= 1.25 for r in refs): continue
        j = pomer_k_referenci(val, refs)
        if j == 'kc' and all(300 <= val / r <= 3000 for r in refs):
            rozhodnuti.append(c)
    for c in rozhodnuti:
        _na_tisice(c)
        c['poznamky'].append(f'jednotky: hodnoty v Kč podle téhož roku v jiném dokumentu (hlavička uvádí {c["jednotky"]}) → tis. Kč')
        c['jistota'] = {k: 'nizka' for k in c['jistota']}


def _doc_chyba(pod, soubor, stav):
    return dict(soubor=soubor, trideni=dict(stav_souboru=stav), vzz=None, rozv=None, rok=pod['rok'], popis=pod.get('popis', ''), duvody={})


MAX_ZIP_CLEN = 200 * 2 ** 20


def _rozbal(f, koren, tmp):
    """Soubor podání → [(cesta, popisek, chyba)]. ZIP (XML Finanční správy bývá zabalené) se rozbalí do dočasné složky
    (vstupy se nemění); jiný formát (.ole …) = záznam s důvodem, ne tiché vynechání."""
    rel = _rel(f, koren); low = f.lower()
    if low.endswith(('.xml', '.pdf')): return [(f, rel, None)]
    if not low.endswith('.zip'):
        pr = os.path.splitext(f)[1].lower()
        return [(None, rel, f'nepodporovaný formát {pr or "(bez přípony)"}' + (' (dokument Office, např. Word)' if pr in ('.ole', '.doc', '.docx', '.xls', '.xlsx', '.rtf') else ''))]
    try:
        with zipfile.ZipFile(f) as z:
            cleny = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(('.xml', '.pdf'))]
            if not cleny: return [(None, rel, 'ZIP bez XML / PDF')]
            out = []
            for n, i in enumerate(sorted(cleny, key=lambda i: i.filename)):
                if i.file_size > MAX_ZIP_CLEN:
                    out.append((None, f'{rel}!{i.filename}', 'soubor v ZIP je příliš velký')); continue
                cil = os.path.join(tmp, f'{len(os.listdir(tmp))}_{n}{os.path.splitext(i.filename)[1].lower()}')
                with z.open(i) as src, open(cil, 'wb') as dst: dst.write(src.read())
                out.append((cil, f'{rel}!{i.filename}', None))
            return out
    except (zipfile.BadZipFile, OSError) as e:
        return [(None, rel, f'poškozený ZIP ({str(e)[:60]})')]


def _drobne_z_ocr(c):
    """Katalog 200 (příklad: časové rozlišení na skenu 0, přečteno 1, aktiva 5 655 = 5 615 + 40): číslo 1 nebo 2 ze skenu, bez kterého
    součet vychází přesně a s ním ne, je spíš šmouha než hodnota; tolerance ±2 ho jinak pustí. → řádek je nepřečtený, čtení zůstane v důvodu."""
    if 'OCR' not in (c.get('metoda') or ''): return
    R = _radky_vykazu(c); cizi = c.get('z_t1') or {}
    for r, (k, v, _) in list(R.items()):
        t, n = _rad(r)
        if not 1 <= abs(v or 0) <= 2 or k in cizi or k in (c.get('vzorce') or {}) or t not in _PREF_XML: continue
        for s, sl in STROM_XML[_PREF_XML[t]]:
            if n not in sl or not R.get(f'{t}.{s}', (0, 0))[1]: continue
            if sum(z * (R[f'{t}.{m}'][1] or 0) for m, z in sl.items() if f'{t}.{m}' in R) - R[f'{t}.{s}'][1] != sl[n] * v: continue
            c['hodnoty'].pop(k, None); c['jistota'].pop(k, None); (c.get('podrobne') or {}).pop(k, None)
            c.setdefault('neprectene', {})[k] = (r, f'na skenu přečteno {v}, součet ale vychází přesně bez něj – ověř na stránce', v); break


def _rozpor_vh(vybrane):
    """Katalog 197 (příklady): konečná rozvaha a výsledovka roku bývají z různých závěrek a VH za období se pak liší.
    Každý výkaz sám o sobě vychází, rozdíl pozná jen porovnání až po výběru → nízká jistota obou čísel a zdroje v poznámce."""
    for (rok, vyk, ent), c in vybrane.items():
        o = vybrane.get((rok, 'VZZ', ent)) if vyk == 'ROZ' else None
        if not o: continue
        R, V = _radky_vykazu(c), _radky_vykazu(o); r = next((x for x in ('VZZ.55', 'VZZU.33') if x in V), None)
        if not r or 'P.22' not in R or abs(R['P.22'][1] - V[r][1]) <= TOLERANCE: continue
        z = lambda d, k: (d.get('z_t1') or {}).get(k, d)
        zdr = lambda d: d['soubor'] + (' (minulé období)' if d['druh'].endswith('minule') else '')
        a, b = z(c, R['P.22'][0]), z(o, V[r][0])
        t = f'ROZPOR VH: rozvaha P.22 = {R["P.22"][1]} z {zdr(a)}, výsledovka {r} = {V[r][1]} z {zdr(b)}'
        for d, k in ((c, R['P.22'][0]), (o, V[r][0])):
            d['kontroly'].append(t)
            if k in d['hodnoty']: d['jistota'][k] = 'nizka'
            else: v_, r_, _, p_ = d['podrobne'][k]; d['podrobne'][k] = (v_, r_, 'nizka', p_)


def zpracuj_firmu(ico, podani, ocr=None, koren='', vsechna=()):
    """podani: [dict(rok:int, soubory:[abs cesty], popis:str)]; vsechna: [(rok, popis, datum)] všech známých listin firmy, i mimo
    zvolené roky – hospodářský rok se podle nich pozná stejně při každém výběru let (katalog 198). Vrací (radky, uplnost, doklady)."""
    vsechna = list(vsechna) + [(p['rok'], p.get('popis', ''), p.get('datum', '')) for p in podani]
    vzor = obdobi.vzor_rejstriku(vsechna)
    podani = [dict(p, konec_rejstrik=obdobi.z_rejstriku(p['rok'], p.get('popis'), p.get('datum'), vzor)) for p in podani]
    K, docs, xml_bez_vzz, obd_firmy = [], [], set(), []
    with tempfile.TemporaryDirectory(prefix='ju_zip_') as tmp:
        for pod in sorted(podani, key=lambda p: (p['rok'], sorted(p['soubory']))):
            # katalog 109 i pro PDF: XML téhož podání určuje období (zdobd_od, d_uv); PDF téhož podání je tatáž závěrka
            obd_pod = {}; kopie_pod = set(); xml_pod = False
            for f in pod['soubory']:
                if f.lower().endswith('.xml'):
                    x0 = xml_fs.nacti(f)
                    if x0 and x0.get('rok') and _datum(x0.get('obdobi_od')): obd_pod[x0['rok']] = (_datum(x0['obdobi_od']), _datum(x0.get('d_uv'))); obd_firmy.append(obd_pod[x0['rok']])
                    if x0 and x0.get('rok'):
                        xml_pod = True
                        if x0['rok'] not in obd_pod: obd_firmy.append((None, _datum(x0.get('d_uv'))))
                    if x0 and x0.get('rok') and _kopie_bezneho(x0): kopie_pod.add(x0['rok'])
            for f in sorted(pod['soubory']):
                for cesta, popisek, chyba in _rozbal(f, koren, tmp):
                    if chyba:
                        docs.append(_doc_chyba(pod, popisek, chyba)); continue
                    if cesta.lower().endswith('.xml'):
                        kx = _kandidati_xml(ico, pod, cesta, koren, popisek)
                        if not kx:  # nečitelné XML se dřív tiše ztratilo → „bez dokumentu“ (nález 8)
                            x0 = xml_fs.nacti(cesta)
                            duv = (f'XML s neznámou jednotkou (uz_rad="{x0["uz_rad"]}")' if x0 and x0['rok'] and x0.get('uz_rad') not in JEDNOTKY_UZ_RAD
                                   else 'XML bez čitelného výkazu (chybí UcetniZaverka / d_uv)')
                            docs.append(_doc_chyba(pod, popisek, duv)); continue
                        K += kx
                        if any(c['druh'] == 'XML-bezne' and c['vykaz'] == 'ROZ' for c in kx) and not any(c['druh'] == 'XML-bezne' and c['vykaz'] == 'VZZ' for c in kx):
                            xml_bez_vzz.add(next(c['rok'] for c in kx if c['druh'] == 'XML-bezne'))
                    else:
                        roky_pod = _roky_v_popisu(pod)
                        if len(roky_pod) >= 2 and ocr:  # katalog 121: víceleté podání → PDF rozdělit podle roků
                            dily = dokument.cti_vicelete(cesta, ocr, roky_pod, **_ico_kw(ico))
                        else:
                            dily = [(None, None)]
                        k, info = [], None
                        for y, r_ in dily:
                            k_, i_ = _kandidati_pdf(ico, dict(pod, rok=y) if y else pod, cesta, koren, ocr, popisek, r=r_, s_xml=xml_pod)
                            if y: i_['poznamka_deleni'] = f'víceleté podání: úsek roku {y}'
                            k += k_
                            if info is None: info = i_
                            else: docs.append(i_)
                        for c in list(k):
                            od_, duv_ = obd_pod.get(c['rok'] + (1 if c['druh'] == 'PDF-minule' else 0), (None, None))
                            if c['druh'] == 'PDF-minule' and c['rok'] + 1 in kopie_pod and not c.get('kopie'):  # XML téhož podání = kopie
                                c['kopie'] = True; c['jistota'] = {kk: 'nizka' for kk in c['jistota']}
                                c['poznamky'].append('minulé = běžné v XML téhož podání (možná kopie) – nepoužije se jako oprava')
                            if c['druh'] == 'PDF-bezne': c['konec'] = duv_ or c.get('konec')
                            elif od_:
                                c['konec'] = od_ - _dt.timedelta(days=1)
                                if not _minule_platne(c['konec'], od_, duv_, c['rok']):  # část roku t+1 / zahajovací rozvaha
                                    k.remove(c)
                        K += k; docs.append(info)
    # katalog 128, pojistka: firma prokazatelně nemá kalendářní účetní rok a PDF konec období neuvádí → rok z něj není jistý
    # (listina „[2020]“ může být období do 3/2020 i do 3/2021) → nevydává se
    if obdobi.nekalendarni(obd_firmy + [d['obdobi'] for d in docs if d.get('obdobi')], [p for _, p, _ in vsechna]):
        for d in docs:
            if d.get('konec_overen') is False and (d.get('vzz') or d.get('rozv')):
                d['duvod'] = 'nepřečteno – nelze určit účetní období (firma má hospodářský rok, dokument konec období neuvádí)'
                K = [c for c in K if c['soubor'] != d['soubor']]
    za_mezi = _za_mezilehlou(K, docs); K = [c for c in K if not any(c is x for x, _ in za_mezi)]
    za_mezi += [x for d in docs for x in d.get('minule_mimo') or ()]
    _posun_sloupce(K)
    _vh_z_rozvahy(K)
    K0 = K; K = _rozhodni_halere(K, docs); minule0 = list(K0)
    bez_jednotek = {(c['rok'], c['vykaz']): c['soubor'] for c in K0 if c['entita'] == 'jednotlivá' and c['druh'].endswith('minule') and not any(c is x for x in K)}
    _kapital_v_kc(K); _oprav_jednotky(K)
    for c in K: _dopocti(c); _kontrola_aktiv(c)
    chybny_rok, nejisty_rok = _chybny_rok(K, docs)
    # výběr jednoho kandidáta na (rok, výkaz, entita)
    skup = defaultdict(list)
    for c in K: skup[(c['rok'], c['vykaz'], c['entita'])].append(c)
    vybrane, puvodni, starsi, nepouzite, nevydane = {}, {}, defaultdict(list), {}, {}
    for key, cs in skup.items():
        # XML téhož druhu: novější podání první (N4: opravná / nová verze listiny za týž rok); jinak podle souboru
        # katalog 182 (příklad): rozvaha potvrzená jen s časovým rozlišením až za běžně potvrzenou, dřív rozhodl název souboru
        # katalog 261 (příklad): stručný přehled v příloze bez vlastního kapitálu až za tiskopisem rozvahy, který ho má (úplná rozvaha s jediným nepřečteným řádkem stručný přehled není, příklad)
        cs.sort(key=lambda c: (PORADI[c['druh']], abs(c.get('rok_opraven', 0)), c['kontroly'][:1] == [CASOVE], c['vykaz'] == 'ROZ' and c['zdroj'] != 'XML' and 'VK' not in c['hodnoty'] and len(_radky_vykazu(c)) < 20, -_datum_ord(c.get('datum')) if c['zdroj'] == 'XML' else 0, c['soubor']))
        best = cs[0]
        nahr = None
        if _nevyplneny(best, K):  # katalog 178: samé nuly vedle vyplněného minulého období nejsou přečtený výkaz
            t0 = f'běžné období v {best["soubor"]} má samé nuly a minulé období čísla – nejspíš nevyplněný výkaz'; prazdny = best
            jiny = next((d for d in cs[1:] if d['druh'].endswith('bezne') and any(v for v, _ in d['hodnoty'].values())), None)
            nahr = jiny or next((d for d in cs[1:] if d['druh'].endswith('minule') and d['soubor'] != best['soubor'] and not d.get('kopie') and any(v for v, _ in d['hodnoty'].values())
                                 and not (best.get('konec') and d.get('konec') and best['konec'] != d['konec'])), None)
            if nahr:
                best = nahr; best['kontroly'].append(t0 + ('; platí jiné podání za týž rok' if jiny else '; platí minulé období výkazu t+1')); puvodni[key] = prazdny
            elif key[1] == 'ROZ':
                nevydane[key[:2]] = f'Rozvaha podána – {t0}' if key[2] == 'jednotlivá' else ''; continue
            elif not any(d['druh'].endswith('bezne') and d['hodnoty'].get('VH_BEZ', (None,))[0] == 0 and not _nevyplneny(d, K) for d in skup.get((key[0], 'ROZ', key[2]), [])):
                best['kontroly'].append(t0); best['jistota'] = {k: 'nizka' for k in best['jistota']}
        elif best['kontroly'][:1] == [CASOVE] and not best.get('podrobne'):
            # katalog 182 (příklad): z vlastního skenu jsou jen hlavní součty, výkaz t+1 je potvrzuje a má i podrobné řádky → platí podrobnější
            N = _radky_vykazu(best)
            for d in cs[1:]:
                if not d['druh'].endswith('minule') or d.get('kopie') or d['soubor'] == best['soubor'] or best.get('konec') and d.get('konec') and best['konec'] != d['konec']: continue
                M = _radky_vykazu(d)
                if len(M) > len(N) and all(M[r][1] == x[1] if r in M else not x[1] for r, x in N.items()):
                    d['kontroly'].append(f'hlavní součty souhlasí s vlastním výkazem v {best["soubor"]}, podrobné řádky má jen výkaz t+1'); best = d; break
        # návaznost: běžné období vs minulé období výkazu t+1 z jiného souboru
        klice = KLICE_VZZ if key[1] == 'VZZ' else KLICE_ROZ
        if best['druh'].endswith('bezne'):
            for d in cs[1:]:
                if d is best: continue
                # katalog 109: minulé období výkazu t+1 jen když navazuje (konec minulého = rozvahový den roku t)
                if best.get('konec') and d.get('konec') and best['konec'] != d['konec']: continue
                jine = _kopie_proti_vlastnimu(best, d) if d.get('kopie') and d['druh'].endswith('minule') and d['soubor'] != best['soubor'] else []
                if jine:
                    r, a, b = max(jine, key=lambda x: abs(x[1] - x[2]))
                    best['kontroly'].append(f'ROZPOR s minulým obdobím v {d["soubor"]}: je shodné s jeho běžným (možná kopie) a liší se od vlastního výkazu v {len(jine)} řádcích, '
                                            f'nejvíc {r}: {a} × {b} – ponecháno vlastní číslo, varianta „nepoužitá oprava“')
                    nepouzite.setdefault(key, d); continue
                if d.get('kopie'):  # katalog 114: kopie běžného sloupce t+1 nikdy neopravuje vlastní výkaz t
                    best['kontroly'].append(f'minulé období v {d["soubor"]} = jeho běžné (možná kopie) – nepoužito'); continue
                if d['druh'].endswith('minule') and d['soubor'] != best['soubor']:
                    nv = navaznost({k: v for k, (v, _) in best['hodnoty'].items()}, {k: v for k, (v, _) in d['hodnoty'].items()}, klice)
                    if nv is None:  # katalog 190: málo společných hlavních součtů na posouzení, rozdíl se ale nezamlčí
                        O, N = _radky_vykazu(best), _radky_vykazu(d); jine = [r for r in O if r in N and abs(O[r][1] - N[r][1]) > TOLERANCE]
                        if jine: best['kontroly'].append(f'ROZPOR s minulým obdobím v {d["soubor"]} v řádcích {", ".join(sorted(jine, key=_rad)[:5])} – nepoužito, málo společných součtů'); nepouzite.setdefault(key, d)
                    if nv == 'shoda' and key[1] == 'VZZ' and _opraveny_zaver(best, d):
                        nv = 'rozpor'; d['jen_zaver'] = True; d['kontroly'].append('provozní řádky se shodují, liší se daň / VH (oprava závěru výsledovky)')
                    if nv == 'shoda':  # hlavní součty souhlasí; řádek po řádku až po výběru obou výkazů roku (katalog 165)
                        best['shoda_t1'] = d
                    elif nv == 'rozpor' and _stary_sloupec(d, skup.get((key[0] - 1,) + key[1:], []), klice):
                        d['kopie'] = True  # neopravuje ani druhý výkaz roku (katalog 115)
                        best['kontroly'].append(f'ROZPOR s minulým obdobím v {d["soubor"]}: sloupec nese čísla roku {key[0] - 1} (neaktualizovaný) – nepoužito')
                        continue
                    elif nv == 'rozpor' and key[1] == 'ROZ' and _oprava_proti_vysledovce(best, d, skup.get((key[0], 'VZZ', key[2]), [])):
                        d['kopie'] = True
                        best['kontroly'].append(f'ROZPOR s minulým obdobím v {d["soubor"]}: sloupec odporuje výsledovce (VH {d["hodnoty"]["VH_BEZ"][0]}, '
                                                f'vlastní rozvaha i výsledovka {best["hodnoty"]["VH_BEZ"][0]}) – nepoužito, varianta „nepoužitá oprava“')
                        best['jistota'] = {k: ('stredni' if j == 'vysoka' else j) for k, j in best['jistota'].items()}
                        d['jistota'] = {k: 'nizka' for k in d['jistota']}
                        d['kontroly'].append(f'odporuje výsledovce roku; platí vlastní výkaz {best["soubor"]}')
                        nepouzite.setdefault(key, d)
                        continue
                    elif nv == 'rozpor' and _vadny_sloupec_t1(best, d):  # katalog 168, 172
                        if d['zdroj'] != 'XML':
                            # katalog 172: vyvrácený je jen součet; liší-li se sloupce jen v něm, zbytek t+1 se posoudí řádek po řádku
                            vyv = _vyvraceny_soucet(_radky_vykazu(best), _radky_vykazu(d)); bez = lambda c: {k: v for k, (v, r) in c['hodnoty'].items() if r not in vyv and k not in ('AKT', 'PAS')}
                            if navaznost(bez(best), bez(d), [k for k in klice if k not in ('AKT', 'PAS')]) == 'shoda':
                                best['shoda_t1'] = dict(d, hodnoty=dict(d['hodnoty']), podrobne=dict(d.get('podrobne') or {}), jistota=dict(d['jistota']), kontroly=list(d['kontroly']))
                        d['kopie'] = True
                        best['kontroly'].append(f'ROZPOR s minulým obdobím v {d["soubor"]}: {_vadny_sloupec_t1(best, d)} – nepoužito, varianta „nepoužitá oprava“')
                        best['jistota'] = {k: ('stredni' if j == 'vysoka' else j) for k, j in best['jistota'].items()}
                        d['jistota'] = {k: 'nizka' for k in d['jistota']}
                        d['kontroly'].append(f'sloupec minulého období je vadný ({_vadny_sloupec_t1(best, d)}); platí vlastní výkaz {best["soubor"]}')
                        nepouzite.setdefault(key, d)
                        continue
                    elif nv == 'rozpor':
                        # Oprava minulého období: platí NOVĚJŠÍ číslo (sloupec minulého období výkazu t+1),
                        # původní se nezahazuje – jde do výstupu jako varianta „původní (před opravou)“.
                        # Výjimka: novější je čtení PDF s nízkou jistotou a původní je XML → nechá se XML, rozpor se jen hlásí.
                        if best['zdroj'] == 'XML' and d['zdroj'] != 'XML' and 'nizka' in d['jistota'].values():
                            best['kontroly'].append(f'ROZPOR s minulým obdobím v {d["soubor"]} (čtení PDF s nízkou jistotou; ponecháno XML)'); nepouzite.setdefault(key, d)
                        else:
                            best['kontroly'].append(f'nahrazeno opravou minulého období ve {d["soubor"]}')
                            d['kontroly'].append(f'oprava minulého období: původní hodnoty v {best["soubor"]} (varianta „původní“)')
                            # ověření oboru (příklad VK 1 218 → 313): rozdíl se neprahuje, jen hlásí příznakem ROZPOR
                            rozd = [(k, v0, d['hodnoty'][k][0]) for k, (v0, _) in best['hodnoty'].items()
                                    if k in d['hodnoty'] and abs(d['hodnoty'][k][0] - v0) > TOLERANCE]
                            if rozd:
                                k, a, b = max(rozd, key=lambda r: abs(r[2] - r[1]) / max(1, abs(r[1])))
                                d['kontroly'].append(f'ROZPOR OPRAVY: {len(rozd)} řádků se liší, největší {k} {a} → {b}'
                                                     + (f' ({(b - a) / abs(a):+.0%})' if a else ''))
                                # rozhodnutí 2026-12-23 (příklad): oprava z PDF se změnou > 20 % = nízká jistota; XML ne
                                if d['zdroj'] != 'XML' and (not a or abs(b - a) / abs(a) > 0.2):
                                    d['jistota'] = {kk: ('nizka' if not d.get('jen_zaver') or kk in {r[0] for r in rozd} else j) for kk, j in d['jistota'].items()}
                            puvodni[key] = best
                            best = d
                    break
        if best['druh'].endswith('bezne'):  # katalog 190 (příklad): nepřečtený minulý sloupec t+1 není shoda ani „bez rozporu“
            for x, den in za_mezi:
                if (x['rok'], x['vykaz'], x['entita']) == key: best['kontroly'].append(f'minulé období v {x["soubor"]} nepoužito – je za období do {den:%d.%m.%Y} (mezilehlá závěrka)')
            t1 = [d for d in skup.get((key[0] + 1,) + key[1:], []) if d['druh'] == 'PDF-bezne' and d['soubor'] != best['soubor']]
            if t1 and not any(d['druh'].endswith('minule') and d['soubor'] != best['soubor'] for d in cs) and not any((x['rok'], x['vykaz'], x['entita']) == key for x, _ in za_mezi):
                best['kontroly'].append(f'minulé období ve výkazu t+1 ({t1[0]["soubor"]}) nepřečteno – shoda ani rozpor s ním nejsou ověřené')
        # katalog 153: jediný sloupec čísel, hlavička neříká období a t+1 ho nepotvrdilo → může to být i minulé období
        # (běžné prázdné nebo nepřečtené) → nízká jistota
        if best.get('jediny_sloupec') and not best.get('shoda_t1'):
            best['kontroly'].append('jediný sloupec čísel a hlavička neurčuje období – může jít o minulé období')
            best['jistota'] = {k: 'nizka' for k in best['jistota']}
        # chyba 47: duplicitní / opravná podání za stejný rok – rozpor mezi nimi = nízká jistota (nevybírá se „správné“ potichu)
        for d in cs[1:]:
            if d['druh'].split('-')[1] == best['druh'].split('-')[1] and d['soubor'] != best['soubor']:
                nv = navaznost({k: v for k, (v, _) in best['hodnoty'].items()}, {k: v for k, (v, _) in d['hodnoty'].items()}, klice)
                if best['zdroj'] == d['zdroj'] == 'XML': continue  # verze XML řeší N4 níže
                if nv == 'rozpor' and best['zdroj'] == 'XML' and d['zdroj'] != 'XML':
                    best['kontroly'].append(f'PDF {d["soubor"]} se liší od XML (XML má přednost)')
                elif nv == 'rozpor':
                    best['kontroly'].append(f'ROZPOR s jiným podáním za stejný rok ({d["soubor"]}) – opravná závěrka?')
                    best['jistota'] = {k: 'nizka' for k in best['jistota']}
                elif nv == 'shoda' and d['zdroj'] != best['zdroj']:
                    best['kontroly'].append(f'shoda s {d["zdroj"]} ({d["soubor"]})')
        # N4: víc verzí XML běžného období za týž rok (opravná / nová listina) s různými čísly → vydává se novější podání
        # (nebo ještě novější sloupec minulého období výkazu t+1), starší verze jako varianta, rozdíl = příznak „ROZPOR VERZÍ“.
        xb = [c for c in cs if c['druh'] == 'XML-bezne']
        if len(xb) > 1:
            nova = xb[0]
            dat = lambda c: (c.get('datum') or '?')
            for d in xb[1:]:
                sk = set(nova['hodnoty']) | set(d['hodnoty'])
                if navaznost({k: v for k, (v, _) in nova['hodnoty'].items()}, {k: v for k, (v, _) in d['hodnoty'].items()}, sk) != 'rozpor':
                    continue
                if _datum_ord(nova.get('datum')) > _datum_ord(d.get('datum')):
                    best['kontroly'].append(f'ROZPOR VERZÍ XML za týž rok: novější podání {nova["soubor"]} ({dat(nova)}), '
                                            f'starší {d["soubor"]} ({dat(d)}) jako varianta „starší verze“')
                    if d is not best and puvodni.get(key) is not d: starsi[key].append(d)
                else:
                    best['kontroly'].append(f'ROZPOR VERZÍ XML za týž rok ({nova["soubor"]} × {d["soubor"]}), datum podání neurčuje novější')
                    best['jistota'] = {k: 'nizka' for k in best['jistota']}
        if best['druh'].endswith('minule'):
            best['poznamky'].append('doplněno ze sloupce minulého období výkazu t+1')
            if key not in puvodni and key[2] == 'jednotlivá':
                # katalog 131 (příklad): vlastní výkaz roku se nepřečetl → není původní číslo ani varianta „původní“; říct to nahlas
                ds = [d for d in docs if d['rok'] == key[0]]
                if ds: best['kontroly'].append(f'VLASTNÍ VÝKAZ ROKU: {_stav_neprecteno(key[1], ds)}; shodu s ním nelze ověřit, varianta „původní“ proto chybí')
        vybrane[key] = best
    # katalog 149: rozvaha t+1 za rok neplatí (katalog 130) a platná vlastní rozvaha potvrzuje VH vlastní výsledovky → neplatí ani závěr
    # výsledovky z t+1 (katalog 146); jinak by rozvaha měla VH 628 a výsledovka 501
    for (rok, vyk, ent), d in list(nepouzite.items()):
        kv = (rok, 'VZZ', ent); n = vybrane.get(kv)
        if vyk != 'ROZ' or kv not in puvodni or not n.get('jen_zaver'): continue
        o = puvodni.pop(kv); vybrane[kv] = o; nepouzite[kv] = n
        o['kontroly'] = [t for t in o['kontroly'] if not t.startswith('nahrazeno opravou')] + [
            f'ROZPOR s minulým obdobím v {n["soubor"]}: jiná daň / VH ({n["hodnoty"]["VH"][0]}); platí vlastní výkaz, VH potvrzuje vlastní rozvaha, varianta „nepoužitá oprava“']
        o['jistota'] = {k: ('stredni' if j == 'vysoka' else j) for k, j in o['jistota'].items()}
        n['kontroly'].append(f'nepoužito: VH vlastního výkazu {o["soubor"]} potvrzuje vlastní rozvaha'); n['jistota'] = {k: 'nizka' for k in n['jistota']}
    # katalog 115 (ověření oboru E): oprava minulého období platí pro oba výkazy roku stejně. příklad: rozvaha převzala
    # opravu z t+1 (VH 84), VZZ zůstala (96) – VZZ se porovnávala jen v provozních řádcích, které se nezměnily.
    for (rok, vyk, ent), c in list(vybrane.items()):
        if (rok, vyk, ent) not in puvodni: continue
        ko = (rok, 'VZZ' if vyk == 'ROZ' else 'ROZ', ent); o = vybrane.get(ko)
        if not o or ko in puvodni or not o['druh'].endswith('bezne'): continue
        alt = next((d for d in skup.get(ko, []) if d['druh'].endswith('minule') and d['soubor'] == c['soubor'] and not d.get('kopie')), None)
        if alt and any(alt['hodnoty'].get(k, (v,))[0] != v for k, (v, _) in o['hodnoty'].items() if k in alt['hodnoty']):
            o['kontroly'].append(f'nahrazeno opravou minulého období ve {alt["soubor"]} (konzistentně s {vyk})')
            alt['kontroly'].append(f'oprava minulého období převzata i pro tento výkaz (druhý výkaz roku opraven); původní v {o["soubor"]}')
            puvodni[ko] = o; vybrane[ko] = alt
    for (rok, vyk, ent), c in vybrane.items():
        d = c.get('shoda_t1')
        if not d: continue
        ko = (rok, 'VZZ' if vyk == 'ROZ' else 'ROZ', ent)
        vl = next((x for x in skup.get(ko, []) if x['druh'].endswith('bezne')), None)
        t1 = next((x for x in skup.get(ko, []) if x['druh'].endswith('minule') and x['soubor'] == d['soubor'] and not x.get('kopie')), None)
        _novejsi_radky(c, d, vl, t1)
    for key, o in puvodni.items(): _dopln_z_puvodni(vybrane[key], o)
    for c in vybrane.values(): _cislo_sousedniho_radku(c); _rozpor_s_nadrazenym(c); _prazdne_s_duvodem(c)
    # skoky mezi roky: příznak; nepotvrzené čtení se nevydá (katalog 166)
    for (rok, vyk, ent), duv in nejisty_rok.items():  # katalog 169
        if vybrane.pop((rok, vyk, ent), None) and ent == 'jednotlivá': nevydane[(rok, vyk)] = duv
        puvodni.pop((rok, vyk, ent), None); nepouzite.pop((rok, vyk, ent), None)
    for (rok, vyk, ent), c in list(vybrane.items()):
        ost = [_klic_soucet(d) for (r2, v2, e2), d in vybrane.items() if v2 == vyk and e2 == ent and r2 != rok]
        if skok(_klic_soucet(c), ost):
            jinak = _potvrzeno_jinak(c, skup, vybrane, (rok, vyk, ent)); duv = _skok_nevydat(c, ost, jinak)
            if duv:
                nevydane[(rok, vyk)] = duv if ent == 'jednotlivá' else ''; del vybrane[(rok, vyk, ent)]; puvodni.pop((rok, vyk, ent), None); continue
            c['kontroly'].append('SKOK > 50× proti ostatním rokům (jednotky?) – k ověření' + (f'; {jinak}' if jinak else ''))
            c['jistota'] = {k: 'nizka' for k in c['jistota']}
    # katalog 90b: záporné cizí zdroje / závazky (příklad: −599) jsou ve výkazu opravdu, ale nevěrohodné (přeplatek patří
    # do aktiv) → celá rozvaha nejvýš střední jistota a příznak
    for c in list(vybrane.values()) + list(puvodni.values()) + [c for cs in starsi.values() for c in cs] + list(nepouzite.values()):
        zap = [(k, c['hodnoty'][k][0]) for k in ('CIZ', 'ZAV') if k in c['hodnoty'] and c['hodnoty'][k][0] < -TOLERANCE]
        if c['vykaz'] == 'ROZ' and zap:
            c['kontroly'].append('NEVĚROHODNÉ: záporné ' + ', '.join(f'{k} = {v}' for k, v in zap))
            c['jistota'] = {k: ('stredni' if j == 'vysoka' else j) for k, j in c['jistota'].items()}
    for c in vybrane.values(): _drobne_z_ocr(c)
    _rozpor_vh(vybrane)
    for c in vybrane.values():  # katalog 179: tisíce doložené jen osobními náklady nemají vysokou jistotu ani po shodě s t+1
        if any(t.startswith(TISICE_MZDY) for t in c['kontroly']): c['jistota'] = {k: ('stredni' if j == 'vysoka' else j) for k, j in c['jistota'].items()}
    for c in list(vybrane.values()) + list(puvodni.values()):  # katalog 141: mezera ve výkazu přečteném jako celek je vidět i u čísel
        if c['vykaz'] == 'VZZ' and 'VH' not in c['hodnoty']: c['kontroly'].append(f'CHYBÍ VH za účetní období: {_proc_chybi_vh(c)}')
    radky = []
    vystup_k = [(k, c, 'hlavní') for k, c in vybrane.items()] + [(k, c, 'původní (před opravou)') for k, c in puvodni.items()] \
        + [(k, c, 'nepoužitá oprava (výkaz t+1)') for k, c in nepouzite.items()] \
        + [(k, c, f'starší verze (podání {c.get("datum") or "?"})') for k, cs in starsi.items() for c in cs] \
        + [(k, c, 'nepoužité podání (chybný rok v hlavičce)') for k, cs in chybny_rok.items() for c in cs]
    for (rok, vyk, ent), c, varianta in sorted(vystup_k, key=lambda x: (x[0][0], x[0][1], x[0][2], x[2])):
        # katalog 165: co o řádku říká výkaz t+1, a odkud číslo je, se píše ke každému řádku zvlášť
        zdr = lambda s: dict(obdobi_ve_zdroji='běžné' if s['druh'].endswith('bezne') else 'minulé (výkaz t+1)', zdroj=s['zdroj'], soubor=s['soubor'],
                             strana=s['strana'], metoda=s['metoda'], jednotky_zdroje=s['jednotky'])
        z_t1 = c.get('z_t1') or {}; t1 = c.get('t1') or {}; h_t1 = c.get('shoda_t1')
        kon = lambda k: ' | '.join(c['kontroly'] + ([t1[k]] if k in t1 else [f'hlavní součty souhlasí s minulým obdobím v {h_t1["soubor"]}, tento řádek tam není'] if h_t1 else []))
        for k, (v, radek) in sorted(c['hodnoty'].items(), key=lambda x: (x[1][1].split('.')[0], int(x[1][1].split('.')[1]))):
            radky.append(dict(dict(ico=ico, rok=rok, entita=ent, vykaz=vyk, varianta=varianta, radek=radek, klic=k,
                              popis=_popis(vyk, k), hodnota_tis=v,
                              vzorec=(c.get('vzorce') or {}).get(k, '')), **zdr(z_t1.get(k, c)), jistota=c['jistota'].get(k, ''),
                              kontroly=kon(k), poznamka=' | '.join(z_t1.get(k, c)['poznamky'])))
        # katalog 154: podrobné řádky (jistota nejvýš jako hlavní řádky výkazu) a vyplněné řádky, které se nepřečetly
        por = ['nizka', 'stredni', 'vysoka'].index; strop = max(c['jistota'].values(), key=por) if c['jistota'] else 'nizka'
        spol = dict(ico=ico, rok=rok, entita=ent, vykaz=vyk, vzorec='', **zdr(c))
        if varianta == 'hlavní' and c.get('neurcene'):  # čísla ve sloupci výkazu na řádcích, jejichž popisek nejde přečíst
            radky.append(dict(spol, varianta='nepřečteno', radek='', klic='', popis='řádky s číslem bez čitelného popisku', hodnota_tis=None, jistota='',
                              kontroly='', poznamka=f"řádek nepřečten – počet řádků s číslem, jejichž popisek nejde určit: {c['neurcene']}"))
        cr = lambda x: (x[1].split('.')[0], int(x[1].split('.')[1]))
        for k, radek, v, j, p, var in sorted([(k, x[1], x[0], x[2], x[3], varianta) for k, x in (c.get('podrobne') or {}).items() if k not in c['hodnoty']]
                                             + [(k, x[0], None, '', f'řádek nepřečten – {x[1]}', 'nepřečteno') for k, x in (c.get('neprectene') or {}).items()
                                                if k not in c['hodnoty'] and varianta == 'hlavní'], key=cr):
            radky.append(dict(dict(spol, **zdr(z_t1.get(k, c) if v is not None else c)), varianta=var, radek=radek, klic=k, popis=_popis(vyk, k), hodnota_tis=v, jistota=min(j, strop, key=por) if j else '',
                              kontroly=kon(k) if v is not None else '', poznamka=' | '.join(([p] if p else []) + (['jistota snížena podle hlavních řádků výkazu'] if j and por(j) > por(strop) else []) + (z_t1.get(k, c)['poznamky'] if v is not None else []))))
        for k, (v, radek, j, p, vz) in sorted((c.get('pred_opravou') or {}).items(), key=lambda x: cr((0, x[1][1]))) if varianta == 'hlavní' else ():  # katalog 165
            radky.append(dict(spol, varianta='původní (před opravou)', radek=radek, klic=k, popis=_popis(vyk, k), hodnota_tis=v, jistota=j, vzorec=vz,
                              kontroly=f'ROZPOR s minulým obdobím v {h_t1["soubor"]}: platí novější číslo', poznamka=' | '.join(([p] if p else []) + c['poznamky'])))
        for k, (v, radek) in sorted((c.get('rozpor_t1') or {}).items(), key=lambda x: cr((0, x[1][1]))) if varianta == 'hlavní' and (rok, vyk, ent) not in nepouzite else ():  # katalog 190
            radky.append(dict(dict(spol, **zdr(h_t1)), varianta='nepoužitá oprava (výkaz t+1)', radek=radek, klic=k, popis=_popis(vyk, k), hodnota_tis=v, jistota='nizka',
                              kontroly=t1.get(k, ''), poznamka=' | '.join(h_t1['poznamky'])))
        for k, (v, radek, o, p, j) in sorted((c.get('z_puvodni') or {}).items(), key=lambda x: cr((0, x[1][1]))) if varianta == 'hlavní' else ():  # katalog 155, 181
            radky.append(dict(spol, varianta=varianta, radek=radek, klic=k, popis=_popis(vyk, k), hodnota_tis=v, jistota=j, kontroly='', poznamka=p,
                              obdobi_ve_zdroji='běžné', zdroj=o['zdroj'], soubor=o['soubor'], strana=o['strana'], metoda=o['metoda'], jednotky_zdroje=o['jednotky']))
    radky += duvody_nesouctu(radky)
    uplnost = _uplnost(ico, podani, vybrane, docs, xml_bez_vzz, nevydane)
    for x, den in za_mezi:  # katalog 189
        for u in uplnost:
            s = f'stav_{x["vykaz"].lower()}'
            if x['entita'] == 'jednotlivá' and int(u['rok']) == x['rok'] and (x['rok'], x['vykaz'], x['entita']) not in vybrane and x['soubor'] not in u[s]:
                u[s] += f'; minulé období v {x["soubor"]} nevydáno, je za období do {den:%d.%m.%Y}, ne za rok {x["rok"]}'
    for u in uplnost:  # katalog 179 (příklad): rok uvádí jen výkaz t+1 a ten má nejasné jednotky
        for vyk in ('VZZ', 'ROZ'):
            if u[f'stav_{vyk.lower()}'].startswith('výkaz v dokumentech není') and (int(u['rok']), vyk) in bez_jednotek:
                u[f'stav_{vyk.lower()}'] += f'; minulé období v {bez_jednotek[int(u["rok"]), vyk]} nevydáno, jednotky nejasné'
    mam = {int(u['rok']) for u in uplnost}
    for u in uplnost:  # rok bez vlastní závěrky, za který je závěrka t+1: proč se její minulé období nepřevzalo (volající doplní do stavu)
        if int(u['rok']) - 1 in mam: continue
        d = {v: _proc_neprevzato(int(u['rok']) - 1, v, u, minule0, za_mezi, bez_jednotek, docs) for v in ('VZZ', 'ROZ')}
        if any(d.values()): u['minule_neprevzato'] = d
    return radky, uplnost, docs


def _proc_neprevzato(rok, vyk, u, K, za_mezi, bez_jednotek, docs):
    """Proč se za rok bez vlastní závěrky nevydalo minulé období závěrky rok+1; '' = není co říct. Text nesmí obsahovat „nepřečteno“
    ani „prázdný výkaz“: přehled oboru podle nich třídí stav roku, a ten zůstává „žádná závěrka“."""
    uvod = f'; minulé období závěrky {rok + 1} nepřevzato: '
    for x, den in za_mezi:
        if (x['rok'], x['vykaz'], x['entita']) == (rok, vyk, 'jednotlivá'): return uvod + f'v {x["soubor"]} je za období do {den:%d.%m.%Y}'
    if (rok, vyk) in bez_jednotek: return uvod + f'v {bez_jednotek[rok, vyk]} jsou nejasné jednotky'
    c = next((c for c in K if (c['rok'], c['vykaz'], c['entita']) == (rok, vyk, 'jednotlivá') and c['druh'].endswith('minule')), None)
    if c: return uvod + f'čísla v {c["soubor"]} neprošla kontrolami'
    x = next((c for c in K if (c['rok'], c['vykaz'], c['druh']) == (rok + 1, vyk, 'XML-bezne')), None)
    if x: return uvod + f'v {x["soubor"]} je prázdné nebo samé nuly'
    ds = [(d['soubor'], d['vzz' if vyk == 'VZZ' else 'rozv']) for d in docs if d['rok'] == rok + 1 and d.get('vzz' if vyk == 'VZZ' else 'rozv')]
    ok = [(s, r) for s, r in ds if r.get('stav') == 'ok']
    for s, r in ok:
        if r.get('pri') and not any(r['pri'].values()): return uvod + f'v {s} jsou samé nuly'
    if u[f'stav_{vyk.lower()}'].startswith('nepřečteno'): return uvod + ('výsledovka' if vyk == 'VZZ' else 'rozvaha') + f' za rok {rok + 1} se nepřečetla'
    if ok: return uvod + f'sloupec v {ok[0][0]} je prázdný, nebo se nepřečetl spolehlivě'
    return ''


def _popis(vyk, k):
    p = (VZZ_POPIS if vyk == 'VZZ' else ROZ_POPIS).get(k)
    return p or (OSNOVA_POPIS.get((k[:2], int(k[2:])), '') if k[2:].isdigit() else '')


def _podil(c):
    """Podíl přečtených vyplněných řádků výkazu („38/41“); XML má všechny. Prázdné = řádky výkazu nejde spočítat (jiná šablona)."""
    h = c['hodnoty']; n = sum(1 for v, _ in h.values() if v) + sum(1 for k, x in (c.get('podrobne') or {}).items() if x[0] and k not in h) + len(c.get('z_puvodni') or ())
    if c['zdroj'] == 'XML': return f'{n}/{n}'
    if c.get('neurcene') is None or any(t.startswith('POKRAČOVÁNÍ PASIV') for t in c['kontroly']): return ''  # řádky nepřečtené strany nejde spočítat
    return f"{n}/{n + c['neurcene'] + sum(1 for k in c['neprectene'] if k not in h)}"


def _typ_listiny(popis):
    """Typy listin z popisu podání za „[rok]“ (katalog 124): {'rozvaha', 'příloha', 'vzz', …}; None = obecné / neznámé."""
    m = re.search(r'\]\s*(.*)$', popis or '')
    t = ND(m.group(1)) if m else ''
    if not t.strip() or re.search(r'predan|spravce dane|vyrocni|auditor|vztazich|konsolid', t): return None
    if re.search(r'bez\s+vykazu\s+zisku', t): return {'rozvaha', 'bez VZZ'} if re.search(r'rozvah', t) else {'bez VZZ'}
    typy = set()
    if re.search(r'\bvzz\b|\bvzaz\b|\bvz\b|vykaz|zisk|vysledovk', t): typy.add('vzz')
    if re.search(r'rozvah|\br\b', t): typy.add('rozvaha')
    if re.search(r'prilo|\bpr\b|\bp\b', t): typy.add('příloha')
    zbytek = re.sub(r'\bvzz\b|\bvzaz\b|\bvz\b|vykaz\w*|zisk\w*|ztrat\w*|vysledovk\w*|rozvah\w*|\br\b|prilo\w*|\bpr\b|\bp\b|'
                    r'\bk\b|\buz\b|\ba\b|\bvc\b|\bvcetne\b|[\W\d_]+', ' ', t).strip()
    return typy if typy and not zbytek else None


def _maly_rozdil(h):
    """Katalog 265 (příklad: OCR 3 místo 5, tržby 5): tolerance ±2 je na zaokrouhlení tisíců, ne na výsledovku, kde je 2 velká část
    největšího čísla – tam je rozdíl chyba čtení. True = součet nevychází přesně a rozdíl je víc než 10 % největšího řádku."""
    from .cteni import ident_ok
    full = {k: h.get(k, 0) for k in ('I', 'II', 'A', 'B', 'C', 'D', 'E', 'E1', 'III', 'F', 'P')}; m = max(abs(x) for x in full.values())
    return m < 20 and not ident_ok(full, int(0.1 * m))


def _jen_financni(per, nv):
    """Katalog 259 (příklad: firma bez provozu, jen bankovní poplatky 3): provozní řádky mají výslovné nuly a závěr výsledovky
    finanční VH → před zdaněním → po zdanění → za období vychází přesně a není nulový."""
    if any(per.values()) or not {'I', 'A', 'P'} <= set(per) or not all(isinstance(nv.get(k), int) for k in ('FIN', 'PRED', 'PO', 'VH')): return False
    return bool(nv['VH']) and nv['PRED'] == nv['FIN'] and nv['PO'] == nv['PRED'] - (nv.get('DAN') or 0) and nv['VH'] == nv['PO'] - (nv.get('ROZD') or 0)


def _proc_neni_nulova(r):
    nn = r.get('nenulove')
    if nn: return 'ale finanční část nebo závěr má čísla (' + ', '.join(map(str, nn[:4])) + (' …' if len(nn) > 4 else '') + ')'
    return 'řádek VH za účetní období nenalezen, nulovost nejde doložit'


def _stav_neprecteno(vyk, ds):
    """Důvod, proč výkaz za rok není přečtený. Nikdy „chybí“ – jen ověřená nepřítomnost má vlastní stav."""
    key = 'vzz' if vyk == 'VZZ' else 'rozv'
    if not ds: return 'bez dokumentu za tento rok'
    ok = [d for d in ds if d['trideni'].get('stav_souboru') in (None, 'ok')]
    if not ok:
        return 'nepřečteno – ' + '; '.join(dict.fromkeys(d['trideni']['stav_souboru'] for d in ds))
    ds = ok  # nečitelný soubor vedle čitelného nerozhoduje o důvodu
    if vyk == 'VZZ' and any(d.get('nulova_vzz') for d in ds): return 'VZZ podána – nulový výkaz'
    # katalog 188: jiný druh závěrky se pojmenuje, „nesedí aktiva = pasiva“ by ukazovalo na chybu čtení
    if any(d['trideni'].get('ifrs') for d in ds) and not any((d.get(k) or {}).get('stav') == 'ok' for d in ds for k in ('vzz', 'rozv')):
        return 'nepřečteno – závěrka podle IFRS (nemá řádky české vyhlášky, čtečka ji zatím nepodporuje)'
    if any((d.get(key) or {}).get('sablona') == 'neziskova_504' and d[key].get('stav') != 'ok' for d in ds) and not any((d.get(key) or {}).get('stav') == 'ok' for d in ds):
        return 'nepřečteno – neziskový tiskopis (vyhláška 504/2002; čtečka ho zatím nepodporuje)'
    # katalog 107: dokument výslovně uvádí, že VZZ nezveřejňuje (§ 21a odst. 9) – a žádná strana nenese tabulku VZZ
    if vyk == 'VZZ' and any(d['trideni'].get('vzz_nezverejnena') for d in ds) and not any(d.get(key) for d in ds):
        return 'VZZ nezveřejněna (dokument uvádí § 21a odst. 9 zákona o účetnictví – mikro / malá jednotka bez auditu)'
    # katalog 106: tiskopis VZZ s popisky bez hodnot – jen z textové vrstvy dobré kvality je to důkaz (OCR mohlo čísla ztratit)
    for d in ds:
        r = d.get(key)
        if vyk == 'VZZ' and r and r.get('nulove_bezne') and r.get('zdroj') == 'text' and not r.get('kvalita_textu_nizka'):
            vh = r.get('vh_bezne')
            if vh == 0: return 'VZZ podána – nulový výkaz (běžné období jen nuly, VH 0; minulé období vyplněné)'
            if vh is None: return 'nepřečteno – provozní část běžného období nulová, VH nezjištěn'
            return f'nepřečteno – VZZ podána, provozní část běžného období nulová, VH {vh} (jen finanční / ostatní část)'
        if r and r.get('bez_cisel') and vyk == 'VZZ' and r.get('vh_dukaz') is None:  # katalog 163
            return 'nepřečteno – provozní část výsledovky bez čísel, ' + _proc_neni_nulova(r)
        if r and r.get('bez_cisel'):
            if r.get('zdroj') == 'text' and not r.get('kvalita_textu_nizka'):
                return ('VZZ' if vyk == 'VZZ' else 'Rozvaha') + ' podána – prázdný výkaz (tiskopis bez čísel' + (', jen nuly)' if r.get('nul') else ')')
            return 'nepřečteno – výkaz bez čitelných čísel (OCR; sken k ověření)'
    for d in ds:
        if d.get('duvod'): return d['duvod']
    for d in ds:
        r = d.get(key)
        if r and r.get('stav') == 'ok' and vyk == 'VZZ' and r.get('sablona') not in PODPOROVANE_VZZ:
            return f"nepřečteno – šablona {r.get('sablona')} (čtečka ji zatím nepodporuje)"
    for d in ds:
        if (d.get('duvody') or {}).get(vyk): return d['duvody'][vyk]
    for d in ds:
        r = d.get(key)
        if r and r.get('stav') == 'ok':  # přečteno, ale neprošlo validací po převodu (např. nulový výkaz)
            return 'nepřečteno – výkaz přečten, ale neprošel validací'
        if r and r.get('stav') != 'ok': return f"nepřečteno – {r.get('stav')} (chyba čtení nebo vada výkazu)"
    # katalog 126: výkaz tohoto druhu v dokumentech je, ale patří jiné firmě (omylem založená listina)
    ciz = sorted({c['ico'] for d in ds for c in d['trideni'].get('cizi_firma') or [] if key in c['vykaz']})
    if ciz: return f'nepřečteno – výkaz jiné firmy (IČO {", ".join(ciz)})'
    # katalog 124 (vision dávka 3: příklad): typy listin z popisů podání. Všechna podání roku jsou typovaná („[2020]
    # rozvaha“, „[2020] příloha“), žádné není VZZ a žádná strana nenese tabulku ani titulek VZZ → VZZ nepodána, i když
    # sken nejde celý ověřit. Obecné podání („účetní závěrka [2020]“, „předána prostřednictvím správce daně“) = nerozhodnuto.
    typy = [_typ_listiny(d.get('popis', '')) for d in ds]
    # katalog 132: titulek v samostatné příloze bez tabulky (kapitola komentáře „Výkaz zisku a ztráty“, příklad) není výkaz
    titulek = any(set(d['trideni'].get('vzz_titulek') or []) - set((d['trideni'].get('vzz_titulek_bez_tabulky') or []) if t == {'příloha'} else [])
                  for d, t in zip(ds, typy))
    if vyk == 'VZZ' and not any(d.get(key) for d in ds) and any(d['trideni'].get('vzz_jen_zahlavi') and t == {'vzz'} for d, t in zip(ds, typy)):
        return 'VZZ podána – prázdný výkaz (jen záhlaví tiskopisu, bez řádků)'
    if vyk == 'VZZ' and not any(d.get(key) for d in ds) and not titulek:
        if typy and None not in typy and not any('vzz' in t for t in typy) and any('rozvaha' in t or 'bez VZZ' in t for t in typy):
            return 'VZZ nepodána (podle popisů podání: ' + ', '.join(sorted(set().union(*typy))) + ')'
    # katalog 120: OCR některé strany narazilo na časový limit → výkaz mohl být právě tam
    lim = next((c for d in ds for c in (d['trideni'].get('chyby_ocr') or []) if 'časový limit' in c), None)
    if lim: return f'nepřečteno – časový limit OCR ({lim})'
    obraz = any(d['trideni'].get('strany_obraz') and not d['trideni'].get('ocr_stran') for d in ds)
    if obraz: return 'nepřečteno – sken bez OCR'
    if vyk == 'VZZ' and any(d['trideni'].get('vzz_jen_financni') for d in ds):  # katalog 163
        return 'nepřečteno – výsledovka má řádky jen ve finanční části (čtečka tento tvar nepodporuje)'
    if vyk == 'VZZ' and titulek: return 'nepřečteno – titulek VZZ bez čitelné tabulky'
    # katalog 108: strany přečtené OCR v dobré kvalitě nebo prázdné už nejsou „nekvalitní“; OCR vynechané strany ano
    nizka = any((set(d['trideni'].get('strany_nizka_kvalita') or []) | set(d['trideni'].get('strany_obraz') or []))
                - set(d['trideni'].get('strany_pokryte_ocr') or []) or d['trideni'].get('ocr_vynechano_stran') for d in ds)
    pres_ocr = any(d['trideni'].get('strany_pokryte_ocr') for d in ds)
    if vyk == 'VZZ' and any(re.search(r'rozvaha\s*\+\s*p', d.get('popis', ''), re.I) for d in ds) and not nizka:
        return 'VZZ nepodána (podle popisu podání; text dokumentu celý čitelný)'
    # katalog 133 (příklad bledý sken, příklad prázdná aktiva): popis podání výkaz jmenuje, nebo strana nese řádky
    # rozvahy → nikdy „není“, i když je text čitelný
    druh = 'vzz' if vyk == 'VZZ' else 'rozvaha'
    jm = [d.get('popis', '') for d, t in zip(ds, typy) if t and druh in t and 'bez VZZ' not in t]
    st_r = [f"{d.get('soubor', '?')} s.{','.join(map(str, s))}" for d, t in zip(ds, typy) if vyk == 'ROZ' and t != {'příloha'}
            for s in [sorted(set(d['trideni'].get('strany_rozv') or []) | set(d['trideni'].get('rozv_stopa_ocr') or []))] if s]
    if not nizka and (jm or st_r) or st_r and any(d['trideni'].get('rozv_stopa_ocr') for d in ds):  # příklad: rozvaha je na s. 1, „neověřená“ byla jen s. 2 s výsledovkou
        return ('nepřečteno – výkaz v dokumentu je (' + ('podle popisu podání „' + jm[0] + '“' if jm and not nizka else 'strana ' + '; '.join(st_r))
                + '), ale součty se nepodařilo přečíst (nečitelný nebo neúplně vyplněný)')
    if not nizka and pres_ocr:
        return 'výkaz v dokumentech není (strany bez textu přečteny OCR nebo prázdné, žádná strana výkazu)'
    if not nizka: return 'výkaz v dokumentech není (text všech stran čitelný, žádná strana výkazu)'
    neov = '; '.join(f"{d.get('soubor', '?')} s.{','.join(map(str, sorted((set(d['trideni'].get('strany_nizka_kvalita') or []) | set(d['trideni'].get('strany_obraz') or [])) - set(d['trideni'].get('strany_pokryte_ocr') or []))))}"
                     for d in ds if (set(d['trideni'].get('strany_nizka_kvalita') or []) | set(d['trideni'].get('strany_obraz') or [])) - set(d['trideni'].get('strany_pokryte_ocr') or []))
    return 'nepřečteno – strana výkazu nenalezena (sken nebo nekvalitní textová vrstva' + (f'; neověřené strany: {neov})' if neov else ')')


def _roky_v_popisu(p):
    """Víceleté podání (katalog 116, ověření oboru F): „účetní závěrka [2020] 2018, 2019, 2020“ → {2018, 2019, 2020}."""
    m = re.search(r'\]\s*((?:(?:19|20)\d{2}\s*,\s*)+(?:19|20)\d{2})\b', p.get('popis', ''))
    return {int(y) for y in re.findall(r'\d{4}', m.group(1))} if m else set()


def _proc_chybi_vh(c):
    if c['zdroj'] == 'XML': return 'XML řádek 55 neuvádí'
    return c.get('vh_duvod') or 'řádky 48–55 neprošly součty'


def _stav_jinam(rok, ds):
    """Podání vedené pod rokem `rok`, které se podle data ve výkazu zařadilo k jinému roku."""
    d = ds[0]; kon = (d.get('obdobi') or (None, None))[1]
    if kon and d['rok'] > rok: return f"bez dokumentu za tento rok (podání [{rok}] {d['soubor']} je závěrka k {kon:%d.%m.%Y}, viz rok {d['rok']})"
    return f"nepřečteno – podání [{rok}] {d['soubor']} má ve výkazu datum roku {d['rok']} a zařadilo se k němu; ověř rok"


def _uplnost(ico, podani, vybrane, docs, xml_bez_vzz=(), nevydane={}):
    vicelete = {y: p for p in podani for y in _roky_v_popisu(p) if y != p['rok']}
    roky = sorted({p['rok'] for p in podani} | {k[0] for k in vybrane if k[2] == 'jednotlivá'} | {k[0] for k, d in nevydane.items() if d} | set(vicelete))
    byrok = defaultdict(list)
    for d in docs: byrok[d['rok']].append(d)
    out = []
    for rok in roky:
        row = dict(ico=ico, rok=rok)
        for vyk in ('VZZ', 'ROZ'):
            c = vybrane.get((rok, vyk, 'jednotlivá'))
            if c:
                row[f'radky_{vyk.lower()}'] = _podil(c)
                row[f'stav_{vyk.lower()}'] = 'přečteno – ' + c['zdroj'] + (' (minulé období výkazu t+1)' if c['druh'].endswith('minule') else '')
                if vyk == 'ROZ' and 'AKT' not in c['hodnoty'] and 'PAS' in c['hodnoty']:
                    row['stav_roz'] += ' – jen pasiva; ' + next((p for p in c['poznamky'] if p.startswith('aktiva nepřečtena')), 'aktiva nepřečtena')
                if any(t.startswith('POKRAČOVÁNÍ PASIV') for t in c['kontroly']): row['stav_roz'] += ' – pokračování pasiv na další straně nepřečteno'
                if vyk == 'VZZ' and 'VH' not in c['hodnoty']: row['stav_vzz'] += f' – chybí VH ({_proc_chybi_vh(c)})'  # katalog 141
                row[f'soubor_{vyk.lower()}'] = c['soubor'] + (f" s.{c['strana']}" if c['strana'] else '')
                row[f'jistota_{vyk.lower()}'] = min(c['jistota'].values(), key=['nizka', 'stredni', 'vysoka'].index) if c['jistota'] else ''
            elif (rok, vyk, 'konsolidovaná') in vybrane:  # nález 7: přečteno, ale jen za skupinu
                st = 'jen konsolidovaná závěrka (výkaz skupiny je ve výstupu s entitou konsolidovaná)'
                row[f'stav_{vyk.lower()}'] = st
                row[f'soubor_{vyk.lower()}'] = vybrane[(rok, vyk, 'konsolidovaná')]['soubor']
                row[f'jistota_{vyk.lower()}'] = ''
            elif rok in vicelete and not byrok.get(rok):
                p = vicelete[rok]
                st = (f'nepřečteno – víceleté podání [{p["rok"]}] obsahuje i rok {rok} (víc závěrek v jednom PDF; '
                      'dělení PDF zatím nepodporováno)')
                row[f'stav_{vyk.lower()}'] = st
                row[f'soubor_{vyk.lower()}'] = ' '.join(os.path.basename(s) for s in p['soubory'])
                row[f'jistota_{vyk.lower()}'] = ''
            else:
                st = nevydane.get((rok, vyk)) or _stav_neprecteno(vyk, byrok.get(rok, []))
                if vyk == 'VZZ' and rok in xml_bez_vzz and not st.startswith('nepřečteno – šablona'):
                    st = 'VZZ nepodána (XML podání obsahuje jen rozvahu)' + ('' if not st.startswith('nepřečteno') else '; PDF: ' + st)
                row[f'stav_{vyk.lower()}'] = st
                jinam = [d for d in docs if d.get('rok_podani') == rok and d['rok'] != rok] if st == 'bez dokumentu za tento rok' else []
                if jinam: st = row[f'stav_{vyk.lower()}'] = _stav_jinam(rok, jinam)  # katalog 194: soubor nesmí zmizet beze slova
                row[f'soubor_{vyk.lower()}'] = ' '.join(d['soubor'] for d in byrok.get(rok, []) or jinam)
                row[f'jistota_{vyk.lower()}'] = ''
        row['konsolidace'] = int(any(k[0] == rok and k[2] == 'konsolidovaná' for k in vybrane))
        # katalog 161: soubor, který nejde otevřít, se hlásí vždy; „výkaz v dokumentech není“ se s ním nedá tvrdit
        zav = [d for d in byrok.get(rok, []) if d['trideni'].get('stav_souboru') not in (None, 'ok')]
        row['neprectene_soubory'] = '; '.join(dict.fromkeys(f"{d['soubor']} – {d['trideni']['stav_souboru']}" for d in zav))
        for vyk in ('vzz', 'roz') if zav else ():
            if row[f'stav_{vyk}'].startswith('výkaz v dokumentech není'):
                row[f'stav_{vyk}'] = ('nepřečteno – výkaz může být v souboru, který nejde otevřít (' + row['neprectene_soubory'] + '); v ostatních dokumentech není')
        out.append(row)
    return out
