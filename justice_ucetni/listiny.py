"""Listiny firem na disku: co ve složce <data>/sl/<IČO>/ je a co z toho se vezme pro zvolené roky. Bez sítě.

Složka má buď index.json {"ico", "docs": [{"rok", "popis", "datum", "soubory": [...]}], "vsechny_roky": [...]}, nebo jen ručně
uložené soubory. Bez indexu se rok bere z názvu souboru (index_ze_souboru). Pole vsechny_roky = roky všech listin firmy ve
Sbírce; jen s ním se dá o chybějícím roce říct „ve Sbírce není“, jinak je to „není ve složce“.
"""
import json, os, re

PRIPONY = ('.pdf', '.xml', '.zip', '.xhtml', '.ole')
VEDLEJSI = ('.json', '.part', '.tmp', '.ini', '.db')   # soubory programu a systému, o těch se nemluví
CHYBI = 've složce <data>/sl/<IČO>/ nejsou žádné listiny'


def patri_do_vyberu(rok_podani, popis, roky):
    """Vzít listinu pro účetní roky `roky` (rok = rok KONCE období, katalog 128)? „[2020]“ ve Sbírce je jen rok, pod kterým je
    listina vedená: závěrka k 31. 3. 2021 bývá [2020] (příklad), opožděná [2022]. Proto zásoba yearFrom−1 až yearTo+2 (týž
    rozsah posunu přijímá pipeline). S datem v popisu („k 31.3.2021“) se rozhoduje podle něj; i závěrka roku t+1 se bere, její
    minulé období opravuje rok t. Listina vedená přímo pod zvoleným rokem se bere vždy. Konečný filtr = až po přečtení."""
    from . import obdobi
    if roky is None: return True
    if not rok_podani: return False
    if rok_podani in roky: return True
    d = obdobi.z_popisu(popis)
    if d and -2 <= d.year - rok_podani <= 1: return rok_uzitecny(d.year, roky)
    return any(-1 <= rok_podani - y <= 2 for y in roky)


def rok_uzitecny(rok, roky):
    """Závěrka se známým koncem období v roce `rok` přispěje k `roky`: je to zvolený rok, nebo rok po něm (minulé období)."""
    return rok in roky or rok - 1 in roky


def jen_uzitecne_soubory(soubory, roky):
    """Podání, jehož XML má známý konec období mimo zvolené roky: PDF / ZIP už nic nepřidá (jen OCR) → zůstane jen XML
    (levné, dokládá hospodářský rok firmy). Bez XML beze změny."""
    from . import xml_fs
    r = set()
    for f in soubory:
        if not f.lower().endswith('.xml'): continue
        try: x = xml_fs.nacti(f)
        except Exception: x = None
        if x and x.get('rok'): r.add(x['rok'])
    if not r or any(rok_uzitecny(y, roky) for y in r): return list(soubory)
    return [f for f in soubory if f.lower().endswith('.xml')]


def rok_ze_jmena(jmeno):
    """Rok z názvu souboru: na začátku („2023_1_0.pdf“, „2023 rozvaha.pdf“), jinak jediný rok v názvu mimo data a delší čísla.
    „PRILOHA9-12-2025.PDF“ nese datum podání, ne rok závěrky → None."""
    t = os.path.splitext(jmeno)[0]
    m = re.match(r'(?:19|20)\d\d(?!\d)', t)
    if m: return int(m.group())
    t = re.sub(r'\d{1,2}[-._ ]+\d{1,2}[-._ ]+(?:19|20)\d\d(?!\d)|(?<!\d)(?:19|20)\d\d[-._ ]\d{1,2}[-._ ]\d{1,2}(?!\d)', ' ', t)
    r = {int(x) for x in re.findall(r'(?<!\d)(?:19|20)\d\d(?!\d)', t)}
    return r.pop() if len(r) == 1 else None


def _soubory(d):
    return sorted(f for f in os.listdir(d) if not f.startswith(('.', '~')) and not f.lower().endswith(VEDLEJSI))


def index_ze_souboru(d):
    """Index ručně uložené složky (nikam se nezapisuje). „<rok>_<listina>_<cokoli>“: stejný rok a číslo listiny = soubory jednoho
    podání (XML a PDF téže závěrky), jinak je každý soubor samostatná listina. XML bez roku v názvu ho má v obsahu."""
    from . import xml_fs
    docs = {}
    for f in _soubory(d):
        if not f.lower().endswith(PRIPONY) or os.path.isdir(os.path.join(d, f)): continue
        rok = rok_ze_jmena(f)
        if not rok and f.lower().endswith('.xml'):
            try: rok = (xml_fs.nacti(os.path.join(d, f)) or {}).get('rok')
            except Exception: rok = None
        if not rok: continue  # ohlásí nezarazene()
        m = re.match(r'(\d{4}_\d+)_', f)
        docs.setdefault(m.group(1) if m else f, dict(rok=rok, popis='', datum='', soubory=[]))['soubory'].append(f)
    return dict(ico=os.path.basename(os.path.normpath(d)), docs=list(docs.values()), err=None)


def nacti_index(d):
    """index.json složky firmy, bez něj index podle názvů souborů; None = složka není, je prázdná nebo je z přerušeného stahování."""
    f = os.path.join(d, 'index.json')
    if os.path.exists(f):
        with open(f, encoding='utf-8-sig') as fh: return json.load(fh)
    if not os.path.isdir(d) or os.path.exists(os.path.join(d, 'index.chyba.json')) or not _soubory(d): return None
    return index_ze_souboru(d)


def nezarazene(d, idx):
    """Důvody, proč se některé soubory ve složce firmy nečtou (nesmí se vynechat potichu)."""
    if not idx or not os.path.isdir(d): return []
    mam = {s for z in idx.get('docs') or [] for s in z.get('soubory') or []}; out = []
    s_indexem = os.path.exists(os.path.join(d, 'index.json'))
    if not s_indexem and os.path.exists(os.path.join(d, 'index.chyba.json')): return []
    for f in _soubory(d):
        if f in mam: continue
        if os.path.isdir(os.path.join(d, f)): duvod = 'podsložka, soubory patří přímo do složky firmy'
        elif not f.lower().endswith(PRIPONY): duvod = 'nepodporovaný typ souboru (čte se PDF, XML a ZIP)'
        elif s_indexem: duvod = 'není uvedený v index.json'
        else: duvod = 'z názvu není poznat rok závěrky, přejmenovat na <rok>_<název>'
        out.append(f'soubor {f} se nečte – {duvod}')
    out += [f'soubor {s} z index.json ve složce není' for s in sorted(mam) if not os.path.exists(os.path.join(d, s))]
    return out


class JenStazene:
    """Zdroj listin bez sítě: čte jen <cil>/<ICO>/, nic se nestahuje. duvod_i_u_let: důvod se přidá i k rokům, které v indexu chybí."""

    def __init__(self, cil, duvod='není ve stažených datech (běh bez stahování)', duvod_i_u_let=False):
        self.cil, self.duvod, self.duvod_i_u_let = cil, duvod, duvod_i_u_let

    def stahni(self, ico, roky=None):
        idx = nacti_index(os.path.join(self.cil, ico))
        if idx is None: return dict(ico=ico, docs=[], err=self.duvod)
        # listina ve Sbírce je, jen se dřív nestáhla (užší roky): nesmí z ní být „žádná závěrka ve Sbírce“
        mam = {z.get('rok') for z in idx.get('docs', [])}
        t = 'listina ve Sbírce je, ale není ve stažených datech' + (f'; {self.duvod}' if self.duvod_i_u_let else '')
        idx['docs'] = idx.get('docs', []) + [dict(rok=y, popis='', soubory=[], nestazeno=[t])
                                             for y in idx.get('vsechny_roky') or [] if y not in mam and patri_do_vyberu(y, '', roky)]
        return idx
