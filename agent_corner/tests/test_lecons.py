"""Les lecons, les notes des IA et la mise a jour, sur deux petits championnats inventes. Ni reseau ni IA."""
import asyncio
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agent_corner import autopsie, avant_match, base, bilan, bot, decisions, fiches, graphe, lecons, meilleurs, mise_a_jour, notes, reglages
from agent_corner.calcul import signes
from agent_corner.calcul.analyse import League
from agent_corner.raisonnement import roles, scenarios
from agent_corner.raisonnement.ia import LimiteForfait

A, B = "italy/serie-a", "england/premier-league"
DEBUT = datetime(2026, 8, 1, 15)
SIGNE = "recoit: concede=beaucoup | visite: attaque=forte"


@pytest.fixture
def ligues(tmp_path, monkeypatch):
    """Dans chaque championnat, 10 equipes et 90 matchs : e0 marque le plus, e9 concede le plus de corners."""
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    monkeypatch.setattr(reglages, "CHAMPIONNATS", {A: "Serie A", B: "Premier League"})
    with closing(base.connect()) as con:
        for ligue, x in ((A, "a"), (B, "b")):
            for n, (h, v) in enumerate([(i, (i + k) % 10) for k in range(1, 10) for i in range(10)]):
                con.execute("INSERT INTO matches (id, league, season, start_time, home_id, home, away_id, away, home_goals,"
                            " away_goals, ck1_home, ck1_away) VALUES (?,?,'s',?,?,?,?,?,?,?,?,?)",
                            (f"{x}{n}", ligue, (DEBUT + timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ"), f"{x}e{h}", f"{x}e{h}",
                             f"{x}e{v}", f"{x}e{v}", 9 - h, 9 - v, v // 3, h // 2))
        con.commit()


def oui(id, ligue, avis="GARDER"):
    with closing(base.connect()) as con:
        con.execute("INSERT OR IGNORE INTO predictions (match_id, league, start_time, home, away, proba, reference, seuil, decision,"
                    " avis, enregistre_le) SELECT id, ?, start_time, home, away, .8, .7, .75, 'OUI', ?, '' FROM matches WHERE id=?",
                    (ligue, avis, id))
        con.commit()


def rate(id, ligue, verdict="PARTIEL", lecon="regarder les centres", signe=SIGNE, format=autopsie.FORMAT):
    """Un OUI rate, avec son autopsie."""
    oui(id, ligue)
    a = {"format": format, "verdict": verdict, "raison": f"raison {id}",
         "lignes": {**{k: f"{k} {id}" for k in autopsie.LIGNES}, "lecon": lecon, "signe": signe}}
    with closing(base.connect()) as con:
        con.execute("UPDATE matches SET ck1_home=5, ck1_away=4 WHERE id=?", (id,))
        con.execute("INSERT INTO autopsies VALUES (?,'ia',?,'')", (id, json.dumps(a)))
        con.commit()


def demain(x, h, v):
    return {"id": "futur", "start_time": "2027-01-01T15:00:00Z", "season": "s", "home_id": f"{x}e{h}", "home": f"{x}e{h}",
            "away_id": f"{x}e{v}", "away": f"{x}e{v}"}


# ---- les signes -------------------------------------------------------------------

def test_signes_connus_avant_le_match_seulement(ligues):
    m = demain("a", 9, 0)
    avant = signes.Signes(League(A)).match(m)
    assert avant[0]["concede"] == "beaucoup" and avant[0]["place"] == "bas" and avant[1]["attaque"] == "forte"
    debut = League(A).matches[10]
    assert signes.Signes(League(A)).match(debut) is None                       # moins de 5 matchs joues
    milieu = League(A).matches[60]
    attendu = signes.Signes(League(A)).match(milieu)
    with closing(base.connect()) as con:                                        # changer la suite ne change rien
        con.execute("UPDATE matches SET ck1_home=9, home_goals=9 WHERE start_time>=?", (milieu["start_time"],))
        con.commit()
    assert signes.Signes(League(A)).match(milieu) == attendu


def test_absents_comptes_parmi_les_titulaires_habituels(ligues):
    lg = League(A)
    lg.usual = lambda *a: {"eleven": {"p1": "", "p2": "", "p3": ""}}
    lire = lambda *ids: signes.Signes(lg).match(demain("a", 9, 0), [ids, ()])[0]["absents"]
    assert lire("p1", "p2") == "plusieurs" and lire("p1", "remplacant") == "peu"


def test_absents_non_publies_dits_inconnus(ligues):
    """Aucun absent des deux cotes : la source n'a rien publie, et personne ne doit croire l'equipe au complet."""
    lg = League(A)
    lg.usual = lambda *a: {"n": 8, "eleven": {"p1": "Un", "p2": "Deux"}, "system": "4-4-2", "coach": "C"}
    d, p, m = graphe.dossier.Dossier(lg, "2027", "s"), {"proba": .7, "reference": .7, "attendu": 4}, demain("a", 9, 0)
    dit = lambda *absents: re.findall("annonces absents: (.*)", d.match(m, p, absents))
    autre, un = ("x", "Autre", "Injury", 0), ("p1", "Un", "Injury", 1)
    assert dit([], []) == ["non publies"] * 2 and dit([autre], []) == ["aucun"] * 2
    assert dit([], [un]) == ["aucun", "Un [?, Injury, incertain]"] and graphe.dossier.a_traiter(d.match(m, p, ([], [])))[0] == []
    sans, avec = (signes.Signes(lg).match(m, x) for x in ([(), ()], [("x",), ()]))
    assert "absents" not in sans[0] and avec[0] == {**sans[0], "absents": "peu"}
    assert signes.present({(0, "absents"): "peu"}, avec) and not signes.present({(0, "absents"): "peu"}, sans)
    assert all("« non publiés »" in roles.CONSIGNES[x] for x in ("analyste", "contradicteur", "scenarios")) and "« non publies »" in roles.CONSIGNES["dossier"]


def test_compte_des_matchs_semblables(ligues):
    s = signes.Signes(League(A))
    signe = signes.lire(SIGNE)
    bons, n, tous_bons, tous = s.compter(signe)
    pareils = [m for m, x in s.passes if x[0]["concede"] == "beaucoup" and x[1]["attaque"] == "forte"]
    assert n == len(pareils) > 0 and bons == sum(m["ck1_home"] + m["ck1_away"] <= 5 for m in pareils) and tous == len(s.passes)
    assert s.compter(signe, sauf=pareils[0]["id"])[1] == n - 1                   # le match de la lecon ne se compte pas


@pytest.mark.parametrize("texte", ["", "concede=beaucoup", "recoit: concede=enorme", "recoit: bidon=forte", "ailleurs: place=bas",
                                   "recoit: place=bas, attaque=faible, subit=peu | visite: place=haut"])
def test_signe_mal_ecrit_refuse(texte):
    with pytest.raises(ValueError):
        signes.lire(texte)


@pytest.mark.parametrize("chiffres, mot", [((5, 19, 70, 100), "trop peu"), ((8, 20, 70, 100), "plus fort que d'habitude"),
                                           ((14, 20, 70, 100), "n'a pas été"), ((13, 20, 70, 100), "écart trop petit")])
def test_verdict_des_chiffres(chiffres, mot):
    assert mot in signes.juger(*chiffres)


def test_l_autopsie_ne_peut_pas_inventer_un_signe():
    lignes = "\n".join([f"{x}: texte" for x in autopsie.LIGNES[:-1]] + ["signe: recoit: place=bas", "verdict: PARTIEL | raison"])
    du_match = [{"place": "bas"}, {"place": "haut"}]
    assert autopsie.lire(lignes, du_match)["lignes"]["signe"] == "recoit: place=bas"
    for connus in ([{"place": "haut"}, {"place": "haut"}], None):
        with pytest.raises(ValueError):
            autopsie.lire(lignes, connus)


# ---- le fichier -------------------------------------------------------------------

def test_une_lecon_sert_partout_mais_les_chiffres_restent_du_championnat_du_jour(ligues):
    rate("a80", A)
    rate("b81", B, lecon="autre consigne")
    rate("b82", B, verdict="MALCHANCE", signe="aucun")
    with closing(base.connect()) as con:                                        # la-bas, tous les matchs depassent 5
        con.execute("UPDATE matches SET ck1_away=ck1_away+6 WHERE league=?", (B,))
        con.commit()
    memoire = lecons.Lecons(League(A))
    texte, n = memoire.pour(demain("a", 9, 0), [(), ()])
    assert n == 2 and texte.index("origine a80") < texte.index("autre consigne") and "raison b82" not in texte
    assert texte.count("[leçon de Premier League]") == 1 and "leçon de Serie A" not in texte
    assert "OUI du bot dans ce championnat : 0 réussi(s), 1 raté(s)" in texte
    ici, la_bas = (signes.Signes(League(x)).compter(signes.lire(SIGNE), "b81") for x in (A, B))
    chiffre = lambda x: f"{x[0]}/{x[1]} à 5 corners ou moins"
    assert chiffre(ici) != chiffre(la_bas) and chiffre(ici) in texte.split("autre consigne")[1]
    lecons.ecrire_fichier()
    fichier = lecons.chemin().read_text(encoding="utf-8")
    assert "dans les autres championnats : Premier League" in fichier and "dans les autres championnats : Serie A" in fichier


def test_signe_d_une_lecon_dans_le_match_du_jour(ligues):
    rate("a80", A)
    memoire = lecons.Lecons(League(A))
    entiere, courte = (memoire.pour(demain("a", *x), [(), ()])[0] for x in ((9, 0), (0, 9)))
    histoire = ("deroulement a80", "origine a80", "signes a80", "avis a80", "matchs semblables")
    assert "signe présent dans le match d'aujourd'hui : OUI" in entiere and all(x in entiere for x in histoire)
    assert "aujourd'hui : NON" in courte and not any(x in courte for x in histoire)
    assert all("LEÇON : regarder les centres" in x and "signe : équipe qui reçoit" in x for x in (entiere, courte))


def test_une_lecon_sans_signe_reste_entiere(ligues):
    """Le programme ne peut pas dire si elle concerne le match du jour : l'IA en juge."""
    rate("a80", A, signe="aucun")
    memoire = lecons.Lecons(League(A))
    assert "origine a80" in memoire.pour(demain("a", 0, 9), [(), ()])[0]
    assert "origine a80" in "".join(memoire.ecrire(memoire.vues[0], None, True))      # debut de saison : signes du jour inconnus


def test_aucun_echec_aucune_lecon(ligues):
    oui("a1", A)
    assert lecons.Lecons(League(A)).pour(demain("a", 9, 0), [(), ()]) == ("", 0)
    assert lecons.ecrire_fichier() == 0 and "Aucun OUI raté" in lecons.chemin().read_text(encoding="utf-8")


def test_malchance_notee_sans_consigne_et_reussites_en_tete(ligues):
    oui("a1", A)
    rate("a80", A, verdict="MALCHANCE", signe="aucun")
    texte, n = lecons.Lecons(League(A)).pour(demain("a", 9, 0), [(), ()])
    assert n == 0 and "1 réussi(s), 1 raté(s)" in texte and "raison a80. Rien à changer" in texte and "regarder" not in texte


def test_les_lecons_du_jour_passent_avant_et_le_fichier_garde_tout(ligues):
    for n in range(lecons.MAXIMUM + 3):
        rate(f"a{60 + n}", A, lecon=f"consigne {n}.", signe=SIGNE if n == 0 else "aucun")
    texte, n = lecons.Lecons(League(A)).pour(demain("a", 9, 0), [(), ()])
    assert n == lecons.MAXIMUM and texte.index("consigne 0.") < texte.index("consigne 14.") and "consigne 1." not in texte
    assert lecons.ecrire_fichier() == lecons.MAXIMUM + 3
    fichier = lecons.chemin().read_text(encoding="utf-8")
    assert all(f"consigne {k}." in fichier for k in range(15)) and fichier.index("## Serie A") < fichier.index("## Premier League")


def test_seuls_les_oui_rates_attendent_une_lecon(ligues):
    for id, avis in (("a80", "GARDER"), ("a81", "PASSER")):
        oui(id, A, avis)
        with closing(base.connect()) as con:
            con.execute("UPDATE matches SET ck1_home=8 WHERE id=?", (id,))
            con.commit()
    assert lecons.Lecons(League(A)).en_attente == 1


def rejouer(id, lecon=None):
    """Un match du rejeu : reussi, ou rate avec sa lecon."""
    a = lecon and json.dumps({"format": autopsie.FORMAT, "verdict": "PARTIEL", "raison": "r", "lignes": {
        **{k: f"{k} {id}" for k in autopsie.LIGNES}, "lecon": lecon, "signe": SIGNE}})
    with closing(base.connect()) as con:
        con.execute("UPDATE matches SET ck1_home=?, ck1_away=1 WHERE id=?", (8 if lecon else 2, id))
        con.execute("INSERT INTO rejeux VALUES (?,?,'')", (id, a))
        con.commit()


def test_le_rejeu_donne_des_lecons_sans_compter_au_bilan(ligues):
    oui("a1", A)
    rejouer("a70")
    rejouer("a80", "consigne du rejeu")
    vues = lecons.Lecons(League(A))
    texte, n = vues.pour(demain("a", 9, 0), [(), ()])
    assert n == 1 and "consigne du rejeu" in texte and "[rejeu de la saison]" in texte and vues.en_attente == 0
    assert "OUI du bot dans ce championnat : 1 réussi(s), 0 raté(s) ; rejeu de la saison : 1 réussi(s), 1 raté(s)" in texte
    assert "[leçon de Serie A] [rejeu de la saison]" in lecons.Lecons(League(B)).pour(demain("b", 9, 0), [(), ()])[0]
    assert lecons.ecrire_fichier() == 1 and "consigne du rejeu" in lecons.chemin().read_text(encoding="utf-8")
    assert [r["match_id"] for r in lecons.resultats(A)] == ["a1"] and not autopsie.toutes()
    assert [r["match_id"] for r in bilan.lire()] == ["a1"]


def test_un_match_vraiment_analyse_n_est_pas_repris_du_rejeu(ligues):
    rejouer("a80", "consigne du rejeu")
    rate("a80", A, lecon="consigne du bot")
    texte, n = lecons.Lecons(League(A)).pour(demain("a", 9, 0), [(), ()])
    assert n == 1 and "consigne du bot" in texte and "rejeu" not in texte
    assert lecons.ecrire_fichier() == 1
    assert "rejeu" not in lecons.chemin().read_text(encoding="utf-8").split("## Serie A")[1]


# ---- toutes les IA les lisent -------------------------------------------------------

@pytest.fixture
def lectures(ligues, monkeypatch):
    """Ce que lit chaque role, avec le vrai montage des dossiers (graphe.monter) ; fiches et fixtures inventees."""
    vus, par_match = {}, []

    class IA:
        def __init__(self, nom, reflexion=None):
            self.nom, self.role = nom, nom.split(":")[1]

        def demander(self, messages):
            vus[self.role] = messages
            if self.role == "autopsie":
                return "\n".join([f"{x}: {messages[1]['content']}" for x in autopsie.LIGNES[:-1]] + ["signe: aucun", "verdict: PARTIEL | r"])
            if self.role in reglages.SCENARIOS:
                par_match.append((self.role, messages))
                return "\n".join(f"{x}: " + ("20 | 2 | 2 | faits" if x in scenarios.TYPES else "aucun") for x in scenarios.LIGNES)
            passe = "PASSER" if self.role == "contradicteur" else "GARDER"           # force l'appel du juge
            return "\n".join([f"{e}: texte" for e in roles.ETAPES[self.role][:-1]] + [f"decision: {passe} | 74 | raison"])
    monkeypatch.setattr(roles, "IA", IA)
    monkeypatch.setattr(reglages, "ia", lambda role: f"faux:{role}")
    monkeypatch.setattr(reglages, "mode", lambda: "profond")
    monkeypatch.setattr(fiches, "obtenir", lambda e: {"sections": {"style": f"fiche de {e['nom']}"}, "matchs": {}})
    monkeypatch.setattr(graphe.equipe, "ecrire", lambda e, f: f"  == FICHE {e['nom']}")
    monkeypatch.setattr(graphe.dossier, "missing", lambda _: [[], []])
    monkeypatch.setattr(graphe.source, "avant_match", lambda id: ("2026-12-30", f"Form :\nARTICLE {id}"))
    monkeypatch.setattr(graphe.dossier.Dossier, "match", lambda self, m, p, absents, calcul=True: f"dossier {m['home']} - {m['away']} | {'avec' if calcul else 'sans'} calcul")
    monkeypatch.setattr(graphe.equipe, "etudier", lambda d, t, nom: {"id": t, "nom": nom, "matchs": []})
    plus_tard = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    monkeypatch.setattr(graphe.source, "fixtures", lambda ligue: [
        {"id": f"futur-{ligue}", "start_time": plus_tard, "home": {"id": f"{x}e9", "name": f"{x}e9"}, "away": {"id": f"{x}e0", "name": f"{x}e0"}}
        for x, l in (("a", A), ("b", B)) if l == ligue])
    monkeypatch.setattr(graphe.collecte, "run", lambda _: 0)
    monkeypatch.setattr(meilleurs.prediction, "today", lambda fixtures, now: fixtures)

    def predire(ligue, now):
        with closing(base.connect()) as con:
            con.execute("INSERT OR IGNORE INTO predictions (match_id, league, start_time, home, away, proba, reference, seuil, decision,"
                        " motif, enregistre_le) VALUES (?,?,?,'h','v',.8,.7,.75,'OUI','m','')", (f"futur-{ligue}", ligue, plus_tard))
            con.commit()
        return decisions.lignes([f"futur-{ligue}"])
    monkeypatch.setattr(graphe.prediction, "predict_today", predire)
    monkeypatch.setattr(autopsie, "demande", lambda lg, p, apres: (f"consigne rattrapee de {p['match_id']}", None))
    rate("a80", A, lecon="consigne italienne")
    rate("b81", B, lecon="consigne anglaise")
    vus["tous"] = par_match
    return vus


def test_bouton_championnat_chaque_ia_lit_les_lecons(lectures):
    texte = graphe.analyser(A)
    assert not lectures.pop("tous") and set(lectures) == {"analyste", "contradicteur", "juge"} and "📓 Leçons lues : 2" in texte
    for role, messages in lectures.items():
        assert "consigne italienne" in messages[1]["content"] and "consigne anglaise" in messages[1]["content"], role
        assert "« LECONS »" in messages[0]["content"] and "\nlecons: " in messages[0]["content"], role
    assert decisions.lignes([f"futur-{A}"])[0]["lecons"] == 2
    assert "lecons" in decisions.avis(f"futur-{A}")["analyste"]["etapes"]


def test_bouton_tous_les_championnats_chaque_ia_lit_toutes_les_lecons(lectures):
    texte = meilleurs.analyser()
    par_match = lectures.pop("tous")
    assert texte.count("📓 Leçons lues : 2") == 2 and set(lectures) == set(reglages.SCENARIOS) and len(par_match) == 4
    for role, (systeme, demande) in par_match:
        lu = demande["content"]
        ailleurs = "consigne italienne" if "be9" in lu else "consigne anglaise"
        assert "consigne anglaise" in lu and "consigne italienne" in lu, role
        assert lu.count("[leçon de ") == 1 and lu.index("[leçon de ") < lu.index(ailleurs), role
        assert "sans calcul" in lu and "SITUATIONS" in lu and "« LECONS »" in systeme["content"] and "\nlecons: " in systeme["content"], role


@pytest.mark.parametrize("analyser, combien, matchs", [(lambda: graphe.analyser(A), 3, 1), (meilleurs.analyser, 4, 2)])
def test_chaque_ia_lit_l_article_d_avant_match(lectures, analyser, combien, matchs):
    """Avec tous les boutons ; l'article est a la fin du dossier, la consigne dit qu'il ne decide pas seul, et la reponse le signale."""
    texte = analyser()
    lus = [*lectures.pop("tous")] or list(lectures.items())
    assert len(lus) == combien and texte.count("\n   📓 Leçons lues : 2\n   📰 Avant-match lu\n") == matchs
    for role, (systeme, demande) in lus:
        ligue = A if "dossier ae9" in demande["content"] else B
        assert (f"\n  == AVANT-MATCH : article de Flashscore du 2026-12-30, en anglais\n   Form :\n   ARTICLE futur-{ligue}\n"
                "  == FICHE") in demande["content"], role
        assert "« AVANT-MATCH »" in systeme["content"] and "Il ne suffit **jamais à lui seul** pour GARDER, pour PASSER" in systeme["content"], role


def test_sans_article_l_analyse_se_fait_quand_meme(lectures, monkeypatch):
    monkeypatch.setattr(graphe.source, "avant_match", lambda id: None)
    texte = graphe.analyser(A)
    assert "⭐ OUI FORT" in texte and "À savoir" not in texte and "Avant-match lu" not in texte
    assert all("AVANT-MATCH" not in lectures[r][1]["content"] for r in ("analyste", "contradicteur", "juge"))


@pytest.mark.parametrize("analyser", [lambda: graphe.analyser(A), meilleurs.analyser])
def test_article_illisible_dit_mais_l_analyse_continue(lectures, monkeypatch, analyser):
    monkeypatch.setattr(graphe.source, "avant_match", lambda id: 1 / 0)
    texte = analyser()
    assert "⭐ OUI FORT" in texte and "article d'avant-match impossible à lire (ZeroDivisionError). Cela ne bloque pas l'analyse." in texte
    assert "Avant-match lu" not in texte


def test_l_article_lu_avant_le_match_est_relu_par_l_autopsie(ligues, monkeypatch):
    """Flashscore l'efface apres le match : seule la copie gardee en base peut encore le donner."""
    monkeypatch.setattr(avant_match.source, "avant_match", lambda id: ("2026-10-18", "premiere version"))
    avant_match.chercher("a80")
    monkeypatch.setattr(avant_match.source, "avant_match", lambda id: ("2026-10-19", "Form :\nderniere version"))
    avant_match.chercher("a80")
    monkeypatch.setattr(avant_match.source, "avant_match", lambda id: None)
    avant_match.chercher("a80")
    oui("a80", A)
    lg = League(A)
    lu, _ = autopsie.demande(lg, decisions.lignes(["a80"])[0], graphe.dossier.Dossier(lg, "2027", "s"))
    avant, apres = lu.split("# APRES LE MATCH")
    assert "AVANT-MATCH : article de Flashscore du 2026-10-19, en anglais\n   Form :\n   derniere version\n" in avant and "premiere" not in lu
    oui("a81", A)
    assert "AVANT-MATCH" not in autopsie.demande(lg, decisions.lignes(["a81"])[0], graphe.dossier.Dossier(lg, "2027", "s"))[0]


def test_donnees_manquantes_annoncees_aux_ia(ligues):
    lg = League(A)
    d = SimpleNamespace(lg=lg, cut="2027", season="s")
    sans = graphe.dossier.Dossier.trous(d, demain("a", 9, 0))
    assert "ae9 : minutes des corners inconnues pour 18 match(s) sur 18, dont 18 sans aucun commentaire" in sans[0]
    assert "| ae0 : minutes des corners inconnues pour 15 match(s) sur 18, dont 15 sans" in sans[0]    # trois 0-0 : rien a dater
    lg.corners_ok = lambda m: True
    assert graphe.dossier.Dossier.trous(d, demain("a", 9, 0)) == []


def test_chiffres_defavorables_comptes_par_le_programme():
    def matchs(domicile, exterieur, *totaux):
        return [{"id": f"{domicile}{n}", "home_id": domicile, "away_id": exterieur, "ck1_home": t, "ck1_away": 0} for n, t in enumerate(totaux)]
    tous = [*matchs("x", "y", *[3] * 20), *matchs("a", "y", 8, 8, 8, 3), *matchs("y", "b", 3, 3, 3), *matchs("z", "b", 9, 9)]
    d = SimpleNamespace(cut="", season="s", kind={"y": "moyen", "z": "domine", "a": "moyen", "b": "domine"}, proches=lambda m: tous[:15],
                        lg=SimpleNamespace(before=lambda cut, t=None, season=None: [x for x in tous if t in (None, x["home_id"], x["away_id"])]))
    m = {"home": "Alpha", "home_id": "a", "away": "Beta", "away_id": "b"}
    ligne = graphe.dossier.Dossier.defavorables(d, m)
    assert "championnat 83 %" in ligne                                   # 24 sur 29
    assert "D1 Alpha sur la saison 1/4 | D2 Alpha a domicile 1/4 | D3 Alpha sur ses 5 derniers matchs 1/4 | D4 Beta sur la saison 3/5" in ligne
    assert "genre domine" not in ligne and "Beta face" not in ligne      # aucun match, puis 3 matchs : trop peu pour le dire
    assert graphe.dossier.a_traiter(ligne)[1] == ["D1", "D2", "D3", "D4", "D5", "D6"]
    tous[:] = matchs("a", "b", *[3] * 9)
    assert graphe.dossier.Dossier.defavorables(d, m).endswith(": aucun")


@pytest.mark.parametrize("nom, attendues", [*roles.ETAPES.items(), ("scenarios", scenarios.LIGNES)])
def test_les_consignes_demandent_chaque_ligne(nom, attendues):
    lignes = [x.split(":")[0] for x in roles.CONSIGNES[nom].splitlines() if x.split(":")[0] in attendues]
    assert lignes == attendues and f"ces {len(lignes)} lignes" in roles.CONSIGNES[nom]


def test_les_scenarios_ne_savent_rien_du_calcul(ligues):
    """Sans quoi les IA repeteraient son avis au lieu de donner le leur."""
    lg = League(A)
    d, p = graphe.dossier.Dossier(lg, "2027", lg.matches[-1]["season"]), {"proba": .7345, "reference": .7, "attendu": 4.321}
    avec, sans = (d.match(demain("a", 9, 0), p, [[], []], calcul) for calcul in (True, False))
    assert "calcul 73.5 % (habituel 70.0 %" in avec and "4.321" in avec and avec.split("\n", 1)[1] == sans.split("\n", 1)[1]
    assert "calcul" not in sans and "4.321" not in sans and "frequence habituelle du championnat 70.0 %" in sans
    assert not any("e calcul " in roles.CONSIGNES[n] for n in ("scenarios", "dossier")) and "le calcul" in roles.CONSIGNES["calcul"]


@pytest.mark.parametrize("role", roles.CONSIGNES)
def test_consignes_sans_nom_d_equipe_reelle(role):
    """Un exemple avec une vraie equipe se melangerait aux donnees du match."""
    assert not any(nom in roles.CONSIGNES[role] for nom in ("Leeds", "Chelsea", "Arsenal", "Benfica", "Porto", "Inter ", "Milan", "Madrid"))


def oublier():
    """Deux OUI rates, un par championnat, sans autopsie : le bouton de mise a jour n'a pas ete touche."""
    with closing(base.connect()) as con:
        con.execute("DELETE FROM autopsies")
        con.commit()


def test_une_analyse_etudie_d_abord_les_echecs_oublies(lectures):
    oublier()
    texte = graphe.analyser(A)
    assert "📓 Leçons lues : 2" in texte and "À savoir" not in texte
    assert all("consigne rattrapee de a80" in lectures[r][1]["content"] for r in ("analyste", "contradicteur", "juge"))
    assert set(autopsie.toutes()) == {"a80", "b81"} and "rattrapee" in lecons.chemin().read_text(encoding="utf-8")


def test_tous_les_championnats_etudie_aussi_les_echecs_oublies(lectures):
    oublier()
    texte = meilleurs.analyser()
    assert texte.count("📓 Leçons lues : 2") == 2 and set(autopsie.toutes()) == {"a80", "b81"} and "À savoir" not in texte


@pytest.mark.parametrize("ou", ["demande", "completer"])
def test_un_echec_impossible_a_etudier_n_arrete_pas_l_analyse(lectures, monkeypatch, ou):
    oublier()
    monkeypatch.setattr(autopsie, ou, lambda *a: 1 / 0)
    texte = graphe.analyser(A)
    assert "⭐ OUI FORT" in texte and "Leçons lues" not in texte and "1 OUI raté(s) pas encore étudié(s)" in texte


def test_rien_a_rattraper_aucun_appel(lectures):
    graphe.analyser(A)
    assert "autopsie" not in lectures


# ---- les notes ----------------------------------------------------------------------

def noter(role, avis):
    """`avis` : [(GARDER ou PASSER, proba, total de corners)]."""
    with closing(base.connect()) as con:
        for n, (d, p, total) in enumerate(avis):
            con.execute("UPDATE matches SET ck1_home=?, ck1_away=0 WHERE id=?", (total, f"a{n}"))
            con.execute("INSERT INTO avis VALUES (?,?,'ia',?,?,'r','{}','')", (f"a{n}", role, d, p))
        con.commit()


def test_notes_des_ia(ligues):
    assert notes.bilan() == [] and notes.pour(["analyste"]) == ""
    noter("analyste", [("GARDER", .8, 5), ("GARDER", .8, 6), ("PASSER", .4, 6), ("PASSER", .4, 5)])
    x = notes.lire()["analyste"]
    assert (x["n"], x["justes"]) == (4, 2) and x["annonce"] == pytest.approx(.6) and x["reel"] == .5
    assert "2/4 décisions justes" in "\n".join(notes.bilan()) and "trop tôt" in notes.bilan()[-1]
    assert notes.pour(["analyste"]) == ""                                        # pas encore montrees au juge


@pytest.mark.parametrize("bas, mot", [(12, "trop confiante"), (15, "bien réglée"), (19, "trop prudente")])
def test_notes_lues_apres_20_matchs(ligues, bas, mot):
    noter("contradicteur", [("GARDER", .75, 3 if n < bas else 7) for n in range(20)])
    assert mot in notes.pour(["analyste", "contradicteur"]) and "trop tôt" not in "\n".join(notes.bilan())


def test_bilan_separe_avec_et_sans_lecons():
    r = lambda n, total, lues: {"match_id": n, "total": total, "finale": "OUI", "decision": "OUI", "league": A, "analyste": None,
                                "contradicteur": None, "start_time": "2026-12-20", "home": "h", "away": "a", "corners": "", "lecons": lues}
    texte = bilan.texte([r(1, 4, None), r(2, 7, 0), r(3, 3, 2)])
    assert "avec des leçons : 1/1" in texte and "sans leçon : 1/2" in texte
    assert "leçon" not in bilan.texte([r(1, 4, None)])


# ---- la mise a jour --------------------------------------------------------------------

@pytest.fixture
def maj(ligues, monkeypatch):
    appels = []
    monkeypatch.setattr(mise_a_jour.collecte, "run", lambda ligue: appels.append(("collecte", ligue)) or 0)
    monkeypatch.setattr(autopsie, "demande", lambda lg, p, apres: (p["match_id"], None))
    monkeypatch.setattr(autopsie.dossier, "Dossier", lambda *a: None)
    monkeypatch.setattr(autopsie.roles, "consulter", lambda role, texte, verifier: appels.append(("autopsie", texte)) or {
        "ia": "ia", **verifier("\n".join([f"{x}: neuve" for x in autopsie.LIGNES[:-1]] + ["signe: aucun", "verdict: PARTIEL | r"]))})
    monkeypatch.setattr(fiches.equipe, "etudier", lambda d, t, nom: {"id": t, "nom": nom, "matchs": [{"id": f"dernier-{t}"}]})
    monkeypatch.setattr(fiches, "derniere", lambda e, anciennes=False: (int(e["nom"] in faites), None))
    faites = set()

    def obtenir(e):
        if panne := pannes.get(e["nom"]):
            raise panne
        faites.add(e["nom"])
        appels.append(("fiche", e["nom"]))
    pannes = {}
    monkeypatch.setattr(fiches, "obtenir", obtenir)
    return SimpleNamespace(appels=appels, pannes=pannes, faites=faites)


def test_mise_a_jour_ne_fait_que_ce_qui_manque(maj):
    rate("a80", A, format=1)                                                    # autopsie d'un ancien format : refaite une fois
    rate("b81", B, format=1)
    maj.faites.update({"ae0", "ae1"})
    dits = []
    texte = mise_a_jour.produire(A, dits.append)
    assert [x for x in maj.appels if x[0] != "fiche"] == [("collecte", A), ("autopsie", "a80")]
    assert "Fiches : 10/10 à jour (8 faite(s)" in texte and any("8 fiche(s) à faire sur 10, environ 5 min" in d for d in dits)
    assert "neuve" in lecons.chemin().read_text(encoding="utf-8") and "Ce n'est pas fini" not in texte
    maj.appels.clear()
    mise_a_jour.produire(A)
    assert maj.appels == [("collecte", A)]


def test_forfait_epuise_pendant_la_mise_a_jour_puis_reprise(maj):
    maj.pannes.update({f"ae{n}": LimiteForfait("resets 5pm") for n in range(3, 10)})
    texte = mise_a_jour.produire(A)
    assert "3/10 à jour" in texte and texte.count("Limite de ton forfait") == 1 and "Ce n'est pas fini" in texte
    maj.pannes.clear()
    assert "10/10 à jour (7 faite(s)" in mise_a_jour.produire(A)


def test_bouton_mise_a_jour(ligues, monkeypatch):
    monkeypatch.setenv("TELEGRAM_UTILISATEUR", "42")
    monkeypatch.setattr(bot.mise_a_jour, "produire", lambda ligue, suivi: suivi("fiches") or f"fini {ligue}")

    def toucher(data):
        chat = SimpleNamespace(type="private", send_message=AsyncMock(return_value=SimpleNamespace(edit_text=AsyncMock())))
        u = SimpleNamespace(effective_user=SimpleNamespace(id=42), effective_chat=chat, message=None,
                            callback_query=SimpleNamespace(data=data, answer=AsyncMock()))
        asyncio.run(bot.choix(u, SimpleNamespace(bot_data={})))
        return chat.send_message.await_args_list
    touches = lambda clavier: [b.callback_data for ligne in clavier.inline_keyboard for b in ligne]
    assert "maj" in touches(bot.boutons())
    menu, = toucher("maj")
    assert touches(menu.kwargs["reply_markup"]) == [f"maj:{A}", f"maj:{B}"]
    assert toucher(f"maj:{B}")[-1].args[0] == f"fini {B}" and not toucher("maj:inconnu")
    with closing(base.connect()) as con:
        assert not con.execute("SELECT * FROM demandes").fetchall()               # ce n'est pas une analyse


def test_ancienne_base_acceptee_sans_rien_perdre(tmp_path, monkeypatch):
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    with closing(sqlite3.connect(tmp_path / "corner.db")) as con:
        ancien = base.SCHEMA.split("CREATE TABLE IF NOT EXISTS predictions")[1].split("lecons INTEGER")[0].rstrip().rstrip(",")
        assert "lecons" not in ancien
        con.execute("CREATE TABLE predictions" + ancien.replace("avis_le TEXT,", "avis_le TEXT") + "\n)")
        con.execute("INSERT INTO predictions (match_id, league, start_time, proba, reference, seuil, decision, enregistre_le)"
                    " VALUES ('x','l','2026',.8,.7,.75,'OUI','')")
        con.commit()
    for _ in range(2):
        with closing(base.connect()) as con:
            assert [(r["match_id"], r["lecons"]) for r in con.execute("SELECT * FROM predictions")] == [("x", None)]
