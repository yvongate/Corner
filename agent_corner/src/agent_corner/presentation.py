"""La reponse envoyee a l'utilisateur, en texte simple."""
from datetime import datetime

from . import reglages
from .decisions import finale

TITRES = (("OUI", "✅ OUI"), ("JE PASSE", "⛔ JE PASSE"), ("NON RAISONNE", "⏳ NON RAISONNÉ (ce n'est pas un OUI)"))


def message(championnat, rows, erreurs, fuseau):
    out = [f"{reglages.CHAMPIONNATS[championnat]} : 5 corners ou moins en 1re mi-temps"]
    if not rows:
        out += ["", "Aucun match à venir aujourd'hui."]
    for cle, titre in TITRES:
        groupe = [r for r in rows if finale(r) == cle]
        if groupe:
            out += ["", titre]
        for r in groupe:
            heure = datetime.fromisoformat(r["start_time"].replace("Z", "+00:00")).astimezone(fuseau).strftime("%H:%M")
            out.append(f"{heure}  {r['home']} - {r['away']} (calcul {100 * r['proba']:.0f} %)")
            if cle != "NON RAISONNE":
                out.append(f"   {r['raison_retrait'] or r['avis_raison'] or 'calcul : ' + r['motif']}")
    if erreurs:
        out += ["", "⚠️ À savoir"] + [f"- {e}" for e in erreurs]
    return "\n".join(out)
