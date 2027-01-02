"""Tous les championnats : choix des meilleurs, scenarios des deux IA, addition du danger. Ni reseau ni IA."""
import json
import subprocess
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from agent_corner import base, decisions, meilleurs, reglages
from agent_corner.raisonnement import ia as module_ia
from agent_corner.raisonnement import roles, scenarios

A, B = "italy/serie-a", "england/premier-league"
MAINTENANT = datetime.now(timezone.utc)
DOSSIER = "calcul 71.2 % | <=5 12/17 | tirs 5.4"


def heure(h):
    return (MAINTENANT + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


def avis(absents="aucun", defavorables="aucun", bascule="deux series de corners", **deroulements):
    """Une reponse complete ; sans deroulement donne, un match calme : 21 % de danger."""
    dits = deroulements or {"equilibre": (100, 2, 2)}
    lignes = {"absents": absents, "lecons": "aucune", "defavorables": defavorables,
              **{t: "{} | {} | {} | faits".format(*dits.get(t, (0, 0, 0))) for t in scenarios.TYPES}, "bascule": bascule}
    return "\n".join(f"{k}: {v}" for k, v in lignes.items())


DANGEREUX = avis(ouvert=(100, 4, 4), bascule="un siege de V")          # 81 % de danger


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
            r = m.prevu.get((self.role, match), avis())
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
    monkeypatch.setattr(meilleurs.graphe, "monter", lambda ligue, rows, calcul: ([
        {"id": r["match_id"], "match": r["home"], "dossier": f"dossier de {r['match_id']} : {DOSSIER}", "equipes": [{"nom": "h", "matchs": []}, {"nom": "a", "matchs": []}],
         "lecons": ("LECONS de ce championnat", 2), "habituel": 1 - r["reference"]} for r in rows], []))
    monkeypatch.setattr(meilleurs.graphe.fiches, "obtenir", lambda e: {"sections": {"style": "s"}, "matchs": {}})
    m.analyser = lambda **k: meilleurs.analyser(MAINTENANT, **k)
    return m


def etudies(m):
    """Matchs etudies, dans l'ordre."""
    return list(dict.fromkeys(match for _, match, _ in m.appels))


def test_les_plus_au_dessus_de_leur_championnat(monde):
    # b1 a une probabilite plus faible que a2, mais depasse plus la moyenne de SON championnat.
    for id, p, h in (("a1", .80, 5), ("a2", .79, 1), ("a3", .78, 3), ("a4", .73, 2), ("a5", .74, 2)):
        monde.ajouter(A, id, p, h=h)
    monde.ajouter(A, "non", .60, decision="JE PASSE")
    monde.ajouter(B, "b1", .734, reference=.64, h=4)
    vus = []
    texte = monde.analyser(suivi=vus.append)
    assert etudies(monde) == ["a2", "a3", "b1", "a1"]                       # le plus proche d'abord
    assert "7 match(s) à venir calculé(s), 4 retenu(s)" in texte and "2 autre(s) OUI" in texte
    assert "(Premier League, calcul 73 %, +9 points)" in texte and "21 % (36 % d'habitude)" in texte and "100 % : match équilibré, environ 4 corners" in texte
    assert any("match 1 sur 4" in v and "a2" in v for v in vus) and any("match 4 sur 4" in v and "a1" in v for v in vus)


def test_le_3e_et_le_4e_doivent_valoir_le_coup(monde):
    """Les deux premiers passent toujours ; ensuite il faut 7 points de plus que la moyenne du championnat."""
    for id, p in (("a1", .76), ("a2", .75), ("a3", .745)):
        monde.ajouter(A, id, p)
    texte = monde.analyser()
    assert etudies(monde) == ["a1", "a2"] and "2 retenu(s)" in texte and "1 autre(s) OUI" in texte
    monde.ajouter(B, "b1", .71, reference=.64, h=3)           # 7 points juste : il prend la 3e place
    monde.ajouter(B, "b2", .7099, reference=.64, h=3)
    texte = monde.analyser()
    assert etudies(monde) == ["a1", "a2", "b1"] and "3 retenu(s)" in texte and "2 autre(s) OUI" in texte


def test_les_oui_non_etudies_sont_cites_avec_leur_championnat(monde):
    for id, p, h in (("a1", .80, 1), ("a2", .79, 1), ("a3", .75, 3)):
        monde.ajouter(A, id, p, h=h)
    monde.ajouter(B, "b1", .68, reference=.655, h=2)
    monde.ajouter(B, "non", .60, decision="JE PASSE")
    fin = monde.analyser().split("2 autre(s) OUI du calcul")[1].splitlines()[1:]
    h = lambda n: (MAINTENANT + timedelta(hours=n)).strftime("%H:%M")
    assert fin == [f"{h(2)}  b1 - X (Premier League, calcul 68 %, +2 points)", f"{h(3)}  a3 - X (Serie A, calcul 75 %, +5 points)"]
    for id in ("a3", "b1"):                                   # etudies par le bouton de leur championnat : plus rien a citer
        decisions.trancher(id, {"decision": "GARDER", "raison": "calme"})
    assert "autre(s) OUI du calcul" not in monde.analyser()


def test_le_choix_suit_l_ecart_et_non_la_probabilite(monde):
    """81 % dans un championnat a 78 % passe apres 74 % dans un championnat a 64 %."""
    for id in ("a1", "a2"):
        monde.ajouter(A, id, .81, reference=.78)
    for id in ("b1", "b2"):
        monde.ajouter(B, id, .74, reference=.64)
    monde.analyser()
    assert set(etudies(monde)) == {"b1", "b2"}


def test_redemander_ne_refait_rien_et_ne_remplace_pas_un_refus(monde):
    for n in range(6):
        monde.ajouter(A, f"a{n}", .80 - n / 100)
    monde.prevu["scenarios_1", "a0"] = monde.prevu["scenarios_2", "a0"] = DANGEREUX
    premier = monde.analyser()
    assert premier.count("Danger d'avoir 6 corners ou plus") == 4 and "⛔ JE PASSE" in premier and "⭐ OUI FORT" in premier
    monde.appels.clear()
    assert monde.analyser() == premier and not monde.appels


def test_jamais_force(monde):
    monde.ajouter(A, "a1", .80)
    monde.ajouter(A, "non", .60, decision="JE PASSE")
    assert "2 match(s) à venir calculé(s), 1 retenu(s)" in monde.analyser() and etudies(monde) == ["a1"]


def test_un_match_deja_decide_prend_une_place_sans_appel(monde):
    monde.ajouter(A, "a1", .80)
    decisions.trancher("a1", {"decision": "GARDER", "raison": "deja decide"})
    texte = monde.analyser()
    assert not monde.appels and "deja decide" in texte and "À surveiller" not in texte


def test_effort_de_chaque_role(monkeypatch):
    monkeypatch.setattr(reglages, "lire", lambda nom, defaut=None: defaut)
    moyen = {r for r in reglages.ROLES if reglages.reflexion(r) == "medium"}
    assert moyen == {"specialiste", "contradicteur", "scenarios_2"}
    assert {reglages.reflexion(r) for r in set(reglages.ROLES) - moyen} == {reglages.reflexion()} == {"xhigh"}


def test_l_effort_des_scenarios_est_fixe(monde, monkeypatch):
    monkeypatch.setenv("REFLEXION", "low")
    monde.ajouter(A, "a1", .80)
    monde.analyser()
    assert monde.niveaux == {"scenarios_1": "xhigh", "scenarios_2": "medium"}
    assert reglages.reflexion("analyste") == "low"


def test_une_ia_inquiete_suffit_si_le_danger_moyen_depasse_l_habitude(monde):
    """81 % et 21 % : 51 % de danger, contre 30 % d'habitude. Le danger montre est celui de l'IA inquiete."""
    monde.ajouter(A, "a1", .80)
    monde.prevu["scenarios_2", "a1"] = DANGEREUX
    texte = monde.analyser()
    assert "⛔ JE PASSE" in texte and "51 % (30 % d'habitude)" in texte and "À surveiller : un siege de V" in texte
    assert {r: a["decision"] for r, a in decisions.avis("a1").items()} == {"scenarios_1": "GARDER", "scenarios_2": "PASSER"}


def test_les_deux_ia_travaillent_separement_et_sans_le_calcul(monde):
    monde.ajouter(A, "a1", .80)
    monde.analyser()
    assert len(monde.appels) == 2
    for _, _, messages in monde.appels:
        assert "Avis" not in messages[1]["content"] and "LECONS" in messages[1]["content"]
        assert "## Le calcul" not in messages[0]["content"] and "Lire le dossier" in messages[0]["content"]


def test_forfait_epuise_arret_propre_puis_reprise(monde, monkeypatch):
    monkeypatch.setattr(meilleurs, "NOMBRE", 3)
    monde.ajouter(A, "a1", .80, h=1)
    monde.ajouter(A, "a2", .79, h=2)
    monde.ajouter(A, "a3", .78, h=3)
    monde.prevu["scenarios_2", "a2"] = module_ia.LimiteForfait("hit your limit, resets 5pm")
    texte = monde.analyser()
    assert "Limite de ton forfait" in texte and "resets 5pm" in texte and "a3" not in etudies(monde)
    assert [decisions.finale(r) for r in decisions.lignes(["a1", "a2", "a3"])] == ["OUI", "NON RAISONNE", "NON RAISONNE"]
    monde.prevu.clear(), monde.appels.clear()
    assert "Limite" not in monde.analyser() and etudies(monde) == ["a2", "a3"]
    assert [decisions.finale(r) for r in decisions.lignes(["a2", "a3"])] == ["OUI", "OUI"]


def test_claude_deconnecte_arret_propre(monde):
    monde.ajouter(A, "a1", .80, h=1)
    monde.ajouter(A, "a2", .79, h=2)
    monde.prevu["scenarios_2", "a1"] = module_ia.ConnexionPerdue("Not logged in")
    texte = monde.analyser()
    assert "Claude n'est plus connecté" in texte and "/login" in texte and "Not logged in" not in texte
    assert "Limite" not in texte and "a2" not in etudies(monde)


def test_une_panne_n_arrete_ni_les_championnats_ni_les_matchs(monde, monkeypatch):
    monde.ajouter(A, "a1", .80)
    monde.ajouter(B, "b1", .80, h=1)
    monde.ajouter(B, "b2", .79, h=3)
    monde.prevu["scenarios_1", "b1"] = RuntimeError("panne")

    def run(ligue):
        if ligue == A:
            raise OSError
        return 0
    monkeypatch.setattr(meilleurs.collecte, "run", run)
    texte = monde.analyser()
    assert "Serie A : calcul impossible. Erreur inattendue (OSError)." in texte and "b1 : panne" in texte
    assert [decisions.finale(r) for r in decisions.lignes(["b1", "b2"])] == ["NON RAISONNE", "OUI"]


def test_un_championnat_qui_commence_n_est_pas_en_panne(monde, monkeypatch):
    monde.ajouter(A, "a1", .80)
    monde.ajouter(B, "b1", .80)
    predire = meilleurs.prediction.predict_today

    def jeune(ligue, now):
        if ligue == A:
            raise meilleurs.prediction.SaisonJeune("Serie A : saison trop jeune")
        return predire(ligue, now)
    monkeypatch.setattr(meilleurs.prediction, "predict_today", jeune)
    texte = monde.analyser()
    assert "- Serie A : saison trop jeune" in texte and "impossible" not in texte and etudies(monde) == ["b1"]


def test_seulement_des_championnats_qui_commencent(monde, monkeypatch):
    """Il y a des matchs aujourd'hui, mais aucun calcul : ne pas dire « aucun match à venir »."""
    def jeune(ligue, now):
        raise meilleurs.prediction.SaisonJeune("Serie A : saison trop jeune")
    monde.ajouter(A, "a1", .80)
    monkeypatch.setattr(meilleurs.prediction, "predict_today", jeune)
    texte = monde.analyser()
    assert "Aucun match calculé aujourd'hui." in texte and "saison trop jeune" in texte and not monde.appels


def test_un_match_trop_proche_n_est_pas_choisi(monde):
    monde.ajouter(A, "proche", .85, h=.05)
    monde.ajouter(A, "a1", .80)
    assert "1 autre(s) OUI" in monde.analyser() and etudies(monde) == ["a1"]


def test_aucun_match_aujourdhui(monde):
    assert "Aucun match à venir" in monde.analyser() and not monde.appels


# ---- les scenarios ------------------------------------------------------------

ABSENTS = ("equipe: x | titulaires habituels annonces absents: Lopez A. [LATERAL, Injury, incertain], Joao Sousa [milieu, Cards]\n"
           "equipe: y | titulaires habituels annonces absents: aucun\n")
DEFAVORABLES = "CHIFFRES DEFAVORABLES (matchs a 5 corners ou moins ; championnat 70 %): D1 X a domicile 2/6 | D2 Y sur la saison 7/15"


def consulter(monkeypatch, role, texte, verifier, *reponses):
    recus, reste = [], list(reponses)
    monkeypatch.setattr(roles, "IA", lambda *a: SimpleNamespace(
        nom="faux", demander=lambda messages: recus.append(messages[-1]["content"]) or reste.pop(0)))
    return roles.consulter(role, texte, verifier), recus


def test_le_danger_est_la_somme_des_deroulements():
    # Un seul deroulement : la loi de Poisson dit 38,4 % de 6 corners ou plus pour 5 attendus, 21,5 % pour 4.
    assert 1 - scenarios.lire(avis(ouvert=(100, 3, 2)), "", .3)["proba"] == pytest.approx(.384, abs=.001)
    a = scenarios.lire(avis(ouvert=(50, "3,0", 2), ferme=("50 %", 2, 2)), "", .3)
    assert 1 - a["proba"] == pytest.approx((.384 + .2149) / 2, abs=.001)
    assert a["decision"] == "GARDER" and scenarios.lire(avis(ouvert=(100, 3, 2)), "", .3)["decision"] == "PASSER"


@pytest.mark.parametrize("faux, erreur", [
    (avis(ouvert=(90, 3, 2)), "la somme des chances fait 90"), (avis(ouvert=(100, 30, 2)), "nombre impossible"),
    (avis(ouvert=(100, "beaucoup", 2)), "attendu chance"), (avis().replace("ferme: 0 | 0 | 0 | faits", "ferme: 0 | 0 | 0"), "ferme : attendu"),
    (avis().replace("bascule: ", "autre: "), "ligne invalide"), (avis().rsplit("\n", 1)[0], "manquantes : bascule")])
def test_une_reponse_mal_ecrite_est_refusee(faux, erreur):
    with pytest.raises(ValueError, match=erreur):
        scenarios.lire(faux, "", .3)


def test_les_deux_ia_reunies():
    a, b = (scenarios.lire(x, "", .3) for x in (avis(ouvert=(20, 3, 3), equilibre=(80, 2, 2)), avis(ouvert=(60, 4, 3), equilibre=(40, 2, 1))))
    assert scenarios.moyenne([a, b], ["H", "V"]) == [("match équilibré", 60, pytest.approx(11 / 3)), ("les deux équipes poussent", 40, 6.75)]
    fin = scenarios.conclure([a, b], .3)
    assert fin["decision"] == "PASSER" and "(30 % d'habitude)" in fin["raison"]
    assert scenarios.montrer([a, b], ["H", "V"])[0] == "60 % : match équilibré, environ 3,7 corners"
    siege = scenarios.lire(avis(**{"siege visiteur": (70, 1, 3), "siege domicile": (30, 3, 1)}), "", .3)
    assert scenarios.montrer([siege], ["H", "V"])[:2] == ["70 % : V pousse, environ 4 corners", "30 % : H pousse, environ 4 corners"]


def test_les_scenarios_parlent_de_chaque_absent_et_de_chaque_chiffre(monkeypatch):
    texte = ABSENTS + DEFAVORABLES
    a, recus = consulter(monkeypatch, "scenarios_1", texte, lambda r: scenarios.lire(r, texte, .3), avis(absents="Lopez manque", defavorables="D1 non"),
                         avis(absents="Lopez et Sousa manquent", defavorables="D1 non ; D2 oui"))
    assert "il manque : Joao Sousa, D2)" in recus[1] and a["etapes"]["absents"] == "Lopez et Sousa manquent"


@pytest.mark.parametrize("role", ["analyste", "contradicteur", "juge"])
def test_celui_qui_tranche_repond_a_chaque_chiffre_defavorable(monkeypatch, role):
    def reponse(defavorables):
        dit = {"absents": "Lopez, Sousa", "defavorables": defavorables}
        return "\n".join([f"{e}: {dit.get(e, 'texte')}" for e in roles.ETAPES[role][:-1]] + ["decision: GARDER | 72 | r"])
    a, recus = consulter(monkeypatch, role, ABSENTS + DEFAVORABLES, None, reponse("D1 sans cause"), reponse("D1 sans cause ; D2 autre lieu"))
    assert a["etapes"]["defavorables"].endswith("autre lieu") and "il manque : D2)" in recus[1] and len(recus) == 2


def test_situations_comptees_avant_le_match():
    """a assiege, b est assiegee, match ouvert ou ferme : comptes par equipe, avec les corners vus par elle."""
    def joue(id, h, v, pression, corners, buts=()):
        return {"id": id, "start_time": f"2026-10-{id}T15:00", "home_id": h, "away_id": v, "ck1_home": corners[0], "ck1_away": corners[1],
                "season": "s", "pression": pression, "buts": buts}
    tous = [joue("01", "a", "b", (1, -1), (5, 1), [(9, 1, 0)]), joue("02", "b", "a", (-.5, .9), (0, 4)), joue("03", "a", "c", (.4, .4), (4, 3), [(30, 0, 1)]),
            joue("04", "c", "b", (-.6, -.3), (1, 1)), joue("05", "c", "a", (.5, 0), (2, 2))]
    lg = SimpleNamespace(block=lambda m, i, cles: m["pression"][i], goals=lambda m: m["buts"],
                         before=lambda cut, t=None, season=None: [x for x in tous if x["start_time"] < cut and t in (None, x["home_id"], x["away_id"])])
    texte = scenarios.situations(SimpleNamespace(lg=lg, cut="2026-10-05", season="s"), {"home": "A", "home_id": "a", "away": "D", "away_id": "d"})
    assert "championnat, 2 saisons, 4 matchs" in texte and "equilibre" not in texte and "10-05" not in texte
    assert "siege domicile : 25 % des matchs, corners 5.0 pour l'equipe qui recoit et 1.0 pour le visiteur, 6 ou plus dans 100 %" in texte
    assert "0-0 a la pause 0 % (2 matchs), but dans les 15 premieres minutes 100 % (1 matchs), but plus tard 100 % (1 matchs)" in texte
    assert "elle assiege 2 fois (10-01 D 5-1, 10-02 E 4-0) ; ouvert 1 fois (10-03 D 4-3)" in texte and "D, cette saison" in texte and "aucun match" in texte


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
