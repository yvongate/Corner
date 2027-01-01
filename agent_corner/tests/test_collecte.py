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


# ---- l'article d'avant-match (textes inventes) ----------------------------------------------

DEBUT = ('[p][b]Alpha host [a href="/team/beta/x1/" variant="link"]Beta[/a] on Sunday.[/b] Alpha start as the outsider at 21%. Beta stand at 55%.[/p]'
         '[h2]Current Form[/h2][p]Alpha won 2-0 last time out. Bookmakers have cut the odds on Beta all week. Beta are unbeaten (W3, D1).[/p]'
         '[image alt="Win Probability" id="7" /][p]Beta lost at St. Gamma.[/p]'
         '[h2]Team News[/h2][p]Line-ups will appear on Flashscore before kick-off.[/p]')
NET = "Alpha host Beta on Sunday.\nCurrent Form :\nAlpha won 2-0 last time out. Beta are unbeaten (W3, D1).\nBeta lost at St. Gamma."


@pytest.fixture
def page(monkeypatch):
    """`page(apercu)` : ce que contient la page du match."""
    monkeypatch.setattr(source._m, "get_page", lambda chemin, expect: f"{chemin} {expect}")
    return lambda apercu: monkeypatch.setattr(source._m.P, "page_environment", lambda html: {
        "/match/m1/ m1": {"eventPreview": apercu} if apercu is not ... else {}}[html])


@pytest.mark.parametrize("fin, reste", [
    ("[h2]Betting Analysis[/h2][p]Back under 2.5 goals at 1.85.[/p][p][i]Author: Someone[/i][/p]", ""),
    ("[h2]Betting Insights[/h2][p]Take under 3 goals.[/p][h2]Match Notes[/h2][p]Beta have one red card.[/p][p]A preview generated using AI.[/p]",
     "\nMatch Notes :\nBeta have one red card.")])
def test_article_d_avant_match_sans_rien_sur_les_paris(page, fin, reste):
    """Les deux formes d'articles : le conseil de pari est une partie, mais les cotes sont aussi citees ailleurs."""
    page({"contentParsed": DEBUT + fin, "publishedAt": 1798630936})
    assert source.avant_match("m1") == ("2026-12-30", NET + reste)


@pytest.mark.parametrize("apercu", [..., None, {}, {"contentParsed": ""}, {"contentParsed": None},
                                    {"contentParsed": "[h2]Betting Tips[/h2][p]Alpha to score first.[/p]", "publishedAt": 1798630936}])
def test_article_d_avant_match_pas_publie(page, apercu):
    page(apercu)
    assert source.avant_match("m1") is None


@pytest.mark.parametrize("phrase, gardee", [
    ("They look good value here.", False), ("Despite their underdog status, Alpha won.", False), ("Alpha have a 62% chance of winning.", False),
    ("Beta are the favourites.", False), ("We predict a draw.", False), ("Beta are 49% to win.", False),
    ("Beta's four away games all had over 10.5 corners.", True), ("Passes completed near the box: 71% (others 64%).", True),
    ("Alpha bounced back from two goals down.", True), ("Beta have the better defence.", True)])
def test_une_phrase_tiree_des_cotes_est_retiree(page, phrase, gardee):
    page({"contentParsed": f"[h2]Form[/h2][p]Alpha won. {phrase}[/p]", "publishedAt": None})
    assert source.avant_match("m1") == ("date inconnue", "Form :\nAlpha won." + f" {phrase}" * gardee)
