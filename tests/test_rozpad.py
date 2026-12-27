"""Katalog 154: podrobné řádky výkazu (celá osnova vyhlášky), ověření součty, potvrzení z t+1, nepřečtené řádky."""
import os, sys
sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'overeni')]
from justice_ucetni import rozpad, osnova, pipeline, dokument
from justice_ucetni.strom_xml import STROM
from justice_ucetni.text import PARAM_TEXT, PARAM_OCR

POHL = [('C. Oběžná aktiva', 500, 400), ('C.II. Pohledávky', 300, 250), ('C.II.2. Krátkodobé pohledávky', 300, 250),
        ('C.II.2.1. Pohledávky z obchodních vztahů', 200, 150), ('C.II.2.4. Pohledávky - ostatní', 100, 100),
        ('C.II.2.4.3. Stát - daňové pohledávky', 60, 100), ('C.II.2.4.6. Jiné pohledávky', 40, 0),
        ('C.IV. Peněžní prostředky', 200, 150), ('C.IV.1. Peněžní prostředky v pokladně', 20, 30), ('C.IV.2. Peněžní prostředky na účtech', 180, 120)]
KOT = {'cur': {'C_OBEZNA': 500}, 'pri': {'C_OBEZNA': 400}}


def slova(rad, xs=(400, 480)):
    ws = []
    for i, (p, *h) in enumerate(rad):
        x = 20
        for t in p.split(): ws.append((x, 50 + i * 12, x + 4.5 * len(t), t)); x += 4.5 * len(t) + 3
        for v, xr in zip(h, xs):
            if v is not None: ws.append((xr - 5 * len(str(v)), 50 + i * 12, xr, str(v)))
    return ws


def cti(rad, zn=KOT, vyk='ROZ', ocr=False, dalsi=()):
    c = [rozpad.precti(vyk, [(slova(r), PARAM_TEXT)], zn) for r in (rad,) + tuple(dalsi)]
    return {p: rozpad.spoj(vyk, [x[p] for x in c], zn[p], ocr) for p in ('cur', 'pri')}


def zmen(i, *h): return [(p, *(h if j == i else v)) for j, (p, *v) in enumerate(POHL)]


def test_c154_podrobne_radky_overene_souctem():
    o = cti(POHL)
    assert o['cur']['UA', 72] == (20, 'soucet') and o['cur']['UA', 58] == (200, 'soucet') and o['cur']['UA', 64] == (60, 'soucet')
    assert o['pri']['UA', 73] == (120, 'soucet') and o['cur']['UA', 37] == (500, 'hlavní')


def test_c154_stejny_popisek_dve_casti():
    # „Pohledávky z obchodních vztahů“ je v dlouhodobých (48) i krátkodobých (58): rozhodne pořadí a označení
    r = POHL[:2] + [('C.II.1. Dlouhodobé pohledávky', 90, 90), ('C.II.1.1. Pohledávky z obchodních vztahů', 90, 90)] + [('C.II.2. Krátkodobé pohledávky', 210, 160),
         ('C.II.2.1. Pohledávky z obchodních vztahů', 210, 160)] + POHL[7:]
    o = cti(r)['cur']
    assert o['UA', 48][0] == 90 and o['UA', 58][0] == 210


def test_c154_spatne_cislo_se_nevyda():
    o = cti(zmen(8, 25, 30))['cur']  # pokladna 25 místo 20: součet nesedí
    assert o['UA', 72][1] == 'součet s podřádky nesedí' and o['UA', 73][1] == 'součet s podřádky nesedí' and o['UA', 58][1] == 'soucet'


def test_c154_nejednoznacny_radek_se_nevyda():
    # popisek bez označení a bez okolí: 48 i 58 stejně dobré
    o = cti([('Oběžná aktiva', 500, 400), ('Pohledávky z obchodních vztahů', 70, 60)])['cur']
    assert all(st not in rozpad.VYDAT for (t, n), (v, st) in o.items() if n in (48, 58))


def test_c154_soucet_a_podradek_se_stejnym_popiskem():
    zn = {'cur': {'VK': 300}, 'pri': {'VK': 250}}
    r = [('A. Vlastní kapitál', 300, 250), ('Základní kapitál', 100, 100), ('Výsledek hospodaření minulých let', 200, 150)]
    o = cti(r, zn)['cur']
    assert o['UD', 3] == (100, 'soucet') and ('UD', 4) not in o and o['UD', 18] == (200, 'soucet')


def test_c154_ocr_bez_potvrzeni_se_nevyda_dve_cteni_ano():
    r = [POHL[0], ('C.II.2.4.3. Stát - daňové pohledávky', 11, 5)]
    assert cti(r)['cur']['UA', 64] == (11, 'neovereno')
    assert cti(r, ocr=True)['cur']['UA', 64][1] not in rozpad.VYDAT
    assert cti(r, ocr=True, dalsi=(r,))['cur']['UA', 64] == (11, 'dvojí čtení')
    assert cti(r, ocr=True, dalsi=([r[0], (r[1][0], 1, 5)],))['cur']['UA', 64][1] == 'dvě čtení se liší'


def test_c154_druhe_cteni_opravi_soucet():
    o = cti(zmen(8, 25, 30), ocr=True, dalsi=(POHL,))['cur']
    assert o['UA', 72] == (20, 'soucet') and o['UA', 73] == (180, 'soucet')


def test_c154_strana_bez_overeneho_cisla_prevezme_sloupec():
    p2 = [(p.replace('C.', 'C.'), *h) for p, *h in POHL[1:]]
    x = rozpad.precti('ROZ', [(slova(POHL[:1]), PARAM_TEXT), (slova(p2), PARAM_TEXT)], KOT)
    assert rozpad.spoj('ROZ', [x['cur']], KOT['cur'])['UA', 72] == (20, 'soucet')


def _kand(podr, nepr, hod=None, **kw):
    hod = hod or {'AKT': (900, 'A.1')}
    return dict(hodnoty=hod, jistota={k: 'stredni' for k in hod}, podrobne=podr, neprectene=nepr, **{**dict(zdroj='PDF-text', soubor='a.pdf', vykaz='ROZ', kontroly=[], poznamky=[]), **kw})


def test_c154_c165_potvrzeni_z_t1():
    c = _kand({'UA72': (20, 'A.72', 'stredni', ''), 'UA58': (7, 'A.58', 'nizka', 'x'), 'UA64': (8, 'A.64', 'nizka', 'x'), 'UA73': (5, 'A.73', 'stredni', '')},
              {'UA39': ('A.39', 'součet s podřádky nesedí', 33), 'UA40': ('A.40', 'součet s podřádky nesedí', 44)})
    d = _kand({}, {}, {'AKT': (900, 'A.1'), 'UA72': (20, 'A.72'), 'UA58': (7, 'A.58'), 'UA64': (9, 'A.64'), 'UA39': (33, 'A.39'), 'UA40': (4, 'A.40'), 'UA73': (6, 'A.73')},
              zdroj='XML', soubor='b.xml')
    pipeline._novejsi_radky(c, d); p = c['podrobne']
    assert p['UA72'][2] == 'vysoka' and p['UA58'][2] == 'stredni' and p['UA39'][:1] == (33,)
    # 72 + 73 nemá v t+1 vyplněný součet 71 → číslo t+1 není ověřené, vlastní zůstává a rozpor je vidět
    assert 'UA64' in c['neprectene'] and 'UA40' in c['neprectene'] and p['UA73'][0] == 5 and 'tam 6, nepoužito' in c['t1']['UA73']


def test_c154_vystup_nese_podil_a_neprectene(monkeypatch):
    x = rozpad.precti('ROZ', [(slova(zmen(8, 25, 30)), PARAM_TEXT)], {'cur': {'AKT': 500, 'C_OBEZNA': 500}, 'pri': {}})
    h = dict(AKT=500, PAS=500, VK=300, CIZ=200, ZAV=200)
    roz = dict(stav='ok', cur=h, pri=None, jednotky='tis', zdroj='text', strana='1', sablona='podnikatel_2016', metoda='popisky', obdobi_hlavicka=True,
               navic={'cur': {'C_OBEZNA': 500}, 'pri': {}}, podrobne=[x])
    monkeypatch.setattr(dokument, 'cti', lambda *a, **k: dict(trideni=dict(stav_souboru='ok', strany=[], strany_vzz=[], strany_rozv=[1], stran=1), vzz=None, rozv=roz))
    k, _ = pipeline._kandidati_pdf('1', dict(rok=2022), 'x.pdf', '', None)
    c = k[0]
    assert c['podrobne']['UA58'][0] == 200 and set(c['neprectene']) >= {'UA72', 'UA73'}
    assert pipeline._podil(c) == '13/15'
    assert pipeline._popis('ROZ', 'UA72').startswith('Peněžní prostředky v pokladně')


def test_c154_zkoseny_sken_sloupec_se_sleduje():
    r = [POHL[0]] + [(p, *h) for p, *h in POHL[1:]]; ws = slova(r)
    pos = lambda w: (w[0] - (w[1] - 50) * 0.12, w[1], w[2] - (w[1] - 50) * 0.12, w[3]) if w[2] > 300 else w  # sloupec ujede o 13 bodů
    x = rozpad.precti('ROZ', [([pos(w) for w in ws], PARAM_TEXT)], KOT)
    assert rozpad.spoj('ROZ', [x['cur']], KOT['cur'])['UA', 73] == (180, 'soucet')


def test_c154_strana_v_jinem_meritku():
    p2 = [(a * 1.5, b, c * 1.5, t) for a, b, c, t in slova(POHL[1:])]
    x = rozpad.precti('ROZ', [(slova(POHL[:1]), PARAM_TEXT), (p2, PARAM_TEXT)], KOT)
    assert rozpad.spoj('ROZ', [x['cur']], KOT['cur'])['UA', 72] == (20, 'soucet')


def test_c154_neurceny_sloupec_oznaci_vyplnene_radky():
    x = rozpad.precti('ROZ', [(slova(POHL), PARAM_TEXT)], {'cur': {'C_OBEZNA': 999}, 'pri': {}})
    o = rozpad.spoj('ROZ', [x['cur']], {})
    assert o['UA', 72] == (None, 'sloupec období nejde určit') and not any(st in rozpad.VYDAT for _, st in o.values())


def test_c154_male_cislo_v_toleranci_neni_overene():
    r = [('C. Oběžná aktiva', 502, 400), ('C.I. Zásoby', 300, 250), ('C.II. Pohledávky', 200, 150), ('C.IV. Peněžní prostředky', 1, 0)]
    o = cti(r, {'cur': {'C_OBEZNA': 502}, 'pri': {'C_OBEZNA': 400}})['cur']
    assert o['UA', 38] == (300, 'soucet±') and o['UA', 71][1] not in ('soucet', 'soucet±')


def test_nove_sloupce_uplnosti_jsou_na_konci():
    from justice_ucetni import vystup
    assert vystup.SLOUPCE_UPLNOST == ['ico', 'rok', 'stav_vzz', 'jistota_vzz', 'soubor_vzz', 'stav_roz', 'jistota_roz', 'soubor_roz', 'konsolidace',
                                      'radky_vzz', 'radky_roz', 'neprectene_soubory']
