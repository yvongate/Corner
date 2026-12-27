"""Les roles : consignes, format de reponse et verification."""
import re
from pathlib import Path

from .. import reglages
from . import dossier
from .ia import IA, ErreurIA

# Lues une fois au demarrage : modifier un fichier ne derange pas un bot deja lance.
CONSIGNES = {f.stem: f.read_text(encoding="utf-8") for f in (Path(__file__).parent / "consignes").glob("*.md")}
ETAPES = {
    "analyste": ["identite", "adaptation", "causes", "absents", "scenario", "tableaux", "affiche", "offensives",
                 "domicile", "enjeu", "lecons", "defavorables", "contre", "decision"],
    "contradicteur": ["affiche", "danger", "preuves", "repetition", "absents", "lecons", "defavorables", "limites", "decision"],
    "juge": ["desaccord", "verification", "lecons", "defavorables", "poids", "decision"],
}


def simple(texte):
    """Minuscules sans accents courants ni espaces doubles, pour comparer ce qu'une IA a ecrit."""
    return " ".join(texte.lower().translate(str.maketrans("éèêàâîïôûùç", "eeeaaiiouuc")).split())


def lignes(texte, attendues):
    """{nom: contenu} d'une reponse « nom: contenu », ou ValueError s'il manque une ligne ou s'il y en a une de trop."""
    vues = {}
    for ligne in filter(None, (x.strip() for x in texte.splitlines())):
        nom, sep, contenu = (x.strip() for x in ligne.partition(":"))
        nom = nom.lower()
        if not sep or nom not in attendues or nom in vues or not contenu:
            raise ValueError(f"ligne invalide : {ligne[:80]}")
        vues[nom] = contenu
    if manquantes := [e for e in attendues if e not in vues]:
        raise ValueError(f"etapes manquantes : {', '.join(manquantes)}")
    return vues


def lire(role, texte):
    """La reponse complete d'un role, ou ValueError."""
    vues = lignes(texte, ETAPES[role])
    mot, valeur, raison = ([x.strip() for x in vues.pop("decision").split("|", 2)] + ["", ""])[:3]
    try:
        proba = float(valeur.rstrip(" %").replace(",", ".")) / 100
    except ValueError:
        proba = 0
    if mot not in ("GARDER", "PASSER") or not raison or not 0.01 <= proba <= 0.99:
        raise ValueError("decision attendue : GARDER ou PASSER | probabilite en % | raison")
    return {"decision": mot, "proba": round(proba, 4), "raison": raison, "etapes": vues}


def controler(avis, texte):
    """L'avis, ou ValueError s'il ne parle pas de chaque absent et de chaque chiffre defavorable du dossier lu."""
    noms, codes = dossier.a_traiter(texte)
    oublis, etapes = [], {k: simple(v) for k, v in avis["etapes"].items()}
    if "absents" in etapes:                  # le mot le plus long du nom suffit : « Lopez » pour « Lopez A. »
        oublis += [n for n in noms if max(simple(n).split(), key=len) not in etapes["absents"]]
    if "defavorables" in etapes:
        oublis += [c for c in codes if not re.search(rf"\b{c.lower()}\b", etapes["defavorables"])]
    if oublis:
        raise ValueError(f"lignes absents ou defavorables incompletes, il manque : {', '.join(oublis)}")
    return avis


def ecrire(avis):
    """Un avis en texte, pour le juge."""
    return "\n".join([f"{k}: {v}" for k, v in avis["etapes"].items()]
                     + [f"decision: {avis['decision']} | {100 * avis['proba']:.0f} | {avis['raison']}"])


def consulter(role, texte, verifier=None, essais=3):
    """Fait repondre l'IA du role ; une reponse incomplete lui est renvoyee.

    `verifier` transforme le texte en resultat, ou leve ValueError."""
    verifier = verifier or (lambda reponse: controler(lire(role, reponse), texte))
    noms = [role] if role == "specialiste" else ["scenarios", "dossier"] if role in reglages.SCENARIOS else [role, "dossier", "calcul"]
    ia = IA(reglages.ia(role), reglages.reflexion(role))
    messages = [{"role": "system", "content": "\n".join(CONSIGNES[nom] for nom in noms)}, {"role": "user", "content": texte}]
    for _ in range(essais):
        reponse = ia.demander(messages)
        try:
            return {"role": role, "ia": ia.nom, **verifier(reponse)}
        except ValueError as e:
            erreur = e
            messages += [{"role": "assistant", "content": reponse or "(vide)"},
                         {"role": "user", "content": f"Reponse refusee ({erreur}). Renvoie toute la reponse "
                                                     "corrigee, au format demande."}]
    raise ErreurIA(f"{ia.nom} : {essais} reponses invalides de suite ({erreur})")
