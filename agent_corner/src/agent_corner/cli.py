"""Ligne de commande : python -m agent_corner analyser "Serie A" """
import argparse
import logging
import sys
from datetime import datetime

from . import bilan, fiches, graphe, meilleurs, mise_a_jour, reglages
from .calcul import prediction
from .collecte import collecte


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(prog="agent_corner")
    ap.add_argument("action", choices=["analyser", "tous", "calcul", "maj", "fiches", "bilan", "bot"],
                    help="analyser : tout, avec le raisonnement ; tous : les meilleurs matchs de tous les championnats (4 au plus), "
                         "etudies par scenarios ; calcul : sans IA ; maj : resultats, lecons et fiches ; "
                         "fiches : etudie d'avance toutes les equipes ; bilan : resultats ; bot : lance Telegram")
    ap.add_argument("championnat", nargs="?", default="", help=", ".join(reglages.CHAMPIONNATS.values()))
    ap.add_argument("equipes", nargs="*", help="pour « fiches » : seulement ces equipes")
    args = ap.parse_args()
    try:
        if args.action == "bot":
            from . import bot
            bot.lancer()
            return
        if args.action == "bilan":
            print(bilan.produire())
            return
        if args.action == "tous":
            print(meilleurs.analyser(suivi=lambda texte: print("...", texte, flush=True)))
            return
        league = reglages.championnat(args.championnat)
        if args.action == "analyser":
            print(graphe.analyser(league))
            return
        if args.action == "maj":
            print(mise_a_jour.produire(league, lambda texte: print("...", texte, flush=True)))
            return
        if args.action == "fiches":
            collecte.run(league)
            f = fiches.preparer(league, lambda texte: print(texte, flush=True), args.equipes)
            print(f"{reglages.CHAMPIONNATS[league]} : {f['a_jour']}/{f['total']} fiches a jour")
            for e in f["erreurs"]:
                print("-", e)
            return
        errors = collecte.run(league)
        rows = prediction.predict_today(league)
    except (ValueError, RuntimeError) as e:
        raise SystemExit(str(e))
    name = reglages.CHAMPIONNATS[league]
    if errors:
        print(f"Attention : {errors} match(s) non telecharge(s), repris a la prochaine demande.")
    if not rows:
        print(f"{name} : aucun match a venir aujourd'hui.")
    for r in rows:
        hour = datetime.fromisoformat(r["start_time"].replace("Z", "+00:00")).astimezone().strftime("%H:%M")
        word = "OUI du calcul" if r["decision"] == "OUI" else "JE PASSE"
        print(f"{hour}  {r['home']} - {r['away']} : {word}, {100 * r['proba']:.0f} % ({r['motif']})")
