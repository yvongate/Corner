"""Tous les championnats d'un coup : les meilleurs OUI du calcul, etudies par quatre experts.

    calculer (un championnat a la fois) -> choisir -> preparer -> etudier (un match a la fois) -> repondre

Chaque championnat garde son propre calcul ; seul l'ecart a sa moyenne sert a comparer les matchs.
Les matchs sont etudies l'un apres l'autre, le plus proche d'abord : si le forfait s'epuise,
le premier est complet au lieu d'avoir deux etudes a moitie faites.

L'etude s'inspire de STORM (Stanford) : plusieurs points de vue questionnent une base, creusent,
puis un arbitre tranche. Ici la base est celle du projet, et le programme controle les faits cites.
"""
import operator
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from . import alertes, base, decisions, graphe, notes, presentation, reglages
from .calcul import prediction
from .collecte import collecte, source
from .raisonnement import roles
from .raisonnement.ia import ArretIA

NOMBRE = 2          # matchs etudies par jour, au plus. Sur deux saisons, le 3e et le 4e choix du jour ne
                    # reussissaient pas mieux qu'un match pris au hasard (69 %), les deux premiers 80 %.
MARGE = 10          # minutes avant le coup d'envoi en dessous desquelles un match n'est plus choisi


# ---- etude d'un match : quatre experts, puis l'arbitre -------------------------

class Etude(graphe.Etude):
    enquete: object


def expert(role):
    def noeud(etat: Etude):
        return graphe._consulter(role, etat, graphe.complet(etat), etat["enquete"])
    return noeud


def arbitre(etat: Etude):
    avis = "\n\n".join(f"# Avis : {r}\n{roles.ecrire(etat['avis'][r])}" for r in reglages.EXPERTS)
    return graphe._consulter("arbitre", etat, f"# Dossier\n{graphe.complet(etat)}\n\n{avis}{notes.pour(reglages.EXPERTS)}")


def decider(etat: Etude):
    decisions.trancher(etat["id"], etat["avis"]["arbitre"], etat["lecons"][1])
    return {}


def graphe_experts():
    g = StateGraph(Etude)
    specialistes = ["fiche_domicile", "fiche_exterieur"]
    for cote, nom in enumerate(specialistes):
        g.add_node(nom, graphe.specialiste(cote))
        g.add_edge(START, nom)
    for role in reglages.EXPERTS:
        g.add_node(role, expert(role))
        g.add_edge(specialistes, role)
    g.add_node("arbitre", arbitre)
    g.add_node("decider", decider)
    g.add_edge(reglages.EXPERTS, "arbitre")
    g.add_edge("arbitre", "decider")
    g.add_edge("decider", END)
    return g.compile()


# ---- la journee ----------------------------------------------------------------

class Journee(TypedDict, total=False):
    maintenant: datetime
    a_calculer: list                               # championnats restants
    lignes: Annotated[list, operator.add]          # matchs a venir calcules
    choisis: list                                  # identifiants retenus
    dossiers: list                                 # etudes restantes
    erreurs: Annotated[list, operator.add]
    arret: str
    reponse: str


def calculer(etat: Journee):
    """Collecte et calcul d'un championnat, s'il joue aujourd'hui."""
    ligue, *reste = etat["a_calculer"]
    nom, rows, erreurs = reglages.CHAMPIONNATS[ligue], [], []
    try:
        if prediction.today(source.fixtures(ligue), etat["maintenant"]):
            if n := collecte.run(ligue):
                erreurs.append(f"{nom} : {n} match(s) déjà joué(s) non téléchargé(s)")
            rows = prediction.predict_today(ligue, etat["maintenant"])
    except Exception as e:           # un championnat en panne n'arrete pas les autres
        erreurs.append(f"{nom} : calcul impossible. {alertes.expliquer(e)}")
    return {"a_calculer": reste, "lignes": rows, "erreurs": erreurs}


def oui(rows):
    return [r for r in rows if r["decision"] == "OUI" and not r["retire_le"]]


def choisir(etat: Journee):
    """Les OUI du calcul les plus au-dessus de la moyenne de leur championnat.

    Le choix du jour est garde en base : redemander plus tard rend les memes matchs."""
    jour = etat["maintenant"].date().isoformat()
    limite = prediction.iso(datetime.now(timezone.utc) + timedelta(minutes=MARGE))
    with closing(base.connect()) as con:
        deja = [r["match_id"] for r in con.execute("SELECT match_id FROM choix WHERE jour=?", (jour,))]
        libres = sorted((r for r in oui(etat["lignes"]) if r["match_id"] not in deja and r["start_time"] > limite),
                        key=lambda r: (r["reference"] - r["proba"], r["start_time"], r["match_id"]))
        nouveaux = [r["match_id"] for r in libres[:max(0, NOMBRE - len(deja))]]
        con.executemany("INSERT INTO choix (jour, match_id) VALUES (?,?)", [(jour, m) for m in nouveaux])
        con.commit()
    return {"choisis": deja + nouveaux}


def preparer(etat: Journee):
    ligues, dossiers, erreurs = defaultdict(list), [], []
    todo = [r for r in decisions.lignes(etat["choisis"])
            if decisions.finale(r) == "NON RAISONNE" and r["start_time"] > decisions.maintenant()]
    for r in todo:
        ligues[r["league"]].append(r)
    for ligue, rows in ligues.items():
        try:
            d, e = graphe.monter(ligue, rows)
        except Exception as x:
            d, e = [], [f"{reglages.CHAMPIONNATS[ligue]} : dossiers impossibles ({type(x).__name__})"]
        dossiers += d
        erreurs += e
    ordre = [r["match_id"] for r in todo]          # decisions.lignes suit l'ordre des horaires
    return {"dossiers": sorted(dossiers, key=lambda d: ordre.index(d["id"])), "erreurs": erreurs}


def etudier(etat: Journee):
    """Le prochain match ; s'arrete si le forfait est epuise ou Claude deconnecte."""
    d, *reste = etat["dossiers"]
    try:
        graphe_experts().invoke({k: d[k] for k in ("id", "dossier", "equipes", "lecons", "enquete")}
                                | {"fiches": {}, "avis": decisions.avis(d["id"])})
    except ArretIA as e:
        return {"dossiers": [], "arret": str(e)}
    except Exception as e:           # ce match reste « non raisonne », les autres continuent
        return {"dossiers": reste, "erreurs": [f"{d['match']} : {e}"]}
    return {"dossiers": reste}


def voter(match_id):
    """(pour, contre) parmi les experts qui ont donne leur avis."""
    v = [a["decision"] for r, a in decisions.avis(match_id).items() if r in reglages.EXPERTS]
    return v.count("GARDER"), v.count("PASSER")


def repondre(etat: Journee):
    rows = decisions.lignes(etat["choisis"])
    votes = {r["match_id"]: v for r in rows if any(v := voter(r["match_id"]))}
    autres = [r for r in decisions.lignes([r["match_id"] for r in oui(etat["lignes"])])
              if r["match_id"] not in etat["choisis"] and decisions.finale(r) == "NON RAISONNE"]
    return {"reponse": presentation.meilleurs(rows, votes, len(etat["lignes"]), len(autres), etat["erreurs"],
                                              etat.get("arret"), etat["maintenant"].tzinfo)}


def construire():
    g = StateGraph(Journee)
    for noeud in (calculer, choisir, preparer, etudier, repondre):
        g.add_node(noeud.__name__, noeud)
    encore = lambda etat: "etudier" if etat["dossiers"] else "repondre"
    g.add_edge(START, "calculer")
    g.add_conditional_edges("calculer", lambda etat: "calculer" if etat["a_calculer"] else "choisir", ["calculer", "choisir"])
    g.add_edge("choisir", "preparer")
    g.add_conditional_edges("preparer", encore, ["etudier", "repondre"])
    g.add_conditional_edges("etudier", encore, ["etudier", "repondre"])
    g.add_edge("repondre", END)
    return g.compile()


def analyser(maintenant=None, suivi=None):
    """La reponse complete pour tous les championnats ; `suivi(texte)` recoit l'avancement."""
    dire = suivi or (lambda texte: None)
    ligues = list(reglages.CHAMPIONNATS)
    demande = {"maintenant": maintenant or datetime.now().astimezone(), "a_calculer": ligues, "lignes": [], "erreurs": []}
    total = 0
    dire(f"calcul de {reglages.CHAMPIONNATS[ligues[0]]}…")
    for mise_a_jour in construire().stream(demande, {"recursion_limit": 50}, stream_mode="updates"):
        for noeud, sortie in mise_a_jour.items():
            if noeud == "repondre":
                return sortie["reponse"]
            if noeud == "calculer" and sortie["a_calculer"]:
                dire(f"calcul de {reglages.CHAMPIONNATS[sortie['a_calculer'][0]]}…")
            elif noeud == "choisir":
                dire(f"{len(sortie['choisis'])} match(s) retenu(s), je vérifie les leçons et je prépare les dossiers…")
            elif noeud in ("preparer", "etudier") and sortie["dossiers"]:
                total = total or len(sortie["dossiers"])
                dire(f"match {total - len(sortie['dossiers']) + 1} sur {total} : les 4 experts enquêtent sur "
                     f"{sortie['dossiers'][0]['match']}. Cela prend plusieurs minutes…")
