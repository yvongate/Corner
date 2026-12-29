import sqlite3

import pytest

from agent_corner.calcul import essai


@pytest.fixture(autouse=True)
def base_rapide(monkeypatch):
    """N'attend pas le disque a chaque ecriture : les bases des tests sont jetables."""
    vrai = sqlite3.connect

    def connect(*a, **k):
        con = vrai(*a, **k)
        con.execute("PRAGMA synchronous=OFF")
        return con
    monkeypatch.setattr(sqlite3, "connect", connect)


@pytest.fixture(autouse=True)
def sans_essai(monkeypatch):
    """Les petites bases des tests ont trop peu de matchs pour le second calcul : il a ses tests dans test_essai.py."""
    monkeypatch.setattr(essai, "noter", lambda rows: [])
