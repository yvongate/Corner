"""Le fichier des lecons : chaque OUI rate, son pourquoi, et ce qu'il faut mieux regarder.

La base garde les autopsies ; `data/lecons.md` en est la copie lisible. Avant chaque decision, les
IA recoivent les lecons du championnat du match, jamais celles d'un autre. Pour qu'une liste
d'echecs ne les rende pas peureuses, chaque lecon porte un chiffre du programme : combien
d'anciens matchs semblables sont quand meme restes a 5 corners ou moins.
"""
import json
from contextlib import closing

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


def utile(a):
    """Vrai si l'autopsie donne une consigne ; la malchance n'en donne pas."""
    return a["verdict"] != "MALCHANCE" and not a["lignes"]["lecon"].lower().startswith("aucune")


class Lecons:
    """Les lecons d'un seul championnat ; `lg` (League) sert a compter les matchs semblables."""

    def __init__(self, lg):
        self.signes = signes.Signes(lg)
        finis = resultats(lg.name)
        rates = [r for r in finis if r["total"] > signes.LIMITE]
        self.vues = [r for r in rates if r["autopsie"]]
        self.en_attente = len(rates) - len(self.vues)
        self.entete = f"{len(finis) - len(rates)} OUI réussi(s), {len(rates)} raté(s) dans ce championnat"

    def signe(self, r):
        return signes.lire(r["autopsie"]["lignes"].get("signe", "aucun"))

    def ecrire(self, r, du_jour=None, aujourd_hui=False):
        """Une lecon ; `aujourd_hui` ajoute si son signe est present dans le match du jour, decrit par `du_jour`."""
        a = r["autopsie"]
        titre = (f"{r['start_time'][8:10]}/{r['start_time'][5:7]} {r['home']} - {r['away']} : {r['total']} corners "
                 f"({r['ck1_home']}-{r['ck1_away']}), {VERDICTS[a['verdict']]}")
        if not utile(a):
            return [f"{titre}. {a['raison']} Rien à changer."]
        out = [titre] + [f"   {nom} : {a['lignes'][cle]}" for cle, nom in LIGNES]
        if not (signe := self.signe(r)):
            return out + ["   signe : aucun que le programme sache compter"]
        bons, n, tous_bons, tous = self.signes.compter(signe, r["match_id"])
        out.append(f"   signe : {signes.ecrire(signe)}")
        out.append("   matchs semblables, 2 saisons : " + (
            f"{bons}/{n} à 5 corners ou moins ({100 * bons / n:.0f} %), d'habitude {100 * tous_bons / tous:.0f} % : "
            f"{signes.juger(bons, n, tous_bons, tous)}" if n else "aucun"))
        if aujourd_hui:
            out.append(f"   signe présent dans le match d'aujourd'hui : {'OUI' if signes.present(signe, du_jour) else 'NON'}")
        return out

    def pour(self, m, absents):
        """(texte lu par les IA pour le match `m`, nombre de lecons avec une consigne) ; ("", 0) sans OUI rate.

        `absents` : identifiants des joueurs annonces absents, [domicile, exterieur]."""
        if not self.vues:
            return "", 0
        du_jour = self.signes.match(m, absents)
        porte = lambda r: bool(s := self.signe(r)) and signes.present(s, du_jour)
        choisies = sorted(self.vues, key=lambda r: (utile(r["autopsie"]), porte(r), r["start_time"]), reverse=True)[:MAXIMUM]
        out = [f"  == LECONS des OUI ratés ({self.entete})"]
        for r in choisies:
            out += [f"   {x}" for x in self.ecrire(r, du_jour, True)]
        return "\n".join(out), sum(utile(r["autopsie"]) for r in choisies)


def ecrire_fichier():
    """Refait `data/lecons.md` d'apres la base ; rend le nombre de lecons avec une consigne."""
    out, nombre = ["# Leçons des OUI ratés", "",
                   "Écrit par le programme : une modification à la main serait effacée à la prochaine mise à jour.",
                   "Lu par toutes les IA avant chaque décision, championnat par championnat."], 0
    for ligue, nom in reglages.CHAMPIONNATS.items():
        out += ["", f"## {nom}", ""]
        if not any(r["autopsie"] for r in resultats(ligue)):
            out.append("Aucun OUI raté étudié.")
            continue
        lecons = Lecons(League(ligue))
        out.append(lecons.entete + (f", dont {lecons.en_attente} pas encore étudié(s)" if lecons.en_attente else ""))
        for r in reversed(lecons.vues):
            nombre += utile(r["autopsie"])
            titre, *reste = lecons.ecrire(r)
            out += ["", f"### {titre}"] + [f"- {x.strip()}" for x in reste]
    chemin().write_text("\n".join(out) + "\n", encoding="utf-8")
    return nombre
