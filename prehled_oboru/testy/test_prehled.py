"""Testy na umělých datech (žádná skutečná firma, žádná síť).  python -m pytest testy -q"""
import csv, json, os, sys
from datetime import date
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import prehled as Z, vlastnici as VL, vypocet as V

POP = {'I': 0, 'II': 0, 'III': 0, 'A': 0, 'B': 0, 'C': 0, 'D': 0, 'E': 0, 'F': 0}


def vzz(ico, rok, jistota='vysoka', bez=(), **kw):
    r = {**POP, **{k: v for k, v in kw.items() if k in POP}}
    P = kw.get('P', sum(V.ZNAMENKA[k] * v for k, v in r.items())); x = {**{k: v for k, v in r.items() if k not in bez}, **{k: v for k, v in kw.items() if k not in POP}, 'P': P}
    return {(ico, rok, 'VZZ', k): (v, jistota, 'sl/x.pdf', '1') for k, v in x.items()}


def roz(ico, rok, AKT, VK, CIZ, **kw):
    return {(ico, rok, 'ROZ', k): (v, 'vysoka', 'sl/x.pdf', '1') for k, v in dict(AKT=AKT, VK=VK, CIZ=CIZ, **kw).items()}


def par(**kw):
    p = Z.vzor('Zkušební obor', '99'); p.update(roky=[2018, 2025], prurez_od=2022, vek_k_roku=2026, min_n=2, **kw)
    p['trychtyr'].update(od=2020, posledni_min=2023); return p


def obor(n=6, **kw):
    """n firem, roky 2021–2025, tržby (i+1)*10 mil., marže 20 % (odpisy 5 %)."""
    firmy, val, upl = {}, {}, {}
    for i in range(n):
        ico = f'{i + 1:08d}'; firmy[ico] = dict(ico=ico, firma=f'Firma {i}', zanik='', kraj='Praha' if i % 2 else 'Zlínský', forma='112'); upl[ico] = {}
        for r in range(2021, 2026):
            t = round((i + 1) * 10000 * 1.1 ** (r - 2025)); val.update(vzz(ico, r, I=t, A=round(t * .5), D=round(t * .3), E=round(t * .05), E1=round(t * .05), **kw)); val.update(roz(ico, r, 1000, 600, 400))
            upl[ico][r] = dict(rok=r, stav_vzz='přečteno – XML', stav_roz='přečteno – PDF-text', soubor_vzz='sl/a/1.xml', soubor_roz='sl/a/2.pdf s.1')
    return firmy, val, upl


def test_ebitda_bere_e1_a_ne_cele_e():
    d, _ = V.vysledovka(vzz('1', 2024, I=1000, A=600, D=200, E=80, E1=50), '1', 2024)
    assert (d['trzby'], d['provozni_vh'], d['ebitda'], d['odpisy_zdroj']) == (1000, 120, 170, 'E.1')
    d, _ = V.vysledovka(vzz('1', 2024, I=1000, A=600, D=200, E=80), '1', 2024); assert (d['ebitda'], d['odpisy_zdroj']) == (200, 'E')


def test_normalizace_a_prodej_materialu():
    d, _ = V.vysledovka(vzz('1', 2024, I=1000, III=300, A=600, F=100, E=50, E1=50, UB21=80, UB22=200, UB25=30, UB28=20), '1', 2024)
    assert d['ebitda'] == 600 and d['ebitda_norm'] == 600 - (80 - 30) + 20 and d['marze_s_materialem'] == 600 / 1200
    d, _ = V.vysledovka(vzz('1', 2024, I=1000, III=300, A=600, E=50, E1=50), '1', 2024); assert d['ebitda_norm'] is None and d['iii2'] is None      # podřádek neznámý, není to nula
    d, _ = V.vysledovka(vzz('1', 2024, I=1000, A=600, E=50, E1=50), '1', 2024); assert d['ebitda_norm'] == d['ebitda']                                  # III = 0 a F = 0


def test_chybejici_radek_je_nula_jen_kdyz_sedi_soucet():
    assert V.vysledovka(vzz('1', 2024, I=1000, A=600, E=50, bez=('II',)), '1', 2024)[0]['trzby'] == 1000
    d, duvod = V.vysledovka(vzz('1', 2024, I=1000, II=500, A=600, E=50, bez=('II',)), '1', 2024); assert d is None and duvod == 'tržby nepřečteny'


def test_nizka_jistota_a_ucelove_cleneni_jsou_mezera():
    assert V.vysledovka(vzz('1', 2024, 'nizka', I=1000), '1', 2024) == (None, 'nízká jistota')
    assert 'účelové' in V.vysledovka({**vzz('1', 2024, I=1), ('1', 2024, 'VZZ', 'U_I'): (5, 'vysoka', '', '')}, '1', 2024)[1]
    v = roz('1', 2024, 10, 5, 5); v[('1', 2024, 'ROZ', 'VK')] = (5, 'nizka', '', ''); assert V.rozvaha(v, '1', 2024) is None


def test_uver_jen_kdyz_jsou_oba_radky():
    assert V.rozvaha(roz('1', 2024, 10, 5, 5, UD35=3), '1', 2024)['uver'] is None
    assert V.rozvaha(roz('1', 2024, 10, 5, 5, UD35=3, UD50=0), '1', 2024)['uver'] == 3


@pytest.mark.parametrize('stav,co', [('přečteno – XML (minulé období výkazu t+1)', ('přečteno', 'XML')), ('přečteno – PDF-text', ('přečteno', 'PDF s textem')), ('přečteno – PDF-text+OCR', ('přečteno', 'sken (OCR)')), ('přečteno – PDF-OCR', ('přečteno', 'sken (OCR)')),
    ('VZZ nepodána (XML podání obsahuje jen rozvahu); PDF: nepřečteno – titulek', ('nepřečteno', '')), ('VZZ nepodána (XML)', ('výkaz není zveřejněn', '')), ('VZZ podána – nulový výkaz', ('podán prázdný nebo nulový výkaz', '')),
    ('nestaženo – stahování vypnuto', ('nestaženo', '')), ('žádná závěrka za tento rok ve Sbírce listin', ('bez závěrky', '')), ('něco nového', ('nejasný stav', ''))])
def test_tridy_stavu(stav, co): assert V.trida(stav) == co


def test_stat_malo_firem_nevyda_median():
    assert V.stat([1, 2, 3], 5) == dict(n=3) and V.stat([1, None, 3, 2, 5, 4], 5)['median'] == 3 and 'podil' not in V.podil([True], 5)


def test_cely_obor():
    f, v, u = obor(); S, F, K = V.prehled(f, v, u, None, par(), date(2026, 12, 24))
    assert S['trzby']['prurez']['n'] == 6 and S['trzby']['prurez']['median'] == 35000 and abs(S['marze']['vykazana']['median'] - .2) < .001 and S['marze']['panel']['firem'] == 6
    assert abs(S['trzby']['rust']['median'] - .1) < .001 and S['kandidati']['kroky'][-1][1] == len(K) == 6 and 'vlastnici' not in S and 'mzda' not in S
    assert S['pokryti']['po_letech'][2025]['format_vysledovky'] == {'XML': 6} and S['pokryti']['po_letech'][2018]['pouzitelna_vysledovka'] == 0


def test_neposouzene_kriterium_neni_nesplnene_ani_nula():
    f, v, u = obor(); [v.pop(('00000003', r, 'ROZ', 'CIZ')) for r in range(2021, 2026)]
    S, F, K = V.prehled(f, v, u, None, par(), date(2026, 12, 24)); assert len(K) == 5 and V.posud(F['00000003']['u'], par()['trychtyr'])['zadluzeni'] is None and 1 in S['kandidati']['nejde_posoudit'].values()


def test_prah_null_se_nepouzije_a_zaporny_vk_vyradi():
    p = par(); p['trychtyr'].update(marze_min=None, rust_min=None); u = dict(trzby=20000, marze_med=None, rust=None, zadluzeni=.5, vk=-1); assert V.posud(u, p['trychtyr']) == dict(trzby=True, zadluzeni=False)


def test_mzda_majitele():
    p = par(); p['mzda_majitele'].update(hruba_mesicne=50000, odvody=0, zdroj='zkouška'); f, v, u = obor()
    z = lambda k, r='1960', typ='FO': dict(typ=typ, klic=k, osoba=k, rok_narozeni=r, zapsano='2015-01-01', vymazano='')
    vl = {i: dict(stav='ok', vznik='2015-01-01', zapisy=[z(f'FO-{i}a'), z(f'FO-{i}b', '1980')]) for i in f}
    m = V.prehled(f, v, u, vl, p, date(2026, 12, 24))[0]['mzda']; assert m['rocni_naklad'] == 600 and m['n'] == 6
    assert abs(m['vykazana']['median'] - m['po_jedne']['median'] - (600 / 30000 + 600 / 40000) / 2) < .001 and m['po_vsech']['median'] < m['po_jedne']['median']
    p['mzda_majitele']['zdroj'] = ''
    with pytest.raises(SystemExit): V.prehled(f, v, u, vl, p, date(2026, 12, 24))


def test_vlastnici_skupiny_vek_a_zmeny():
    f = {i: dict(zanikla=False) for i in ('00000001', '00000002', '00000003', '00000004')}
    z = lambda k, r='1960', od='2015-01-01', do='', typ='FO': dict(typ=typ, klic=k, osoba=k, rok_narozeni=r, zapsano=od, vymazano=do)
    vl = {'00000001': dict(stav='ok', vznik='2015-01-01', zapisy=[z('FO-a'), z('FO-b', '1990')]), '00000002': dict(stav='ok', vznik='2015-01-01', zapisy=[z('FO-a')]),
          '00000003': dict(stav='ok', vznik='2015-01-01', zapisy=[z('FO-c', '1950', do='2024-05-01'), z('PO-00000001', '', '2024-05-01', typ='PO')]), '00000004': dict(stav='v rejstříku nenalezeno', vznik='', zapisy=[])}
    s = V.vlastnictvi(vl, f, 2026, date(2026, 12, 24)); assert s['typ'] == {'jen lidé': 2, 'jen firmy': 1, 'vlastník nezjištěn': 1} and s['vlastniku_lidi'] == 2 and s['vlastniku_s_vice'] == 1
    assert (s['skupin'], s['firem_ve_skupine']) == (1, 3) and s['vek_n'] == 2 and s['vek_nad'] == {'60': 2, '65': 2, '70': 0}                          # dceřiná firma patří do skupiny
    assert (s['zmeny'][2024]['nova_firma'], s['zmeny'][2024]['vymena_vsech'], s['zmeny'][2023]['vymena_vsech']) == (1, 1, 0)


def test_opakovany_zapis_neni_novy_vlastnik():
    z = [dict(typ='FO', klic='k1', osoba='o', rok_narozeni='1960', zapsano='2015-01-01', vymazano='2024-02-01'), dict(typ='FO', klic='k2', osoba='o', rok_narozeni='1960', zapsano='2024-02-01', vymazano='')]
    s = V.vlastnictvi({'1': dict(stav='ok', vznik='2015-01-01', zapisy=z)}, {'1': dict(zanikla=False)}, 2026, date(2026, 12, 24)); assert s['zmeny'][2024]['novy_clovek'] == 0 and s['zmeny'][2024]['vymena_vsech'] == 0


def ares(): return {'zaznamy': [{'primarniZaznam': True, 'datumZapisu': '2015-01-01', 'spolecnici': [{'spolecnik': [
    {'datumZapisu': '2015-01-01', 'osoba': {'fyzickaOsoba': {'jmeno': 'Zkušební', 'prijmeni': 'Osoba', 'datumNarozeni': '1961-02-03'}}},
    {'datumZapisu': '2016-01-01', 'datumVymazu': '2017-01-01', 'osoba': {'pravnickaOsoba': {'ico': '00000009', 'obchodniJmeno': 'X'}}}]}]}]}


def test_ares_neulozi_jmeno_ani_datum(tmp_path):
    (tmp_path / 'f.csv').write_text('ico;firma\n00000001;A\n00000002;B\n00000003;C\n', encoding='utf-8'); d = {'00000001': ares(), '00000002': {}, '00000003': None}
    a = ['--firmy', str(tmp_path / 'f.csv'), '--vystup', str(tmp_path / 'v')]; assert VL.main(a, lambda i, b: d[i]) == 1
    t = ''.join((tmp_path / 'v' / n).read_text(encoding='utf-8-sig') for n in ('vlastnici_stav.csv', 'vlastnici_zapisy.csv')); assert not any(x in t for x in ('Zkušební', 'Osoba', '1961-02', '02-03')) and ';1961;' in t and 'PO-00000009' in t
    volano = []; assert VL.main(a, lambda i, b: volano.append(i) or {}) == 0 and volano == ['00000003']                                                       # naváže jen na chybu
    s = V.nacti_vlastniky(str(tmp_path / 'v')); assert s['00000001']['stav'] == 'ok' and s['00000002']['stav'] == 'v rejstříku nenalezeno' and len(s['00000001']['zapisy']) == 2


def test_cely_beh_z_csv(tmp_path):
    f, v, u = obor(); d = tmp_path / 'data'; d.mkdir(); w = lambda p, c, r: (lambda h: (lambda x: (x.writeheader(), x.writerows(r), h.close()))(csv.DictWriter(h, c, delimiter=';', extrasaction='ignore')))(open(p, 'w', encoding='utf-8-sig', newline=''))
    w(d / 'radky.csv', ['ico', 'rok', 'entita', 'vykaz', 'varianta', 'klic', 'hodnota_tis', 'jistota', 'soubor', 'strana'], [dict(ico=i, rok=r, entita='jednotlivá', vykaz=x, varianta='hlavní', klic=k, hodnota_tis=h, jistota=j, soubor=s, strana=t) for (i, r, x, k), (h, j, s, t) in v.items()]
      + [dict(ico='00000001', rok=2025, entita='konsolidovaná', vykaz='VZZ', varianta='hlavní', klic='I', hodnota_tis=9e9, jistota='vysoka', soubor='', strana='')]
      + [dict(ico='00000001', rok=2025, entita='jednotlivá', vykaz=x, varianta='nepřečteno', klic=k, hodnota_tis='', jistota='', soubor='', strana='') for x, k in (('ROZ', 'UD35'), ('ROZ', 'UD50'), ('VZZ', 'I'))])
    w(d / 'uplnost.csv', ['ico', 'rok', 'stav_vzz', 'soubor_vzz', 'stav_roz', 'soubor_roz'], [dict(x, ico=i) for i, y in u.items() for x in y.values()]); w(tmp_path / 'firmy.csv', ['ico', 'firma', 'forma', 'zanik'], f.values())
    p = par(); json.dump(p, open(tmp_path / 'p.json', 'w', encoding='utf-8')); _, val, _, _ = V.nacti(str(d), str(tmp_path / 'firmy.csv')); assert val == v                      # řádky „nepřečteno“ a konsolidace nic nepřidají ani nepřepíšou
    a = ['--data', str(d), '--firmy', str(tmp_path / 'firmy.csv'), '--parametry', str(tmp_path / 'p.json'), '--vystup', str(tmp_path / 'o'), '--bez-grafu']; assert Z.main(a) == 0
    t = (tmp_path / 'o' / 'prehled.md').read_text(encoding='utf-8'); assert 'Medián tržeb: 35,0 mil. Kč' in t and 'první zaznamenaný běh' in t and 'Firma 1' not in t and '00000001' not in t and 'Nespočítáno' in t and 'Nezjištěno' in t
    assert (tmp_path / 'o' / 'prehled_tabulky.xlsx').exists() and 'Firma 1' in (tmp_path / 'o' / 'INTERNI_firmy.csv').read_text(encoding='utf-8-sig')
    Z.main(a); assert 'se nezměnily' in (tmp_path / 'o' / 'prehled.md').read_text(encoding='utf-8')
    p['trychtyr']['marze_min'] = .3; json.dump(p, open(tmp_path / 'p.json', 'w', encoding='utf-8')); Z.main(a); assert '1× změnily' in (tmp_path / 'o' / 'prehled.md').read_text(encoding='utf-8')


def test_prazdny_vyber_a_obor_bez_vysledovek(tmp_path):
    f, v, u = obor(3); v = {k: x for k, x in v.items() if k[2] == 'ROZ'}
    for y in u.values():
        for x in y.values(): x['stav_vzz'] = 'VZZ nepodána (XML)'
    p = par(); S, F, K = V.prehled(f, v, u, None, p, date(2026, 12, 24)); T = Z.tabulky(S, p); t = Z.zprava(S, p, T, {}, (0, 0)); assert not K and 'málo firem (n = 0)' in t and S['pokryti']['duvody_bez_vysledovky'] == {'výsledovka není zveřejněna': 3}
    import grafy; assert 'trychtyr' in grafy.kresli(S, p, str(tmp_path))


def test_excel_ma_cisla(tmp_path):
    from openpyxl import load_workbook
    Z.excel(str(tmp_path / 'a.xlsx'), [('T', ['a', 'b', 'c'], [['−10,4 %', '1\u00a0234,5 mil. Kč', '1,0 % až 2,0 %']])]); s = load_workbook(tmp_path / 'a.xlsx')['T']
    assert (round(s['A4'].value, 4), s['B4'].value, s['C4'].value) == (-.104, 1234.5, '1,0 % až 2,0 %') and s.freeze_panes is None


def test_pocet_stazenych(tmp_path):
    (tmp_path / 'sl' / '1').mkdir(parents=True); [(tmp_path / 'sl' / '1' / n).write_text('x') for n in ('a.pdf', 'b.xml', 'listiny.json')]; assert Z.stazeno([None, str(tmp_path)], ['1', '2']) == 2 and Z.stazeno([str(tmp_path / 'neni')], ['1']) is None


def test_rozpis_prurezu_da_cely_obor():
    f, v, u = obor(8); r = range(2021, 2026); pryc = lambda i, vyk: [v.pop(k) for k in list(v) if k[0] == i and k[2] == vyk]; stav = lambda i, s: [x.update(stav_vzz=s) for x in u[i].values()]
    pryc('00000001', 'VZZ'); stav('00000001', 'VZZ nepodána (XML)'); pryc('00000002', 'VZZ'); stav('00000002', 'nepřečteno – nesedí identita'); pryc('00000003', 'VZZ'); pryc('00000003', 'ROZ'); u.pop('00000003')
    [v.update(vzz('00000004', y, I=10)) for y in r]; [v.pop(k) for k in list(v) if k[0] == '00000005' and k[1] >= 2022 and k[2] == 'VZZ']
    x = V.prehled(f, v, u, None, par(), date(2026, 12, 24))[0]['pokryti']['prurez_rozpis']
    assert x == {'v průřezu tržeb a marže': 3, 'výsledovka není zveřejněna': 1, 'výsledovka je, ale nepřečetla se': 1, 'závěrka není zveřejněná': 1, 'tržby pod hranicí průřezu': 1, 'poslední čitelná výsledovka je starší': 1}


def test_prodej_majetku_neni_v_medianu_marze():
    d, _ = V.vysledovka(vzz('1', 2024, I=1000, III=9000, A=100, F=500, UB21=9000, UB25=500), '1', 2024); assert d['prodej_majetku'] and d['marze'] is None and d['ebitda'] == 9400
    f, v, u = obor()
    for r in range(2021, 2026): v.update(vzz('00000001', r, I=5000, III=90000, UB21=90000, A=100))
    S, F, K = V.prehled(f, v, u, None, par(), date(2026, 12, 24))
    assert S['marze']['prodej_majetku']['vyrazeno'] == 1 and S['marze']['vykazana']['n'] == 5 and S['trzby']['prurez']['n'] == 6 and abs(S['marze']['vykazana']['median'] - .2) < .001


def test_financovani_a_vzorek():
    f, v, u = obor()
    for i in range(1, 7): v.update(roz(f'{i:08d}', 2025, 1000, 600, 400, ZAV=400, ZAV_DL=300, ZAV_KR=100, UD39=300, UD52=100))
    p = par(vzorek_z=387); S, F, K = V.prehled(f, v, u, None, p, date(2026, 12, 24)); d = S['financovani']
    assert d['s_rozpisem'] == 6 and d['zdroje']['zavazky_spriznene']['podil']['median'] == .75 and d['vk_a_skupina_aktiva']['median'] == .9 and d['zdroje']['bankovni_uvery']['firem']['pocet'] == 0
    t = Z.zprava(S, p, Z.tabulky(S, p), {}, (0, 0)); assert 'Jde o vzorek:** 6 firem z 387' in t and 'V oboru je' not in t and 'Kdo firmy financuje' in t
