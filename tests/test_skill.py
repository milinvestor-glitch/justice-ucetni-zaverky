"""Celá cesta skillu na smyšlené firmě: XML i PDF → čtení → CSV → přehled oboru. Bez sítě, bez OCR."""
import csv, json, os, sys
import pytest
import actor_main as A
from justice_ucetni import listiny as S, pdf, velky_beh
from justice_ucetni.sablony import ROZ_A, ROZ_P, VZZ_RADKY

ICO = '11111119'
KOREN = os.path.dirname(os.path.dirname(os.path.abspath(A.__file__)) + os.sep)


def vykaz(k):
    """Smyšlené výkazy (tis. Kč), k = násobek: tržby 1 000 k, provozní VH 200 k, odpisy 50 k, aktiva 800 k."""
    v = dict(I=1000, A=500, D=200, E=50, E1=50, F=50, P=200, PRED=200, DAN=40, PO=160, VH=160)
    r = dict(AKT=800, B_STALA=300, C_OBEZNA=500, PAS=800, VK=460, CIZ=340, ZAV=340, ZK=300, VH_BEZ=160)
    return {a: b * k for a, b in v.items()}, {a: b * k for a, b in r.items()}


def xml(rok, k=2, k0=1):
    (v, r), (v0, r0) = vykaz(k), vykaz(k0); t = [f'<UcetniZaverka><VetaD d_uv="31.12.{rok}" zdobd_od="1.1.{rok}" uv_vyhl="500"/>']
    t += [f'<VetaUA c_radku="{c}" kc_netto="{r[x]}" kc_netto_min="{r0[x]}"/>' for x, c in ROZ_A.items() if x in r]
    t += [f'<VetaUD c_radku="{c}" kc_sled="{r[x]}" kc_min="{r0[x]}"/>' for x, c in ROZ_P.items() if x in r]
    t += [f'<VetaUB c_radku="{c}" kc_sled="{v[x]}" kc_min="{v0[x]}"/>' for x, c in VZZ_RADKY.items() if x in v]
    return ''.join(t) + '</UcetniZaverka>'


def pdf_vykaz(cesta, rok, k=2, k0=1):
    """Dvoustránkové PDF s textovou vrstvou: rozvaha a výsledovka."""
    pytest.importorskip('matplotlib'); import matplotlib; matplotlib.use('Agg')
    from matplotlib import pyplot as plt; from matplotlib.backends.backend_pdf import PdfPages
    (v, r), (v0, r0) = vykaz(k), vykaz(k0); f_ = lambda x: f'{x:,}'.replace(',', ' ')
    roz = [('AKTIVA CELKEM', 'AKT'), ('B. Stálá aktiva', 'B_STALA'), ('C. Oběžná aktiva', 'C_OBEZNA'), ('PASIVA CELKEM', 'PAS'), ('A. Vlastní kapitál', 'VK'),
           ('A.I. Základní kapitál', 'ZK'), ('A.V. Výsledek hospodaření běžného účetního období', 'VH_BEZ'), ('B.+C. Cizí zdroje', 'CIZ'), ('C. Závazky', 'ZAV')]
    vzz = [('I. Tržby z prodeje výrobků a služeb', 'I'), ('II. Tržby za prodej zboží', None), ('A. Výkonová spotřeba', 'A'), ('B. Změna stavu zásob vlastní činnosti', None),
           ('C. Aktivace', None), ('D. Osobní náklady', 'D'), ('E. Úpravy hodnot v provozní oblasti', 'E'), ('III. Ostatní provozní výnosy', None),
           ('F. Ostatní provozní náklady', 'F'), ('* Provozní výsledek hospodaření', 'P'), ('** Výsledek hospodaření před zdaněním', 'PRED'), ('L. Daň z příjmů', 'DAN'),
           ('** Výsledek hospodaření po zdanění', 'PO'), ('*** Výsledek hospodaření za účetní období', 'VH')]
    with plt.rc_context({'pdf.fonttype': 42, 'font.family': 'DejaVu Sans'}), PdfPages(cesta, metadata=dict(CreationDate=None)) as P:
        for tit, rad, a, b in (('ROZVAHA', roz, r, r0), ('VÝKAZ ZISKU A ZTRÁTY', vzz, v, v0)):
            f = plt.figure(figsize=(8.27, 11.69)); y = .95
            for x in (tit + ' ve zkráceném rozsahu', f'ke dni 31.12.{rok}', '(v celých tisících Kč)', f'IČO {ICO}'): f.text(.08, y, x, fontsize=10); y -= .02
            f.text(.78, y, 'běžné', fontsize=8, ha='right'); f.text(.92, y, 'minulé', fontsize=8, ha='right'); y -= .025
            for p, kl in rad:
                f.text(.08, y, p, fontsize=9)
                f.text(.78, y, f_(a[kl]) if kl else '0', fontsize=9, ha='right'); f.text(.92, y, f_(b[kl]) if kl else '0', fontsize=9, ha='right'); y -= .022
            P.savefig(f); plt.close(f)


def nacti(p): return list(csv.DictReader(open(p, encoding='utf-8-sig'), delimiter=';'))


def data(tmp_path, soubory, ico=ICO):
    d = tmp_path / 'data' / 'sl' / ico; d.mkdir(parents=True)
    docs = []
    for rok, jmeno, zapis in soubory:
        zapis(str(d / jmeno)); docs.append(dict(rok=rok, popis=f'účetní závěrka [{rok}]', soubory=[jmeno], datum=''))
    (d / 'index.json').write_text(json.dumps(dict(ico=ico, err=None, docs=docs)), encoding='utf-8')


def zapis_xml(rok, **k): return lambda p: open(p, 'w', encoding='utf-8').write(xml(rok, **k))


@pytest.fixture
def ticho(monkeypatch):
    monkeypatch.setattr('sys.stdout.reconfigure', lambda **k: None, raising=False)


def test_xml_do_csv(tmp_path, ticho):
    data(tmp_path, [(2024, 'a.xml', zapis_xml(2024))]); v = tmp_path / 'v'
    assert A.lokalne(['--ico', ICO, '--od', '2022', '--do', '2024', '--mode', 'fast', '--data', str(tmp_path / 'data'), '--vystup', str(v)]) == 0
    s = {x['rok']: x for x in nacti(v / 'souhrn.csv')}
    assert (s['2024']['trzby'], s['2024']['ebitda'], s['2024']['cisty_zisk'], s['2024']['aktiva']) == ('2000', '500', '320', '1600')
    assert s['2023']['trzby'] == '1000' and s['2023']['aktiva'] == '800'            # ze sloupce minulého období
    u = {x['rok']: x for x in nacti(v / 'uplnost.csv')}
    assert u['2024']['stav_vzz'] == 'přečteno – XML' and 'minulé období' in u['2023']['stav_vzz'] and not u['2022']['stav_vzz'].startswith('přečteno')
    r = nacti(v / 'radky.csv'); assert r and all(x['soubor'].endswith('a.xml') and x['jistota'] in ('vysoka', 'stredni') for x in r)


@pytest.mark.skipif(not all(ok for _, ok, _ in A.kontrola()[:3]), reason='chybí Poppler')
def test_pdf_s_textem(tmp_path, ticho):
    data(tmp_path, [(2024, 'a.pdf', lambda p: pdf_vykaz(p, 2024))]); v = tmp_path / 'v'
    A.lokalne(['--ico', ICO, '--od', '2024', '--do', '2024', '--mode', 'fast', '--data', str(tmp_path / 'data'), '--vystup', str(v)])
    s = nacti(v / 'souhrn.csv')[0]
    assert (s['trzby'], s['provozni_vh'], s['aktiva'], s['vlastni_kapital']) == ('2000', '400', '1600', '920')
    assert 's.' in s['zdroj_vzz'] or 'a.pdf' in s['zdroj_vzz']


def test_nesedici_soucet_nema_vysokou_jistotu(tmp_path, ticho):
    data(tmp_path, [(2024, 'a.xml', lambda p: open(p, 'w', encoding='utf-8').write(xml(2024).replace('kc_sled="1000" kc_min="500"', 'kc_sled="1300" kc_min="500"')))]); v = tmp_path / 'v'
    A.lokalne(['--ico', ICO, '--od', '2024', '--do', '2024', '--mode', 'fast', '--data', str(tmp_path / 'data'), '--vystup', str(v)])
    x = next(r for r in nacti(v / 'radky.csv') if r['klic'] == 'A' and r['rok'] == '2024'); assert x['hodnota_tis'] == '1300' and x['jistota'] == 'nizka'


@pytest.mark.parametrize('rok, popis, roky, ano', [(2020, 'účetní závěrka [2020] k 31.3.2021', {2021}, True), (2020, 'účetní závěrka [2020]', {2021}, True),
    (2023, 'účetní závěrka [2023]', {2020}, False), (2018, 'účetní závěrka [2018] k 31.3.2019', {2020, 2021}, False), (None, 'účetní závěrka', {2020}, False)])
def test_rok_je_rok_konce_obdobi(rok, popis, roky, ano): assert S.patri_do_vyberu(rok, popis, roky) is ano


def test_seznam_oboru(tmp_path):
    f = tmp_path / 'res.csv'
    f.write_text('ICO,DDATZAN,FORMA,KATPO,NACE,FIRMA\n11,,112,000,75000,"A, s.r.o."\n22,,112,000,75,B\n33,,112,000,86230,C 75\n44,2015-01-01,112,000,75000,D\n55,,101,000,75000,E\n', encoding='utf-8')
    assert [x['ico'] for x in A.firmy_oboru('750', str(f), 2018)] == ['00000011', '00000022'] == [x['ico'] for x in velky_beh.seznam_ico('750', str(f), 2018)]


def test_poppler_pred_xpdf_z_gitu(tmp_path, monkeypatch):
    n = 'pdftotext.exe' if os.name == 'nt' else 'pdftotext'; cesty = []
    for d in ('Git/bin', 'nekde/bin'): (tmp_path / d).mkdir(parents=True); (tmp_path / d / n).write_text(''); cesty.append(str(tmp_path / d))
    monkeypatch.delenv('JU_POPPLER', raising=False); monkeypatch.setattr(pdf, '_winget', lambda: [])
    monkeypatch.setenv('PATH', os.pathsep.join(cesty)); assert pdf.poppler_bin() == cesty[1]
    monkeypatch.setenv('PATH', cesty[0])
    with pytest.raises(RuntimeError, match='xpdf'): pdf.poppler_bin()
    monkeypatch.setenv('JU_POPPLER', cesty[1]); assert pdf.poppler_bin() == cesty[1]


def test_vystup_skillu_do_prehledu_oboru(tmp_path, ticho, monkeypatch):
    """Skutečný formát radky.csv a uplnost.csv projde až do zprávy přehledu."""
    pytest.importorskip('openpyxl'); sys.path.insert(0, os.path.join(KOREN, 'prehled_oboru')); import prehled as Z
    icos = [f'{i:08d}' for i in range(1, 7)]
    for i, ico in enumerate(icos, 2): data(tmp_path, [(r, f'{r}.xml', zapis_xml(r, k=i + r - 2022, k0=i + r - 2023)) for r in (2022, 2023, 2024)], ico)
    v = tmp_path / 'v'; assert A.lokalne(['--ico', *icos, '--od', '2022', '--do', '2024', '--mode', 'fast', '--data', str(tmp_path / 'data'), '--vystup', str(v)]) == 0
    # firma bez závěrky a firma bez stažených dat mají v uplnost.csv prázdný rok; přehled s nimi musí počítat
    u = nacti(v / 'uplnost.csv'); cols = list(u[0]); icos += ['00000007', '00000008']
    u += [dict(ico='00000007', rok='', stav_vzz='žádná účetní závěrka za zvolené roky ve Sbírce listin'), dict(ico='00000008', rok='', stav_vzz='nestaženo – ve složce nejsou žádné listiny')]
    with open(v / 'uplnost.csv', 'w', encoding='utf-8-sig', newline='') as f: w = csv.DictWriter(f, cols, delimiter=';'); w.writeheader(); w.writerows(u)
    (tmp_path / 'firmy.csv').write_text('ico;firma;forma;zanik\n' + ''.join(f'{i};Firma {i[-1]};112;\n' for i in icos), encoding='utf-8')
    p = Z.vzor('Zkušební obor', '99'); p.update(roky=[2022, 2024], prurez_od=2022); p['trychtyr'].update(od=2022, posledni_min=2023); (tmp_path / 'p.json').write_text(json.dumps(p), encoding='utf-8')
    assert Z.main(['--data', str(v), '--firmy', str(tmp_path / 'firmy.csv'), '--parametry', str(tmp_path / 'p.json'), '--vystup', str(tmp_path / 'o'), '--bez-grafu']) == 0
    S_ = json.load(open(tmp_path / 'o' / 'prehled.json', encoding='utf-8'))['vysledky']
    assert S_['pokryti']['s_vysledovkou'] == 6 and S_['trzby']['prurez']['n'] == 6 and abs(S_['marze']['vykazana']['median'] - .25) < 1e-9
    assert S_['pokryti']['prurez_rozpis'] == {'v průřezu tržeb a marže': 6, 'závěrka není zveřejněná': 1, 'nestaženo': 1}
