"""Souhrn: zdroj sedí u každého čísla, rozpory a důvody jsou v poznámce. Stav roku bez závěrky říká, proč se minulé období nepřevzalo."""
import datetime as dt
import actor_main as A
from justice_ucetni import pipeline as P, souhrn as S


def radek(klic, v, soubor='sl/1/2023.xml', vyk='ROZ', **k):
    return dict(dict(ico='1', rok=2023, entita='jednotlivá', varianta='hlavní', vykaz=vyk, klic=klic, hodnota_tis=v, jistota='vysoka', zdroj='XML',
                     soubor=soubor, strana='', kontroly='', obdobi_ve_zdroji='běžné'), **k)


def jeden(R): return S.souhrn(R, [dict(ico='1', rok=2023, stav_vzz='VZZ nepodána', stav_roz='přečteno – XML')])[0]


def test_zdroj_prevzateho_cisla():
    t1 = dict(soubor='sl/1/2024.xml', obdobi_ve_zdroji='minulé (výkaz t+1)')
    s = jeden([radek('VK', 1994, **t1), radek('AKT', 4378), radek('PAS', 4378), radek('CIZ', 2383)])   # převzatý řádek je první
    assert s['zdroj_roz'] == 'XML sl/1/2023.xml' and s['zdroj_odlisny'] == 'vlastni_kapital: XML sl/1/2024.xml (minulé období výkazu t+1)'
    assert S.SLOUPCE[-1] == 'zdroj_odlisny' and S.SLOUPCE[-4:-1] == ['zdroj_vzz', 'zdroj_roz', 'poznamka'] and s['zdroj_vzz'] == 'VZZ nepodána'


def test_soucet_ze_dvou_zdroju_uvede_oba():
    R = [radek(k, 10, vyk='VZZ', soubor='a.pdf', zdroj='PDF-OCR', strana='3') for k in ('I', 'II', 'P', 'VH')] + [radek('E1', 5, vyk='VZZ', soubor='b.pdf', zdroj='PDF-OCR', strana='4')]
    s = jeden(R); assert s['zdroj_vzz'] == 'PDF-OCR a.pdf s.3'
    assert s['zdroj_odlisny'] == 'odpisy: PDF-OCR b.pdf s.4 | ebitda: PDF-OCR a.pdf s.3 + PDF-OCR b.pdf s.4'


def test_bez_odchylky_prazdne(): assert jeden([radek('AKT', 1), radek('VK', 1)])['zdroj_odlisny'] == ''


def test_rozpor_v_poznamce():
    t = 'ROZPOR s minulým obdobím v b.xml: 38 × 46'
    s = jeden([radek('AKT', 38, kontroly='XML: ok | ' + t), radek('VK', 23, kontroly=t)]); assert s['poznamka'] == 'rozvaha: ' + t
    s = jeden([radek('AKT', 38), radek('VK', 23, kontroly=t)]); assert s['poznamka'] == 'vlastni_kapital: ' + t
    s = jeden([radek('AKT', 38), radek('UA57', 5, kontroly=t)]); assert s['poznamka'] == 'rozvaha: rozpor nebo varování ještě u 1 podrobných řádků, viz kontroly v radky.csv'


def duvod(K=(), za=(), jed=None, docs=(), stav='přečteno – PDF-text'):
    return P._proc_neprevzato(2022, 'ROZ', dict(stav_vzz='', stav_roz=stav), K, za, jed or {}, docs)


def test_proc_se_minule_obdobi_neprevzalo():
    doc = lambda pri: [dict(soubor='a.pdf', rok=2023, vzz=None, rozv=dict(stav='ok', pri=pri))]
    k = dict(rok=2022, vykaz='ROZ', entita='jednotlivá', soubor='a.xml', druh='XML-minule')
    T = [duvod(docs=doc(None)), duvod(docs=doc(dict(AKT=0, PAS=0))), duvod(K=[dict(k, rok=2023, druh='XML-bezne')]), duvod(K=[k]), duvod(za=[(k, dt.date(2022, 6, 30))]),
         duvod(jed={(2022, 'ROZ'): 'a.pdf'}), duvod(stav='nepřečteno – nesedí aktiva = pasiva (chyba čtení nebo vada výkazu)')]
    for t, x in zip(T, ('prázdný, nebo se nepřečetl', 'samé nuly', 'prázdné nebo samé nuly', 'neprošla kontrolami', 'do 30.06.2022', 'nejasné jednotky', 'se nepřečetla')):
        assert t.startswith('; minulé období závěrky 2023 nepřevzato: ') and x in t and 'nepřečteno' not in t and 'prázdný výkaz' not in t
    assert duvod() == ''


def test_stav_roku_bez_zaverky():
    u = [dict(ico='1', rok=2023, stav_vzz='nepřečteno – x', stav_roz='přečteno – XML', minule_neprevzato=dict(VZZ='; a', ROZ='; b'))]
    o = A._chybejici_roky('1', u, range(2021, 2024), [])
    assert [(x['rok'], x['stav_vzz'], x['stav_roz']) for x in o] == [(2021, *['žádná závěrka za tento rok ve Sbírce listin'] * 2),
        (2022, 'žádná závěrka za tento rok ve Sbírce listin; a', 'žádná závěrka za tento rok ve Sbírce listin; b')]
    assert 'minule_neprevzato' not in u[0]
