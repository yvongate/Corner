"""Tous les championnats : choix des 2 meilleurs, enquete des experts, controle des faits. Ni reseau ni IA."""
import json
import subprocess
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from agent_corner import base, decisions, meilleurs, reglages
from agent_corner.raisonnement import ia as module_ia
from agent_corner.raisonnement import recherche, roles

A, B = "italy/serie-a", "england/premier-league"
MAINTENANT = datetime.now(timezone.utc)
DOSSIER = "calcul 71.2 % | <=5 12/17 | tirs 5.4"


def heure(h):
    return (MAINTENANT + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


def final(decision="GARDER", absents="aucun", faits=("DOSSIER | 12/17 | solide", "R1 | 7/8 | regulier", "DOSSIER | 5.4 | peu de tirs")):
    return "\n".join(["lecture: texte", *(f"fait: {f}" for f in faits), "scenario: calme", f"absents: {absents}", "lecons: aucune", "contre: une serie",
                      f"decision: {decision} | 74 | raison"])


ARBITRE = "\n".join([f"{e}: texte" for e in roles.ETAPES["arbitre"][:-1]] + ["decision: {} | 72 | raison arbitre"])


class FausseEnquete:
    texte = DOSSIER

    def repondre(self, question):
        return "5 ou moins 7/8"

    def exact(self, source, valeur, reponses):
        return recherche.contient(DOSSIER if source == "DOSSIER" else reponses.get(source, ""), valeur)


@pytest.fixture
def monde(tmp_path, monkeypatch):
    """Deux championnats ; `m.prevu[role, match]` remplace la reponse finale d'une IA."""
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    monkeypatch.setattr(reglages, "CHAMPIONNATS", {A: "Serie A", B: "Premier League"})
    monkeypatch.setattr(reglages, "ia", lambda role: f"faux:{role}")
    m = SimpleNamespace(appels=[], prevu={}, niveaux={}, rows={A: [], B: []})

    class Appel:
        def __init__(self, nom, reflexion=None):
            self.nom, self.role = nom, nom.split(":")[1]
            m.niveaux[self.role] = reflexion

        def demander(self, messages):
            match = messages[1]["content"].split("dossier de ")[1].split()[0]
            m.appels.append((self.role, match, messages))
            if self.role == "arbitre":
                r = m.prevu.get((self.role, match), ARBITRE.format("GARDER"))
            elif len(messages) == 2:
                r = "CHERCHER: semblables"
            else:
                r = m.prevu.get((self.role, match), final())
            if isinstance(r, Exception):
                raise r
            return r
    monkeypatch.setattr(roles, "IA", Appel)

    def ajouter(ligue, id, proba, reference=.70, h=2, decision="OUI"):
        with closing(base.connect()) as con:
            con.execute("INSERT INTO predictions (match_id, league, start_time, home, away, proba, reference, seuil, decision,"
                        " motif, enregistre_le) VALUES (?,?,?,?,'X',?,?,.72,?,'motif','')",
                        (id, ligue, heure(h), id, proba, reference, decision))
            con.commit()
        m.rows[ligue].append(id)
    m.ajouter = ajouter
    monkeypatch.setattr(meilleurs.source, "fixtures", lambda ligue: m.rows[ligue])
    monkeypatch.setattr(meilleurs.collecte, "run", lambda ligue: 0)
    monkeypatch.setattr(meilleurs.prediction, "today", lambda fixtures, now: fixtures)
    monkeypatch.setattr(meilleurs.prediction, "predict_today", lambda ligue, now: decisions.lignes(m.rows[ligue]))
    monkeypatch.setattr(meilleurs.graphe, "monter", lambda ligue, rows: ([
        {"id": r["match_id"], "match": r["home"], "dossier": f"dossier de {r['match_id']} : {DOSSIER}", "equipes": [{"nom": "h", "matchs": []}, {"nom": "a", "matchs": []}],
         "lecons": ("LECONS de ce championnat", 2),
         "enquete": FausseEnquete()} for r in rows], []))
    monkeypatch.setattr(meilleurs.graphe.fiches, "obtenir", lambda e: {"sections": {"style": "s"}, "matchs": {}})
    m.analyser = lambda **k: meilleurs.analyser(MAINTENANT, **k)
    return m


def etudies(m):
    """Matchs etudies, dans l'ordre."""
    return list(dict.fromkeys(match for _, match, _ in m.appels))


def test_les_2_plus_au_dessus_de_leur_championnat(monde):
    # b1 a une probabilite plus faible que a2, mais depasse plus la moyenne de SON championnat.
    for id, p, h in (("a1", .80, 5), ("a2", .79, 1), ("a3", .78, 3), ("a4", .73, 2), ("a5", .74, 2)):
        monde.ajouter(A, id, p, h=h)
    monde.ajouter(A, "non", .60, decision="JE PASSE")
    monde.ajouter(B, "b1", .734, reference=.64, h=4)
    vus = []
    texte = monde.analyser(suivi=vus.append)
    assert etudies(monde) == ["b1", "a1"]                                   # le plus proche d'abord
    assert "7 match(s) à venir calculé(s), 2 retenu(s)" in texte and "4 autre(s) OUI" in texte
    assert "(Premier League, calcul 73 %)" in texte and "Experts : 4 pour, 0 contre" in texte and "raison arbitre" in texte
    assert any("match 1 sur 2" in v and "b1" in v for v in vus) and any("match 2 sur 2" in v and "a1" in v for v in vus)


def test_redemander_ne_refait_rien_et_ne_remplace_pas_un_refus(monde):
    for n in range(6):
        monde.ajouter(A, f"a{n}", .80 - n / 100)
    monde.prevu["arbitre", "a0"] = ARBITRE.format("PASSER")
    premier = monde.analyser()
    assert premier.count("raison arbitre") == 2 and "⛔ JE PASSE" in premier
    monde.appels.clear()
    assert monde.analyser() == premier and not monde.appels


def test_deux_au_plus_mais_jamais_force(monde):
    monde.ajouter(A, "a1", .80)
    monde.ajouter(A, "non", .60, decision="JE PASSE")
    assert "2 match(s) à venir calculé(s), 1 retenu(s)" in monde.analyser() and etudies(monde) == ["a1"]


def test_un_match_deja_decide_prend_une_place_sans_appel(monde):
    monde.ajouter(A, "a1", .80)
    decisions.trancher("a1", {"decision": "GARDER", "raison": "deja decide"})
    texte = monde.analyser()
    assert not monde.appels and "deja decide" in texte and "Experts" not in texte


def test_experts_et_arbitre_toujours_en_extra(monde, monkeypatch):
    monkeypatch.setenv("REFLEXION", "low")
    monde.ajouter(A, "a1", .80)
    monde.analyser()
    assert set(monde.niveaux) == {*reglages.EXPERTS, "arbitre"} and set(monde.niveaux.values()) == {"xhigh"}
    assert reglages.reflexion("analyste") == "low"


def test_experts_separes_puis_arbitre_qui_lit_les_quatre(monde):
    monde.ajouter(A, "a1", .80)
    monde.prevu["expert_danger", "a1"] = final("PASSER")
    texte = monde.analyser()
    assert "Experts : 3 pour, 1 contre" in texte and "✅ OUI" in texte
    for role, _, messages in monde.appels:
        contenu = messages[1]["content"]
        if role == "arbitre":
            assert all(f"# Avis : {r}" in contenu for r in reglages.EXPERTS) and "decision: PASSER" in contenu
        else:
            assert "Avis" not in contenu and "documentaliste" in messages[0]["content"]


def test_forfait_epuise_arret_propre_puis_reprise(monde, monkeypatch):
    monkeypatch.setattr(meilleurs, "NOMBRE", 3)
    monde.ajouter(A, "a1", .80, h=1)
    monde.ajouter(A, "a2", .79, h=2)
    monde.ajouter(A, "a3", .78, h=3)
    monde.prevu["expert_defense", "a2"] = module_ia.LimiteForfait("hit your limit, resets 5pm")
    texte = monde.analyser()
    assert "Limite de ton forfait" in texte and "resets 5pm" in texte and "a3" not in etudies(monde)
    assert [decisions.finale(r) for r in decisions.lignes(["a1", "a2", "a3"])] == ["OUI", "NON RAISONNE", "NON RAISONNE"]
    monde.prevu.clear(), monde.appels.clear()
    assert "Limite" not in monde.analyser() and etudies(monde) == ["a2", "a3"]
    assert [decisions.finale(r) for r in decisions.lignes(["a2", "a3"])] == ["OUI", "OUI"]


def test_claude_deconnecte_arret_propre(monde):
    monde.ajouter(A, "a1", .80, h=1)
    monde.ajouter(A, "a2", .79, h=2)
    monde.prevu["expert_defense", "a1"] = module_ia.ConnexionPerdue("Not logged in")
    texte = monde.analyser()
    assert "Claude n'est plus connecté" in texte and "/login" in texte and "Not logged in" not in texte
    assert "Limite" not in texte and "a2" not in etudies(monde)


def test_une_panne_n_arrete_ni_les_championnats_ni_les_matchs(monde, monkeypatch):
    monde.ajouter(A, "a1", .80)
    monde.ajouter(B, "b1", .80, h=1)
    monde.ajouter(B, "b2", .79, h=3)
    monde.prevu["arbitre", "b1"] = RuntimeError("panne")

    def run(ligue):
        if ligue == A:
            raise OSError
        return 0
    monkeypatch.setattr(meilleurs.collecte, "run", run)
    texte = monde.analyser()
    assert "Serie A : calcul impossible. Erreur inattendue (OSError)." in texte and "b1 : panne" in texte
    assert [decisions.finale(r) for r in decisions.lignes(["b1", "b2"])] == ["NON RAISONNE", "OUI"]


def test_un_match_trop_proche_n_est_pas_choisi(monde):
    monde.ajouter(A, "proche", .85, h=.05)
    monde.ajouter(A, "a1", .80)
    assert "1 autre(s) OUI" in monde.analyser() and etudies(monde) == ["a1"]


def test_aucun_match_aujourdhui(monde):
    assert "Aucun match à venir" in monde.analyser() and not monde.appels


# ---- un expert --------------------------------------------------------------

def enqueter(monkeypatch, *reponses, texte=DOSSIER):
    recus, reste = [], list(reponses)

    class Appel:
        nom = "faux:x"

        def __init__(self, *a):
            pass

        def demander(self, messages):
            recus.append(messages[-1]["content"])
            return reste.pop(0)
    monkeypatch.setattr(roles, "IA", Appel)
    return roles.enqueter("expert_attaque", texte, FausseEnquete()), recus


def test_deux_tours_de_questions_puis_avis(monkeypatch):
    q = "CHERCHER: semblables"
    a, recus = enqueter(monkeypatch, f"{q}\n{q}", q, final(faits=("R3 | 7/8 | x",) * 3))
    assert "## R2" in recus[1] and "dernières questions" in recus[1] and "## R3" in recus[2] and "maintenant" in recus[2]
    assert a["decision"] == "GARDER" and a["etapes"]["questions"].count("semblables") == 3


def test_sans_question_ou_avec_une_question_de_trop_la_reponse_est_refusee(monkeypatch):
    q = "CHERCHER: semblables"
    a, recus = enqueter(monkeypatch, final(), q, q, q, final())
    assert "pose d'abord" in recus[1] and "plus de question" in recus[4] and a["decision"] == "GARDER"


def test_un_fait_faux_est_retire_et_signale(monkeypatch):
    a, _ = enqueter(monkeypatch, "CHERCHER: semblables", final(faits=("R1 | 7/8 | vrai", "DOSSIER | 13/17 | faux", "DOSSIER | 5.4 | vrai")))
    assert a["etapes"]["faits retires"] == "1" and "13/17" not in roles.ecrire(a)


def test_trop_de_faits_faux_l_avis_est_refait(monkeypatch):
    a, recus = enqueter(monkeypatch, "CHERCHER: semblables", final(faits=("DOSSIER | 13/17 | faux",) * 3), final())
    assert "absents de leur source" in recus[2] and "faits retires" not in a["etapes"]


ABSENTS = ("equipe: x | titulaires habituels annonces absents: Lopez A. [LATERAL, Injury, incertain], Joao Sousa [milieu, Cards]\n"
           "equipe: y | titulaires habituels annonces absents: aucun\n")


def test_un_expert_doit_parler_de_chaque_absent(monkeypatch):
    a, recus = enqueter(monkeypatch, "CHERCHER: semblables", final(), final(absents="Lopez manque, moins de centres"),
                        final(absents="Lopez et Sousa manquent"), texte=ABSENTS + DOSSIER)
    assert "il manque : Lopez A., Joao Sousa)" in recus[2] and "il manque : Joao Sousa)" in recus[3]
    assert a["etapes"]["absents"] == "Lopez et Sousa manquent"


@pytest.mark.parametrize("role", ["analyste", "contradicteur", "juge", "arbitre"])
def test_celui_qui_tranche_repond_a_chaque_chiffre_defavorable(monkeypatch, role):
    def reponse(defavorables):
        dit = {"absents": "Lopez, Sousa", "defavorables": defavorables}
        return "\n".join([f"{e}: {dit.get(e, 'texte')}" for e in roles.ETAPES[role][:-1]] + ["decision: GARDER | 72 | r"])
    recus, reste = [], [reponse("D1 sans cause"), reponse("D1 sans cause ; D2 autre lieu")]
    monkeypatch.setattr(roles, "IA", lambda *a: SimpleNamespace(
        nom="faux", demander=lambda messages: recus.append(messages[-1]["content"]) or reste.pop(0)))
    texte = ABSENTS + "CHIFFRES DEFAVORABLES (matchs a 5 corners ou moins ; championnat 70 %): D1 X a domicile 2/6 | D2 Y sur la saison 7/15"
    assert roles.consulter(role, texte)["etapes"]["defavorables"].endswith("autre lieu")
    assert "il manque : D2)" in recus[1] and not reste


# ---- le documentaliste ----------------------------------------------------------

@pytest.mark.parametrize("valeur, vrai", [("7/8", True), ("7/8 à 5 ou moins", True), ("1,9", True), ("71 %", False), ("71.2 %", True),
                                          ("17/8", False), ("7/80", False), ("1.95", False), ("beaucoup", False), ("9", False)])
def test_un_nombre_doit_etre_ecrit_tel_quel(valeur, vrai):
    assert recherche.contient("calcul 71.2 %, 5 ou moins 7/8, obtient 1.9", valeur) == vrai


@pytest.fixture
def enquete():
    """Leeds : 4-3 a domicile en menant, 0-2 dehors en etant mene, 1-1 dehors a egalite."""
    e = recherche.Enquete(None, {"home": "Leeds", "home_id": "L", "away": "Fulham", "away_id": "F"}, DOSSIER)
    ligne = lambda date, corners, lieu, genre, pause: {
        "date": date, "corners": corners, "lieu": lieu, "genre": genre, "pause": pause, "adversaire": "Y", "rang": 18, "place": "bas" if lieu == "domicile" else "haut", "texte": f"### {date} tirs 9-4",
        "pour": int(corners[0]), "contre": int(corners[2]), "total": "haut" if int(corners[0]) + int(corners[2]) > 5 else "bas"}
    e.__dict__["matchs"] = {"L": [ligne("08-24", "4-3", "domicile", "moyen", "mene"), ligne("09-01", "0-2", "exterieur", "dominant", "est mene"),
                                  ligne("09-14", "1-1", "exterieur", "dominant", "egalite")], "F": []}
    return e


@pytest.mark.parametrize("question, attendu", [
    ("matchs | Leeds", "3 match(s) : obtient 1.7, concede 2.0, total 3.7, 5 ou moins 2/3"),
    ("Matchs | leeds | lieu=extérieur | pause=est mené", "1 match(s) : obtient 0.0"),
    ("matchs | Leeds | derniers=2 | total=haut", "1 match(s) : obtient 4.0"),
    ("matchs | Leeds | place=bas", "contre Y (18e, bas du classement, moyen) : 4-3, a la pause elle mene"),
    ("recit | Leeds | 09-01", "### 09-01 tirs 9-4"),
    ("recit | Leeds | 10-10", "aucun match"),
    ("recit | Leeds", "demande impossible : recit"),
    ("matchs | Arsenal", "demande impossible : equipe"),
    ("matchs | Leeds | meteo=pluie", "demande impossible : filtre inconnu"),
    ("cotes | Leeds", "demande impossible : type inconnu")])
def test_questions(enquete, question, attendu):
    assert attendu in enquete.repondre(question)


@pytest.mark.parametrize("source, valeur, vrai", [
    ("Leeds 08-24", "4-3", True), ("Leeds 08-24", "3-4", False), ("Leeds 08-24", "tirs 9-4", True), ("Leeds 08-24", "9-4", True), ("Leeds 08-24", "5-2", False), ("Leeds 12-25", "4-3", False),
    ("Fulham 08-24", "4-3", False), ("DOSSIER", "12/17", True), ("R1", "7/8", True), ("R2", "7/8", False), ("FICHE", "12/17", False)])
def test_controle_des_faits(enquete, source, valeur, vrai):
    assert enquete.exact(source, valeur, {"R1": "5 ou moins 7/8"}) == vrai


# ---- le forfait -------------------------------------------------------------------

def test_limite_du_forfait_reconnue_et_appels_suivants_evites(tmp_path, monkeypatch):
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    monkeypatch.setitem(module_ia._limite, "quand", None)
    monkeypatch.setattr(module_ia.shutil, "which", lambda _: "claude")
    lances = []

    def run(cmd, **k):
        lances.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, json.dumps({"is_error": True, "result": "You've hit your session limit · resets 5pm"}), "")
    monkeypatch.setattr(module_ia.subprocess, "run", run)
    appel = module_ia.IA("abonnement:x", "xhigh")
    for _ in range(3):
        with pytest.raises(module_ia.LimiteForfait, match="resets 5pm"):
            appel.demander([{"content": "c"}, {"content": "t"}])
    assert len(lances) == 1 and lances[0][lances[0].index("--effort") + 1] == "xhigh"


@pytest.mark.parametrize("texte", ["Prompt is too long", "Invalid API key", "API Error: 500"])
def test_une_autre_erreur_n_est_pas_une_limite(monkeypatch, texte):
    monkeypatch.setitem(module_ia._limite, "quand", None)
    assert type(module_ia._refuser(texte)) is module_ia.ErreurIA and module_ia._limite["quand"] is None
