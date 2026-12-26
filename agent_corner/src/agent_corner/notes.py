"""Les notes des IA : combien de fois chacune a eu raison, et si elle est trop sure d'elle.

Juste = GARDER et 5 corners ou moins, ou PASSER et 6 ou plus. Tous championnats confondus : on
note une IA, pas des equipes.
"""
from collections import defaultdict
from contextlib import closing

from . import base, reglages

LIMITE = 5
ASSEZ = 20              # matchs termines avant de montrer ses notes au juge ou a l'arbitre
ECART = 0.10            # entre la confiance annoncee et la realite
NOMS = {"analyste": "Analyste", "contradicteur": "Contradicteur", "juge": "Juge", "expert_attaque": "Expert attaque",
        "expert_defense": "Expert défense", "expert_contexte": "Expert contexte", "expert_danger": "Expert danger",
        "arbitre": "Arbitre"}


def lire():
    """{role: {"n", "justes", "annonce", "reel"}} sur les matchs termines."""
    vus = defaultdict(list)
    with closing(base.connect()) as con:
        for r in con.execute("SELECT a.role, a.decision, a.proba, m.ck1_home + m.ck1_away AS total FROM avis a "
                             "JOIN matches m ON m.id=a.match_id WHERE m.ck1_home IS NOT NULL"):
            vus[r["role"]].append((r["decision"] == "GARDER", r["proba"], r["total"] <= LIMITE))
    return {role: {"n": len(v), "justes": sum(garde == bas for garde, _, bas in v),
                   "annonce": sum(p for _, p, _ in v) / len(v), "reel": sum(bas for *_, bas in v) / len(v)}
            for role, v in vus.items()}


def ecrire(role, x):
    texte = (f"{NOMS[role]} : {x['justes']}/{x['n']} décisions justes ; annonce {100 * x['annonce']:.0f} % en moyenne, "
             f"réalité {100 * x['reel']:.0f} %")
    if x["n"] < ASSEZ:
        return texte
    ecart = x["annonce"] - x["reel"]
    return texte + (" : trop confiante" if ecart >= ECART else " : trop prudente" if ecart <= -ECART else " : bien réglée")


def bilan():
    """Les lignes du bilan, ou rien."""
    notes = lire()
    out = [f"   {ecrire(r, notes[r])}" for r in reglages.ROLES if r in notes]
    if any(x["n"] < ASSEZ for x in notes.values()):
        out.append(f"   Moins de {ASSEZ} matchs : trop tôt pour conclure.")
    return ["", "🎯 Notes des IA"] + out if out else []


def pour(roles):
    """Ce que le juge ou l'arbitre lit sur ces roles, une fois qu'il y a assez de matchs."""
    notes = lire()
    connus = [ecrire(r, notes[r]) for r in roles if r in notes and notes[r]["n"] >= ASSEZ]
    return "\n\n# Notes de ces IA sur leurs anciens matchs (exactes ; pour peser un doute, jamais seules)\n" + "\n".join(connus) \
        if connus else ""
