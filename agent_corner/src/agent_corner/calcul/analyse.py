"""Etude d'un match a la fois, a partir de la base. Aucun reseau, aucun LLM.

Deux familles d'informations, jamais melangees :
  * avant le match : corners attendus, classement, repos, equipe habituelle ;
  * pendant la 1re mi-temps : pression, defense, scenario. Elles expliquent un
    match joue et servent a decrire le style, pas a prevoir ce match-la.
"""
from collections import Counter, defaultdict
from datetime import datetime

import numpy as np

from .. import base
from ..collecte.source import FIRST

SIDES = ("home", "away")
PRIOR = 8           # matchs "moyens" ajoutes a chaque equipe : freine les petits echantillons
OLD_SEASON = 0.35   # poids d'un match de la saison precedente
BIG_GAP = 2         # ecart attendu/observe a partir duquel on cherche une cause
STRONG = 0.75       # ecart-type moyen a partir duquel un bloc est juge inhabituel

PRESSURE = ["Centres hors corners", "Total shots", "Touches in opposition box",
            "Passes in final third (tentes)"]
DEFENCE = ["Blocked shots", "Degagements adverses", "Arrets adverses"]


def _date(m):
    return datetime.fromisoformat(m["start_time"].replace("Z", "+00:00"))


class League:
    def __init__(self, league):
        con = base.connect()
        self.name = league
        self.matches = [m for m in base.load(con, league) if m["ck1_home"] is not None]
        self.by_id = {m["id"]: m for m in self.matches}
        self.events, self.comments, self.players, self.absents = (defaultdict(list) for _ in range(4))
        for r in con.execute("SELECT * FROM events ORDER BY match_id, n"):
            self.events[r["match_id"]].append(r)
        for r in con.execute("SELECT * FROM comments ORDER BY match_id, n"):
            self.comments[r["match_id"]].append(r)
        for r in con.execute("SELECT * FROM lineup_players WHERE minute_in=0"):
            self.players[r["match_id"], r["side"]].append(r)
        for r in con.execute("SELECT * FROM absents"):
            self.absents[r["match_id"], r["side"]].append(r)
        self.lineups = {(r["match_id"], r["side"]): r for r in con.execute("SELECT * FROM lineups")}
        con.close()
        rows = [self._raw(m, i) for m in self.matches for i in (0, 1)]
        self.scale = {k: (np.mean(v), np.std(v)) for k in PRESSURE + DEFENCE
                      if (v := [r[k] for r in rows if r[k] is not None])}

    # ---- avant le match ------------------------------------------------------

    def before(self, when, team=None, season=None):
        return [m for m in self.matches if m["start_time"] < when
                and (team is None or team in (m["home_id"], m["away_id"]))
                and (season is None or m["season"] == season)]

    def table(self, when, season):
        """{equipe: rang} d'apres les seuls matchs joues avant `when`."""
        t = defaultdict(lambda: [0, 0, 0])
        for m in self.before(when, season=season):
            h, a = m["home_goals"], m["away_goals"]
            for team, f, g in ((m["home_id"], h, a), (m["away_id"], a, h)):
                t[team][0] += 3 if f > g else int(f == g)
                t[team][1] += f - g
                t[team][2] += f
        order = sorted(t, key=lambda k: t[k], reverse=True)
        return {team: n for n, team in enumerate(order, 1)}

    def attack(self, when, season):
        """{equipe: (rang, buts marques par match, matchs joues)} avant `when`."""
        goals = defaultdict(list)
        for m in self.before(when, season=season):
            goals[m["home_id"]].append(m["home_goals"])
            goals[m["away_id"]].append(m["away_goals"])
        order = sorted(goals, key=lambda t: -np.mean(goals[t]))
        return {t: (n, float(np.mean(goals[t])), len(goals[t])) for n, t in enumerate(order, 1)}

    def tables(self, when, season, last=8):
        """Tableaux points / attaque / defense avant `when`, saison, `last` derniers
        matchs et selon le lieu : {tableau: {equipe: (rang, par match, total, matchs)}}.
        Rang 1 = le plus de points, le plus de buts marques, le moins encaisses."""
        rows = defaultdict(list)       # equipe : [(a domicile, points, marques, encaisses)]
        for m in self.before(when, season=season):
            h, a = m["home_goals"], m["away_goals"]
            for team, home, f, g in ((m["home_id"], True, h, a), (m["away_id"], False, a, h)):
                rows[team].append((home, 3 if f > g else int(f == g), f, g))
        cuts = {"saison": lambda r: r, f"{last} derniers": lambda r: r[-last:],
                "domicile": lambda r: [x for x in r if x[0]], "exterieur": lambda r: [x for x in r if not x[0]]}
        out = {}
        for where, cut in cuts.items():
            for col, what in ((1, "points"), (2, "attaque"), (3, "defense")):
                v = {t: [x[col] for x in cut(r)] for t, r in rows.items() if cut(r)}
                order = sorted(v, key=lambda t: np.mean(v[t]) * (1 if what == "defense" else -1))
                out[what, where] = {t: (n, float(np.mean(v[t])), sum(v[t]), len(v[t]))
                                    for n, t in enumerate(order, 1)}
        return out

    def stakes(self, when, season):
        """{equipe: (points, retard sur le 1er, sur le 4e, avance sur le 3e en partant de la fin)}"""
        points = defaultdict(int)
        for m in self.before(when, season=season):
            h, a = m["home_goals"], m["away_goals"]
            points[m["home_id"]] += 3 if h > a else int(h == a)
            points[m["away_id"]] += 3 if a > h else int(h == a)
        order = sorted(points.values(), reverse=True)
        if len(order) < 8:
            return {}
        return {t: (p, order[0] - p, order[3] - p, p - order[-3]) for t, p in points.items()}

    def alerts(self, home_id, away_id, when, season):
        """Signaux affiches et comptes a part, sans effet sur la decision.
        Definitions fixees le 25/12/2026 : 5 matchs joues au moins ; offensive =
        moitie haute du championnat en buts marques par match."""
        attack, ranks = self.attack(when, season), self.table(when, season)
        pair = (home_id, away_id)
        if any(t not in attack or attack[t][2] < 5 for t in pair):
            return []
        out = []
        if all(attack[t][0] <= len(attack) / 2 for t in pair):
            out.append("deux offensives")
        if any(ranks[t] <= 4 for t in pair):
            out.append("top 4")
        return out

    def expected(self, home_id, away_id, when, season):
        """Corners de 1re mi-temps attendus (domicile, exterieur), ou None s'il
        n'y a pas encore assez de matchs dans le championnat."""
        past = self.before(when)
        if len(past) < 50:
            return None
        w = np.array([1.0 if m["season"] == season else OLD_SEASON for m in past])
        mu = [float(np.average([m[k] for m in past], weights=w)) for k in ("ck1_home", "ck1_away")]
        got = defaultdict(lambda: [PRIOR, PRIOR])     # corners obtenus : [observes, normaux]
        given = defaultdict(lambda: [PRIOR, PRIOR])   # corners concedes
        for m, x in zip(past, w):
            for team, opp, ck, avg in ((m["home_id"], m["away_id"], m["ck1_home"], mu[0]),
                                       (m["away_id"], m["home_id"], m["ck1_away"], mu[1])):
                for d, k in ((got, team), (given, opp)):
                    d[k][0] += x * ck / avg
                    d[k][1] += x
        rate = lambda d, k: d[k][0] / d[k][1]
        return (mu[0] * rate(got, home_id) * rate(given, away_id),
                mu[1] * rate(got, away_id) * rate(given, home_id))

    def usual(self, team, when, season, last=8):
        """Onze le plus frequent, systeme et entraineur sur les derniers matchs."""
        starts, names, systems, coach = Counter(), {}, Counter(), None
        past = self.before(when, team, season)[-last:]
        for m in past:
            side = SIDES[m["away_id"] == team]
            for p in self.players[m["id"], side]:
                starts[p["player_id"]] += 1
                names[p["player_id"]] = p["player"]
            line = self.lineups.get((m["id"], side))
            if line:
                systems[line["formation"]] += 1
                coach = line["coach"] or coach
        eleven = [p for p, n in starts.most_common(11) if n >= len(past) / 2]
        return {"n": len(past), "eleven": {p: names[p] for p in eleven},
                "system": systems.most_common(1)[0][0] if systems else None, "coach": coach}

    def rest(self, team, when_match):
        past = self.before(when_match["start_time"], team)
        return (_date(when_match) - _date(past[-1])).days if past else None

    # ---- pendant la 1re mi-temps ---------------------------------------------

    def _raw(self, m, i):
        s = m["stats"].get(FIRST, {})
        get = lambda k, side: s[k][side] if k in s else None
        crosses, corners = get("Crosses (tentes)", i), get("Corner kicks", i)
        out = {k: get(k, i) for k in PRESSURE + DEFENCE}
        # Un corner est souvent compte comme un centre : on le retire.
        out["Centres hors corners"] = None if crosses is None else max(crosses - corners, 0)
        out["Degagements adverses"] = get("Clearances", 1 - i)
        out["Arrets adverses"] = get("Goalkeeper saves", 1 - i)
        return out

    def block(self, m, i, keys):
        """Ecart moyen a la normale du championnat, en ecarts-types."""
        raw = self._raw(m, i)
        z = [(raw[k] - self.scale[k][0]) / self.scale[k][1] for k in keys if raw[k] is not None]
        return float(np.mean(z)) if z else 0.0

    def corners(self, m):
        """[(minute, 0|1|None)] d'apres les commentaires ; None = equipe non identifiee."""
        out = []
        for c in self.comments[m["id"]]:
            if c["icon"] != "corner":
                continue
            # Si les deux equipes sont citees, celle qui attaque l'est en premier.
            # Les commentaires ecrivent parfois « Manchester United » pour « Manchester Utd ».
            at = [(pos, i) for i, name in enumerate((m["home"], m["away"]))
                  for form in {name, name.replace(" Utd", " United")} if (pos := (c["text"] or "").find(form)) >= 0]
            out.append((c["minute"], min(at)[1] if at else None))
        return out

    def corners_ok(self, m):
        """Vrai si les commentaires redonnent exactement le total officiel."""
        c = Counter(side for _, side in self.corners(m))
        return (c[0], c[1], c[None]) == (m["ck1_home"], m["ck1_away"], 0)

    def goals(self, m):
        return [(e["minute"], e["home_score"], e["away_score"]) for e in self.events[m["id"]]
                if e["home_score"] is not None]

    def state(self, m, i, minute):
        """+1 mene, 0 egalite, -1 mene au score, pour l'equipe i avant `minute`."""
        h = a = 0
        for t, gh, ga in self.goals(m):
            if t < minute:
                h, a = gh, ga
        return int(np.sign(h - a)) * (1 if i == 0 else -1)

    def study(self, m):
        """Etude complete d'un match joue."""
        when, season = m["start_time"], m["season"]
        exp, ranks = self.expected(m["home_id"], m["away_id"], when, season), self.table(when, season)
        obs = (m["ck1_home"], m["ck1_away"])
        timeline, ok = self.corners(m), self.corners_ok(m)
        reds = [e for e in self.events[m["id"]] if e["type"] == "Red Card"]
        goals = self.goals(m)
        teams = []
        for i, side in enumerate(SIDES):
            team = m[f"{side}_id"]
            usual = self.usual(team, when, season)
            starters = {p["player_id"] for p in self.players[m["id"], side]}
            line = self.lineups.get((m["id"], side))
            mins = [t for t, s in timeline if s == i]
            teams.append({
                "id": team, "name": m[side], "rank": ranks.get(team), "rest": self.rest(team, m),
                "expected": exp and round(exp[i], 1), "observed": obs[i],
                "pressure": round(self.block(m, i, PRESSURE), 2),
                "defence": round(self.block(m, i, DEFENCE), 2),
                "raw": self._raw(m, i),
                "corner_minutes": mins if ok else None,
                "corner_states": dict(Counter(self.state(m, i, t) for t in mins)) if ok else None,
                "in_series": sum(b - a <= 2 for a, b in zip(mins, mins[1:])) if ok else None,
                "formation": line and line["formation"], "coach": line and line["coach"],
                "new_system": bool(line and usual["system"] and line["formation"] != usual["system"]),
                "missing_usual": [n for p, n in usual["eleven"].items() if p not in starters]
                if usual["n"] >= 4 else None,
            })
        out = {"id": m["id"], "date": when[:10], "season": season, "home": m["home"], "away": m["away"],
               "observed": sum(obs), "expected": exp and round(sum(exp), 1), "teams": teams,
               "goals": goals, "red_cards": [(e["minute"], e["side"]) for e in reds]}
        out["verdict"] = self._verdict(out)
        return out

    def _verdict(self, st):
        """Ce qui est COMPATIBLE avec l'ecart ; ce n'est pas une preuve de cause."""
        if st["expected"] is None:
            return "pas assez de matchs avant celui-ci"
        gap = st["observed"] - st["expected"]
        if abs(gap) < BIG_GAP:
            return "conforme a l'attendu"
        sign, why = (1 if gap > 0 else -1), []
        # Seulement l'equipe dont le compte s'ecarte dans le meme sens que le total.
        movers = [t for t in st["teams"] if sign * (t["observed"] - t["expected"]) >= 1]
        for t in movers:
            if sign * t["pressure"] >= STRONG:
                why.append(f"pression {'forte' if sign > 0 else 'faible'} de {t['name']}")
            if sign * t["defence"] >= STRONG:
                why.append(f"{'beaucoup' if sign > 0 else 'peu'} de tirs repousses face a {t['name']}")
            if sign > 0 and (t["in_series"] or 0) >= 2:
                why.append(f"corners en serie pour {t['name']}")
        # Score, systeme, absents et repos n'expliquent pas l'ecart en moyenne
        # (teste sur 980 equipes-matchs) : la fiche les montre sans les accuser.
        text = "; ".join(why) or "aucune cause claire"
        return text + (" (a noter : carton rouge)" if st["red_cards"] else "")
