"""Ručně uložená složka s listinami: zařazení k roku, stav chybějících let, soubory, které se nečtou. Bez sítě."""
import csv, json, os, socket
import pytest
import actor_main as A
from justice_ucetni import listiny as L, vstupy

XML = ('<?xml version="1.0"?><UcetniZaverka><VetaD d_uv="31.12.{r}" zdobd_od="1.1.{r}"/><VetaUA c_radku="1" kc_netto="5" kc_netto_min="4"/>'
       '<VetaUD c_radku="1" kc_sled="5" kc_min="4"/><VetaUB c_radku="1" kc_sled="9" kc_min="8"/>'
       '<VetaUB c_radku="55" kc_sled="9" kc_min="8"/></UcetniZaverka>')


@pytest.mark.parametrize('jmeno, rok', [('2023_1_0.pdf', 2023), ('2023 rozvaha.pdf', 2023), ('2023-12-31 zaverka.pdf', 2023), ('zaverka_2023.PDF', 2023), ('UZ2022.pdf', 2022),
    ('PRILOHA9-12-2025.PDF', None), ('zaverka 2023 podana 30.6.2024.pdf', 2023), ('zaverky 2022 a 2023.pdf', None), ('20231231.pdf', None), ('scan.pdf', None)])
def test_rok_ze_jmena(jmeno, rok): assert L.rok_ze_jmena(jmeno) == rok


@pytest.fixture
def firma(tmp_path):
    d = tmp_path / 'data' / 'sl' / '00000011'; d.mkdir(parents=True); return d


def beh(tmp_path, *navic, ico='11'):
    v = tmp_path / f'v{len(os.listdir(tmp_path))}'
    A.lokalne(['--ico', ico, '--od', '2021', '--do', '2023', '--mode', 'fast', '--data', str(tmp_path / 'data'), '--vystup', str(v), *navic])
    cti = lambda n: list(csv.DictReader(open(v / n, encoding='utf-8-sig'), delimiter=';'))
    return {u['rok']: u for u in cti('uplnost.csv')}, cti('radky.csv'), cti('chyby.csv')


@pytest.fixture(autouse=True)
def ticho(monkeypatch):
    monkeypatch.setattr('sys.stdout.reconfigure', lambda **k: None, raising=False)


def test_seskupeni_do_listin(firma):
    for f in ('2023_1_a.pdf', '2023_1_b.xml', '2023_2_a.pdf', '2022 x.pdf', '2022 y.pdf', 'Thumbs.db'): (firma / f).write_bytes(b'x')
    assert sorted((z['rok'], z['soubory']) for z in L.nacti_index(str(firma))['docs']) == [(2022, ['2022 x.pdf']), (2022, ['2022 y.pdf']), (2023, ['2023_1_a.pdf', '2023_1_b.xml']), (2023, ['2023_2_a.pdf'])]
    assert len(vstupy.podani_firmy(str(firma.parents[1]), '00000011')) == 4 and not (firma / 'index.json').exists()


def test_rucni_slozka_projde_az_do_csv(firma, tmp_path):
    (firma / 'zaverka.xml').write_text(XML.format(r=2023), encoding='utf-8'); (firma / 'scan.pdf').write_bytes(b'%PDF-1.4 x'); (firma / 'dopis.docx').write_bytes(b'PK'); (firma / 'stare').mkdir()
    u, r, ch = beh(tmp_path)
    assert u['2023']['stav_vzz'] == 'přečteno – XML' and any(x['rok'] == '2023' and x['hodnota_tis'] == '9' for x in r)
    assert u['2021']['stav_vzz'] == u['2021']['stav_roz'] == 'nestaženo – ve složce firmy není soubor za tento rok'      # ne „žádná závěrka ve Sbírce“
    t = ' | '.join(x['chyba'] for x in ch); assert all(x in t for x in ('scan.pdf se nečte – z názvu není poznat rok', 'dopis.docx se nečte – nepodporovaný typ', 'stare se nečte – podsložka'))


def test_index_bez_seznamu_sbirky_a_s_nim(firma, tmp_path):
    (firma / 'a.xml').write_text(XML.format(r=2023), encoding='utf-8'); (firma / 'b.pdf').write_bytes(b'x'); idx = dict(docs=[dict(rok=2023, soubory=['a.xml', 'neni.pdf'])])
    (firma / 'index.json').write_text(json.dumps(idx), encoding='utf-8-sig'); u, _, ch = beh(tmp_path)
    assert u['2023']['stav_vzz'] == 'přečteno – XML' and u['2021']['stav_vzz'].startswith('nestaženo – ve složce firmy')
    assert {x['chyba'] for x in ch} == {'soubor b.pdf se nečte – není uvedený v index.json', 'soubor neni.pdf z index.json ve složce není'}
    (firma / 'index.json').write_text(json.dumps(dict(idx, vsechny_roky=[2023])), encoding='utf-8'); assert beh(tmp_path)[0]['2021']['stav_vzz'] == 'žádná závěrka za tento rok ve Sbírce listin'


def test_prazdna_slozka_a_jine_roky(firma, tmp_path):
    u, r, _ = beh(tmp_path); assert list(u) == [''] and u['']['stav_vzz'].startswith('nestaženo – ') and not r
    (firma / '2010.pdf').write_bytes(b'x'); assert beh(tmp_path)[0]['']['stav_vzz'] == 'nestaženo – ve složce firmy není soubor za zvolené roky'


def test_doplneny_soubor_se_precte_pri_opakovani(firma, tmp_path):
    (firma / '2023.xml').write_text(XML.format(r=2023), encoding='utf-8'); a = ['--ico', '11', '--od', '2020', '--do', '2023', '--mode', 'fast', '--data', str(tmp_path / 'data'), '--vystup', str(tmp_path / 'v')]
    A.lokalne(a); (firma / '2021.xml').write_text(XML.format(r=2021), encoding='utf-8'); A.lokalne(a)
    assert {u['rok']: u['stav_vzz'] for u in csv.DictReader(open(tmp_path / 'v' / 'uplnost.csv', encoding='utf-8-sig'), delimiter=';')}['2021'] == 'přečteno – XML'


def test_nedokoncene_stahovani_neni_rucni_slozka(firma):
    (firma / '2023_0_0.pdf').write_bytes(b'x'); assert L.nacti_index(str(firma))
    (firma / 'index.chyba.json').write_text('{"docs": []}'); assert L.nacti_index(str(firma)) is None


def test_kontrola_dat(firma, tmp_path):
    (firma / '2023.pdf').write_bytes(b'x'); (firma / 'scan.pdf').write_bytes(b'x'); sl = firma.parent; (sl / '123').mkdir(); (sl / 'volny.pdf').write_bytes(b'x'); (sl / '00000022').mkdir()
    k = A.kontrola_dat(str(tmp_path / 'data')); assert k[0][1] and 'firem 1, souborů ke čtení 1' in k[0][2]
    t = {(n, d.split(' – ')[-1][:20]) for n, _, d in k[1:]}; assert {n for n, _ in t} == {'Listiny 00000011', 'Listiny 123', 'Listiny volny.pdf', 'Listiny 00000022'}
    assert not A.kontrola_dat(str(tmp_path / 'nic'))[0][1]


def test_kontrola_rekne_kam_s_modely(monkeypatch):
    from justice_ucetni import ocr as O
    monkeypatch.setattr(O, '_tessdata', lambda: None); monkeypatch.setattr(O, '_tessdata_fast', lambda: None); monkeypatch.setattr(O.TesseractOcr, 'dostupny', lambda self: False)
    x = type('T', (), dict(exe='tesseract'))(); koren = os.path.dirname(os.path.abspath(A.__file__))
    assert os.path.join(koren, 'data', 'tessdata_fast') in A._chybi_tesseract(x, 'fast') and 'tessdata_best' in A._chybi_tesseract(x, 'best')
    k = dict((a, c) for a, _, c in A.kontrola()); assert 'JU_TESSDATA_FAST' in k['Tesseract fast'] or 'chybí program' in k['Tesseract fast']


def test_testy_nesmi_na_sit():
    with pytest.raises(AssertionError, match='síťové'): socket.create_connection(('192.0.2.1', 80), timeout=1)


def test_kontrola_hlasi_chybejici_model_natoceni(tmp_path, monkeypatch):
    from justice_ucetni import ocr as O
    (tmp_path / 'ces.traineddata').write_bytes(b'x'); (tmp_path / 'osd.traineddata').write_bytes(b'x')
    monkeypatch.setattr(O, '_tessdata', lambda: str(tmp_path)); monkeypatch.setattr(O, '_tessdata_fast', lambda: str(tmp_path)); monkeypatch.setattr(O.TesseractOcr, 'dostupny', lambda self: True)
    chybi = lambda: [a for a, ok, _ in A.kontrola() if a.startswith('Tesseract') and not ok]
    assert chybi() == []; (tmp_path / 'osd.traineddata').unlink(); assert chybi() == ['Tesseract fast: model natočení', 'Tesseract best: model natočení']
