"""Le bilan sur une petite base dont on connait la reponse."""
from contextlib import closing
from datetime import datetime, timezone

import pytest

from agent_corner import autopsie, base, bilan, reglages

A, B = "italy/serie-a", "england/premier-league"


@pytest.fixture
def ajouter(tmp_path, monkeypatch):
    monkeypatch.setattr(reglages, "DATA", tmp_path)

    def f(id, corners=None, decision="OUI", avis="GARDER", ligue=A, roles=None, retire=None, quand="2026-12-20T15:00:00Z",
          proba=.8):
        with closing(base.connect()) as con:
            con.execute("INSERT INTO predictions (match_id, league, start_time, home, away, proba, reference, seuil,"
                        " decision, avis, retire_le, enregistre_le) VALUES (?,?,?,?,'X',?,.7,.75,?,?,?,'')",
                        (id, ligue, quand, id, proba, decision, avis, retire))
            if corners:
                con.execute("INSERT INTO matches (id, league, season, start_time, ck1_home, ck1_away) VALUES (?,?,'s',?,?,?)",
                            (id, ligue, quand, *corners))
            for role, d in (roles or {}).items():
                con.execute("INSERT INTO avis VALUES (?,?,'ia',?,.7,'r','{}','')", (id, role, d))
            con.commit()
    return f


def test_chaque_match_est_compte_au_bon_endroit(ajouter):
    ajouter("reussi", (3, 2))                                             # 5 pile = reussi
    ajouter("rate", (4, 2), ligue=B)
    ajouter("evite_bien", (6, 1), avis="PASSER", roles={"analyste": "GARDER", "contradicteur": "PASSER"})
    ajouter("evite_mal", (1, 1), avis="PASSER", roles={"analyste": "PASSER", "contradicteur": "PASSER"})
    ajouter("retire", (0, 0), avis=None, retire="2026-12-19T00:00:00Z")
    ajouter("refuse", (2, 1), decision="JE PASSE", avis=None)
    ajouter("sans_avis", (0, 1), avis=None)                               # non raisonne : jamais un OUI
    ajouter("futur")
    t = bilan.texte(bilan.lire())
    assert "OUI réussis : 1/2 (50 %)" in t and "encore 48" in t
    assert "Serie A : 1/1 (100 %)" in t and "Premier League : 0/1 (0 %)" in t
    assert "OUI en attente de résultat : 1" in t
    assert "évités : 3" in t and "1 évité(s) à raison, 2 qui" in t
    assert "Désaccords entre les IA : 1 sur 2 matchs, le juge a eu raison 1 fois" in t
    assert "sans les IA : 3/5" in t and "refusés par le calcul : 1/1" in t and "terminés : 5/7" in t
    assert "❌ 20/12 rate - X : 6 corners (4-2)" in t and "sans_avis" not in t


def test_les_oui_forts_sont_comptes_a_part(ajouter):
    ajouter("ordinaire", (4, 2), proba=.75)
    assert "fort" not in bilan.texte(bilan.lire())
    ajouter("fort", (3, 2))
    ajouter("fort_refuse", (6, 2), avis="PASSER")
    t = bilan.texte(bilan.lire())
    assert "OUI réussis : 1/2 (50 %)\n   ⭐ OUI forts : 1/1 (100 %)\n   Autres OUI : 0/1 (0 %)" in t
    assert "✅ 20/12 fort - X : 5 corners (3-2) ⭐" in t and "❌ 20/12 ordinaire - X : 6 corners (4-2)\n" in t


def test_bilan_vide(ajouter):
    ajouter("futur")
    t = bilan.texte(bilan.lire())
    assert "Aucun OUI terminé" in t and "Pour comparer" not in t


def test_ne_telecharge_que_les_championnats_utiles(ajouter, monkeypatch):
    appels = []

    def run(ligue):
        appels.append(ligue)
        raise OSError
    monkeypatch.setattr(bilan.collecte, "run", run)
    ajouter("connu", (1, 1))
    ajouter("pas_fini", ligue=A, quand="2026-12-26T14:00:00Z")
    ajouter("fini", ligue=B, quand="2026-12-26T12:30:00Z")
    erreurs = bilan.actualiser(datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc))
    assert appels == [B] and erreurs == ["Premier League : résultats indisponibles. Erreur inattendue (OSError)."]


@pytest.mark.parametrize("reussis, mot", [(38, "75 % : atteint"), (37, "pas atteint")])
def test_objectif_apres_50_oui(ajouter, reussis, mot):
    rows = [{"match_id": n, "total": 5 if n < reussis else 6, "finale": "OUI", "decision": "OUI", "league": A, "analyste": None,
             "contradicteur": None, "start_time": "2026-12-20", "home": "h", "away": "a", "corners": ""} for n in range(50)]
    assert mot in bilan.texte(rows)


REPONSE = "\n".join([f"{x}: texte" for x in autopsie.LIGNES[:-1]] + ["signe: aucun", "verdict: PARTIEL | deux series rapides"])


def test_autopsie_une_seule_fois_et_seulement_des_oui_rates(ajouter, monkeypatch):
    ajouter("reussi", (3, 2))
    ajouter("rate", (4, 2))
    ajouter("evite", (6, 1), avis="PASSER")
    ajouter("futur")
    appels = []

    def consulter(role, texte, verifier):
        appels.append(texte)
        return {"ia": "ia", **verifier(REPONSE)}
    monkeypatch.setattr(bilan, "actualiser", lambda: [])
    monkeypatch.setattr(autopsie.dossier, "Dossier", lambda *a: None)
    monkeypatch.setattr(autopsie, "demande", lambda lg, p, apres: (p["match_id"], None))
    monkeypatch.setattr(autopsie.roles, "consulter", consulter)
    t = bilan.produire()
    assert appels == ["rate"] and "en partie prévisible : 1" in t and "Leçon : texte" in t
    assert bilan.produire() == t and len(appels) == 1


def test_autopsie_en_panne_le_bilan_reste_affiche(ajouter, monkeypatch):
    ajouter("rate", (4, 2))
    monkeypatch.setattr(bilan, "actualiser", lambda: [])
    monkeypatch.setattr(autopsie.dossier, "Dossier", lambda *a: None)
    monkeypatch.setattr(autopsie, "demande", lambda *a: 1 / 0)
    t = bilan.produire()
    assert "OUI réussis : 0/1" in t and "autopsie impossible" in t and not autopsie.toutes()


@pytest.mark.parametrize("texte", [REPONSE.replace("PARTIEL", "BOF"), REPONSE.split("\n", 1)[1], REPONSE + "\nautre: x",
                                   REPONSE.replace("signe: aucun", "signe: recoit: place=bas")])
def test_autopsie_incomplete_refusee(texte):
    with pytest.raises(ValueError):
        autopsie.lire(texte)


def test_les_matchs_de_tous_les_championnats_sont_comptes_a_part(ajouter):
    ajouter("expert", (3, 2), roles={"arbitre": "GARDER"})
    ajouter("scenario", (1, 2), roles={"scenarios_1": "GARDER", "scenarios_2": "GARDER"})
    ajouter("classique", (4, 2), roles={"analyste": "GARDER", "contradicteur": "GARDER"})
    t = bilan.texte(bilan.lire())
    assert "OUI réussis : 2/3" in t and "par scénarios : 1/1" in t and "4 experts (ancienne méthode) : 1/1" in t and "par championnat : 0/1" in t
