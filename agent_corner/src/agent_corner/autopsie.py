"""L'autopsie d'un OUI rate : etait-ce previsible, ou de la malchance ?

Une seule fois par match. L'IA compare ce qui etait connu avant le coup d'envoi avec la
1re mi-temps jouee. Le resultat va dans le bilan et dans le fichier des lecons (lecons.py).
"""
import json
import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from . import alertes, avant_match, base, decisions, fiches, lecons, reglages
from .calcul import signes
from .calcul.analyse import SIDES, League
from .raisonnement import dossier, equipe, roles

log = logging.getLogger(__name__)
LIGNES = ["deroulement", "origine", "signes", "avis", "lecon", "signe"]
FORMAT = 2              # 2 : avec un signe que le programme sait compter
PAR_DEMANDE = 6         # le reste est fait au bilan suivant


def lire(texte, connus=None):
    """La reponse complete, ou ValueError. `connus` : les signes du match (voir calcul/signes.py)."""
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
    if verdict not in lecons.VERDICTS or not raison:
        raise ValueError("verdict attendu : PREVISIBLE, PARTIEL ou MALCHANCE | raison")
    signe = signes.lire(vues["signe"])
    if signe and not signes.present(signe, connus):
        raise ValueError("le signe doit etre choisi parmi les signes comptables de ce match")
    return {"format": FORMAT, "verdict": verdict, "raison": raison, "lignes": vues}


def demande(lg, p, apres):
    """(texte, signes du match). Avant : dossier, article, fiches, avis et signes. Apres : la 1re mi-temps jouee."""
    m = lg.by_id[p["match_id"]]
    avant = dossier.Dossier(lg, m["start_time"], m["season"])
    absents = [[(a["player_id"], a["player"], a["reason"], a["unsure"]) for a in lg.absents[m["id"], s]] for s in SIDES]
    out = ["# AVANT LE MATCH\n" + avant.match(m, p, absents) + avant_match.ecrire(m["id"])]
    for s in SIDES:
        e = equipe.etudier(avant, m[f"{s}_id"], m[s])
        _, fiche = fiches.derniere(e, anciennes=True)
        if fiche:
            out.append(equipe.ecrire(e, fiche))
    for role, a in decisions.avis(m["id"]).items():
        aide = " (deroulement : chance en % | corners domicile | corners exterieur | faits)" if role in reglages.SCENARIOS else ""
        out.append(f"## Avis : {role}{aide}\n{roles.ecrire(a)}")
    connus = signes.Signes(lg).match(m)
    out.append("## Signes comptables de ce match\n" + ("\n".join(
        f"{cote} ({m[s]}): " + ", ".join(f"{k}={v}" for k, v in x.items())
        for cote, s, x in zip(signes.COTES, SIDES, connus)) if connus else "aucun : debut de saison"))
    joue = next(x for x in equipe.etudier(apres, m["home_id"], m["home"])["matchs"] if x["id"] == m["id"])
    return "\n\n".join(out + [f"# APRES LE MATCH, vu par {m['home']}\n{joue['texte']}"]), connus


def toutes():
    """{match: autopsie} deja faites."""
    with closing(base.connect()) as con:
        return {r["match_id"]: json.loads(r["autopsie"]) for r in con.execute("SELECT match_id, autopsie FROM autopsies")}


def a_faire(rates):
    """Les OUI rates sans autopsie, ou avec une autopsie d'un ancien format."""
    faites = toutes()
    return [r for r in rates if faites.get(r["match_id"], {}).get("format") != FORMAT]


def completer(rates, suivi=None):
    """Fait les autopsies qui manquent parmi les OUI rates ; rend les erreurs."""
    todo = a_faire(rates)[:PAR_DEMANDE]
    if not todo:
        return []
    if suivi:
        suivi(f"j'étudie {len(todo)} OUI raté(s)…")
    erreurs, ligues = [], defaultdict(list)
    for r in todo:
        ligues[r["league"]].append(r)

    def une(lg, apres, r):
        try:
            texte, connus = demande(lg, r, apres)
            a = roles.consulter("autopsie", texte, lambda reponse: lire(reponse, connus))
            with closing(base.connect()) as con:
                con.execute("INSERT OR REPLACE INTO autopsies (match_id, ia, autopsie, le) VALUES (?,?,?,?)",
                            (r["match_id"], a["ia"], json.dumps(a, ensure_ascii=False), decisions.maintenant()))
                con.commit()
        except Exception as e:       # sera refaite au prochain bilan
            log.warning("autopsie : %s", type(e).__name__)
            erreurs.append(f"{r['home']} - {r['away']} : autopsie impossible pour le moment. {alertes.expliquer(e)}")
    for ligue, rows in ligues.items():
        lg = League(ligue)
        apres = {s: dossier.Dossier(lg, decisions.maintenant(), s) for s in {lg.by_id[r["match_id"]]["season"] for r in rows}}
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda r: une(lg, apres[lg.by_id[r["match_id"]]["season"]], r), rows))
    return erreurs


def rattraper(championnat, suivi=None):
    """Etudie les OUI rates du championnat qui ne le sont pas encore, et refait le fichier des lecons ; rend les erreurs."""
    rates = [r for r in lecons.resultats(championnat) if r["total"] > signes.LIMITE]
    if not a_faire(rates):
        return []
    erreurs = completer(rates, suivi)
    lecons.ecrire_fichier()
    return erreurs
