"""Les roles : consignes, format de reponse et verification."""
from pathlib import Path

from .. import reglages
from . import recherche
from .ia import IA, ErreurIA

# Lues une fois au demarrage : modifier un fichier ne derange pas un bot deja lance.
CONSIGNES = {f.stem: f.read_text(encoding="utf-8") for f in (Path(__file__).parent / "consignes").glob("*.md")}
ETAPES = {
    "analyste": ["identite", "adaptation", "causes", "equipe", "scenario", "tableaux", "affiche", "offensives",
                 "domicile", "enjeu", "lecons", "contre", "decision"],
    "contradicteur": ["affiche", "danger", "preuves", "repetition", "lecons", "limites", "decision"],
    "juge": ["desaccord", "verification", "lecons", "poids", "decision"],
    "arbitre": ["accords", "desaccords", "danger", "lecons", "solidite", "decision"],
    **{r: ["lecture", "scenario", "lecons", "contre", "decision"] for r in reglages.EXPERTS},
}
TOURS = 2                # tours de questions d'un expert
FAITS = range(3, 7)      # nombre de faits demandes
FAITS_SURS = 2           # en dessous, l'avis est refait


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


def ouvrir(role, texte, *annexes):
    """L'IA du role et ses deux premiers messages : consignes, puis texte."""
    consignes = "\n".join(CONSIGNES[nom] for nom in (role, *annexes))
    return (IA(reglages.ia(role), reglages.reflexion(role)),
            [{"role": "system", "content": consignes}, {"role": "user", "content": texte}])


def lire_expert(role, texte, enquete, reponses):
    """L'avis d'un expert, sans les faits dont le chiffre n'est pas dans la source citee ; ou ValueError."""
    lignes = [x.strip() for x in texte.splitlines()]
    faits = [x.split(":", 1)[1] for x in lignes if x.lower().startswith("fait:")]
    a = lire(role, "\n".join(x for x in lignes if not x.lower().startswith("fait:")))
    if len(faits) not in FAITS:
        raise ValueError(f"{len(faits)} ligne(s) fait au lieu de 3 a 6")
    surs, faux = [], []
    for f in faits:
        source, valeur, sens = ([x.strip() for x in f.split("|", 2)] + ["", ""])[:3]
        (surs if sens and enquete.exact(source, valeur, reponses) else faux).append(f"{source} | {valeur} | {sens}")
    if len(surs) < FAITS_SURS:
        raise ValueError("chiffres absents de leur source : " + " ; ".join(x[:80] for x in faux))
    etapes = {"lecture": a["etapes"].pop("lecture"), **{f"fait {n}": x for n, x in enumerate(surs, 1)}, **a["etapes"]}
    if faux:
        etapes["faits retires"] = str(len(faux))
    return {**a, "etapes": etapes}


def enqueter(role, texte, enquete, essais=3):
    """Un expert : il questionne la base (deux tours au plus), puis donne un avis dont les faits sont controles."""
    ia, messages = ouvrir(role, texte + "\n\nCommence par tes questions au documentaliste.", "recherche", "dossier")
    reponses, questions, tours, refus = {}, [], TOURS, 0
    while True:
        reponse = ia.demander(messages)
        posees = recherche.demandes(reponse)[:recherche.PAR_TOUR]
        if posees and tours:
            tours -= 1
            suite = []
            for q in posees:
                reponses[f"R{len(reponses) + 1}"] = r = enquete.repondre(q)
                suite.append(f"## R{len(reponses)} : {q}\n{r}")
            questions += posees
            suite.append("Si une réponse ouvre une question importante, pose tes dernières questions. "
                         "Sinon, donne ta réponse finale." if tours else "Donne maintenant ta réponse finale.")
            suite = "\n\n".join(suite)
        else:
            try:
                if not reponses:
                    raise ValueError("pose d'abord tes questions, une par ligne : CHERCHER: ...")
                if posees:
                    raise ValueError("plus de question possible, donne ta reponse finale")
                a = lire_expert(role, reponse, enquete, reponses)
                return {"role": role, "ia": ia.nom, **a, "etapes": {**a["etapes"], "questions": " ; ".join(questions)}}
            except ValueError as e:
                refus += 1
                if refus == essais:
                    raise ErreurIA(f"{ia.nom} : {essais} reponses invalides de suite ({e})") from None
                suite = f"Reponse refusee ({e}). Renvoie toute la reponse corrigee, au format demande."
        messages += [{"role": "assistant", "content": reponse or "(vide)"}, {"role": "user", "content": suite}]


def consulter(role, texte, verifier=None, essais=3):
    """Fait repondre l'IA du role ; une reponse incomplete lui est renvoyee.

    `verifier` transforme le texte en resultat, ou leve ValueError."""
    verifier = verifier or (lambda reponse: lire(role, reponse))
    ia, messages = ouvrir(role, texte, *(() if role == "specialiste" else ("dossier",)))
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
