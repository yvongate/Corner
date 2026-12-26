"""Niveaux corriges de l'adversaire (1re mi-temps). Servent au dossier, pas au calcul.

1. Niveau corrige : chaque chiffre est compare a ce que CET adversaire laisse
   faire d'habitude, au lieu d'etre moyenne tel quel.
2. Adaptation : ce que l'equipe a fait de plus ou de moins que prevu contre des
   adversaires du meme genre (meme pression exercee et subie).
"""
import numpy as np

from .analyse import OLD_SEASON, PRESSURE, PRIOR
from .modele import STATS

LIKE = 1.0    # distance de style (en ecarts-types) a laquelle un match compte encore beaucoup
DOUBT = 4.0   # matchs "neutres" ajoutes : freine les conclusions sur 2 ou 3 matchs
PRESS = [STATS.index(k) for k in PRESSURE]


class Book:
    """Une ligne par equipe et par match, dans l'ordre du temps."""

    def __init__(self, lg):
        self.lg = lg
        rows = [(m, i) for m in lg.matches for i in (0, 1)]
        self.rows = rows
        self.names = {m[k + "_id"]: m[k] for m in lg.matches for k in ("home", "away")}
        self.index = {t: n for n, t in enumerate(sorted(self.names))}
        side = lambda m, i: m[("home_id", "away_id")[i]]
        self.team = np.array([self.index[side(m, i)] for m, i in rows])
        self.opp = np.array([self.index[side(m, 1 - i)] for m, i in rows])
        self.home = np.array([1 - i for _, i in rows])
        self.time = np.array([m["start_time"] for m, _ in rows])
        self.season = np.array([m["season"] for m, _ in rows])
        self.x = np.array([[{**lg._raw(m, i), "corners": (m["ck1_home"], m["ck1_away"])[i]}[k]
                            for k in STATS] for m, i in rows], float)

    def ratings(self, when, season):
        """Niveaux d'attaque et de defense corriges de l'adversaire, avant `when`."""
        past = np.flatnonzero(self.time < when)
        w = np.where(self.season[past] == season, 1.0, OLD_SEASON)[:, None]
        x, team, opp, home = self.x[past], self.team[past], self.opp[past], self.home[past]
        ok = ~np.isnan(x)
        w, x, n = w * ok, np.nan_to_num(x), len(self.index)
        mean = np.array([(w * x)[home == h].sum(0) / w[home == h].sum(0) for h in (0, 1)])
        base = np.maximum(mean, 1e-9)[home]    # tout premiers matchs : statistique encore a zero
        att, dfc = np.ones((n, x.shape[1])), np.ones((n, x.shape[1]))

        def update(who, other):
            num, den = np.full(att.shape, float(PRIOR)), np.full(att.shape, float(PRIOR))
            np.add.at(num, who, w * x / base)
            np.add.at(den, who, w * other)
            return num / den
        for _ in range(8):
            att = update(team, dfc[opp])
            dfc = update(opp, att[team])
        expected = base * att[team] * dfc[opp]
        # Ecart au niveau prevu : corners, puis pression (moyenne de ses statistiques).
        gap = np.stack([(x[:, 0] - expected[:, 0]) / np.sqrt(expected[:, 0]),
                        np.clip(x[:, PRESS] / expected[:, PRESS] - 1, -1, 2).mean(1)], 1)
        style = np.stack([np.log(att[:, PRESS]).mean(1), np.log(dfc[:, PRESS]).mean(1)], 1)
        style = (style - style.mean(0)) / style.std(0)
        return {"att": att, "def": dfc, "gap": gap, "style": style, "past": past, "w": w[:, 0],
                "expected": expected[:, 0]}

    def adapt(self, r, who, versus, conceded):
        """Ecart habituel de `who` face aux adversaires du genre de `versus`."""
        mine, other = (self.opp, self.team) if conceded else (self.team, self.opp)
        k = np.flatnonzero(mine[r["past"]] == who)
        far = r["style"][other[r["past"]][k]] - r["style"][versus]
        w = r["w"][k] * np.exp(-(far ** 2).sum(1) / (2 * LIKE ** 2))
        return (w[:, None] * r["gap"][k]).sum(0) / (w.sum() + DOUBT)
