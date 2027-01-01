"""Le fichier des lecons : chaque OUI rate, son pourquoi, et ce qu'il faut mieux regarder.

La base garde les autopsies ; `data/lecons.md` en est la copie lisible. Avant chaque decision, les
IA recoivent les lecons de tous les championnats, mais les chiffres viennent toujours de celui du
match du jour. Pour qu'une liste d'echecs ne les rende pas peureuses, chaque lecon porte un chiffre du programme : combien
d'anciens matchs semblables sont quand meme restes a 5 corners ou moins.

S'y ajoutent les matchs du rejeu de la saison (table `rejeux`), notes comme tels et jamais comptes au bilan.
"""
import json
from contextlib import closing
from functools import lru_cache

from . import base, reglages
from .calcul import signes
from .calcul.analyse import League
from .decisions import finale

MAXIMUM = 12            # lecons lues par match, les plus proches du match d'abord ; le fichier les garde toutes
VERDICTS = {"PREVISIBLE": "prévisible", "PARTIEL": "en partie prévisible", "MALCHANCE": "malchance"}
LIGNES = (("deroulement", "ce qui s'est passé"), ("origine", "pourquoi ces corners"), ("signes", "ce qui l'annonçait"),
          ("avis", "ce que les IA ont vu et manqué"), ("lecon", "LEÇON"))


def chemin():
    return reglages.DATA / "lecons.md"


def resultats(championnat):
    """Les OUI termines d'un championnat, avec leur total de corners et leur autopsie (ou None)."""
    with closing(base.connect()) as con:
        rows = con.execute(
            "SELECT p.*, m.ck1_home, m.ck1_away, a.autopsie FROM predictions p JOIN matches m ON m.id=p.match_id "
            "LEFT JOIN autopsies a ON a.match_id=p.match_id WHERE p.league=? AND m.ck1_home IS NOT NULL "
            "ORDER BY p.start_time, p.match_id", (championnat,)).fetchall()
    return [{**dict(r), "total": r["ck1_home"] + r["ck1_away"], "autopsie": r["autopsie"] and json.loads(r["autopsie"])}
            for r in rows if finale(r) == "OUI"]


def rejoues(championnat):
    """Les matchs du rejeu, comme `resultats` ; un match vraiment analyse par le bot n'y est pas repris."""
    with closing(base.connect()) as con:
        rows = con.execute(
            "SELECT m.id AS match_id, m.league, m.start_time, m.home, m.away, m.ck1_home, m.ck1_away, r.autopsie FROM rejeux r "
            "JOIN matches m ON m.id=r.match_id WHERE m.league=? AND m.ck1_home IS NOT NULL "
            "AND m.id NOT IN (SELECT match_id FROM predictions)", (championnat,)).fetchall()
    return [{**dict(r), "total": r["ck1_home"] + r["ck1_away"], "autopsie": r["autopsie"] and json.loads(r["autopsie"]),
             "rejeu": True} for r in rows]


def compte(finis):
    rates = sum(r["total"] > signes.LIMITE for r in finis)
    return f"{len(finis) - rates} réussi(s), {rates} raté(s)"


def utile(a):
    """Vrai si l'autopsie donne une consigne ; la malchance n'en donne pas."""
    return a["verdict"] != "MALCHANCE" and not a["lignes"]["lecon"].lower().startswith("aucune")


class Lecons:
    """Les lecons lues pour un match du championnat `lg` (League), ou sont comptes les matchs semblables.

    `vues` : tous ses OUI rates etudies ; `ailleurs` : ceux des autres championnats qui donnent une consigne."""

    def __init__(self, lg):
        self.ligue, self.signes = lg.name, signes.Signes(lg)
        finis, rejeu = resultats(lg.name), rejoues(lg.name)
        rates = [r for r in finis + rejeu if r["total"] > signes.LIMITE]
        self.vues = sorted((r for r in rates if r["autopsie"]), key=lambda r: (r["start_time"], r["match_id"]))
        self.en_attente = sum(not r["autopsie"] and not r.get("rejeu") for r in rates)
        self.entete = f"OUI du bot dans ce championnat : {compte(finis)}" + (
            f" ; rejeu de la saison : {compte(rejeu)}" if rejeu else "")
        self.ailleurs = [r for ligue in reglages.CHAMPIONNATS if ligue != lg.name for r in resultats(ligue) + rejoues(ligue)
                         if r["total"] > signes.LIMITE and r["autopsie"] and utile(r["autopsie"])]

    def signe(self, r):
        return signes.lire(r["autopsie"]["lignes"].get("signe", "aucun"))

    def ecrire(self, r, du_jour=None, aujourd_hui=False):
        """Une lecon ; `aujourd_hui` dit si son signe est present dans le match du jour, decrit par `du_jour`.

        S'il ne l'est pas, il reste la consigne et le signe : l'histoire du match rate ne servirait qu'a allonger la lecture."""
        a = r["autopsie"]
        titre = (f"{r['start_time'][8:10]}/{r['start_time'][5:7]} {r['home']} - {r['away']} : {r['total']} corners "
                 f"({r['ck1_home']}-{r['ck1_away']}), {VERDICTS[a['verdict']]}"
                 + (f" [leçon de {reglages.CHAMPIONNATS[r['league']]}]" if r["league"] != self.ligue else "")
                 + (" [rejeu de la saison]" if r.get("rejeu") else ""))
        if not utile(a):
            return [f"{titre}. {a['raison'].rstrip('. ')}. Rien à changer."]
        signe = self.signe(r)
        manque = bool(signe) and aujourd_hui and not signes.present(signe, du_jour)
        out = [titre] + [f"   {nom} : {a['lignes'][cle]}" for cle, nom in LIGNES if cle == "lecon" or not manque]
        if not signe:
            return out + ["   signe : aucun que le programme sache compter"]
        out.append(f"   signe : {signes.ecrire(signe)}")
        if not manque:
            bons, n, tous_bons, tous = self.signes.compter(signe, r["match_id"])
            out.append("   matchs semblables dans ce championnat, 2 saisons : " + (
                f"{bons}/{n} à 5 corners ou moins ({100 * bons / n:.0f} %), d'habitude {100 * tous_bons / tous:.0f} % : "
                f"{signes.juger(bons, n, tous_bons, tous)}" if n else "aucun"))
        if aujourd_hui:
            out.append(f"   signe présent dans le match d'aujourd'hui : {'NON' if manque else 'OUI'}")
        return out

    def pour(self, m, absents):
        """(texte lu par les IA pour le match `m`, nombre de lecons avec une consigne) ; ("", 0) sans OUI rate.

        `absents` : identifiants des joueurs annonces absents, [domicile, exterieur]."""
        connues = self.vues + self.ailleurs
        if not connues:
            return "", 0
        du_jour = self.signes.match(m, absents)
        porte = lambda r: bool(s := self.signe(r)) and signes.present(s, du_jour)
        choisies = sorted(connues, key=lambda r: (utile(r["autopsie"]), porte(r), r["league"] == self.ligue, r["start_time"]),
                          reverse=True)[:MAXIMUM]
        out = [f"  == LECONS des OUI ratés ({self.entete})"]
        for r in choisies:
            out += [f"   {x}" for x in self.ecrire(r, du_jour, True)]
        return "\n".join(out), sum(utile(r["autopsie"]) for r in choisies)


def ecrire_fichier():
    """Refait `data/lecons.md` d'apres la base ; rend le nombre de lecons avec une consigne."""
    out, nombre = ["# Leçons des OUI ratés", "",
                   "Écrit par le programme : une modification à la main serait effacée à la prochaine mise à jour.",
                   "Lu par toutes les IA avant chaque décision. Une leçon sert à tous les championnats, une malchance reste dans le sien.", "",
                   "[rejeu de la saison] : match passé, refait à l'aveugle avec les seules données d'avant ce jour-là. Il ne compte pas "
                   "dans le bilan. Les IA ont étudié ses matchs ratés ; ses réussis viennent du calcul seul."], 0
    lire = lru_cache(None)(lambda ligue: Lecons(League(ligue)))
    for ligue, nom in reglages.CHAMPIONNATS.items():
        out += ["", f"## {nom}", ""]
        if not any(r["autopsie"] for r in resultats(ligue) + rejoues(ligue)):
            out.append("Aucun OUI raté étudié.")
            continue
        lecons = lire(ligue)
        out.append(lecons.entete + (f", dont {lecons.en_attente} pas encore étudié(s)" if lecons.en_attente else ""))
        for r in reversed(lecons.vues):
            nombre += utile(r["autopsie"])
            titre, *reste = lecons.ecrire(r)
            out += ["", f"### {titre}"] + [f"- {x.strip()}" for x in reste]
            if signe := utile(r["autopsie"]) and lecons.signe(r):
                chiffres = [(n, lire(x).signes.compter(signe)) for x, n in reglages.CHAMPIONNATS.items() if x != ligue]
                out.append("- dans les autres championnats : " + (" ; ".join(
                    f"{n} {b}/{k} ({100 * b / k:.0f} %, d'habitude {100 * tb / t:.0f} %)" for n, (b, k, tb, t) in chiffres if k) or "aucun"))
    chemin().write_text("\n".join(out) + "\n", encoding="utf-8")
    return nombre
