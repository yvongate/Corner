"""La reponse envoyee a l'utilisateur, en texte simple."""
import math
from datetime import datetime

from . import reglages
from .decisions import FORT, ecart, finale, fort

TITRES = (("FORT", "⭐ OUI FORT (réussit environ 8 fois sur 10)"), ("OUI", "✅ OUI (réussit environ 3 fois sur 4)"),
          ("JE PASSE", "⛔ JE PASSE"), ("NON RAISONNE", "⏳ NON RAISONNÉ (ce n'est pas un OUI)"))
LEGENDE = ("ℹ️ Les points disent de combien un match dépasse la moyenne de son championnat. "
           f"À partir de +{100 * FORT:.0f}, c'est un OUI FORT.")


REPRISE = "Les matchs non raisonnés seront repris si tu redemandes avant leur coup d'envoi."


def message(championnat, rows, erreurs, fuseau):
    out = [f"{reglages.CHAMPIONNATS[championnat]} : 5 corners ou moins en 1re mi-temps"]
    if not rows:
        out += ["", "Aucun match à venir aujourd'hui."]
    return "\n".join(out + groupes(rows, fuseau) + a_savoir(erreurs))


def meilleurs(rows, details, joues, autres, erreurs, arret, fuseau):
    """Reponse pour tous les championnats. `details` : {match: lignes des scenarios} ;
    `joues` : matchs du jour calcules ; `autres` : les OUI du calcul non retenus ;
    `arret` : pourquoi les IA se sont arretees en route."""
    out = ["🌍 Les meilleurs matchs du jour : 5 corners ou moins en 1re mi-temps"]
    if joues:
        out.append(f"{joues} match(s) à venir calculé(s), {len(rows)} retenu(s)")
    if not rows:
        out += ["", "Aucun OUI du calcul aujourd'hui : rien à étudier." if joues else
                f"Aucun match {'calculé' if erreurs else 'à venir'} aujourd'hui."]
    out += groupes(rows, fuseau, details)
    if autres:
        out += ["", f"{len(autres)} autre(s) OUI du calcul, pas encore étudié(s) par les IA : touche leur championnat pour les voir."]
        out += [ligne(r, fuseau, True) for r in autres]
    if arret:
        out += ["", f"⛔ {arret}", f"J'ai arrêté là. {REPRISE}"]
    return "\n".join(out + a_savoir(erreurs))


def a_savoir(erreurs):
    return ["", "⚠️ À savoir"] + [f"- {e}" for e in dict.fromkeys(erreurs)] if erreurs else []


def points(r):
    """« +9 points ». Arrondi vers le bas : un OUI ordinaire n'affiche jamais la barre des OUI forts."""
    n = math.floor(round(100 * ecart(r), 4))
    return f"{n:+d} point{'s' if abs(n) > 1 else ''}"


def ligne(r, fuseau, championnat=False, ecarts=True):
    """« 15:15  Levante - Valencia (La Liga, calcul 76 %, +7 points) »."""
    heure = datetime.fromisoformat(r["start_time"].replace("Z", "+00:00")).astimezone(fuseau).strftime("%H:%M")
    ligue = f"{reglages.CHAMPIONNATS[r['league']]}, " if championnat else ""
    dessus = f", {points(r)}" if ecarts else ""
    return f"{heure}  {r['home']} - {r['away']} ({ligue}calcul {100 * r['proba']:.0f} %{dessus})"


def groupes(rows, fuseau, details=None):
    """Les matchs ranges par decision, les OUI forts d'abord ; avec `details`, chaque match porte aussi son championnat et
    ses scenarios."""
    out = []
    for cle, titre in TITRES:
        groupe = [r for r in rows if ("FORT" if fort(r) else finale(r)) == cle]
        if groupe:
            out += ["", titre]
        for r in groupe:
            out.append(ligne(r, fuseau, details is not None, cle in ("FORT", "OUI")))
            if cle != "NON RAISONNE":
                out.append(f"   {r['raison_retrait'] or r['avis_raison'] or 'calcul : ' + r['motif']}")
                out += [f"   {x}" for x in (details or {}).get(r["match_id"], ())]
                if r["lecons"]:
                    out.append(f"   📓 Leçons lues : {r['lecons']}")
                if r["article"]:
                    out.append("   📰 Avant-match lu")
            if r["essai"]:
                out.append(f"   🧪 Essai, pour info seulement : {r['essai']} ({100 * r['essai_proba']:.0f} %)")
    return out + (["", LEGENDE] if any(finale(r) == "OUI" for r in rows) else [])
