"""Zátěžové scénáře běhu na stovkách firem (2026-12-23), žádná síť."""
import random, pytest
import actor_main
from justice_ucetni import pipeline


class _Stah:
    def __init__(self, idx=None, vyjimka=None): self.idx, self.vyjimka, self.volano = idx or {}, vyjimka or {}, []
    def stahni(self, ico, roky=None):
        self.volano.append(ico)
        if ico in self.vyjimka: raise self.vyjimka[ico]
        return self.idx.get(ico, dict(err=None, docs=[]))


def test_zatez_actor_vstup_duplicity_neplatne_roky(tmp_path):
    st = _Stah()
    out = actor_main.zpracuj(dict(icos=['1', '00000001', ' 1 ', 'abc', '123456789', ''], yearFrom=2024, yearTo=2024, mode='fast'),
                             str(tmp_path), None, st)
    assert st.volano == ['00000001']                           # duplicitní IČO se nestahuje ani neúčtuje dvakrát
    assert sum('neplatné IČO' in c['chyba'] for c in out['chyby']) == 2
    with pytest.raises(ValueError, match='yearFrom'):
        actor_main.zpracuj(dict(icos=['1'], yearFrom=2025, yearTo=2020), str(tmp_path), None, st)
    with pytest.raises(ValueError):
        actor_main.zpracuj(dict(icos=['1'], yearFrom='letos'), str(tmp_path), None, st)


def test_zatez_actor_navazani_po_restartu(tmp_path):
    st = _Stah(); volani = []
    actor_main.zpracuj(dict(icos=['1', '2', '3'], yearFrom=2024, yearTo=2024, mode='fast'), str(tmp_path), None, st,
                       po_firme=volani.append, hotove=['00000001', '00000002'])
    assert st.volano == ['00000003'] and [v['ico'] for v in volani] == ['00000003']
    assert set(volani[0]) >= {'radky', 'uplnost', 'fronta'}    # actor z nich po restartu skládá CSV


def test_zatez_actor_uklid_souboru(tmp_path):
    d = tmp_path / 'data' / 'sl' / '00000001'; d.mkdir(parents=True); (d / 'x.pdf').write_bytes(b'%PDF')
    actor_main.zpracuj(dict(icos=['1'], yearFrom=2024, yearTo=2024, mode='fast'), str(tmp_path), None, _Stah(), uklid=True)
    assert not d.exists()


def test_zatez_cteni_rozbite_soubory_neshodi_firmu(tmp_path):
    d = tmp_path / 'sl' / '00000001'; d.mkdir(parents=True)
    soub = {2020: ('a.pdf', b''), 2021: ('b.pdf', b'%PDF-1.4\n' + random.Random(1).randbytes(20000)),
            2022: ('c.zip', b'PK\x03\x04' + b'\0' * 100), 2023: ('d.xml', b'<?xml version="1.0"?><UcetniZaverka><a>')}
    for r, (fn, b) in soub.items(): (d / fn).write_bytes(b)
    pod = [dict(rok=r, popis='', soubory=[str(d / fn)]) for r, (fn, _) in soub.items()]
    rad, upl, _ = pipeline.zpracuj_firmu('00000001', pod, None, str(tmp_path))
    assert rad == [] and {u['rok'] for u in upl} == set(soub)
    assert all(u['stav_vzz'].startswith('nepřečteno') for u in upl)


def test_zatez_standard_bez_tesseractu_nespusti(tmp_path, monkeypatch):
    from justice_ucetni import ocr as O
    monkeypatch.delenv('JU_BEZ_TESSERACTU', raising=False)
    monkeypatch.setattr(O.TesseractOcr, 'dostupny', lambda self: False)
    assert actor_main.ocr_zdroje('fast', str(tmp_path)) is None
    with pytest.raises(RuntimeError, match='Tesseract'):
        actor_main.ocr_zdroje('standard', str(tmp_path))
    monkeypatch.setenv('JU_BEZ_TESSERACTU', '1'); var = []
    actor_main.ocr_zdroje('audited', str(tmp_path), log=var.append)
    assert var and var[0].startswith('VAROVÁNÍ')
    monkeypatch.delenv('JU_BEZ_TESSERACTU')
    monkeypatch.setattr(O.TesseractOcr, 'dostupny', lambda self: self.model != 'fast'); var = []
    z = actor_main.ocr_zdroje('standard', str(tmp_path), log=var.append)   # jen jeden chybí → varování, běh jede
    assert var and 'fast' in var[0] and any(getattr(x, 'model', '') == 'best' for x in z)
