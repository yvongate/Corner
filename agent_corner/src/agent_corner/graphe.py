"""Orchestration LangGraph : collecter, calculer, essayer, preparer, etudier (un par match), repondre.

L'etude d'un match est un second graphe :
    d'abord : un specialiste par equipe, sauf si sa fiche est a jour
    simple  : analyste
    profond : analyste et contradicteur separement, puis juge s'ils ne sont pas d'accord
"""
import operator
from datetime import datetime
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from . import alertes, autopsie, avant_match, decisions, fiches, lecons, notes, reglages
from .calcul import essai, prediction
from .calcul.analyse import League
from .collecte import collecte, source
from .presentation import REPRISE, message
from .raisonnement import dossier, equipe, roles, scenarios
from .raisonnement.ia import ArretIA


# ---- etude d'un match --------------------------------------------------------

class Etude(TypedDict, total=False):
    id: str
    dossier: str
    equipes: list                            # [domicile, exterieur], voir equipe.etudier
    lecons: tuple                            # (texte, nombre), voir lecons.Lecons.pour
    fiches: Annotated[dict, operator.or_]    # {0 ou 1: fiche}
    avis: Annotated[dict, operator.or_]      # {role: avis}


def specialiste(cote):
    def noeud(etat: Etude):
        return {"fiches": {cote: fiches.obtenir(etat["equipes"][cote])}}
    return noeud


def complet(etat):
    """Tout ce que lit une IA : le dossier du match, les deux fiches, puis les lecons du championnat."""
    fiches_ecrites = [equipe.ecrire(e, etat["fiches"][i]) for i, e in enumerate(etat["equipes"])]
    return "\n".join(filter(None, [etat["dossier"], *fiches_ecrites, etat["lecons"][0]]))


def _consulter(role, etat, texte, verifier=None):
    if role in etat["avis"]:                 # deja enregistre lors d'une demande interrompue
        return {}
    a = roles.consulter(role, texte, verifier)
    decisions.enregistrer_avis(etat["id"], a)
    return {"avis": {role: a}}


def analyste(etat: Etude):
    return _consulter("analyste", etat, complet(etat))


def contradicteur(etat: Etude):
    return _consulter("contradicteur", etat, complet(etat))


def juge(etat: Etude):
    a = etat["avis"]
    return _consulter("juge", etat, f"# Dossier\n{complet(etat)}\n\n"
                                    f"# Avis de l'analyste\n{roles.ecrire(a['analyste'])}\n\n"
                                    f"# Avis du contradicteur\n{roles.ecrire(a['contradicteur'])}"
                                    + notes.pour(["analyste", "contradicteur"]))


def comparer(etat: Etude):
    return {}


def apres_comparaison(etat: Etude):
    a = etat["avis"]
    return "decider" if a["analyste"]["decision"] == a["contradicteur"]["decision"] else "juge"


def decider(etat: Etude):
    a = etat["avis"]
    decisions.trancher(etat["id"], a.get("juge") or a["analyste"], etat["lecons"][1])
    return {}


def graphe_etude(mode):
    g = StateGraph(Etude)
    g.add_node("analyste", analyste)
    g.add_node("decider", decider)
    specialistes = ["fiche_domicile", "fiche_exterieur"]
    for cote, nom in enumerate(specialistes):
        g.add_node(nom, specialiste(cote))
        g.add_edge(START, nom)
    g.add_edge(specialistes, "analyste")
    g.add_edge("decider", END)
    if mode == "simple":
        g.add_edge("analyste", "decider")
        return g.compile()
    g.add_node("contradicteur", contradicteur)
    g.add_node("comparer", comparer)
    g.add_node("juge", juge)
    g.add_edge(specialistes, "contradicteur")
    g.add_edge(["analyste", "contradicteur"], "comparer")
    g.add_conditional_edges("comparer", apres_comparaison, ["juge", "decider"])
    g.add_edge("juge", "decider")
    return g.compile()


# ---- une demande : un championnat --------------------------------------------

class Demande(TypedDict, total=False):
    championnat: str
    maintenant: datetime                     # heure de la demande, avec son fuseau
    matchs: list                             # identifiants des matchs du jour
    dossiers: list                           # [{"id", "match", "dossier", "equipes", "lecons"}] a etudier
    erreurs: Annotated[list, operator.add]
    reponse: str


def collecter(etat: Demande):
    n = collecte.run(etat["championnat"])
    return {"erreurs": [f"{n} match(s) déjà joué(s) non téléchargé(s)"] if n else []}


def calculer(etat: Demande):
    return {"matchs": [r["match_id"] for r in prediction.predict_today(etat["championnat"], etat["maintenant"])]}


def essayer(etat: Demande):
    """Le second calcul repond aussi, pour comparer. Il ne change ni les matchs etudies ni les decisions."""
    return {"erreurs": essai.noter(decisions.lignes(etat["matchs"]))}


def preparer(etat: Demande):
    """Un dossier par OUI du calcul qui n'a pas encore de decision."""
    todo = [r for r in decisions.lignes(etat["matchs"]) if decisions.finale(r) == "NON RAISONNE"]
    dossiers, erreurs = monter(etat["championnat"], todo) if todo else ([], [])
    return {"dossiers": dossiers, "erreurs": erreurs}


def monter(championnat, todo, calcul=True):
    """Ce que les IA liront sur ces matchs d'un championnat : (dossiers, erreurs).

    Sans `calcul`, sa probabilite est cachee et les situations deja vues sont ajoutees, pour les scenarios.

    Les OUI rates pas encore etudies le sont d'abord. Une panne a cette etape n'arrete pas l'analyse."""
    erreurs = []
    for ligue, nom in reglages.CHAMPIONNATS.items():         # une lecon sert a tous les championnats
        try:
            erreurs += autopsie.rattraper(ligue)
        except Exception as e:
            erreurs.append(f"{nom} : leçons pas mises à jour. {alertes.expliquer(e)}")
    lg = League(championnat)
    season = lg.matches[-1]["season"]
    d = dossier.Dossier(lg, decisions.maintenant(), season)
    fixtures = {f["id"]: f for f in source.fixtures(championnat)}
    memoire = lecons.Lecons(lg)
    out = []
    if memoire.en_attente:
        erreurs.append(f"{reglages.CHAMPIONNATS[championnat]} : {memoire.en_attente} OUI raté(s) pas encore étudié(s), "
                       "donc absent(s) des leçons. Je réessaierai à la prochaine demande.")
    for r in todo:
        nom = f"{r['home']} - {r['away']}"
        try:
            f = fixtures[r["match_id"]]
            m = {"id": f["id"], "start_time": f["start_time"], "season": season,
                 "home": f["home"]["name"], "home_id": f["home"]["id"],
                 "away": f["away"]["name"], "away_id": f["away"]["id"]}
            absents = dossier.missing(f["id"])
            texte = d.match(m, r, absents, calcul) + ("" if calcul else "\n" + scenarios.situations(d, m))
            try:
                avant_match.chercher(f["id"])
            except Exception as e:   # l'article n'est qu'un plus
                erreurs.append(f"{nom} : article d'avant-match impossible à lire ({type(e).__name__}). Cela ne bloque pas l'analyse.")
            texte += avant_match.ecrire(f["id"])
            out.append({"id": f["id"], "match": nom, "dossier": texte, "habituel": 1 - r["reference"],
                        "lecons": memoire.pour(m, [[a[0] for a in cote] for cote in absents]),
                        "equipes": [equipe.etudier(d, m[f"{s}_id"], m[s]) for s in ("home", "away")]})
        except Exception as e:       # un dossier impossible n'arrete pas les autres
            erreurs.append(f"{nom} : dossier impossible ({type(e).__name__})")
    return out, erreurs


def vers_etudes(etat: Demande):
    return [Send("etudier", d) for d in etat["dossiers"]] or "repondre"


def etudier(d: dict):
    try:
        graphe_etude(reglages.mode()).invoke(
            {k: d[k] for k in ("id", "dossier", "equipes", "lecons")} | {"fiches": {}, "avis": decisions.avis(d["id"])})
    except ArretIA as e:             # le meme message pour tous les matchs : il ne sera montre qu'une fois
        return {"erreurs": [f"{e} {REPRISE}"]}
    except Exception as e:           # le match reste "non raisonne" et sera repris a la prochaine demande
        return {"erreurs": [f"{d['match']} : {e}"]}
    return {"erreurs": []}


def repondre(etat: Demande):
    return {"reponse": message(etat["championnat"], decisions.lignes(etat["matchs"]), etat["erreurs"],
                               etat["maintenant"].tzinfo)}


def construire():
    g = StateGraph(Demande)
    for noeud in (collecter, calculer, essayer, preparer, etudier, repondre):
        g.add_node(noeud.__name__, noeud)
    g.add_edge(START, "collecter")
    g.add_edge("collecter", "calculer")
    g.add_edge("calculer", "essayer")
    g.add_edge("essayer", "preparer")
    g.add_conditional_edges("preparer", vers_etudes, ["etudier", "repondre"])
    g.add_edge("etudier", "repondre")
    g.add_edge("repondre", END)
    return g.compile()


def etape(noeud, sortie, total, faits):
    """Ce que fait le systeme apres ce noeud, en clair ; None = rien a dire."""
    if noeud == "collecter":
        return "calcul des matchs du jour…"
    if noeud == "calculer" and sortie["matchs"]:
        return f"{len(sortie['matchs'])} match(s) aujourd'hui, je vérifie les leçons et je prépare les dossiers…"
    if noeud == "preparer" and total:
        return f"les IA étudient {total} match(s). Cela peut prendre plusieurs minutes…"
    if noeud == "etudier" and faits < total:
        return f"{faits} match(s) étudié(s) sur {total}…"
    return None


def analyser(championnat, maintenant=None, suivi=None):
    """La reponse complete pour les matchs du jour ; `suivi(texte)` recoit l'avancement."""
    demande = {"championnat": championnat, "erreurs": [], "maintenant": maintenant or datetime.now().astimezone()}
    total = faits = 0
    for mise_a_jour in construire().stream(demande, stream_mode="updates"):
        for noeud, sortie in mise_a_jour.items():
            if noeud == "repondre":
                return sortie["reponse"]
            total = len(sortie["dossiers"]) if noeud == "preparer" else total
            faits += noeud == "etudier"
            if suivi and (texte := etape(noeud, sortie, total, faits)):
                suivi(texte)
