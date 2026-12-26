"""Le specialiste d'une equipe : ce qu'il lit, et le controle de la fiche qu'il ecrit.

Une fiche ne parle jamais du match a venir : elle sert contre n'importe quel adversaire.
"""
import re

import numpy as np

from ..calcul.analyse import SIDES
from ..collecte.source import FIRST

SECTIONS = ["style", "domicile", "exterieur", "obtient", "concede", "score", "adversaires", "evolution", "retenir"]
REPETE = ("OUI", "PARTIEL", "NON")
STATS = (("possession", "Ball possession"), ("xG", "Expected goals (xG)"), ("tirs", "Total shots"),
         ("cadres", "Shots on target"), ("contres", "Blocked shots"), ("dans la surface", "Shots inside the box"),
         ("touches surface", "Touches in opposition box"), ("centres", "Crosses (tentes)"),
         ("passes dernier tiers", "Passes in final third (tentes)"), ("longs ballons", "Long passes (tentes)"),
         ("degagements", "Clearances"), ("arrets", "Goalkeeper saves"))
INUTILES = ("whistle", "time", "funfact", "attendance")      # commentaires sans interet pour les corners


def etudier(d, team, nom):
    """Tout ce que la base sait des matchs de la saison ; `d` est le Dossier du jour."""
    lg, matchs = d.lg, []
    for m in lg.before(d.cut, team, d.season):
        st, j = lg.study(m), int(m["away_id"] == team)
        me, opp = st["teams"][j], st["teams"][1 - j]
        date, corners = st["date"][5:], f"{me['observed']}-{opp['observed']}"
        e, f = (d.r["expected"][d.pos[d.row[m["id"], s]]] for s in (j, 1 - j))
        genre = d.kind.get(opp["id"], "?")
        stats = m["stats"].get(FIRST, {})
        texte = "\n".join([
            f"### {date} | {('domicile', 'exterieur')[j]} contre {opp['name']} (rang {opp['rank'] or '-'}, "
            f"{genre}) | corners {corners} (prevu {e:.1f}-{f:.1f}) | "
            f"pression {me['pressure']:+.1f}/{opp['pressure']:+.1f}",
            f"systeme {me['formation']} contre {opp['formation']}"
            + (" (inhabituel)" if me["new_system"] else "")
            + f" | habituels non titulaires: {', '.join(me['missing_usual'] or []) or 'aucun'}",
            "stats: " + ", ".join(f"{court} {stats[long][j]:g}-{stats[long][1 - j]:g}"
                                  for court, long in STATS if long in stats),
            "buts: " + (", ".join(f"{g}' {(h, a)[j]}-{(h, a)[1 - j]}" for g, h, a in st["goals"]) or "aucun")
            + "".join(f" | ROUGE {g}' {'pour elle' if SIDES[j] == s else 'adverse'}" for g, s in st["red_cards"]),
            *(f"{c['minute_text'] or ''} {'[CORNER] ' if c['icon'] == 'corner' else ''}{c['text']}"
              for c in lg.comments[m["id"]] if c["text"] and c["icon"] not in INUTILES)])
        matchs.append({"id": m["id"], "date": date, "corners": corners, "lieu": ("domicile", "exterieur")[j],
                       "genre": genre, "texte": texte})
    return {"id": team, "nom": nom, "matchs": matchs}


def chiffres(e):
    """Moyennes calculees par le programme, pour que l'IA n'ait pas a compter."""
    def ligne(nom, ms):
        a = np.array([[int(x) for x in m["corners"].split("-")] for m in ms])
        return (f"{nom} ({len(ms)} matchs): obtient {a[:, 0].mean():.1f}, concede {a[:, 1].mean():.1f}, "
                f"5 ou moins {(a.sum(1) <= 5).sum()}/{len(ms)}")
    groupes = [("saison", e["matchs"]), ("5 derniers", e["matchs"][-5:])]
    groupes += [(v, [m for m in e["matchs"] if m["lieu"] == v]) for v in ("domicile", "exterieur")]
    groupes += [(f"face a {v}", [m for m in e["matchs"] if m["genre"] == v]) for v in ("dominant", "moyen", "domine")]
    return "\n".join(ligne(nom, ms) for nom, ms in groupes if ms)


def demande(e, connus=0, fiche=None):
    """Ce que lit le specialiste : toute la saison, ou sa fiche et les matchs joues depuis."""
    out = [f"# {e['nom']} : {len(e['matchs'])} matchs joues cette saison", "## Chiffres calcules\n" + chiffres(e)]
    if fiche:
        out += ["## MISE A JOUR : ta fiche actuelle\n" + ecrire(e["nom"], fiche), "## Nouveaux matchs"]
    else:
        out.append("## Matchs, du plus ancien au plus recent")
    return "\n\n".join(out + [m["texte"] for m in e["matchs"][connus:]])


def lire(texte, e, connus=0):
    """La reponse complete, ou ValueError. Les corners de chaque match sont compares a la base."""
    dates = {m["date"] for m in e["matchs"]}
    attendus = {m["date"]: m["corners"] for m in e["matchs"][connus:]}
    sections, vus = {}, {}
    for ligne in filter(None, (x.strip() for x in texte.splitlines())):
        cle, sep, contenu = (x.strip() for x in ligne.partition(":"))
        cle = cle.lower()
        if not sep or not contenu or cle in sections or cle in vus:
            raise ValueError(f"ligne invalide : {ligne[:80]}")
        if cle in SECTIONS:
            sections[cle] = contenu
        elif cle in attendus:
            corners, repete, cause = ([x.strip() for x in contenu.split("|", 2)] + ["", ""])[:3]
            if corners != attendus[cle]:
                raise ValueError(f"match {cle} : corners {corners or 'absents'} au lieu de {attendus[cle]}")
            if repete not in REPETE or not cause:
                raise ValueError(f"match {cle} : attendu corners | OUI, PARTIEL ou NON | cause")
            vus[cle] = [corners, repete, cause]
        else:
            raise ValueError(f"ligne inconnue, ou match qui n'est pas a decrire : {ligne[:80]}")
    if manque := [x for x in (*attendus, *SECTIONS) if x not in vus and x not in sections]:
        raise ValueError(f"lignes manquantes : {', '.join(manque)}")
    for nom, contenu in sections.items():
        for date in re.findall(r"\b(?:0[1-9]|1[0-2])-(?:[0-2]\d|3[01])\b", contenu):
            if date not in dates:
                raise ValueError(f"{nom} : aucun match le {date}")
    return {"sections": sections, "matchs": vus}


def ecrire(nom, fiche):
    """La fiche en texte, ajoutee au dossier du match."""
    return "\n".join([f"  == FICHE {nom}"] + [f"   {k}: {v}" for k, v in fiche["sections"].items()]
                     + ["   match par match (corners | le total peut-il se repeter ? | cause)"]
                     + [f"   {date}: {' | '.join(v)}" for date, v in fiche["matchs"].items()])
