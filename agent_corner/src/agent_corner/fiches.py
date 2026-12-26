"""Memoire des equipes : une fiche par equipe, completee apres chaque match joue.

Premiere fois : le specialiste lit toute la saison. Ensuite il ne lit que sa fiche
et les matchs joues depuis. Une fiche a jour est relue en base, sans appel a l'IA.
"""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from . import base, decisions
from .calcul.analyse import League
from .raisonnement import dossier, equipe, roles
from .raisonnement.ia import ArretIA

log = logging.getLogger(__name__)
ECHECS_MAX = 3        # au-dela, on arrete
SECONDES = 34         # duree moyenne d'une fiche, trois a la fois (mesuree le 26/12/2026 sur 30 fiches)


def derniere(e, anciennes=False):
    """La fiche la plus recente de cette saison : (nombre de matchs couverts, fiche) ou (0, None).

    Une fiche d'un ancien format est a refaire ; `anciennes` l'accepte quand meme, pour relire le passe."""
    with closing(base.connect()) as con:
        gardees = {r["dernier_match"]: r["fiche"]
                   for r in con.execute("SELECT dernier_match, fiche FROM fiches WHERE team_id=?", (e["id"],))}
    for n in range(len(e["matchs"]), 0, -1):
        if texte := gardees.get(e["matchs"][n - 1]["id"]):
            f = json.loads(texte)
            if anciennes or f.get("format") == equipe.FORMAT:
                return n, f
    return 0, None


def enregistrer(e, f):
    with closing(base.connect()) as con:
        con.execute("INSERT OR REPLACE INTO fiches (team_id, dernier_match, equipe, ia, fiche, le) VALUES (?,?,?,?,?,?)",
                    (e["id"], e["matchs"][-1]["id"], e["nom"], f["ia"], json.dumps(f, ensure_ascii=False),
                     decisions.maintenant()))
        con.commit()


def obtenir(e):
    """La fiche a jour de l'equipe ; `e` vient de equipe.etudier."""
    n, ancienne = derniere(e)
    if n == len(e["matchs"]):
        return ancienne
    f = roles.consulter("specialiste", equipe.demande(e, n, ancienne), lambda reponse: equipe.lire(reponse, e, n))
    if ancienne:
        f["matchs"] = ancienne["matchs"] | f["matchs"]
    f["format"] = equipe.FORMAT
    enregistrer(e, f)
    return f


def minutes(n):
    return max(1, round(n * SECONDES / 60))


def preparer(championnat, dire=log.info, seulement=()):
    """Met a jour les fiches d'un championnat, ou des equipes `seulement`, d'apres les matchs en base.

    Rend {"faites", "a_jour", "total", "erreurs"}. S'arrete si le forfait est epuise ou Claude deconnecte."""
    lg = League(championnat)
    season = lg.matches[-1]["season"]
    d = dossier.Dossier(lg, decisions.maintenant(), season)
    noms = {m[f"{s}_id"]: m[s] for m in lg.matches if m["season"] == season for s in ("home", "away")}
    if inconnues := set(seulement) - set(noms.values()):
        raise ValueError(f"Equipe inconnue : {', '.join(sorted(inconnues))}. Choix : {', '.join(sorted(noms.values()))}")
    noms = {t: n for t, n in noms.items() if not seulement or n in seulement}
    todo, faites, erreurs, arret = [], [], [], []
    for team, nom in sorted(noms.items(), key=lambda x: x[1]):
        e = equipe.etudier(d, team, nom)
        if derniere(e)[0] < len(e["matchs"]):
            todo.append(e)
    dire(f"{len(todo)} fiche(s) à faire sur {len(noms)}" + (f", environ {minutes(len(todo))} min…" if todo else "."))

    def une(e):
        if arret or len(erreurs) >= ECHECS_MAX:
            return
        try:
            obtenir(e)
        except ArretIA as x:
            arret.append(str(x))
            return
        except Exception as x:       # une equipe en echec n'arrete pas les autres
            erreurs.append(f"{e['nom']} : {x}")
            return
        faites.append(e["nom"])
        if reste := len(todo) - len(faites):
            dire(f"fiche de {e['nom']} prête, {len(faites)} sur {len(todo)}. Encore {minutes(reste)} min environ…")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(une, todo))
    return {"faites": len(faites), "a_jour": len(noms) - len(todo) + len(faites), "total": len(noms),
            "erreurs": arret[:1] + erreurs}
