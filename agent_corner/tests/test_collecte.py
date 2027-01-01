"""Lecture des pages de resultats de Flashscore. Aucun appel au reseau."""
import pytest

from agent_corner.collecte import source


@pytest.fixture
def site(monkeypatch):
    """`site(pages, total)` : chaque page est une liste d'identifiants. Rend les numeros des pages lues."""
    def installer(pages, total):
        lues = []

        def lire(ref, page):
            lues.append(page)
            ids = pages[page - 1] if page <= len(pages) else []
            return {"season": "2025/2026", "matches": [{"id": i} for i in ids],
                    "pagination": {"total_count": total, "total_pages": -(-(total or 1) // len(pages[0] or [0]))}}
        monkeypatch.setattr(source._r, "resolve_tournament", lambda link: link)
        monkeypatch.setattr(source._t, "get_results", lire)
        return lues
    return installer


def ids(link="championnat"):
    saison, matchs = source.results(link)
    assert saison == "2025/2026"
    return [m["id"] for m in matchs]


def test_la_derniere_page_est_lue_meme_si_la_premiere_est_plus_longue(site):
    """Liga Portugal 2025/2026 : 104 matchs en page 1, puis 100, 100 et 8, avec 4 doublons. 308 / 104 annonce 3 pages."""
    pages = [range(104), range(100, 200), range(200, 300), range(300, 308)]
    lues = site(pages, 308)
    assert ids() == list(range(308)) and lues == [1, 2, 3, 4]


def test_pas_de_page_lue_pour_rien(site):
    lues = site([range(100), range(100, 160)], 160)
    assert len(ids()) == 160 and lues == [1, 2]


@pytest.mark.parametrize("total", [None, 500])
def test_s_arrete_toujours(site, total):
    """Total inconnu, ou plus grand que ce que le site donne vraiment."""
    lues = site([range(100), range(100, 120)], total)
    assert len(ids()) == 120 and lues == [1, 2, 3]


def test_saison_pas_commencee(site):
    lues = site([[]], None)
    assert ids() == [] and lues == [1]
