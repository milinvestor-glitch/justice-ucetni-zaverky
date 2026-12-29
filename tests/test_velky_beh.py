"""justice_ucetni/velky_beh.py: navázání běhu a co se zapíše jako hotové. Bez sítě."""
import argparse, json, os, sys, threading
from concurrent.futures import ThreadPoolExecutor

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from justice_ucetni import velky_beh  # noqa: E402
import actor_main  # noqa: E402

ICOS = ['00000011', '00000022', '00000033']


def _ok(ico):
    return dict(souhrn=[dict(ico=ico, rok=2024)], radky=[dict(ico=ico, rok=2024, radek='A')],
                uplnost=[dict(ico=ico, rok=2024)], fronta=[], chyby=[], zastaveno=None)


@pytest.fixture
def prostredi(monkeypatch, tmp_path):
    monkeypatch.setattr(velky_beh, '_EXEKUTOR', ThreadPoolExecutor)
    monkeypatch.setattr(velky_beh, 'seznam_ico', lambda nace, res, od=0, **k: [dict(ico=i, firma='F') for i in ICOS])
    monkeypatch.setattr(actor_main, 'ocr_zdroje', lambda *a, **k: [])
    a = argparse.Namespace(nace='750', od=2018, do=2025, vystup=str(tmp_path), zkouska=0, res='', procesy=1)
    return a, tmp_path


def _hotove(d):
    p = os.path.join(d, 'hotove.jsonl')
    return [json.loads(l)['ico'] for l in open(p, encoding='utf-8')] if os.path.exists(p) else []


def test_chyba_stahovani_bez_zastaveni_je_hotova(prostredi, monkeypatch):
    """Firma bez listin / s 404 u jednoho souboru (bez zastaveno) se zapíše – jinak by se běh točil donekonečna."""
    a, d = prostredi
    def firma(ico, od, do, vystup, idx=None):
        v = _ok(ico); v['chyby'] = [dict(ico=ico, chyba='nestaženo – nenalezen v OR')]; return v, 1.0
    monkeypatch.setattr(velky_beh, '_firma', firma)
    assert velky_beh.beh(a) is None
    assert sorted(_hotove(d)) == ICOS
