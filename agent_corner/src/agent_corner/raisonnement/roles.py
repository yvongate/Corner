"""Les roles : consignes, format de reponse et verification."""
from pathlib import Path

from .. import reglages
from .ia import IA, ErreurIA

CONSIGNES = Path(__file__).parent / "consignes"
ETAPES = {
    "analyste": ["identite", "adaptation", "causes", "equipe", "scenario", "tableaux", "affiche", "offensives",
                 "domicile", "enjeu", "contre", "decision"],
    "contradicteur": ["affiche", "danger", "preuves", "repetition", "limites", "decision"],
    "juge": ["desaccord", "verification", "poids", "decision"],
}


def lire(role, texte):
    """La reponse complete d'un role, ou ValueError."""
    etapes, vues = ETAPES[role], {}
    for ligne in filter(None, (x.strip() for x in texte.splitlines())):
        nom, sep, contenu = (x.strip() for x in ligne.partition(":"))
        nom = nom.lower()
        if not sep or nom not in etapes or nom in vues or not contenu:
            raise ValueError(f"ligne invalide : {ligne[:80]}")
        vues[nom] = contenu
    if manquantes := [e for e in etapes if e not in vues]:
        raise ValueError(f"etapes manquantes : {', '.join(manquantes)}")
    mot, valeur, raison = ([x.strip() for x in vues.pop("decision").split("|", 2)] + ["", ""])[:3]
    try:
        proba = float(valeur.rstrip(" %").replace(",", ".")) / 100
    except ValueError:
        proba = 0
    if mot not in ("GARDER", "PASSER") or not raison or not 0.01 <= proba <= 0.99:
        raise ValueError("decision attendue : GARDER ou PASSER | probabilite en % | raison")
    return {"decision": mot, "proba": round(proba, 4), "raison": raison, "etapes": vues}


def ecrire(avis):
    """Un avis en texte, pour le juge."""
    return "\n".join([f"{k}: {v}" for k, v in avis["etapes"].items()]
                     + [f"decision: {avis['decision']} | {100 * avis['proba']:.0f} | {avis['raison']}"])


def consulter(role, texte, verifier=None, essais=3):
    """Fait repondre l'IA du role ; une reponse incomplete lui est renvoyee.

    `verifier` transforme le texte en resultat, ou leve ValueError."""
    verifier = verifier or (lambda reponse: lire(role, reponse))
    ia = IA(reglages.ia(role))
    consignes = "\n".join((CONSIGNES / f"{nom}.md").read_text(encoding="utf-8") 
                          for nom in ([role] if role == "specialiste" else [role, "dossier"]))
    messages = [{"role": "system", "content": consignes}, {"role": "user", "content": texte}]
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
