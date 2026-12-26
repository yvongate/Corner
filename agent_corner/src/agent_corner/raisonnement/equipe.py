"""Le specialiste d'une equipe : ce qu'il lit, et le controle de la fiche qu'il ecrit.

Une fiche ne parle jamais du match a venir : elle sert contre n'importe quel adversaire.
"""
import re

import numpy as np

from ..calcul import affiche
from ..calcul.analyse import SIDES
from ..collecte.source import FIRST

SECTIONS = ["style", "domicile", "exterieur", "obtient", "concede", "score", "adversaires", "classement", "evolution", "retenir"]
FORMAT = 2              # 2 : matchs racontes et ranges selon la place de l'adversaire
SCORES = {1: "mene", 0: "est a egalite", -1: "est menee"}
FIN = 40                # minute a partir de laquelle on parle de fin de mi-temps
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
        # En debut de saison le classement ne veut rien dire : on prend alors la place actuelle.
        tot = len(lg.before(m["start_time"], opp["id"], d.season)) < affiche.MINIMUM
        rang = d.ranks[opp["id"]] if tot else opp["rank"]
        place = affiche.place(rang, len(d.ranks))
        temps = [(t, s == j, SCORES[lg.state(m, j, t)]) for t, s in lg.corners(m)] if lg.corners_ok(m) else None
        dire = lambda pour: ", ".join(f"{t}' ({score})" for t, elle, score in temps if elle == pour) or "aucun"
        stats = m["stats"].get(FIRST, {})
        texte = "\n".join([
            f"### {date} | {('domicile', 'exterieur')[j]} contre {opp['name']} ({rang}e, {place} du "
            f"classement{', place actuelle car debut de saison' if tot else ''} ; {genre}) | corners {corners} (prevu {e:.1f}-{f:.1f}) | "
            f"pression {me['pressure']:+.1f}/{opp['pressure']:+.1f}",
            f"systeme {me['formation']} contre {opp['formation']}"
            + (" (inhabituel)" if me["new_system"] else "")
            + f" | habituels non titulaires: {', '.join(me['missing_usual'] or []) or 'aucun'}",
            "stats: " + ", ".join(f"{court} {stats[long][j]:g}-{stats[long][1 - j]:g}"
                                  for court, long in STATS if long in stats),
            "buts: " + (", ".join(f"{g}' {(h, a)[j]}-{(h, a)[1 - j]}" for g, h, a in st["goals"]) or "aucun")
            + "".join(f" | ROUGE {g}' {'pour elle' if SIDES[j] == s else 'adverse'}" for g, s in st["red_cards"]),
            f"minutes des corners: obtenus {dire(True)} ; concedes {dire(False)}" if temps is not None
            else "minutes des corners: inconnues",
            *(f"{c['minute_text'] or ''} {'[CORNER] ' if c['icon'] == 'corner' else ''}{c['text']}"
              for c in lg.comments[m["id"]] if c["text"] and c["icon"] not in INUTILES)])
        matchs.append({"id": m["id"], "date": date, "corners": corners, "lieu": ("domicile", "exterieur")[j],
                       "genre": genre, "texte": texte, "adversaire": opp["name"], "rang": rang, "place": place,
                       "tot": tot, "temps": temps})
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
    groupes += [(f"contre le {v} du classement", [m for m in e["matchs"] if m["place"] == v]) for v in affiche.PLACES]
    return "\n".join([ligne(nom, ms) for nom, ms in groupes if ms] + selon_le_score(e["matchs"]))


def selon_le_score(matchs):
    """Corners obtenus et concedes quand elle mene, est a egalite ou est menee, puis en fin de mi-temps."""
    connus = [m["temps"] for m in matchs if m["temps"] is not None]
    if not connus:
        return ["minutes des corners inconnues"]
    tous = [c for temps in connus for c in temps]
    compte = lambda garder: tuple(sum(garder(c) and c[1] == pour for c in tous) for pour in (True, False))
    out = [f"corners selon le score, sur {len(connus)} matchs aux minutes connues: " + " ; ".join(
        "quand elle {}, {} obtenus et {} concedes".format(s, *compte(lambda c: c[2] == s)) for s in SCORES.values())]
    fin = compte(lambda c: c[0] >= FIN)
    return out + [f"a partir de la {FIN}e minute: {fin[0]} obtenus et {fin[1]} concedes, sur {len(tous)} corners"]


def demande(e, connus=0, fiche=None):
    """Ce que lit le specialiste : toute la saison, ou sa fiche et les matchs joues depuis."""
    out = [f"# {e['nom']} : {len(e['matchs'])} matchs joues cette saison", "## Chiffres calcules\n" + chiffres(e)]
    if fiche:
        out += ["## MISE A JOUR : ta fiche actuelle\n" + ecrire(e, fiche), "## Nouveaux matchs"]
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


def ecrire(e, fiche):
    """La fiche en texte, ajoutee au dossier du match. Les chiffres et le classement viennent du programme."""
    out = [f"  == FICHE {e['nom']}"] + [f"   {k}: {v}" for k, v in fiche["sections"].items()]
    connus = [m for m in e["matchs"] if m["date"] in fiche["matchs"]]
    out += ["   -- chiffres calcules par le programme"] + [f"   {x}" for x in chiffres({**e, "matchs": connus}).splitlines()]
    out.append("   -- match par match, selon la place de l'adversaire ce jour-la "
               "(corners obtenus-concedes | le total peut-il se repeter ? | recit)")
    for v in affiche.PLACES:
        groupe = [m for m in connus if m["place"] == v]
        if groupe:
            out.append(f"   Contre le {v} du classement:")
        out += [f"   {m['date']} {m['lieu']} contre {m['adversaire']} ({m['rang']}e{', place actuelle' if m['tot'] else ''}): "
                + " | ".join(fiche["matchs"][m["date"]]) for m in groupe]
    return "\n".join(out)
