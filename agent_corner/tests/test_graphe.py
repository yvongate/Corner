"""Le graphe complet avec une fausse IA : aucun reseau, aucun appel paye."""
from datetime import datetime, timedelta, timezone

import pytest

from agent_corner import base, decisions, fiches, graphe, presentation, reglages
from agent_corner.raisonnement import equipe, roles
from agent_corner.raisonnement.ia import ConnexionPerdue, LimiteForfait

LIGUE = "italy/serie-a"
PLUS_TARD = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def match_test(id, date, corners):
    return {"id": id, "date": date, "corners": corners, "lieu": "domicile", "genre": "moyen", "texte": f"### {date} detail",
            "adversaire": "Z", "rang": 18, "place": "bas", "tot": False, "temps": [(12, True, "mene"), (41, False, "est menee")]}


def equipe_test(match, cote):
    nom = f"{match}-{cote}"
    return {"id": nom, "nom": nom, "matchs": [match_test("j1", "08-24", "4-3")]}


def fiche(corners="4-3"):
    return "\n".join([f"08-24: {corners} | OUI | cause"] + [f"{s}: fiche, voir 08-24" for s in equipe.SECTIONS])


def reponse(role, decision="GARDER", proba=74):
    if role == "specialiste":
        return fiche()
    return "\n".join([f"{e}: texte" for e in roles.ETAPES[role][:-1]] + [f"decision: {decision} | {proba} | raison {role}"])


class FausseIA:
    """Reponses par role et par match ; une liste est consommee appel apres appel."""
    def __init__(self):
        self.prevu, self.appels = {}, []

    def __call__(self, nom, reflexion=None):
        outer = self

        class Appel:
            def __init__(self):
                self.nom = nom

            def demander(self, messages):
                role = nom.split(":")[1]
                match = next(m for m in ("m1", "m2") if m in messages[1]["content"])
                outer.appels.append((role, match, messages))
                r = outer.prevu.get((role, match), reponse(role))
                r = r.pop(0) if isinstance(r, list) else r
                if isinstance(r, Exception):
                    raise r
                return r
        return Appel()


@pytest.fixture
def ia(tmp_path, monkeypatch):
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    monkeypatch.setattr(reglages, "ia", lambda role: f"faux:{role}")
    monkeypatch.setattr(reglages, "mode", lambda: "profond")
    fausse = FausseIA()
    monkeypatch.setattr(roles, "IA", fausse)
    con = base.connect()
    for n, decision in (("m1", "OUI"), ("m2", "OUI"), ("m3", "JE PASSE")):
        con.execute("INSERT INTO predictions (match_id, league, start_time, home, away, proba, reference, attendu, seuil,"
                    " decision, motif, enregistre_le) VALUES (?,?,?,?,?,.8,.7,4,.75,?,'motif','')",
                    (n, LIGUE, PLUS_TARD, n, "X", decision))
    con.commit()
    con.close()
    monkeypatch.setattr(graphe.collecte, "run", lambda _: 0)
    monkeypatch.setattr(graphe.prediction, "predict_today", lambda *_: decisions.lignes(["m1", "m2", "m3"]))

    def preparer(etat):
        rows = [r for r in decisions.lignes(etat["matchs"]) if decisions.finale(r) == "NON RAISONNE"]
        return {"dossiers": [{"id": r["match_id"], "match": r["home"], "dossier": f"dossier {r['match_id']}",
                              "equipes": [equipe_test(r["match_id"], c) for c in (0, 1)],
                              "lecons": ("LECONS de ce championnat", 2)} for r in rows]}
    preparer.__annotations__ = {}
    monkeypatch.setattr(graphe, "preparer", preparer)
    return fausse


def resultat():
    return {r["match_id"]: decisions.finale(r) for r in decisions.lignes(["m1", "m2", "m3"])}


def roles_appeles(ia, match):
    return sorted(r for r, m, _ in ia.appels if m == match)


def test_accord_sans_juge(ia):
    texte = graphe.analyser(LIGUE)
    assert resultat() == {"m1": "OUI", "m2": "OUI", "m3": "JE PASSE"}
    assert roles_appeles(ia, "m1") == ["analyste", "contradicteur", "specialiste", "specialiste"]
    assert "⭐ OUI FORT" in texte and "m1 - X (calcul 80 %, +10 points)" in texte and "raison analyste" in texte


def test_les_oui_forts_d_abord():
    """Fort a partir de 7 points de plus que la moyenne du championnat, et seulement si les IA gardent le match."""
    def ligne(nom, proba, avis="GARDER"):
        return {"match_id": nom, "home": nom, "away": "X", "league": LIGUE, "start_time": PLUS_TARD, "proba": proba, "reference": .7, "decision": "OUI",
                "avis": avis, "avis_raison": "raison", "retire_le": None, "raison_retrait": None, "motif": "", "lecons": None, "essai": None,
                "article": "2026-12-30"}
    rows = [ligne("juste_dessous", .7699), ligne("juste_fort", .77), ligne("refuse", .8, "PASSER"), ligne("attente", .8, None)]
    texte = presentation.message(LIGUE, rows, [], timezone.utc)
    forts, ordinaires, refuses, attente = (texte.split(titre)[1].split("\n\n")[0] for _, titre in presentation.TITRES)
    assert "juste_fort - X (calcul 77 %, +7 points)" in forts and "juste_dessous - X (calcul 77 %, +6 points)" in ordinaires
    assert "refuse - X (calcul 80 %)" in refuses and "attente - X (calcul 80 %)" in attente
    assert all("📰 Avant-match lu" in x for x in (forts, ordinaires, refuses)) and "Avant-match lu" not in attente      # pas encore raisonne
    assert texte.index("OUI FORT (") < texte.index("✅ OUI (") and texte.count(" - X ") == 4 and texte.endswith(presentation.LEGENDE)
    assert "+7, c'est un OUI FORT" in presentation.LEGENDE and presentation.LEGENDE not in presentation.message(LIGUE, rows[2:], [], timezone.utc)
    assert [presentation.points({"proba": p, "reference": .7}) for p in (.75, .71, .7, .68)] == ["+5 points", "+1 point", "+0 point", "-2 points"]



def test_les_deux_disent_passer(ia):
    ia.prevu = {(r, "m1"): reponse(r, "PASSER", 60) for r in ("analyste", "contradicteur")}
    graphe.analyser(LIGUE)
    assert resultat()["m1"] == "JE PASSE" and "juge" not in roles_appeles(ia, "m1")


@pytest.mark.parametrize("verdict, final", [("GARDER", "OUI"), ("PASSER", "JE PASSE")])
def test_le_juge_tranche_un_desaccord(ia, verdict, final):
    ia.prevu = {("contradicteur", "m1"): reponse("contradicteur", "PASSER", 61), ("juge", "m1"): reponse("juge", verdict)}
    graphe.analyser(LIGUE)
    assert resultat()["m1"] == final
    texte = next(m[1]["content"] for r, match, m in ia.appels if r == "juge")
    assert "raison analyste" in texte and "raison contradicteur" in texte and "dossier m1" in texte


def test_les_deux_avis_sont_independants(ia):
    graphe.analyser(LIGUE)
    for r, match, m in ia.appels:
        if r != "specialiste":
            assert "raison" not in m[1]["content"] and f"dossier {match}" in m[1]["content"]
            assert f"FICHE {match}-0" in m[1]["content"] and f"FICHE {match}-1" in m[1]["content"]


def test_reponse_incomplete_redemandee(ia):
    ia.prevu = {("analyste", "m1"): ["identite: seul", reponse("analyste")]}
    graphe.analyser(LIGUE)
    assert resultat()["m1"] == "OUI" and roles_appeles(ia, "m1").count("analyste") == 2


@pytest.mark.parametrize("panne, dit", [(ConnexionPerdue("Not logged in"), "Claude n'est plus connecté"),
                                        (LimiteForfait("resets 5pm"), "Limite de ton forfait Claude atteinte")])
def test_arret_des_ia_dit_une_seule_fois(ia, panne, dit):
    ia.prevu = {(r, m): panne for r in ("analyste", "contradicteur") for m in ("m1", "m2")}
    texte = graphe.analyser(LIGUE)
    assert texte.count(dit) == 1 and "seront repris" in texte and "OUI" not in resultat().values()


def test_panne_jamais_oui_puis_reprise(ia):
    ia.prevu = {("contradicteur", "m1"): RuntimeError("limite atteinte")}
    texte = graphe.analyser(LIGUE)
    assert resultat() == {"m1": "NON RAISONNE", "m2": "OUI", "m3": "JE PASSE"}
    assert "NON RAISONNÉ" in texte and "limite atteinte" in texte
    ia.prevu, ia.appels = {}, []
    graphe.analyser(LIGUE)
    assert resultat()["m1"] == "OUI"
    assert not [a for a in ia.appels if a[1] == "m2"]             # deja decide : aucun nouvel appel


def test_deuxieme_demande_sans_appel(ia):
    premier = graphe.analyser(LIGUE)
    ia.appels = []
    assert graphe.analyser(LIGUE) == premier and not ia.appels


def test_mode_simple(ia, monkeypatch):
    monkeypatch.setattr(reglages, "mode", lambda: "simple")
    graphe.analyser(LIGUE)
    assert {r for r, *_ in ia.appels} == {"analyste", "specialiste"} and resultat()["m1"] == "OUI"


def test_trop_tard_apres_le_coup_denvoi(ia):
    con = base.connect()
    con.execute("UPDATE predictions SET start_time='2020-01-01T00:00:00Z' WHERE match_id='m1'")
    con.commit()
    con.close()
    graphe.analyser(LIGUE)
    assert resultat()["m1"] == "NON RAISONNE"


def test_aucun_match(ia, monkeypatch):
    monkeypatch.setattr(graphe.prediction, "predict_today", lambda *_: [])
    assert "Aucun match à venir aujourd'hui" in graphe.analyser(LIGUE) and not ia.appels


def test_fiche_gardee_puis_completee_par_le_seul_nouveau_match(ia):
    e = equipe_test("m1", 0)
    assert fiches.obtenir(e) == fiches.obtenir(e) and len(ia.appels) == 1      # relue en base
    e["matchs"].append(match_test("j2", "08-31", "1-0"))
    ia.prevu = {("specialiste", "m1"): fiche().replace("08-24: 4-3 | OUI | cause", "08-31: 1-0 | NON | autre")}
    f = fiches.obtenir(e)
    demande = ia.appels[-1][2][1]["content"]
    assert "### 08-31 detail" in demande and "### 08-24 detail" not in demande and "4-3 | OUI | cause" in demande
    assert list(f["matchs"]) == ["08-24", "08-31"] and fiches.obtenir(e) == f and len(ia.appels) == 2


@pytest.mark.parametrize("texte", [
    fiche("5-3"),                                             # corners faux
    fiche().replace("08-24: 4-3", "09-01: 4-3"),              # match inexistant
    fiche().replace("voir 08-24", "voir 11-30", 1),           # synthese qui cite un match inexistant
    fiche().split("\n", 1)[1],                                # match oublie
    fiche().replace("| OUI |", "| PEUT-ETRE |")])
def test_fiche_fausse_refusee(texte):
    with pytest.raises(ValueError):
        equipe.lire(texte, equipe_test("m1", 0))


def test_suivi_pendant_l_analyse(ia):
    vus = []
    graphe.analyser(LIGUE, suivi=vus.append)
    assert vus[0].startswith("calcul") and "2 match(s)" in vus[2] and vus[-1].startswith("1 match(s) étudié(s) sur 2")


def test_fiche_rangee_selon_la_place_avec_les_chiffres_du_programme():
    e = equipe_test("m1", 0)
    e["matchs"] += [{**match_test("j2", "08-31", "1-0"), "place": "haut", "rang": 2, "adversaire": "Y", "temps": None}]
    f = equipe.lire(fiche() + "\n08-31: 1-0 | NON | recit", e)
    t = equipe.ecrire(e, f)
    assert t.index("Contre le haut") < t.index("08-31 domicile contre Y (2e): 1-0 | NON | recit") < t.index("Contre le bas")
    assert "contre le bas du classement (1 matchs): obtient 4.0, concede 3.0" in t and "Contre le milieu" not in t
    assert "sur 1 matchs aux minutes connues: quand elle mene, 1 obtenus et 0 concedes" in t
    assert "a partir de la 40e minute: 0 obtenus et 1 concedes, sur 2 corners" in t


def test_fiche_d_un_ancien_format_refaite_mais_lisible_pour_le_passe(ia):
    e = equipe_test("m1", 0)
    vieille = {"ia": "x", "sections": {"style": "vieux"}, "matchs": {"08-24": ["4-3", "OUI", "cause"]}}
    fiches.enregistrer(e, vieille)
    assert fiches.derniere(e) == (0, None) and fiches.derniere(e, anciennes=True) == (1, vieille)
    f = fiches.obtenir(e)
    assert f["format"] == equipe.FORMAT and fiches.derniere(e) == (1, f) and len(ia.appels) == 1
    assert "MISE A JOUR" not in ia.appels[0][2][1]["content"]
