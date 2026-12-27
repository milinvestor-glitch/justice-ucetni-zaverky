import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import socket
import pytest


@pytest.fixture(autouse=True)
def _bez_site(monkeypatch, tmp_path_factory):
    """Žádný test nesmí na síť."""
    puvodni = socket.socket.connect

    def connect(self, adresa):
        if isinstance(adresa, tuple) and adresa[0] not in ('127.0.0.1', '::1', 'localhost'):
            raise AssertionError(f'test se pokusil o síťové spojení: {adresa}')
        return puvodni(self, adresa)
    monkeypatch.setattr(socket.socket, 'connect', connect)
    yield
