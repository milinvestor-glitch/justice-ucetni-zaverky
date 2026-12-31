"""Třídění dokumentu před čtením (metodika: nejdřív typ, pak čtení).

Pro každé PDF: stav souboru (ok / zaheslované / poškozené), vrstva každé strany (text / obraz / prázdná),
skóre kvality textu, kandidátní strany VZZ a rozvahy (tolerantní značky + kotva na čísla řádků), šablona
(podnikatel 2016 / před 2016 / nezisková 504 / banka / pojišťovna / konsolidace / IFRS / účelové členění / opis DP),
typ dokumentu (účetní závěrka / výroční zpráva / příloha / jiný), jednotky, rozvahové dny (více závěrek v PDF, výkaz za jiný rok),
rotace stran a „mikro“ jen jako příznak (chyba 15).
"""
import re
from collections import Counter
from . import pdf as _pdf
from .text import ND, skore_kvality, PRAH_KVALITY
from .jednotky import z_hlavicky, z_desetinnych

VZZ_ZN = [r'konov\w*\W{0,3}\s*s\W?\s?potr', r'provozn\w*\W{0,3}\s*\W?v?\W?\s?sledek', r'zisku\s+a\s+ztr', r'osobn\w*\s+n\w{0,2}klad',
          r'trzb\w*\s+z\w?\s+prodej', r'naklad\w*\s+urok']
ROZ_ZN = [r'aktiva\s+celk', r'pasiva\s+celk', r'vlastn\w*\s+kapit', r'ciz\w*\s+zdroj', r'dlouhodob\w*\s+majet', r'ob\w{0,2}zn\w*\s+aktiv', r'\brozvaha\b']
# Šablony (pořadí = priorita)
SABL = [
    # jen titulek; ne věty z přílohy „…která sestavuje konsolidovanou účetní závěrku“, „zahrnuta do konsolidované …“ (příklad)
    ('konsolidace', r'(?<!sestavuje )(?<!nesestavuje )(?<!do )(?<!sestavila )konsolidovan\w*\s+(?:ucetni\s+zaverk|rozvah|vykaz)'),
    # Značky = ŘÁDKY výkazů dané šablony, ne číslo vyhlášky ani zmínka v příloze (ruční kontrola 2026-12-21:
    # „501/2002“ u derivátů, „technické rezervy“ ve výčtu, „výjimka podle IFRS“, překlep „504/2002“ v příloze)
    ('ifrs', r'(?:sestaven\w*|vypracovan\w*)\s+(?:v\s+souladu\s+s|podle)\s+(?:mezinarodnimi\s+standardy\s+ucetniho\s+vykaznictvi|ifrs)|statement of financial position'),
    ('banka', r'pohledavky\s+za\s+nebankovnimi\s+subjekty|pokladni\s+hotovost\w*\s+a\s+vklady\s+u\s+centralnich\s+bank|vynosy\s+z\s+uroku\s+a\s+podobne'),
    ('pojistovna', r'predepsane\s+hrube\s+pojistne|technicky\s+ucet\s+k\s+(?:neživotnimu|nezivotnimu|zivotnimu)'),
    ('neziskova_504', r'vlastni\s+jmeni\s+(?:celkem|a\s+fondy)|jmeni\s+celkem|hlavni\s+cinnost\w*\s+(?:\w+\s+){0,3}hospodarsk'),
    ('podnikatel_pred_2016', r'obchodni\s+marze|pridana\s+hodnota|\bvykony\s+celkem|\bvykony\b.{0,40}\b0?0?4\b'),
    # pozor: „náklady vynaložené na prodané zboží“ je i řádek A.1 druhového členění → nepoužívat jako značku
    ('ucelove_cleneni', r'ucelov\w*\s+clenen|clenen\w*\s+podle\s+funkce|odbytov\w*\s+naklad|spravn\w*\s+naklad|hrub\w*\s+(?:zisk|ztrat|prispev)'),
]
DOKUMENT = [
    ('opis_dp', r'danov\w*\s+prizn|dan\w*\s+z\s+prijm\w*\s+pravnick'),
    ('vyrocni_zprava', r'vyrocn\w*\s+zprav'),
]
# rozvahový den; „sestaveno k“ / „sestavena dne“ je datum SESTAVENÍ (30.3.2023 by přeznačilo výkaz 2022 na 2023 
# ), proto se „k“ za „sestaven[ao]“ nebere
DATUM = re.compile(r'(?:(?<!sestaveno )(?<!sestavena )\bk|\bke\s+dni|\bke\s+dni:|rozvahovy\s+den)\s*:?\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})')


_MESICE = {t: i + 1 for i, x in enumerate(('ledna lednu', 'unora unoru', 'brezna breznu', 'dubna dubnu', 'kvetna kvetnu', 'cervna cervnu', 'cervence cervenci',
                                          'srpna srpnu', 'zari', 'rijna rijnu', 'listopadu', 'prosince prosinci')) for t in x.split()}
_SLOVY = re.compile(r'(\d{1,2})\s*\.\s*(' + '|'.join(sorted(_MESICE, key=len, reverse=True)) + r')\s+(20\d\d)(?!\d)')


def datum_cislem(t):
    """Katalog 223: „ke dni 31. prosince 2024“ → „ke dni 31.12.2024“ (t bez diakritiky, malými písmeny)."""
    return _SLOVY.sub(lambda m: f'{m.group(1)}.{_MESICE[m.group(2)]}.{m.group(3)}', t)


def _jednotky_vykazu(st):
    c = Counter(s['jednotky'] for s in st if s['jednotky'] and (s['vzz'] >= 2 or s['rozv'] >= 2))
    return c.most_common(1)[0][0] if c else None


def _skore(t, pats): return sum(bool(re.search(p, t)) for p in pats)


def strany_text(pages):
    return [ND(' '.join(w[3] for w in ws)) for ws in pages]


def roztrid_strany(pages):
    """Vrstva, kvalita a kandidáti pro každou stranu (slova už načtená)."""
    out = []
    for i, ws in enumerate(pages):
        t = ND(' '.join(w[3] for w in ws))
        s, duv = skore_kvality(ws)
        vrstva = 'prazdna' if not ws else ('obraz' if len(ws) < 15 else 'text')
        out.append(dict(strana=i + 1, vrstva=vrstva, slov=len(ws), kvalita=s, kvalita_duvody=duv,
                        vzz=_skore(t, VZZ_ZN), rozv=_skore(t, ROZ_ZN), jednotky=z_hlavicky(ws) or z_desetinnych(ws),
                        data=sorted({(int(c), int(b), int(a)) for a, b, c in DATUM.findall(datum_cislem(t))})))
    return out


def roztrid(cesta, pages=None, inf=None):
    """Třídění celého PDF. pages = slova (pokud už načtená)."""
    try:
        inf = inf or _pdf.info(cesta)
        pages = pages if pages is not None else _pdf.slova(cesta)
        # Encrypted: yes bývá jen heslo vlastníka (zákaz úprav) – text jde číst; zaheslované = nejde nic vytáhnout
        if inf['zaheslovane'] and not any(pages) and inf['stran'] > 0 and not pages:
            return dict(stav_souboru='zaheslované PDF', strany=[])
    except _pdf.PdfChyba as e:
        return dict(stav_souboru=str(e), strany=[])
    return roztrid_slova(pages, inf)


def roztrid_slova(pages, inf=None):
    """Třídění z už načtených slov (testovatelné bez PDF)."""
    inf = inf or {}
    st = roztrid_strany(pages)
    full = ' '.join(strany_text(pages))
    vrstvy = Counter(s['vrstva'] for s in st)
    nizka = [s['strana'] for s in st if s['vrstva'] == 'text' and s['kvalita'] < PRAH_KVALITY]
    typ_vrstvy = ('sken' if vrstvy.get('text', 0) == 0 else
                  'smisene' if vrstvy.get('obraz', 0) + vrstvy.get('prazdna', 0) else 'text')
    # šablona jen z textu stran výkazů (příloha zmiňuje cizí vyhlášky, IFRS výjimky, technické rezervy …)
    vyk = ' '.join(t for s_, t in zip(st, strany_text(pages)) if s_['vzz'] >= 2 or s_['rozv'] >= 2)
    sablona = next((k for k, p in SABL if re.search(p, vyk)), 'podnikatel_2016' if re.search(r'aktiva\s+celk|zisku\s+a\s+ztr', vyk) else None)
    typ_dok = next((k for k, p in DOKUMENT if re.search(p, full)), None)
    if not typ_dok:
        typ_dok = 'ucetni_zaverka' if any(s['vzz'] >= 2 or s['rozv'] >= 2 for s in st) else (
            'priloha' if re.search(r'priloh\w*\s+(?:k\s+)?ucetni', full) else ('nezname' if typ_vrstvy != 'sken' else 'sken_bez_textu'))
    # rozvahové dny: více různých let na titulních stranách výkazů → více závěrek / výkaz za jiný rok (chyba 31, 32)
    roky = sorted({d[0] for s in st if s['vzz'] >= 2 or s['rozv'] >= 2 for d in s['data'] if d[1] in (12, 6, 3, 9) or d[2] in (30, 31)})
    titul_rozv = sum(1 for t in strany_text(pages) if re.search(r'\brozvaha\b', t) and re.search(r'aktiva\s+celk', t))
    titul_vzz = sum(1 for t in strany_text(pages) if re.search(r'zisku\s+a\s+ztr', t) and re.search(r'provozn\w*\s+\w*sledek', t))
    return dict(stav_souboru='ok', stran=len(pages), typ_vrstvy=typ_vrstvy, sablona=sablona, typ_dokumentu=typ_dok,
                strany_vzz=[s['strana'] for s in st if s['vzz'] >= 2], strany_rozv=[s['strana'] for s in st if s['rozv'] >= 2],
                strany_nizka_kvalita=nizka, strany_obraz=[s['strana'] for s in st if s['vrstva'] != 'text'],
                rotace={k: v for k, v in (inf.get('rotace') or {}).items() if v},
                # jednotky dokumentu jen ze stran VÝKAZŮ – příloha „v Kč“ nesmí přepočítat výkaz v tis.
                jednotky=_jednotky_vykazu(st),
                roky_vykazu=roky, vice_zaverek=int(len(roky) > 2 or ((titul_rozv > 1 or titul_vzz > 1) and len(roky) >= 2)),  # stejný rok 2× = jen rozvaha ve 2 rozsazích (příklad)
                mikro_zmineno=int('mikro' in full), strany=st)
