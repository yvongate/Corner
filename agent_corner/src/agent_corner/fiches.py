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
from .collecte import collecte
from .raisonnement import dossier, equipe, roles

log = logging.getLogger(__name__)
ECHECS_MAX = 3        # au-dela, la limite du forfait est sans doute atteinte : on arrete


def derniere(e):
    """La fiche la plus recente de cette saison : (nombre de matchs couverts, fiche) ou (0, None)."""
    with closing(base.connect()) as con:
        gardees = {r["dernier_match"]: r["fiche"]
                   for r in con.execute("SELECT dernier_match, fiche FROM fiches WHERE team_id=?", (e["id"],))}
    for n in range(len(e["matchs"]), 0, -1):
        if e["matchs"][n - 1]["id"] in gardees:
            return n, json.loads(gardees[e["matchs"][n - 1]["id"]])
    return 0, None


def enregistrer(e, f):
    with closing(base.connect()) as con:
        con.execute("INSERT OR IGNORE INTO fiches (team_id, dernier_match, equipe, ia, fiche, le) VALUES (?,?,?,?,?,?)",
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
    enregistrer(e, f)
    return f


def preparer(championnat, dire=log.info):
    """Met a jour les fiches de toutes les equipes d'un championnat : (nombre a jour, erreurs)."""
    collecte.run(championnat)
    lg = League(championnat)
    season = lg.matches[-1]["season"]
    d = dossier.Dossier(lg, decisions.maintenant(), season)
    noms = {m[f"{s}_id"]: m[s] for m in lg.matches if m["season"] == season for s in ("home", "away")}
    todo, erreurs = [], []
    for team, nom in sorted(noms.items(), key=lambda x: x[1]):
        e = equipe.etudier(d, team, nom)
        if derniere(e)[0] < len(e["matchs"]):
            todo.append(e)
    dire(f"{len(noms) - len(todo)} fiche(s) deja a jour, {len(todo)} a faire")

    def une(e):
        if len(erreurs) >= ECHECS_MAX:
            return False
        try:
            obtenir(e)
        except Exception as x:       # une equipe en echec n'arrete pas les autres
            erreurs.append(f"{e['nom']} : {x}")
            return False
        dire(f"{e['nom']} : fiche prete")
        return True
    with ThreadPoolExecutor(3) as pool:
        faites = sum(pool.map(une, todo))
    return len(noms) - len(todo) + faites, len(noms), erreurs
