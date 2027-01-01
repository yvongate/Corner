"""Avis des IA et decision finale, en base. Un avis enregistre n'est jamais refait."""
import json
from contextlib import closing
from datetime import datetime, timezone

from . import base

FORT = 0.07         # un OUI fort depasse d'autant la moyenne de son championnat. Deux saisons rejouees avec le calcul seul :
                    # 210/258 (81 %) contre 413/557 (74 %) pour les autres OUI dans les 8 championnats du bot, et
                    # 400/538 (74 %) contre 681/1001 (68 %) dans 14 championnats absents du bot.


def maintenant():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def finale(p):
    """OUI seulement si le calcul ET le raisonnement sont d'accord."""
    if p["decision"] != "OUI" or p["retire_le"] or p["avis"] == "PASSER":
        return "JE PASSE"
    return "OUI" if p["avis"] == "GARDER" else "NON RAISONNE"


def ecart(p):
    """De combien la probabilite du calcul depasse la moyenne du championnat."""
    return round(p["proba"] - p["reference"], 6)


def fort(p):
    """Vrai pour un OUI parmi les plus solides. Cela se montre, mais ne change aucune decision."""
    return finale(p) == "OUI" and ecart(p) >= FORT


def avis(match_id):
    """{role: avis} deja enregistres pour ce match."""
    with closing(base.connect()) as con:
        return {r["role"]: {**dict(r), "etapes": json.loads(r["etapes"])}
                for r in con.execute("SELECT * FROM avis WHERE match_id=?", (match_id,))}


def enregistrer_avis(match_id, a):
    with closing(base.connect()) as con:
        con.execute("INSERT OR IGNORE INTO avis (match_id, role, ia, decision, proba, raison, etapes, le) "
                    "VALUES (?,?,?,?,?,?,?,?)", (match_id, a["role"], a["ia"], a["decision"], a["proba"], a["raison"],
                                                 json.dumps(a["etapes"], ensure_ascii=False), maintenant()))
        con.commit()


def trancher(match_id, a, lecons=None):
    """La decision du raisonnement, une seule fois et avant le coup d'envoi ; `lecons` : nombre de lecons lues."""
    with closing(base.connect()) as con:
        n = con.execute("UPDATE predictions SET avis=?, avis_raison=?, avis_le=?, lecons=? WHERE match_id=? AND decision='OUI' "
                        "AND avis IS NULL AND retire_le IS NULL AND start_time>?",
                        (a["decision"], a["raison"], maintenant(), lecons, match_id, maintenant())).rowcount
        con.commit()
    if not n:
        raise RuntimeError("le match a commence avant la fin de l'etude")


def lignes(ids):
    """Predictions de ces matchs, dans l'ordre des horaires, avec la reponse de l'essai et la date de l'article d'avant-match
    s'il y en a."""
    with closing(base.connect()) as con:
        marques = ",".join("?" * len(ids))
        return [dict(r) for r in con.execute(
            "SELECT p.*, e.decision AS essai, e.proba AS essai_proba, a.publie_le AS article FROM predictions p "
            "LEFT JOIN essais e USING (match_id) LEFT JOIN avant_matchs a USING (match_id) "
            f"WHERE match_id IN ({marques}) ORDER BY p.start_time, match_id", ids)]
