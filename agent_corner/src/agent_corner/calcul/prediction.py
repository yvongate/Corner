"""OUI du calcul ou JE PASSE, pour les matchs du jour d'un championnat.

Regles fixees a l'avance :
  * OUI si la probabilite atteint le seuil du championnat ;
  * le seuil retient environ un match sur trois. Il est calcule une seule fois
    par saison, sur les probabilites passees, sans regarder les resultats ;
  * JE PASSE d'office si une equipe a joue moins de 10 matchs cette saison ;
  * pas de reponse du tout avant 50 matchs joues dans la saison : le seuil serait mal regle ;
  * une prediction est enregistree avant le coup d'envoi, jamais recalculee.
"""
from datetime import datetime, timezone

import numpy as np

from .. import base, reglages
from ..collecte import source
from . import modele
from .analyse import League

KEEP = 1 / 3
MIN_MATCHES = 10
MIN_SEASON = 50


class SaisonJeune(RuntimeError):
    """Le championnat vient de commencer : trop peu de matchs pour repondre. Ce n'est pas une panne."""


def iso(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today(fixtures, now):
    """Matchs du jour pas encore commences ; `now` porte le fuseau de l'utilisateur."""
    local = lambda f: datetime.fromisoformat(f["start_time"].replace("Z", "+00:00")).astimezone(now.tzinfo)
    return [f for f in fixtures if local(f) > now and local(f).date() == now.date()]


def threshold(con, lg, season):
    row = con.execute("SELECT seuil FROM seuils WHERE league=? AND season=?", (lg.name, season)).fetchone()
    if row:
        return row["seuil"]
    past = modele.walk(modele.dataset(lg), modele.VARIANTS[modele.CHOSEN], modele.ALPHA)
    probs = [r[1] for r in past.values() if r[4] == season]
    if len(probs) < MIN_SEASON:
        return None
    value = round(float(np.quantile(probs, 1 - KEEP)), 3)
    con.execute("INSERT INTO seuils VALUES (?,?,?,?)", (lg.name, season, value, iso(datetime.now(timezone.utc))))
    con.commit()
    return value


def decide(p, played, limit):
    if played < MIN_MATCHES:
        return "JE PASSE", f"moins de {MIN_MATCHES} matchs joues par une equipe"
    if p["proba"] >= limit:
        return "OUI", "au-dessus du seuil"
    return "JE PASSE", "risque" if p["proba"] <= p["reference"] - 0.05 else "pas assez sur"


def predict_today(league, now=None):
    """Calcule et enregistre les matchs du jour ; rend leurs predictions, dans l'ordre des horaires."""
    now = now or datetime.now().astimezone()
    games = today(source.fixtures(league), now)
    if not games:
        return []
    con = base.connect()
    try:
        lg, limit = None, None
        for f in games:
            if con.execute("SELECT 1 FROM predictions WHERE match_id=?", (f["id"],)).fetchone():
                continue
            if lg is None:
                lg = League(league)
                if not lg.matches:
                    raise RuntimeError(f"{league} : aucun match en base, lance d'abord la collecte")
                season = f["season"]
                limit = threshold(con, lg, season)
            if limit is None:
                joues = len(lg.before(f["start_time"], season=season))
                raise SaisonJeune(
                    f"{reglages.CHAMPIONNATS[league]} : saison trop jeune, {joues} match(s) joué(s). Je réponds à partir "
                    f"de {MIN_SEASON} environ, et je peux dire OUI quand les deux équipes en ont joué {MIN_MATCHES} chacune.")
            home, away, when = f["home"], f["away"], f["start_time"]
            p = modele.predict(lg, {"id": f["id"], "start_time": when, "season": season, "home_id": home["id"],
                                    "home": home["name"], "away_id": away["id"], "away": away["name"]})
            if p is None:
                raise RuntimeError(f"{home['name']} - {away['name']} : pas assez de matchs pour calculer")
            played = min(len(lg.before(when, t["id"], season)) for t in (home, away))
            decision, why = decide(p, played, limit)
            con.execute("""INSERT INTO predictions (match_id, league, start_time, home, away, proba, reference,
                           attendu, seuil, decision, motif, enregistre_le, alertes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (f["id"], league, when, home["name"], away["name"], p["proba"], p["reference"], p["attendu"],
                         limit, decision, why, iso(datetime.now(timezone.utc)),
                         ", ".join(lg.alerts(home["id"], away["id"], when, season))))
            con.commit()
        marks = ",".join("?" * len(games))
        return [dict(r) for r in con.execute(f"SELECT * FROM predictions WHERE match_id IN ({marks}) "
                                             "ORDER BY start_time, match_id", [f["id"] for f in games])]
    finally:
        con.close()
