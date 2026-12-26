"""Le bouton « Mettre a jour » : resultats, lecons et fiches d'un championnat, avant toute analyse."""
from . import autopsie, fiches, lecons, reglages
from .calcul import signes
from .collecte import collecte
from .presentation import a_savoir


def produire(championnat, suivi=None):
    """Fait seulement ce qui manque : relancer apres un arret reprend ou il en etait."""
    dire = suivi or (lambda texte: None)
    dire("je télécharge les nouveaux résultats…")
    n = collecte.run(championnat)
    erreurs = [f"{n} match(s) non téléchargé(s), repris la prochaine fois"] if n else []
    rates = [r for r in lecons.resultats(championnat) if r["total"] > signes.LIMITE]
    avant = len(autopsie.a_faire(rates))
    erreurs += autopsie.rattraper(championnat, dire)
    restent = len(autopsie.a_faire(rates))
    total = lecons.ecrire_fichier()
    f = fiches.preparer(championnat, dire)
    out = [f"🔄 {reglages.CHAMPIONNATS[championnat]} : mise à jour terminée", "",
           f"📋 Fiches : {f['a_jour']}/{f['total']} à jour ({f['faites']} faite(s) maintenant)",
           f"📓 Leçons : {avant - restent} OUI raté(s) étudié(s) maintenant, {total} leçon(s) dans le fichier, tous championnats"]
    if f["a_jour"] < f["total"] or restent:
        out += ["", "⏸ Ce n'est pas fini : touche encore 🔄 plus tard, je reprendrai où je me suis arrêté."]
    return "\n".join(out + a_savoir(erreurs + f["erreurs"]))
