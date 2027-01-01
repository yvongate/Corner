"""Seul point de contact avec le scraper Flashscore (flashscore_scraper/)."""
import functools
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "flashscore_scraper"))

from flashscore import matches as _m, refs as _r, tournaments as _t  # noqa: E402

# Chaque onglet redemande la fiche du match : on ne la telecharge qu'une fois.
_m._core = functools.lru_cache(maxsize=32)(_m._core)

# Le scraper refuse les identifiants tout en minuscules, qui existent pourtant.
# Les notres viennent de Flashscore : inutile de les filtrer.
_m._mid = str

FIRST = "1st Half"


def _ref(path):
    return _r.resolve_tournament(path if path.startswith("http") else f"/football/{path}/")


def season_links(league, seasons):
    """Liens des `seasons` dernieres saisons, saison en cours en premier."""
    archive = _t.get_archive(_ref(league))["seasons"]
    return [f"/football/{league}/"] + [s["link"] for s in archive[1:seasons]]


def results(link):
    """(saison, tous les matchs termines)

    On s'arrete au nombre de matchs annonce, pas au nombre de pages : les pages n'ont pas toutes la meme taille."""
    ref, page, seen = _r.resolve_tournament(link), 1, {}
    while True:
        r = _t.get_results(ref, page=page)
        avant, total = len(seen), r["pagination"].get("total_count")
        seen.update((m["id"], m) for m in r["matches"])
        if len(seen) == avant or (total and len(seen) >= total):
            return r["season"], list(seen.values())
        page += 1


def statistics(match_id):
    """{periode: {stat: [domicile, exterieur]}}

    "33% (3/9)" donne trois entrees : le pourcentage sous le nom d'origine,
    puis "<stat> (reussis)" = 3 et "<stat> (tentes)" = 9."""
    out = {}
    for period in _m.get_statistics(match_id)["periods"]:
        stats = out.setdefault(period["period"], {})
        for group in period["groups"]:
            for s in group["statistics"]:
                stats[s["name"]] = [s["home_value"], s["away_value"]]
                counts = [re.search(r"\((\d+)/(\d+)\)", s[side] or "") for side in ("home", "away")]
                if all(counts):
                    stats[s["name"] + " (reussis)"] = [int(c[1]) for c in counts]
                    stats[s["name"] + " (tentes)"] = [int(c[2]) for c in counts]
    return out


def first_half_events(match_id):
    return [e for p in _m.get_summary(match_id)["periods"] if p["period"] == FIRST
            for e in p["incidents"]]


def first_half_lineups(match_id, events):
    """Titulaires, plus les entrants et sortants d'avant la pause."""
    data = _m.get_lineups(match_id)
    subs = {e["player"]["id"]: e["minute_number"] for e in events
            if (e["type"] or "").startswith("Substitution") and e["player"]}
    out = {}
    for side in ("home", "away"):
        groups = {g["name"]: g["players"] for g in data[side]["groups"]}
        coach = next((p["player"] for name, ps in groups.items()
                      if name and name.startswith("Coach") for p in ps), None) or {}
        players = []
        for i, p in enumerate(groups.get("Starting Lineups", [])):
            pid = p["player"]["id"]
            players.append((pid, p["player"]["name"], i, 0, subs.get(pid)))
            if pid in subs:
                entrant = next((x["player"] for x in p["incidents"]
                                if x["type"] == "substitution_out" and x["player"]), None)
                if entrant:
                    players.append((entrant["id"], entrant["name"], None, subs[pid], None))
        out[side] = {"formation": data[side]["formation"], "coach": coach, "players": players}
    return out


def first_half_comments(match_id):
    """Commentaires dans l'ordre du jeu ; "45+2'" est dans la 1re mi-temps, "46'" non."""
    out = []
    for c in reversed(_m.get_commentary(match_id)["comments"]):
        found = re.match(r"(\d+)", c["minute"] or "")
        if found and int(found[1]) <= 45:
            out.append((int(found[1]), c["minute"], c["clock"], c["icon"], c["text"]))
    return out


def absents(match_id):
    data = _m.get_missing_players(match_id)
    return [(side, (p["player"] or {}).get("id"), (p["player"] or {}).get("name"),
             p["reason"], int(p["is_questionable"]))
            for side in ("home", "away") for p in data[side]]


def fixtures(league):
    """Les prochains matchs, chacun avec sa saison : le 1er jour, la base ne connait encore que la saison d'avant."""
    r = _t.get_fixtures(_ref(league))
    return sorted(({**m, "season": r["season"]} for m in r["matches"]), key=lambda m: m["start_time"])
