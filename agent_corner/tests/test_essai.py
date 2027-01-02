"""L'essai (second calcul) : il repond avant le match, une seule fois, et ne touche jamais aux vraies decisions."""
from contextlib import closing
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from agent_corner import base, bilan, decisions, graphe, meilleurs, presentation, reglages
from agent_corner.calcul import essai, modele
from agent_corner.calcul.analyse import League
from agent_corner.calcul.essai import noter          # la vraie : conftest la remplace pour les autres tests

A, B = "italy/serie-a", "england/premier-league"
EQUIPES, DEBUT = 10, datetime(2026, 8, 1, 15, tzinfo=timezone.utc)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
PLUS_TARD, PASSE = (iso(datetime.now(timezone.utc) + timedelta(hours=h)) for h in (2, -1))


@pytest.fixture
def ligues(tmp_path, monkeypatch):
    """Deux championnats de 170 matchs deja joues ; on tire deux fois plus de corners dans le second."""
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    monkeypatch.setattr(reglages, "CHAMPIONNATS", {A: "Serie A", B: "Premier League"})
    rng = np.random.default_rng(0)
    with closing(base.connect()) as con:
        for ligue, moyenne in ((A, 1.8), (B, 3.6)):
            for n in range(170):
                h, a = rng.choice(EQUIPES, 2, replace=False)
                con.execute("INSERT INTO matches (id, league, season, start_time, home_id, home, away_id, away, home_goals,"
                            " away_goals, ck1_home, ck1_away) VALUES (?,?,'2026/2027',?,?,?,?,?,?,?,?,?)",
                            (f"{ligue}{n}", ligue, iso(DEBUT + timedelta(hours=20 * n)), f"id{h}", f"e{h}", f"id{a}", f"e{a}",
                             int(rng.integers(4)), int(rng.integers(4)), int(rng.poisson(moyenne)), int(rng.poisson(moyenne))))
        con.commit()


def predire(id, ligue=A, quand=PLUS_TARD, decision="OUI", home="e1", proba=.8):
    with closing(base.connect()) as con:
        con.execute("INSERT INTO predictions (match_id, league, start_time, home, away, proba, reference, seuil, decision, motif,"
                    " enregistre_le) VALUES (?,?,?,?,'e2',?,.7,.75,?,'motif','')", (id, ligue, quand, home, proba, decision))
        con.commit()


def repondre(id, decision, proba, ligue=A):
    with closing(base.connect()) as con:
        con.execute("INSERT INTO essais VALUES (?,?,'2026/2027',?,.72,?,'')", (id, ligue, proba, decision))
        con.commit()


def notes():
    with closing(base.connect()) as con:
        return {r["match_id"]: dict(r) for r in con.execute("SELECT * FROM essais")}


def test_un_championnat_ajoute_ensuite_ne_change_pas_l_essai(ligues, monkeypatch):
    predire("m1")
    predire("m2", ligue="greece/super-league")
    with closing(base.connect()) as con:
        con.execute("INSERT INTO matches SELECT 'g'||id, 'greece/super-league', season, round, start_time, home_id, home, away_id, away,"
                    " home_goals, away_goals, home_goals_2h, away_goals_2h, ck1_home, ck1_away, stats, fetched, fetched_at"
                    " FROM matches WHERE league=?", (B,))
        con.commit()
    assert noter(decisions.lignes(["m1", "m2"])) == [] and set(notes()) == {"m1"}
    seul = notes()["m1"]["proba"]
    monkeypatch.setitem(reglages.CHAMPIONNATS, "greece/super-league", "Grèce")
    with closing(base.connect()) as con:
        con.execute("DELETE FROM essais")
        con.commit()
    assert noter(decisions.lignes(["m1", "m2"])) == [] and notes()["m1"]["proba"] == seul and len(notes()) == 1


def test_l_avenir_ne_change_rien(ligues):
    """Meme reponse avec tous les matchs en base, ou seulement ceux d'avant."""
    milieu = iso(DEBUT + timedelta(hours=20 * 120))
    tout = {x: modele.dataset(League(x)) for x in (A, B)}
    avant = {x: [r for r in rows if r["time"] < milieu] for x, rows in tout.items()}
    un, deux = ({x: essai.Lignes(rows) for x, rows in d.items()} for d in (tout, avant))
    test = un[A].x[-2:]
    assert essai.prevoir(un, A, milieu, test) == pytest.approx(essai.prevoir(deux, A, milieu, test))


def test_chaque_championnat_garde_sa_moyenne(ligues):
    """Les memes equipes, vues dans deux championnats : seul celui ou l'on tire beaucoup de corners est dangereux."""
    lignes = {x: essai.Lignes(modele.dataset(League(x))) for x in (A, B)}
    moyen = np.zeros_like(lignes[A].x[:2])
    p = {x: float(essai.prevoir(lignes, x, "2027", moyen)[0]) for x in (A, B)}
    vrai = {x: float((lignes[x].y.reshape(-1, 2).sum(1) <= 5).mean()) for x in (A, B)}
    assert all(abs(p[x] - vrai[x]) < .12 for x in p) and p[A] - p[B] > .4


def test_trop_peu_de_matchs_aucune_reponse(ligues):
    lignes = {x: essai.Lignes(modele.dataset(League(x))) for x in (A, B)}
    assert essai.prevoir(lignes, A, iso(DEBUT + timedelta(hours=20 * 50)), lignes[A].x[-2:]) is None


def test_une_seule_reponse_et_avant_le_coup_d_envoi(ligues):
    predire("futur")
    predire("commence", quand=PASSE)
    avant = decisions.lignes(["futur", "commence"])
    assert noter(avant) == []
    n = notes()
    assert set(n) == {"futur"} and 0 < n["futur"]["proba"] < 1
    assert n["futur"]["decision"] == ("OUI" if n["futur"]["proba"] >= n["futur"]["seuil"] else "JE PASSE")
    with closing(base.connect()) as con:                                 # de nouveaux resultats arrivent
        con.execute("UPDATE matches SET ck1_home=ck1_home+3")
        con.commit()
    predire("ensuite")
    assert noter(decisions.lignes(["futur", "ensuite"])) == []
    assert notes()["futur"] == n["futur"] and notes()["ensuite"]["seuil"] == n["futur"]["seuil"]     # seuil fixe une fois
    apres = decisions.lignes(["futur"])[0]
    assert {k: v for k, v in apres.items() if not k.startswith("essai")} == {k: v for k, v in avant[1].items() if not k.startswith("essai")}


def test_equipe_inconnue_je_passe(ligues):
    predire("promu", home="nouvelle equipe")
    assert noter(decisions.lignes(["promu"])) == [] and notes()["promu"]["decision"] == "JE PASSE"


def test_une_panne_de_l_essai_n_arrete_rien(ligues, monkeypatch):
    predire("futur")
    monkeypatch.setattr(essai, "_calculer", lambda *a: 1 / 0)
    assert noter(decisions.lignes(["futur"])) == ["Essai pas calculé (ZeroDivisionError). Cela ne change rien aux OUI."]
    assert not notes()


def test_les_deux_boutons_demandent_l_essai(ligues, monkeypatch):
    predire("futur")
    vus = []
    monkeypatch.setattr(essai, "noter", lambda rows: vus.append([r["match_id"] for r in rows]) or ["panne"])
    assert graphe.essayer({"matchs": ["futur"]}) == meilleurs.essayer({"lignes": decisions.lignes(["futur"])}) == {"erreurs": ["panne"]}
    assert vus == [["futur"]] * 2
    for g in (graphe.construire(), meilleurs.construire()):
        assert ("calculer", "essayer") in {(a.source, a.target) for a in g.get_graph().edges}


def test_message_pour_info(ligues):
    predire("contre")
    predire("sans")
    repondre("contre", "JE PASSE", .69)
    decisions.trancher("contre", {"decision": "GARDER", "raison": "calme"})
    rows = decisions.lignes(["contre", "sans"])
    texte = presentation.message(A, rows, [], timezone.utc)
    assert "⭐ OUI FORT" in texte and "⛔" not in texte                         # la reponse de l'essai ne change pas la decision
    assert texte.count("🧪 Essai, pour info seulement") == 1 and "🧪 Essai, pour info seulement : JE PASSE (69 %)" in texte
    assert "JE PASSE (69 %)" in presentation.meilleurs(rows, {}, 2, [], [], None, timezone.utc)


def test_bilan_compare_les_deux_calculs(ligues):
    def fini(id, actuel, second, total):
        predire(id, decision=actuel, home=id)
        if second:
            repondre(id, second, .69)
        with closing(base.connect()) as con:
            con.execute("INSERT INTO matches (id, league, season, start_time, ck1_home, ck1_away) VALUES (?,?,'s',?,?,0)",
                        (id, A, PASSE, total))
            con.commit()
    assert "🧪" not in bilan.texte(bilan.lire())
    predire("attente")
    repondre("attente", "OUI", .8)
    assert "Pas encore de résultat, 1 match(s) en attente" in bilan.texte(bilan.lire())
    fini("d'avant l'essai", "OUI", None, 9)                              # jamais compte dans la comparaison
    fini("accord", "OUI", "OUI", 4)
    fini("accord rate", "OUI", "OUI", 6)
    fini("actuel seul", "OUI", "JE PASSE", 7)
    fini("essai seul", "JE PASSE", "OUI", 5)
    texte = bilan.texte(bilan.lire()).split("🧪 Essai")[1]
    assert "Calcul actuel, sans les IA : 1/3" in texte and "\n   Essai : 2/3" in texte and "Les deux disent OUI : 1/2" in texte
    assert "encore 197 OUI" in texte and "(2 sur 2)" in texte
    assert "❌ actuel seul - e2 : 7 corners\n      actuel OUI (80 %), essai JE PASSE (69 %)" in texte
    assert "✅ essai seul - e2 : 5 corners\n      actuel JE PASSE (80 %), essai OUI (69 %)" in texte
