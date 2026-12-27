"""Les scenarios d'un match : chaque IA chiffre cinq deroulements de la 1re mi-temps, le programme additionne.

Danger = chance d'avoir 6 corners ou plus. Le calcul est cache aux IA : leur avis ne depend pas du sien.
"""
from collections import defaultdict

import numpy as np
from scipy.stats import poisson

from ..calcul.analyse import PRESSURE, SIDES
from . import roles

TYPES = {"ferme": "match fermé", "equilibre": "match équilibré", "siege domicile": "{} pousse", "siege visiteur": "{} pousse",
         "ouvert": "les deux équipes poussent"}
LIGNES = ["absents", "lecons", "defavorables", *TYPES, "bascule"]
LIMITE = 5
SIEGE = 1.2             # ecart de pression a partir duquel une equipe domine nettement
POUSSE = .2             # au-dessus : l'equipe pousse ; en dessous de l'oppose : elle ne pousse pas
TOT = 15                # minute du 1er but


# ---- ce qui est deja arrive ------------------------------------------------------

def deroulement(lg, m):
    """Le deroulement d'une 1re mi-temps jouee, d'apres la pression des deux equipes."""
    a, b = (lg.block(m, i, PRESSURE) for i in (0, 1))
    if abs(a - b) >= SIEGE:
        return "siege domicile" if a > b else "siege visiteur"
    return "ouvert" if min(a, b) >= POUSSE else "ferme" if max(a, b) <= -POUSSE else "equilibre"


def situations(d, m):
    """Frequence et corners de chaque deroulement : dans le championnat, puis cette saison pour chaque equipe."""
    lg, avant = d.lg, d.lg.before(d.cut)
    types, buts = defaultdict(list), defaultdict(list)
    for x in avant:
        corners, g = (x["ck1_home"], x["ck1_away"]), lg.goals(x)
        types[deroulement(lg, x)].append(corners)
        buts["0-0 a la pause" if not g else f"but dans les {TOT} premieres minutes" if g[0][0] <= TOT else "but plus tard"].append(sum(corners) > LIMITE)
    out = ["  == SITUATIONS : 1res mi-temps deja jouees, comptees par le programme", f"   championnat, 2 saisons, {len(avant)} matchs :"]
    for t in filter(types.get, TYPES):
        v = np.array(types[t])
        out.append(f"   {t} : {100 * len(v) / len(avant):.0f} % des matchs, corners {v[:, 0].mean():.1f} pour l'equipe qui recoit et "
                   f"{v[:, 1].mean():.1f} pour le visiteur, 6 ou plus dans {100 * (v.sum(1) > LIMITE).mean():.0f} %")
    out.append("   selon le 1er but, 6 ou plus : " + ", ".join(f"{k} {100 * np.mean(v):.0f} % ({len(v)} matchs)" for k, v in sorted(buts.items())))
    for s in SIDES:
        types = defaultdict(list)
        for x in lg.before(d.cut, m[f"{s}_id"], d.season):
            i, t = int(x["away_id"] == m[f"{s}_id"]), deroulement(lg, x)
            if t.startswith("siege"):
                t = "elle assiege" if (t == "siege visiteur") == i else "elle est assiegee"
            c = (x["ck1_home"], x["ck1_away"])
            types[t].append(f"{x['start_time'][5:10]} {'DE'[i]} {c[i]}-{c[1 - i]}")
        out.append(f"   {m[s]}, cette saison (D domicile, E exterieur, corners obtenus-concedes) : " + (" ; ".join(
            f"{t} {len(v)} fois ({', '.join(v)})" for t, v in sorted(types.items(), key=lambda x: -len(x[1]))) or "aucun match"))
    return "\n".join(out)


# ---- ce que disent les IA --------------------------------------------------------

def chiffres(etapes):
    """{deroulement: (chance en %, corners domicile, corners exterieur)}, ou ValueError."""
    out = {}
    for t in TYPES:
        try:
            *nombres, faits = [x.strip() for x in etapes[t].split("|", 3)]
            chance, a, b = (float(x.rstrip(" %").replace(",", ".")) for x in nombres)
        except ValueError:
            raise ValueError(f"{t} : attendu chance | corners | corners | faits") from None
        if not (0 <= chance <= 100 and 0 <= a <= 12 and 0 <= b <= 12 and faits):
            raise ValueError(f"{t} : nombre impossible ou faits absents")
        out[t] = chance, a, b
    if abs((somme := sum(x[0] for x in out.values())) - 100) > 1:
        raise ValueError(f"la somme des chances fait {somme:.0f}, pas 100")
    return out


def decider(danger, habituel):
    return "PASSER" if danger > habituel else "GARDER"


def lire(reponse, texte, habituel):
    """L'avis d'une IA, ou ValueError. `habituel` : part des matchs du championnat a 6 corners ou plus."""
    etapes = roles.lignes(reponse, LIGNES)
    danger = sum(chance / 100 * poisson.sf(LIMITE, a + b) for chance, a, b in chiffres(etapes).values())
    return roles.controler({"decision": decider(danger, habituel), "proba": round(1 - danger, 4), "etapes": etapes,
                            "raison": f"danger {100 * danger:.0f} %, {100 * habituel:.0f} % d'habitude"}, texte)


def moyenne(avis, noms):
    """[(deroulement en clair, chance, corners)] des IA reunies, du plus probable au moins probable."""
    lus, out = [chiffres(a["etapes"]) for a in avis], []
    for t, nom in TYPES.items():
        v = np.array([x[t] for x in lus])
        if v[:, 0].any():
            out.append((nom.format(noms[t.endswith("visiteur")]), v[:, 0].mean(), np.average(v[:, 1] + v[:, 2], weights=v[:, 0])))
    return sorted(out, key=lambda x: -x[1])


def nombre(x):
    return f"{x:.1f}".replace(".", ",").removesuffix(",0")


def conclure(avis, habituel):
    """La decision des IA reunies : JE PASSE si leur danger moyen depasse celui d'un match ordinaire du championnat."""
    danger = float(np.mean([1 - a["proba"] for a in avis]))
    return {"decision": decider(danger, habituel),
            "raison": f"Danger d'avoir 6 corners ou plus : {100 * danger:.0f} % ({100 * habituel:.0f} % d'habitude)"}


def montrer(avis, noms):
    """Les lignes du message : chaque scenario, puis le danger vu par l'IA la plus inquiete."""
    inquiete = min(avis, key=lambda a: a["proba"])
    return [f"{chance:.0f} % : {nom}, environ {nombre(corners)} corners" for nom, chance, corners in moyenne(avis, noms)] \
        + [f"⚠️ À surveiller : {inquiete['etapes']['bascule']}"]
