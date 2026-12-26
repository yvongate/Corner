import sqlite3

import pytest


@pytest.fixture(autouse=True)
def base_rapide(monkeypatch):
    """N'attend pas le disque a chaque ecriture : les bases des tests sont jetables."""
    vrai = sqlite3.connect

    def connect(*a, **k):
        con = vrai(*a, **k)
        con.execute("PRAGMA synchronous=OFF")
        return con
    monkeypatch.setattr(sqlite3, "connect", connect)
