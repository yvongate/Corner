"""L'autopsie d'un OUI rate : etait-ce previsible, ou de la malchance ?

Une seule fois par match. L'IA compare ce qui etait connu avant le coup d'envoi avec la
1re mi-temps jouee. Le resultat est affiche dans le bilan et ne change aucune regle.
"""
import json
import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from . import base, decisions, fiches
from .calcul.analyse import SIDES, League
from .raisonnement import dossier, equipe, roles

log = logging.getLogger(__name__)
LIGNES = ["deroulement", "origine", "signes", "avis", "lecon"]
VERDICTS = {"PREVISIBLE": "prévisible", "PARTIEL": "en partie prévisible", "MALCHANCE": "malchance"}
PAR_DEMANDE = 6         # le reste est fait au bilan suivant


def lire(texte):
    """La reponse complete, ou ValueError."""
    vues = {}
    for ligne in filter(None, (x.strip() for x in texte.splitlines())):
        nom, sep, contenu = (x.strip() for x in ligne.partition(":"))
        nom = nom.lower()
        if not sep or nom not in (*LIGNES, "verdict") or nom in vues or not contenu:
            raise ValueError(f"ligne invalide : {ligne[:80]}")
        vues[nom] = contenu
    if manque := [x for x in (*LIGNES, "verdict") if x not in vues]:
        raise ValueError(f"lignes manquantes : {', '.join(manque)}")
    verdict, _, raison = (x.strip() for x in vues.pop("verdict").partition("|"))
    if verdict not in VERDICTS or not raison:
        raise ValueError("verdict attendu : PREVISIBLE, PARTIEL ou MALCHANCE | raison")
    return {"verdict": verdict, "raison": raison, "lignes": vues}


def demande(lg, p, apres):
    """Avant le match : dossier, fiches et avis. Apres : la 1re mi-temps jouee."""
    m = lg.by_id[p["match_id"]]
    avant = dossier.Dossier(lg, m["start_time"], m["season"])
    absents = [[(a["player_id"], a["player"], a["reason"], a["unsure"]) for a in lg.absents[m["id"], s]] for s in SIDES]
    out = ["# AVANT LE MATCH\n" + avant.match(m, p, absents)]
    for s in SIDES:
        e = equipe.etudier(avant, m[f"{s}_id"], m[s])
        _, fiche = fiches.derniere(e, anciennes=True)
        if fiche:
            out.append(equipe.ecrire(e, fiche))
    for role, a in decisions.avis(m["id"]).items():
        out.append(f"## Avis : {role}\n{roles.ecrire(a)}")
    joue = next(x for x in equipe.etudier(apres, m["home_id"], m["home"])["matchs"] if x["id"] == m["id"])
    return "\n\n".join(out + [f"# APRES LE MATCH, vu par {m['home']}\n{joue['texte']}"])


def toutes():
    """{match: autopsie} deja faites."""
    with closing(base.connect()) as con:
        return {r["match_id"]: json.loads(r["autopsie"]) for r in con.execute("SELECT match_id, autopsie FROM autopsies")}


def completer(rates, suivi=None):
    """Fait les autopsies qui manquent parmi les OUI rates ; rend les erreurs."""
    faites = toutes()
    todo = [r for r in rates if r["match_id"] not in faites][:PAR_DEMANDE]
    if not todo:
        return []
    if suivi:
        suivi(f"j'étudie {len(todo)} OUI raté(s)…")
    erreurs, ligues = [], defaultdict(list)
    for r in todo:
        ligues[r["league"]].append(r)

    def une(lg, apres, r):
        try:
            a = roles.consulter("autopsie", demande(lg, r, apres), lire)
            with closing(base.connect()) as con:
                con.execute("INSERT OR IGNORE INTO autopsies (match_id, ia, autopsie, le) VALUES (?,?,?,?)",
                            (r["match_id"], a["ia"], json.dumps(a, ensure_ascii=False), decisions.maintenant()))
                con.commit()
        except Exception as e:       # sera refaite au prochain bilan
            log.warning("autopsie : %s", type(e).__name__)
            erreurs.append(f"{r['home']} - {r['away']} : autopsie impossible pour le moment ({type(e).__name__})")
    for ligue, rows in ligues.items():
        lg = League(ligue)
        apres = {s: dossier.Dossier(lg, decisions.maintenant(), s) for s in {lg.by_id[r["match_id"]]["season"] for r in rows}}
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda r: une(lg, apres[lg.by_id[r["match_id"]]["season"]], r), rows))
    return erreurs
