"""Les signes d'avant-match qu'un programme sait compter, en categories simples.

Ils repondent a une question : parmi les anciens matchs de CE championnat qui ressemblaient a un
OUI rate, combien sont quand meme restes a 5 corners ou moins ? Rien ici ne decide.
"""
from collections import defaultdict
from functools import cached_property, lru_cache

import numpy as np
from scipy.stats import binomtest

from . import affiche
from .analyse import PRESSURE, SIDES

LIMITE = 5
MESURES = {             # moyenne par match cette saison : 30 % les plus hautes, milieu, 30 % les plus basses
    "attaque": ("forte", "moyenne", "faible"),        # buts marques
    "obtient": ("beaucoup", "moyen", "peu"),          # corners de 1re mi-temps obtenus
    "concede": ("beaucoup", "moyen", "peu"),
    "pression": ("forte", "moyenne", "faible"),       # pression exercee en 1re mi-temps
    "subit": ("beaucoup", "moyen", "peu"),            # pression subie
}
VALEURS = {"place": affiche.PLACES, **MESURES, "absents": ("plusieurs", "peu")}
NOMS = {"place": "place au classement", "attaque": "attaque", "obtient": "corners obtenus", "concede": "corners concédés",
        "pression": "pression exercée", "subit": "pression subie", "absents": "titulaires habituels absents"}
COTES = ("recoit", "visite")
CONDITIONS = 3          # au-dela, il ne reste presque plus de matchs semblables
PLUSIEURS = 2           # titulaires habituels annonces absents
ASSEZ = 20              # matchs semblables en dessous desquels on ne conclut rien
DOUTE = 0.10            # risque accepte de se tromper en disant que le danger est reel


def lire(texte):
    """« recoit: concede=beaucoup | visite: pression=forte » -> {(0, "concede"): "beaucoup", ...} ; « aucun » -> {}."""
    if texte.strip().lower().rstrip(".") == "aucun":
        return {}
    out = {}
    for partie in texte.split("|"):
        cote, _, conditions = (x.strip().lower() for x in partie.partition(":"))
        if cote not in COTES or not conditions:
            raise ValueError("signe attendu : recoit: nom=valeur, nom=valeur | visite: nom=valeur, ou aucun")
        for c in conditions.split(","):
            nom, _, valeur = (x.strip() for x in c.partition("="))
            if valeur not in VALEURS.get(nom, ()):
                raise ValueError(f"signe inconnu « {c.strip()} »")
            out[COTES.index(cote), nom] = valeur
    if len(out) > CONDITIONS:
        raise ValueError(f"signe : {CONDITIONS} conditions au plus")
    return out


def present(signe, signes):
    """Vrai si un match, decrit par `signes`, porte ce signe."""
    return bool(signes) and all(signes[cote].get(nom) == valeur for (cote, nom), valeur in signe.items())


def ecrire(signe):
    dire = lambda i: ", ".join(f"{NOMS[nom]} = {valeur}" for (cote, nom), valeur in signe.items() if cote == i)
    return " ; ".join(f"{qui} : {x}" for i, qui in enumerate(("équipe qui reçoit", "visiteur")) if (x := dire(i)))


def juger(bons, n, tous_bons, tous):
    """Ce que valent ces chiffres, en clair."""
    if n < ASSEZ:
        return "trop peu de matchs pour conclure"
    if binomtest(bons, n, tous_bons / tous, alternative="less").pvalue <= DOUTE:
        return "le risque a été plus fort que d'habitude"
    if bons / n >= tous_bons / tous:
        return "le risque n'a pas été plus fort que d'habitude"
    return "écart trop petit pour conclure"


class Signes:
    """Les signes de chaque match d'un championnat, avec les seuls matchs joues avant lui."""

    def __init__(self, lg):
        self.lg = lg
        self.profils = lru_cache(None)(self._profils)

    @cached_property
    def mesures(self):
        """{match: [ce que chaque equipe y a fait]}, dans l'ordre de MESURES."""
        out = {}
        for m in self.lg.matches:
            buts, corners = (m["home_goals"], m["away_goals"]), (m["ck1_home"], m["ck1_away"])
            pression = [self.lg.block(m, i, PRESSURE) for i in (0, 1)]
            out[m["id"]] = [(buts[i], corners[i], corners[1 - i], pression[i], pression[1 - i]) for i in (0, 1)]
        return out

    def _profils(self, when, season):
        """{equipe: {signe: valeur}} avant `when`, pour les equipes qui ont assez joue cette saison."""
        joues = defaultdict(list)
        for m in self.lg.before(when, season=season):
            for i, s in enumerate(SIDES):
                joues[m[f"{s}_id"]].append(self.mesures[m["id"]][i])
        rangs = self.lg.table(when, season)
        out = {t: {"place": affiche.place(rangs[t], len(rangs))} for t, v in joues.items() if len(v) >= affiche.MINIMUM}
        moyennes = {t: np.mean(v, 0) for t, v in joues.items()}
        for k, (nom, mots) in enumerate(MESURES.items()):
            ordre = sorted(moyennes, key=lambda t: (-moyennes[t][k], t))
            for n, t in enumerate(ordre, 1):
                if t in out:
                    out[t][nom] = mots[affiche.PLACES.index(affiche.place(n, len(ordre)))]
        return out

    def match(self, m, absents=None):
        """[signes de l'equipe qui recoit, signes du visiteur], ou None en debut de saison.

        `absents` : identifiants des absents annonces de chaque equipe ; par defaut, ceux de la base. S'il n'y en a aucun des
        deux cotes, la source n'a rien publie : le signe « absents » n'est pas donne."""
        profils = self.profils(m["start_time"], m["season"])
        if any(m[f"{s}_id"] not in profils for s in SIDES):
            return None
        if absents is None:
            absents = [[a["player_id"] for a in self.lg.absents.get((m["id"], s), ())] for s in SIDES]
        out = [dict(profils[m[f"{s}_id"]]) for s in SIDES]
        if any(absents):
            for i, s in enumerate(SIDES):
                habituels = self.lg.usual(m[f"{s}_id"], m["start_time"], m["season"])["eleven"]
                out[i]["absents"] = VALEURS["absents"][len(set(absents[i]) & set(habituels)) < PLUSIEURS]
        return out

    @cached_property
    def passes(self):
        """[(match, ses signes)] pour tous les matchs joues ou les signes sont connus."""
        return [(m, s) for m in self.lg.matches if (s := self.match(m))]

    def compter(self, signe, sauf=None):
        """(restes a 5 ou moins, matchs semblables, restes a 5 ou moins, tous les matchs), sans le match `sauf`."""
        bons = lambda ms: sum(m["ck1_home"] + m["ck1_away"] <= LIMITE for m in ms)
        tous = [(m, s) for m, s in self.passes if m["id"] != sauf]
        pareils = [m for m, s in tous if present(signe, s)]
        return bons(pareils), len(pareils), bons(m for m, _ in tous), len(tous)
