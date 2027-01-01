"""Tous les championnats d'un coup : les meilleurs OUI du calcul, etudies par scenarios.

    calculer (un championnat a la fois) -> essayer -> choisir -> preparer -> etudier (un match a la fois) -> repondre

Chaque championnat garde son propre calcul ; seul l'ecart a sa moyenne sert a comparer les matchs.
Les matchs sont etudies l'un apres l'autre, le plus proche d'abord : si le forfait s'epuise,
le premier est complet au lieu d'avoir deux etudes a moitie faites.

Deux IA imaginent chacune de leur cote les 1res mi-temps possibles, sans voir le calcul ; le programme
additionne leur danger (raisonnement/scenarios.py). Teste a l'aveugle sur 14 matchs : cela explique le
match, mais ne repere pas mieux les echecs que le calcul seul.
"""
import operator
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from . import alertes, base, decisions, graphe, presentation, reglages
from .calcul import essai, prediction
from .collecte import collecte, source
from .raisonnement import scenarios
from .raisonnement.ia import ArretIA

NOMBRE = 4          # matchs etudies par jour, au plus
PREMIERS = 2        # les deux premiers n'ont pas de barre a passer
BARRE = 0.07        # les suivants doivent depasser d'autant la moyenne de leur championnat. Sur deux saisons et 11
                    # championnats absents du bot, les 3es et 4es choix ont reussi 81 % au-dessus, 66 % en dessous.
MARGE = 10          # minutes avant le coup d'envoi en dessous desquelles un match n'est plus choisi


# ---- etude d'un match : deux IA, chacune ses scenarios --------------------------

class Etude(graphe.Etude):
    habituel: float                                # part des matchs du championnat a 6 corners ou plus


def imaginer(role):
    def noeud(etat: Etude):
        texte = graphe.complet(etat)
        return graphe._consulter(role, etat, texte, lambda reponse: scenarios.lire(reponse, texte, etat["habituel"]))
    return noeud


def decider(etat: Etude):
    a = scenarios.conclure([etat["avis"][r] for r in reglages.SCENARIOS], etat["habituel"])
    decisions.trancher(etat["id"], a, etat["lecons"][1])
    return {}


def graphe_scenarios():
    g = StateGraph(Etude)
    specialistes = ["fiche_domicile", "fiche_exterieur"]
    for cote, nom in enumerate(specialistes):
        g.add_node(nom, graphe.specialiste(cote))
        g.add_edge(START, nom)
    for role in reglages.SCENARIOS:
        g.add_node(role, imaginer(role))
        g.add_edge(specialistes, role)
    g.add_node("decider", decider)
    g.add_edge(reglages.SCENARIOS, "decider")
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
    except prediction.SaisonJeune as e:
        erreurs.append(str(e))
    except Exception as e:           # un championnat en panne n'arrete pas les autres
        erreurs.append(f"{nom} : calcul impossible. {alertes.expliquer(e)}")
    return {"a_calculer": reste, "lignes": rows, "erreurs": erreurs}


def essayer(etat: Journee):
    """Le second calcul repond aussi sur tous les matchs calcules, pour comparer. Il ne change pas le choix."""
    return {"erreurs": essai.noter(etat["lignes"])}


def oui(rows):
    return [r for r in rows if r["decision"] == "OUI" and not r["retire_le"]]


def choisir(etat: Journee):
    """Les OUI du calcul les plus au-dessus de la moyenne de leur championnat : 2, et jusqu'a 4 s'ils le valent.

    Le choix du jour est garde en base : redemander plus tard rend les memes matchs."""
    jour = etat["maintenant"].date().isoformat()
    limite = prediction.iso(datetime.now(timezone.utc) + timedelta(minutes=MARGE))
    with closing(base.connect()) as con:
        deja = [r["match_id"] for r in con.execute("SELECT match_id FROM choix WHERE jour=?", (jour,))]
        ecart = lambda r: round(r["proba"] - r["reference"], 6)
        libres = sorted((r for r in oui(etat["lignes"]) if r["match_id"] not in deja and r["start_time"] > limite),
                        key=lambda r: (-ecart(r), r["start_time"], r["match_id"]))[:max(0, NOMBRE - len(deja))]
        nouveaux = [r["match_id"] for place, r in enumerate(libres, len(deja)) if place < PREMIERS or ecart(r) >= BARRE]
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
            d, e = graphe.monter(ligue, rows, calcul=False)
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
        graphe_scenarios().invoke({k: d[k] for k in ("id", "dossier", "equipes", "lecons", "habituel")}
                                  | {"fiches": {}, "avis": decisions.avis(d["id"])})
    except ArretIA as e:
        return {"dossiers": [], "arret": str(e)}
    except Exception as e:           # ce match reste « non raisonne », les autres continuent
        return {"dossiers": reste, "erreurs": [f"{d['match']} : {e}"]}
    return {"dossiers": reste}


def details(r):
    """Les scenarios d'un match decide, ou rien s'il a ete etudie autrement."""
    a = decisions.avis(r["match_id"])
    lus = [a[role] for role in reglages.SCENARIOS if role in a]
    return scenarios.montrer(lus, [r["home"], r["away"]]) if len(lus) == len(reglages.SCENARIOS) else []


def repondre(etat: Journee):
    rows = decisions.lignes(etat["choisis"])
    autres = [r for r in decisions.lignes([r["match_id"] for r in oui(etat["lignes"])])
              if r["match_id"] not in etat["choisis"] and decisions.finale(r) == "NON RAISONNE"]
    return {"reponse": presentation.meilleurs(rows, {r["match_id"]: details(r) for r in rows}, len(etat["lignes"]), len(autres), etat["erreurs"],
                                              etat.get("arret"), etat["maintenant"].tzinfo)}


def construire():
    g = StateGraph(Journee)
    for noeud in (calculer, essayer, choisir, preparer, etudier, repondre):
        g.add_node(noeud.__name__, noeud)
    encore = lambda etat: "etudier" if etat["dossiers"] else "repondre"
    g.add_edge(START, "calculer")
    g.add_conditional_edges("calculer", lambda etat: "calculer" if etat["a_calculer"] else "essayer", ["calculer", "essayer"])
    g.add_edge("essayer", "choisir")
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
                dire(f"match {total - len(sortie['dossiers']) + 1} sur {total} : 2 IA imaginent les scénarios de "
                     f"{sortie['dossiers'][0]['match']}. Cela peut prendre quelques minutes…")
