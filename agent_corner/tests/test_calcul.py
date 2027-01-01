from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from agent_corner import base, reglages
from agent_corner.calcul import affiche, modele, prediction
from agent_corner.collecte import source

PARIS = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=PARIS)


def game(id, when, home="A", away="B", season="2026/2027"):
    return {"id": id, "start_time": when, "season": season, "home": {"id": home, "name": home}, "away": {"id": away, "name": away}}


def test_seulement_les_matchs_du_jour_pas_commences():
    games = [game("commence", "2026-12-27T10:59:00Z"), game("soir", "2026-12-27T20:00:00Z"),
             game("minuit_passe", "2026-12-27T23:30:00Z"), game("demain", "2026-12-28T15:00:00Z")]
    assert [g["id"] for g in prediction.today(games, NOW)] == ["soir"]     # 23:30 UTC = 0 h 30 demain a Paris


@pytest.mark.parametrize("proba, played, attendu", [
    (0.80, 10, "OUI"), (0.75, 10, "OUI"), (0.749, 10, "JE PASSE"), (0.90, 9, "JE PASSE")])
def test_regle_de_decision(proba, played, attendu):
    assert prediction.decide({"proba": proba, "reference": 0.7}, played, 0.75)[0] == attendu


def test_noms_de_championnat():
    assert {reglages.championnat(t) for t in ("Serie A", "serie-a", "italy/serie-a")} == {"italy/serie-a"}
    assert reglages.championnat("Premier League") == "england/premier-league"        # l'Egypte a la meme adresse
    assert reglages.championnat("Égypte") == "egypt/premier-league" and reglages.championnat("La Liga 2") == "spain/laliga2"
    with pytest.raises(ValueError):
        reglages.championnat("Ligue 1")


@pytest.fixture
def league(tmp_path, monkeypatch):
    """Une petite base : 12 matchs joues par A et B, seuil deja fixe a 75 %."""
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    con = base.connect()
    for n in range(12):
        con.execute("INSERT INTO matches (id, league, season, start_time, home_id, home, away_id, away, home_goals,"
                    " away_goals, ck1_home, ck1_away) VALUES (?,?,?,?,?,?,?,?,1,0,2,2)",
                    (f"m{n}", "italy/serie-a", "2026/2027", f"2026-10-{n + 1:02d}T15:00:00Z", "A", "A", "B", "B"))
    con.execute("INSERT INTO seuils VALUES ('italy/serie-a','2026/2027',0.75,'')")
    con.commit()
    con.close()
    return "italy/serie-a"


def test_une_prediction_nest_jamais_recalculee(league, monkeypatch):
    monkeypatch.setattr(prediction.source, "fixtures", lambda _: [game("x", "2026-12-27T20:00:00Z")])
    answer = {"proba": 0.80, "reference": 0.7, "attendu": 4.0}
    monkeypatch.setattr(modele, "predict", lambda *_: answer)
    assert prediction.predict_today(league, NOW)[0]["decision"] == "OUI"
    answer["proba"] = 0.10
    row = prediction.predict_today(league, NOW)[0]
    assert (row["decision"], row["proba"]) == ("OUI", 0.80)


def test_aucun_match_aujourdhui(league, monkeypatch):
    monkeypatch.setattr(prediction.source, "fixtures", lambda _: [game("x", "2026-12-29T20:00:00Z")])
    assert prediction.predict_today(league, NOW) == []


def test_premier_jour_d_une_saison(league, monkeypatch):
    """La base ne connait que la saison d'avant : ni son seuil ni ses 12 matchs par equipe ne comptent."""
    monkeypatch.setattr(prediction.source, "fixtures", lambda _: [game("x", "2026-12-27T20:00:00Z", season="2027/2028")])
    monkeypatch.setattr(modele, "predict", lambda *_: {"proba": 0.90, "reference": 0.7, "attendu": 3.0})
    with pytest.raises(prediction.SaisonJeune, match=r"^Serie A : saison trop jeune, 0 match\(s\) joué\(s\)\. .*50 environ.*10 chacune\.$"):
        prediction.predict_today(league, NOW)
    with closing(base.connect()) as con:
        assert not con.execute("SELECT 1 FROM predictions").fetchone()


def test_la_saison_vient_du_calendrier(monkeypatch):
    monkeypatch.setattr(source._r, "resolve_tournament", lambda link: link)
    monkeypatch.setattr(source._t, "get_fixtures", lambda ref: {"season": "2027", "matches": [
        {"id": "b", "start_time": "2027-01-25"}, {"id": "a", "start_time": "2027-01-24"}]})
    assert [(m["id"], m["season"]) for m in source.fixtures("argentina/liga-profesional")] == [("a", "2027"), ("b", "2027")]


def test_types_d_affiche():
    haut, milieu, bas = (("haut", True), ("milieu", False), ("bas", False))
    assert affiche.nommer(haut, bas) == ("grosse attaque contre bas du classement", True)
    assert affiche.nommer(milieu, haut) == ("grosse attaque contre milieu du classement", False)
    assert affiche.nommer(haut, haut) == ("deux grosses attaques", None)
    assert affiche.nommer(bas, bas) == ("deux equipes du bas du classement", None)
    assert affiche.nommer(bas, ("haut", False)) == ("haut contre bas du classement", False)


def test_affiche_sans_information_du_futur():
    """Le type d'un match ne change pas quand on ajoute les matchs suivants."""
    noms = [f"e{n}" for n in range(10)]
    games = []
    for j in range(16):
        tour = noms[:1] + noms[1:][j % 9:] + noms[1:][:j % 9]
        for k in range(5):
            h, a = tour[k], tour[9 - k]
            games.append({"id": f"{j}-{k}", "season": "s", "start_time": f"2026-09-{j + 1:02d}", "home_id": h, "away_id": a,
                          "home_goals": int(a[1]) // 2, "away_goals": int(h[1]) // 3, "ck1_home": 2, "ck1_away": 2})
    vus = lambda ms: {m["id"]: nom for m, nom, _ in affiche.parcourir(ms)[0]}
    debut, tout = vus(games[:50]), vus(games)
    assert debut and debut.items() <= tout.items() and min(int(i.split("-")[0]) for i in tout) == affiche.MINIMUM
