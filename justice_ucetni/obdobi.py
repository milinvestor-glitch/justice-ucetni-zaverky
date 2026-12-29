"""Účetní období PDF výkazu a hospodářský rok (katalog 128).

Rok výkazu = rok KONCE účetního období (stejně jako u XML: d_uv), ne rok, pod kterým je listina vedená:
příklad „účetní závěrka [2020] k 31.3.2021“, XML téže firmy k 31. 3. 2022 = rok 2022.
Bere se jen úplné datum s posledním dnem měsíce; „předána prostřednictvím správce daně … k 06.10.2025“ je datum předání."""
import re, datetime as _dt
from .text import ND

_D = r'(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*((?:19|20)\d\d)(?!\d)'
_DATA = re.compile(r'(?<![\d.])' + _D)
_KE = re.compile(r'(?<!sestaveno )(?<!sestavena )(?:\bk|\bke\s+dni\s*:?|rozvahovy\s+den\s*:?)\s*' + _D)
_RAMECKY = re.compile(r'\bk[\s.]+((?:\d[\s.]+){7}\d)(?![\s.]*\d)')  # tiskopis: každá číslice data ve vlastním rámečku


_NENI_KONEC = re.compile(r'predan|spravce\s+dane|zahajovac|sestaven')


def _den(d, m, r):
    try: return _dt.date(int(r), int(m), int(d))
    except ValueError: return None


def konec_mesice(d): return bool(d) and (d + _dt.timedelta(days=1)).day == 1


def rocni(od, do): return bool(od and do) and 350 <= (do - od).days <= 380


def z_popisu(popis):
    """Konec období z popisu podání („[2020] rozvaha + příloha k 31.8.2020“); nejednoznačné / zahajovací rozvaha → None."""
    t = ND((popis or '').split(']', 1)[-1])
    if _NENI_KONEC.search(t): return None
    dny = {d for d in (_den(*m.groups()) for m in _KE.finditer(t)) if konec_mesice(d)}
    return dny.pop() if len(dny) == 1 else None


def vzor_rejstriku(podani):
    """podani: [(rok podání, popis, datum)] všech listin firmy → (měsíc konce období, konec − rok podání), nebo None. Jen když popisy
    aspoň dvou různých let shodně uvádějí konec mimo prosinec a se stejným posunem (katalog 198)."""
    d = {(rok, z_popisu(p)) for rok, p, _ in podani if rok}
    d = {(k.month, k.year - rok, k.year) for rok, k in d if k and k.month != 12}
    vz = {x[:2] for x in d}
    return vz.pop() if len(vz) == 1 and len(d) >= 2 else None


def z_rejstriku(rok, popis, datum, vzor):
    """Konec období podání, jehož popis ho výslovně neuvádí: datum listiny v rejstříku nebo „- 31.3.2026“ na konci popisu. Samo o sobě
    to důkaz není (příklad: období do 30. 6., v rejstříku 31. 12.; příklad: datum o rok vedle), platí jen ve shodě se vzorem firmy."""
    t = ND((popis or '').split(']', 1)[-1])
    if not vzor or not rok or _NENI_KONEC.search(t): return None
    m = re.search(r'[-–]\s*' + _D + r'\s*$', t); n = _DATA.match((datum or '').strip())
    dny = {d for d in (_den(*x.groups()) for x in (m, n) if x) if konec_mesice(d) and (d.month, d.year - rok) == vzor}
    return dny.pop() if len(dny) == 1 else None


def ze_strany(t, ramecky=True):
    """(od | None, konec) z textu (ND) strany výkazu, nebo None. „od … do …“ (data smějí stát mimo popisky), pak „k / ke dni“."""
    dny = {d for d in (_den(*m.groups()) for m in _DATA.finditer(t)) if d}
    if re.search(r'\bod\b', t) and re.search(r'\bdo\b', t):
        dvoj = [(a, b) for a in dny for b in dny if a.day == 1 and konec_mesice(b) and rocni(a, b)]
        if len(dvoj) == 1: return dvoj[0]
    ke = {d for d in (_den(*m.groups()) for m in _KE.finditer(t)) if konec_mesice(d)}
    if ramecky:
        for m in _RAMECKY.finditer(t):
            c = re.sub(r'\D', '', m.group(1)); d = _den(c[:2], c[2:4], c[4:])
            if konec_mesice(d) and 1990 < d.year < 2100: ke.add(d)
    return (None, ke.pop()) if len(ke) == 1 else None


def zacatek(texty, konec):
    """Začátek účetního období končícího dnem `konec`, když NENÍ roční: „běžné účetní období od 01.01.2021 do 30.06.2022“ kdekoli
    v dokumentu (i v příloze). Slovo „období“ těsně před daty, jediný začátek, nejvýš 2 roky; roční období nebo rozpor → None."""
    if not konec: return None
    od = set()
    for t in texty:
        for m in re.finditer(r'obdobi[^\d]{0,40}?\bod\s*:?\s*' + _D + r'\s*(?:do|-|–)\s*:?\s*' + _D, t):
            a, b = _den(*m.groups()[:3]), _den(*m.groups()[3:])
            if a and b == konec and a < b: od.add(a)
    a = od.pop() if len(od) == 1 else None
    return a if a and not rocni(a, konec) and (konec - a).days <= 740 else None


def z_vykazu(texty):
    """texty: [(text strany ND, z OCR?)]. Shodný konec na všech stranách výkazů, které ho nesou; rozpor stran → None."""
    nal = [x for x in (ze_strany(t, not ocr) for t, ocr in texty) if x]
    if len({k for _, k in nal}) != 1: return None
    return next((x for x in nal if x[0]), nal[0])


def nekalendarni(obdobi, popisy=()):
    """Firma prokazatelně nemá kalendářní účetní rok: aspoň jedno celoroční období končící mimo prosinec (XML zdobd_od–d_uv,
    „od … do“ ve výkazu), nebo aspoň dva různé roky s týmž koncem mimo prosinec. Jediné „k 31.5.2021“ = mimořádná závěrka."""
    if any(rocni(od, do) and do.month != 12 and konec_mesice(do) for od, do in obdobi): return True
    mes = {}
    for d in [do for _, do in obdobi if do] + [z_popisu(p) for p in popisy]:
        if d and d.month != 12 and konec_mesice(d): mes.setdefault(d.month, set()).add(d.year)
    return any(len(r) >= 2 for r in mes.values())
