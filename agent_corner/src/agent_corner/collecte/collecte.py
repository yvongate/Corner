"""Collecte incrementale d'un championnat.

Relancable a volonte : seuls les matchs nouveaux sont telecharges, et un match
collecte moins de 48 h apres son coup d'envoi est reverifie une fois.
"""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .. import base
from . import source

log = logging.getLogger(__name__)


def second_half(m, side):
    return next((p[side] for p in m["periods"] or [] if p["name"] == "2nd Half"), None)


def fetch(match_id):
    try:
        events = source.first_half_events(match_id)
        return match_id, {"stats": source.statistics(match_id), "events": events,
                          "lineups": source.first_half_lineups(match_id, events),
                          "comments": source.first_half_comments(match_id),
                          "absents": source.absents(match_id)}, None
    except Exception as e:  # un match en echec sera retente au prochain passage
        return match_id, None, f"{type(e).__name__}: {e}"
    finally:
        time.sleep(0.5)  # on menage le site


def save(con, mid, data):
    for table in ("events", "lineups", "lineup_players", "comments", "absents"):
        con.execute(f"DELETE FROM {table} WHERE match_id=?", (mid,))
    for n, e in enumerate(data["events"]):
        p = e["player"] or {}
        con.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, n, e["team"], e["minute_number"], e["minute"], e["type"], e["reason"],
                     p.get("id"), p.get("name"), e["home_score"], e["away_score"]))
    for side, l in data["lineups"].items():
        con.execute("INSERT INTO lineups VALUES (?,?,?,?,?)",
                    (mid, side, l["formation"], l["coach"].get("id"), l["coach"].get("name")))
        con.executemany("INSERT OR IGNORE INTO lineup_players VALUES (?,?,?,?,?,?,?)",
                        [(mid, side, *p) for p in l["players"]])
    con.executemany("INSERT INTO comments VALUES (?,?,?,?,?,?,?)",
                    [(mid, n, *c) for n, c in enumerate(data["comments"])])
    con.executemany("INSERT INTO absents VALUES (?,?,?,?,?,?)",
                    [(mid, *a) for a in data["absents"]])
    ck = data["stats"].get(source.FIRST, {}).get("Corner kicks", [None, None])
    con.execute("UPDATE matches SET stats=?, ck1_home=?, ck1_away=?, fetched=3, fetched_at=? WHERE id=?",
                (json.dumps(data["stats"], ensure_ascii=False), ck[0], ck[1],
                 datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), mid))


def run(league, seasons=2):
    """Met le championnat a jour ; rend le nombre de matchs en echec."""
    con = base.connect()
    for link in source.season_links(league, seasons):
        season, matches = source.results(link)
        for m in matches:
            if m["status"] != "finished" or m["home_score"] is None:
                continue
            con.execute(
                """INSERT OR IGNORE INTO matches (id, league, season, round, start_time,
                   home_id, home, away_id, away, home_goals, away_goals,
                   home_goals_2h, away_goals_2h) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (m["id"], league, season, m["round"], m["start_time"],
                 m["home"]["id"], m["home"]["name"], m["away"]["id"], m["away"]["name"],
                 m["home_score"], m["away_score"],
                 second_half(m, "home"), second_half(m, "away")))
        con.commit()
        log.info("%s %s : %d matchs", league, season, len(matches))

    todo = [r["id"] for r in con.execute(
        """SELECT id FROM matches WHERE league=? AND (fetched<3
             OR (julianday(fetched_at) < julianday(start_time)+2
                 AND julianday('now') >= julianday(start_time)+2))""", (league,))]
    log.info("%d matchs a telecharger", len(todo))
    errors = 0
    with ThreadPoolExecutor(2) as pool:
        for n, (mid, data, error) in enumerate(pool.map(fetch, todo), 1):
            if error:
                errors += 1
                log.warning("match %s : %s", mid, error)
            else:
                save(con, mid, data)
            if n % 20 == 0:
                con.commit()
            if n % 100 == 0:
                log.info("%d/%d", n, len(todo))
    con.commit()
    con.close()
    return errors
