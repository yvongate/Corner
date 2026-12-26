"""Probabilite d'avoir au plus 5 corners en 1re mi-temps.

Une ligne = une equipe dans un match. On prevoit ses corners en croisant ce
qu'elle produit et ce que l'adversaire laisse faire, puis on additionne les
deux equipes. Toutes les variables viennent de matchs anterieurs.
"""
from collections import defaultdict

import numpy as np
from scipy.stats import nbinom, poisson
from sklearn.linear_model import PoissonRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .analyse import DEFENCE, OLD_SEASON, PRESSURE, PRIOR

LINE = 5
WARMUP = 100                       # matchs d'apprentissage minimum
STATS = ["corners"] + PRESSURE + DEFENCE
GROUPS = {"corners": ["corners"], "pression": PRESSURE, "defense": DEFENCE}
VARIANTS = {                       # blocs utilises par chaque version du modele
    "corners seuls": ["corners"],
    "+ pression": ["corners", "pression"],
    "+ defense": ["corners", "pression", "defense"],
    "+ classement": ["corners", "pression", "defense", "classement"],
}


def dataset(lg, upcoming=None):
    """Variables d'avant-match, calculees dans l'ordre du temps. Avec `upcoming`,
    s'arrete a ce match : ses deux lignes sont les dernieres (y inconnu, mis a 0).

    Pour chaque statistique : rapport a la moyenne du championnat, chez
    l'equipe (produit) et chez l'adversaire (laisse faire)."""
    made, allowed = (defaultdict(lambda: np.zeros((2, len(STATS)))) for _ in range(2))
    total, rows, season = np.zeros((2, len(STATS))), [], None
    pending = []   # matchs du meme horaire : ajoutes ensemble, apres coup

    def flush():
        for m in pending:
            for i in (0, 1):
                raw = {**lg._raw(m, i), "corners": (m["ck1_home"], m["ck1_away"])[i]}
                x = np.array([np.nan if raw[k] is None else raw[k] for k in STATS], float)
                add = np.array([np.nan_to_num(x), ~np.isnan(x)])
                made[(m["home_id"], m["away_id"])[i]] += add
                allowed[(m["away_id"], m["home_id"])[i]] += add
                total[:] += add
        pending.clear()

    matches = lg.matches if upcoming is None else [
        *lg.before(upcoming["start_time"]), {**upcoming, "ck1_home": 0, "ck1_away": 0}]
    for m in matches:
        if pending and pending[0]["start_time"] != m["start_time"]:
            flush()
        if m["season"] != season:
            season = m["season"]
            for d in (made, allowed):
                for k in d:
                    d[k] *= OLD_SEASON
            total *= OLD_SEASON
        if total[1, 0] > 0:
            mean = total[0] / np.maximum(total[1], 1e-9)
            rate = lambda t: (t[0] / np.maximum(mean, 1e-9) + PRIOR) / (t[1] + PRIOR)
            ranks = lg.table(m["start_time"], season)
            for i, (t, o) in enumerate(((m["home_id"], m["away_id"]), (m["away_id"], m["home_id"]))):
                gap = (ranks[o] - ranks[t]) / 20 if t in ranks and o in ranks else 0.0
                rows.append({"match": m["id"], "time": m["start_time"], "season": season, "side": i,
                             "y": (m["ck1_home"], m["ck1_away"])[i], "gap": gap,
                             "own": np.log(rate(made[t])), "opp": np.log(rate(allowed[o])),
                             "mean": mean[0]})
        pending.append(m)
    return rows


def matrix(rows, blocks):
    cols = [[1.0 - r["side"] for r in rows]]
    for b in blocks:
        if b == "classement":
            cols.append([r["gap"] for r in rows])
            continue
        idx = [STATS.index(k) for k in GROUPS[b]]
        # Moyenne du bloc : peu de variables, donc peu de surapprentissage.
        cols += [[r[w][idx].mean() for r in rows] for w in ("own", "opp")]
    return np.array(cols).T


def p_under(mean, ratio, line=LINE):
    """P(total <= line) ; `ratio` = variance / moyenne (1 = Poisson)."""
    if ratio <= 1.01:
        return poisson.cdf(line, mean)
    return nbinom.cdf(line, mean / (ratio - 1), 1 / ratio)


def fit_predict(train, test, blocks, alpha):
    """Totaux attendus et P(<= 5) des matchs de `test` (lignes par paires)."""
    model = make_pipeline(StandardScaler(), PoissonRegressor(alpha=alpha, max_iter=500))
    y = np.array([r["y"] for r in train], float)
    model.fit(matrix(train, blocks), y)
    pair = lambda v: np.asarray(v).reshape(-1, 2).sum(1)
    fitted, real = pair(model.predict(matrix(train, blocks))), pair(y)
    ratio = float(np.mean((real - fitted) ** 2 / fitted))
    mean = pair(model.predict(matrix(test, blocks)))
    return mean, p_under(mean, ratio)


def walk(rows, blocks, alpha):
    """{match: (attendu, proba, reference, total observe, saison)}, jour par jour."""
    out, days = {}, sorted({r["time"][:10] for r in rows})
    for day in days:
        train = [r for r in rows if r["time"][:10] < day]
        test = [r for r in rows if r["time"][:10] == day]
        if len(train) < 2 * WARMUP:
            continue
        mean, p = fit_predict(train, test, blocks, alpha)
        past = np.array([r["y"] for r in train]).reshape(-1, 2).sum(1)
        for k in range(len(p)):
            a, b = test[2 * k], test[2 * k + 1]
            out[a["match"]] = (mean[k], p[k], (past <= LINE).mean(), a["y"] + b["y"], a["season"])
    return out


# Version choisie sur la saison 2025/2026 de Serie A.
CHOSEN, ALPHA = "+ classement", 0.01


def predict(lg, match):
    """Prevision d'un match avec les seuls matchs qui le precedent, ou None."""
    rows = dataset(lg, match)
    train, test = rows[:-2], rows[-2:]
    if len(train) < 200 or test[0]["match"] != match["id"]:
        return None
    mean, p = fit_predict(train, test, VARIANTS[CHOSEN], ALPHA)
    past = np.array([r["y"] for r in train]).reshape(-1, 2).sum(1)
    return {"attendu": round(float(mean[0]), 2), "proba": round(float(p[0]), 3),
            "reference": round(float((past <= LINE).mean()), 3)}
