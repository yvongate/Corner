"""Le type d'affiche : grosse attaque contre bas du classement, deux equipes du bas...

Chaque match est classe avec le classement connu juste avant lui. Definitions fixees
d'avance, sans regarder les corners : haut et bas du classement = 30 % des equipes ;
grosse attaque = dans les 30 % qui marquent le plus par match.
"""
from collections import defaultdict
from itertools import groupby

PART = 0.30
MINIMUM = 5             # matchs joues par chaque equipe avant de classer
PLACES = ("haut", "milieu", "bas")


def place(rang, equipes):
    """haut, milieu ou bas du classement."""
    n = round(PART * equipes)
    return "haut" if rang <= n else "bas" if rang > equipes - n else "milieu"


def profils(points, buts):
    """{equipe: (place, grosse attaque)} ; points : {equipe: [pts, diff, marques]}, buts : {equipe: [par match]}."""
    n = round(PART * len(points))
    rang = {t: k for k, t in enumerate(sorted(points, key=lambda t: points[t], reverse=True), 1)}
    fortes = set(sorted(buts, key=lambda t: -sum(buts[t]) / len(buts[t]))[:n])
    return {t: (place(r, len(rang)), t in fortes) for t, r in rang.items()}


def nommer(domicile, exterieur):
    """(type d'affiche, l'equipe la plus forte recoit) d'apres deux profils."""
    (p1, f1), (p2, f2) = domicile, exterieur
    if f1 and f2:
        return "deux grosses attaques", None
    if f1 or f2:
        autre = p2 if f1 else p1
        return f"grosse attaque contre {autre} du classement", f1
    if p1 == p2:
        return f"deux equipes du {p1} du classement", None
    a, b = sorted((p1, p2), key=PLACES.index)
    return f"{a} contre {b} du classement", p1 == a


def parcourir(matches):
    """[(match, type, la plus forte recoit)] et l'etat final {saison: (points, buts)}."""
    etat, out = defaultdict(lambda: (defaultdict(lambda: [0, 0, 0]), defaultdict(list))), []
    for _, lot in groupby(matches, key=lambda m: m["start_time"]):
        lot = list(lot)
        for m in lot:
            points, buts = etat[m["season"]]
            pair = (m["home_id"], m["away_id"])
            if all(len(buts.get(t, ())) >= MINIMUM for t in pair):
                p = profils(points, buts)
                out.append((m, *nommer(p[pair[0]], p[pair[1]])))
        for m in lot:
            points, buts = etat[m["season"]]
            h, a = m["home_goals"], m["away_goals"]
            for t, f, g in ((m["home_id"], h, a), (m["away_id"], a, h)):
                points[t][0] += 3 if f > g else int(f == g)
                points[t][1] += f - g
                points[t][2] += f
                buts[t].append(f)
    return out, etat


def decrire(lg, cut, season, home_id, away_id):
    """L'affiche du jour et ce que ce type d'affiche a donne dans CE championnat, avant `cut`."""
    passes, etat = parcourir(lg.before(cut))
    points, buts = etat[season]
    if any(len(buts.get(t, ())) < MINIMUM for t in (home_id, away_id)):
        return ["type inconnu : moins de 5 matchs joues par une equipe"]
    p = profils(points, buts)
    nom, recoit = nommer(p[home_id], p[away_id])
    total = lambda rows: [m["ck1_home"] + m["ck1_away"] for m, *_ in rows]

    def bilan(rows):
        v = total(rows)
        return f"5 corners ou moins {sum(x <= 5 for x in v)}/{len(v)}, moyenne {sum(v) / len(v):.1f}" if v else "aucun match"
    pareil = [r for r in passes if r[1] == nom]
    sens = "" if recoit is None else f", la plus forte {'recoit' if recoit else 'se deplace'}"
    out = [nom + sens, f"ce type d'affiche (2 saisons) : {bilan(pareil)}"]
    if recoit is not None:
        out.append(f"dans le meme sens domicile/exterieur : {bilan([r for r in pareil if r[2] == recoit])}")
    return out + [f"tous les matchs du championnat : {bilan(passes)}"]
