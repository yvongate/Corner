"""L'essai : un second calcul, pour comparer. Il ne decide rien et les IA ne le voient jamais.

Memes chiffres que modele.py, toujours rapportes au championnat de l'equipe. Seule l'importance
de chaque critere change : elle est apprise sur ses quatre championnats ensemble, soit environ
2000 matchs au lieu de 500.

Rejoues sur deux saisons (1287 matchs), les deux calculs reussissent chacun 75 % de leurs OUI.
Quand ils disent OUI tous les deux : 77 % (235/305) ; un seul des deux : 71 % (184/260). Cet ecart
n'est pas prouve : le bilan le suit sur de vrais matchs.
"""
from contextlib import closing

import numpy as np
from sklearn.linear_model import PoissonRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .. import base, reglages
from ..decisions import maintenant
from . import modele, prediction
from .analyse import League

BLOCS, ALPHA = modele.VARIANTS[modele.CHOSEN], 0.3       # frein choisi sur la saison 2025/2026
# Championnats de depart, fixes : en ajouter un changerait ses reponses au milieu de la comparaison.
LIGUES = ("italy/serie-a", "portugal/liga-portugal", "spain/laliga", "england/premier-league")
MINIMUM = 2 * modele.WARMUP                              # lignes d'apprentissage par championnat


class Lignes:
    """Les lignes d'un championnat (deux par match, voir modele.dataset), en tableaux."""
    def __init__(self, rows):
        self.x = modele.matrix(rows, BLOCS)
        self.y = np.array([r["y"] for r in rows], float)
        self.heure = np.array([r["time"] for r in rows])
        self.saison = np.array([r["season"] for r in rows])


def prevoir(lignes, ligue, avant, test):
    """P(<= 5) des matchs `test` de `ligue`, appris sur ce qui s'est joue avant `avant` ; None s'il y en a trop peu."""
    passe = {nom: d.heure < avant for nom, d in lignes.items()}
    passe = {nom: k for nom, k in passe.items() if k.sum() >= MINIMUM}
    if ligue not in passe:
        return None
    x = np.concatenate([lignes[nom].x[k] for nom, k in passe.items()])
    y = np.concatenate([lignes[nom].y[k] for nom, k in passe.items()])
    # Chaque championnat garde sa moyenne de corners : on apprend l'ecart a cette moyenne.
    moyenne = np.concatenate([np.full(k.sum(), lignes[nom].y[k].mean()) for nom, k in passe.items()])
    model = make_pipeline(StandardScaler(), PoissonRegressor(alpha=ALPHA * len(y) / y.sum(), max_iter=500))
    model.fit(x, y / moyenne, poissonregressor__sample_weight=moyenne)
    pair = lambda v: v.reshape(-1, 2).sum(1)
    d, k = lignes[ligue], passe[ligue]
    prevu, reel = pair(model.predict(d.x[k])), pair(d.y[k])
    echelle = reel.sum() / prevu.sum()
    ratio = float(np.mean((reel - echelle * prevu) ** 2 / (echelle * prevu)))
    return modele.p_under(echelle * pair(model.predict(test)), ratio)


def seuil(con, lignes, ligue, saison):
    """Meme regle que prediction.threshold : le meilleur tiers de la saison, fixe a la premiere reponse."""
    row = con.execute("SELECT seuil FROM essais WHERE league=? AND season=? LIMIT 1", (ligue, saison)).fetchone()
    if row:
        return row["seuil"]
    d, probas = lignes[ligue], []
    jours = np.array([h[:10] for h in d.heure])
    for jour in sorted(set(jours[d.saison == saison])):
        p = prevoir(lignes, ligue, jour, d.x[jours == jour])
        probas += [] if p is None else list(p)
    return round(float(np.quantile(probas, 1 - prediction.KEEP)), 3) if len(probas) >= 50 else None


def _calculer(con, todo):
    ligues = {nom: League(nom) for nom in reglages.CHAMPIONNATS if nom in LIGUES}
    lignes = {nom: Lignes(modele.dataset(lg)) for nom, lg in ligues.items() if lg.matches}
    for r in todo:
        ligue, quand, lg = r["league"], r["start_time"], ligues[r["league"]]
        saison = lg.matches[-1]["season"]
        ids = {m[c]: m[f"{c}_id"] for m in lg.matches for c in ("home", "away")}
        match = {"id": r["match_id"], "start_time": quand, "season": saison,
                 **{f"{c}_id": ids.get(r[c], r[c]) for c in ("home", "away")}}      # equipe inconnue : aucun match joue
        p = prevoir(lignes, ligue, quand, modele.matrix(modele.dataset(lg, match)[-2:], BLOCS))
        limite = seuil(con, lignes, ligue, saison)
        if p is None or limite is None:
            raise RuntimeError("pas assez de matchs")
        proba = round(float(p[0]), 3)
        joues = min(len(lg.before(quand, match[c], saison)) for c in ("home_id", "away_id"))
        decision, _ = prediction.decide({"proba": proba, "reference": r["reference"]}, joues, limite)
        con.execute("INSERT OR IGNORE INTO essais (match_id, league, season, proba, seuil, decision, enregistre_le) "
                    "VALUES (?,?,?,?,?,?,?)", (r["match_id"], ligue, saison, proba, limite, decision, maintenant()))
        con.commit()


def noter(rows):
    """Enregistre la reponse de l'essai pour ces predictions, une seule fois et avant le coup d'envoi.

    Rend les erreurs : une panne de l'essai ne doit jamais toucher aux vraies decisions."""
    try:
        with closing(base.connect()) as con:
            faits = {r["match_id"] for r in con.execute("SELECT match_id FROM essais")}
            todo = [r for r in rows if r["league"] in LIGUES and r["match_id"] not in faits and r["start_time"] > maintenant()]
            if todo:
                _calculer(con, todo)
    except Exception as e:
        return [f"Essai pas calculé ({type(e).__name__}). Cela ne change rien aux OUI."]
    return []
