"""Le documentaliste : repond aux questions des experts avec la base, et controle les faits qu'ils citent.

Aucune IA ici. Une demande mal ecrite recoit une explication, jamais une reponse inventee.
"""
import re
from functools import cached_property

import numpy as np

from ..calcul.analyse import SIDES
from ..collecte.source import FIRST
from . import equipe

PAR_TOUR = 4                    # questions par tour
SEMBLABLES = 15
SERIE = 2                       # minutes entre deux corners d'une meme serie
PAUSE = {1: "mene", 0: "egalite", -1: "est mene"}
TRANCHES = (("0-15", 0, 15), ("16-30", 16, 30), ("31-pause", 31, 99))
FILTRES = {"lieu": ("domicile", "exterieur"), "genre": ("dominant", "moyen", "domine"),
           "pause": tuple(PAUSE.values()), "total": ("haut", "bas")}
NOMBRE = re.compile(r"\d+(?:\.\d+)?(?:[/-]\d+(?:\.\d+)?)?")


def simple(texte):
    """Minuscules sans accents courants ni espaces doubles, pour comparer ce qu'une IA a ecrit."""
    return " ".join(texte.lower().translate(str.maketrans("éèêàâîïôûùç", "eeeaaiiouuc")).split())


def demandes(texte):
    """Les questions d'une reponse : le contenu de chaque ligne CHERCHER."""
    return [x.split(":", 1)[1].strip() for x in map(str.strip, texte.splitlines()) if re.match(r"CHERCHER\s*:", x)]


def contient(texte, valeur):
    """Vrai si tous les nombres de `valeur` sont ecrits tels quels dans `texte`."""
    nombres = NOMBRE.findall(re.sub(r"(?<=\d),(?=\d)", ".", valeur))
    return bool(nombres) and all(re.search(rf"(?<![\d.]){re.escape(n)}(?!\d|\.\d)", texte) for n in nombres)


class Enquete:
    """Ce que la base sait des deux equipes d'un match ; `d` est le Dossier du jour, `texte` le dossier ecrit."""

    def __init__(self, d, m, texte):
        self.d, self.m, self.texte = d, m, texte
        self.noms = {simple(m[s]): m[f"{s}_id"] for s in SIDES}

    @cached_property
    def matchs(self):
        """{equipe: [match vu par elle]}, saison en cours, du plus ancien au plus recent."""
        lg, out = self.d.lg, {}
        for s in SIDES:
            t = self.m[f"{s}_id"]
            textes = {x["id"]: x for x in equipe.etudier(self.d, t, self.m[s])["matchs"]}
            out[t] = []
            for m in lg.before(self.d.cut, t, self.d.season):
                j, x = int(m["away_id"] == t), textes[m["id"]]
                pour, contre = (int(v) for v in x["corners"].split("-"))
                out[t].append({**x, "m": m, "j": j, "adversaire": m[SIDES[1 - j]], "pour": pour, "contre": contre,
                               "total": "haut" if pour + contre >= 6 else "bas", "pause": PAUSE[lg.state(m, j, 999)]})
        return out

    # ---- les questions -------------------------------------------------------

    def repondre(self, question):
        sorte, *reste = [x.strip() for x in question.split("|")]
        sorte = simple(sorte)
        if sorte == "semblables":
            return self.semblables()
        faire = {"matchs": self.liste, "moments": self.moments, "chiffres": self.chiffres, "recit": self.recit}.get(sorte)
        if not faire:
            return "demande impossible : type inconnu (matchs, moments, chiffres, recit ou semblables)"
        team = self.noms.get(simple(reste[0])) if reste else None
        if team is None:
            return f"demande impossible : equipe attendue, {self.m['home']} ou {self.m['away']}"
        try:
            choisis = self.filtrer(self.matchs[team], reste[1:], sorte == "recit")
        except ValueError as e:
            return f"demande impossible : {e}"
        return faire(choisis) if choisis else "aucun match ne correspond"

    def filtrer(self, matchs, filtres, dates):
        derniers = None
        for f in filter(None, (simple(x) for x in filtres)):
            if dates:
                matchs = [x for x in matchs if x["date"] == f]
                continue
            nom, _, valeur = (x.strip() for x in f.partition("="))
            if nom == "derniers" and valeur.isdigit() and int(valeur):
                derniers = int(valeur)
            elif valeur in FILTRES.get(nom, ()):
                matchs = [x for x in matchs if x[nom] == valeur]
            else:
                raise ValueError(f"filtre inconnu « {f} »")
        if dates and not any(simple(x) for x in filtres):
            raise ValueError("recit demande une date MM-JJ")
        return matchs[-derniers:] if derniers else matchs

    @staticmethod
    def resume(matchs):
        a = np.array([[x["pour"], x["contre"]] for x in matchs])
        return (f"{len(a)} match(s) : obtient {a[:, 0].mean():.1f}, concede {a[:, 1].mean():.1f}, total {a.sum(1).mean():.1f}, "
                f"5 ou moins {(a.sum(1) <= 5).sum()}/{len(a)}")

    def liste(self, matchs):
        return "\n".join([self.resume(matchs)] + [
            f"{x['date']} {x['lieu']} contre {x['adversaire']} ({x['genre']}) : {x['corners']}, a la pause elle {x['pause']}"
            if x["pause"] != "egalite" else
            f"{x['date']} {x['lieu']} contre {x['adversaire']} ({x['genre']}) : {x['corners']}, egalite a la pause"
            for x in matchs])

    def moments(self, matchs):
        """Quand tombent les corners, a quel score, et combien arrivent en serie."""
        lg = self.d.lg
        surs = [(x, lg.corners(x["m"])) for x in matchs if lg.corners_ok(x["m"])]
        if not surs:
            return "minutes inconnues pour ces matchs"
        out = [f"minutes connues pour {len(surs)} match(s) sur {len(matchs)} ; moyennes par match"]
        for nom, cote in (("obtient", 0), ("concede", 1)):
            minutes = [([t for t, s in c if s == (x["j"] + cote) % 2], x) for x, c in surs]
            tranche = ", ".join(f"{n} {sum(a <= t <= b for ts, _ in minutes for t in ts) / len(surs):.1f}" for n, a, b in TRANCHES)
            score = ", ".join(f"{mot} {sum(lg.state(x['m'], x['j'], t) == k for ts, x in minutes for t in ts)}"
                              for k, mot in PAUSE.items())
            serie = sum(b - a <= SERIE for ts, _ in minutes for a, b in zip(ts, ts[1:]))
            out.append(f"{nom} : {tranche} | nombre de corners quand elle : {score} | "
                       f"{serie} corner(s) sur {sum(len(ts) for ts, _ in minutes)} dans les {SERIE} minutes apres un autre")
        return "\n".join(out)

    @cached_property
    def normale(self):
        """Moyenne du championnat par equipe et par match, saison en cours."""
        past = self.d.lg.before(self.d.cut, season=self.d.season)
        return {long: np.mean(v) for _, long in equipe.STATS
                if (v := [n for m in past for n in m["stats"].get(FIRST, {}).get(long, ())])}

    def chiffres(self, matchs):
        out = [self.resume(matchs), "moyennes de 1re mi-temps : elle / adversaire (normale du championnat)"]
        for court, long in equipe.STATS:
            v = [(s[x["j"]], s[1 - x["j"]]) for x in matchs if (s := x["m"]["stats"].get(FIRST, {}).get(long))]
            if v and long in self.normale:
                a = np.mean(v, 0)
                out.append(f"{court} {a[0]:.1f} / {a[1]:.1f} ({self.normale[long]:.1f})")
        return "\n".join(out)

    def recit(self, matchs):
        return matchs[0]["texte"]

    def semblables(self):
        """Les matchs de la saison dont les deux equipes ressemblent le plus a celles du jour, dans le meme sens."""
        d = self.d
        style = lambda t: d.r["style"][d.book.index[t]]
        ecart = lambda m: sum(((style(m[f"{s}_id"]) - style(self.m[f"{s}_id"])) ** 2).sum() for s in SIDES)
        past = d.lg.before(d.cut, season=d.season)
        choisis = sorted(past, key=lambda m: (ecart(m), m["id"]))[:SEMBLABLES]
        total = lambda ms: [m["ck1_home"] + m["ck1_away"] for m in ms]
        v, tous = total(choisis), total(past)
        return "\n".join([
            f"les {len(v)} matchs de la saison aux styles les plus proches (pression exercee et subie) : "
            f"total {np.mean(v):.1f}, 5 ou moins {sum(x <= 5 for x in v)}/{len(v)}",
            f"tous les matchs du championnat cette saison : total {np.mean(tous):.1f}, 5 ou moins {sum(x <= 5 for x in tous)}/{len(tous)}"]
            + [f"{m['start_time'][5:10]} {m['home']} {m['ck1_home']}-{m['ck1_away']} {m['away']}" for m in choisis])

    # ---- les faits -----------------------------------------------------------

    def exact(self, source, valeur, reponses):
        """Vrai si `valeur` est bien ecrite dans la source citee : DOSSIER, une reponse R1, R2... ou « Equipe MM-JJ »."""
        s = simple(source)
        if s == "dossier":
            return contient(self.texte, valeur)
        if s.upper() in reponses:
            return contient(reponses[s.upper()], valeur)
        nom, _, date = s.rpartition(" ")
        for x in self.matchs.get(self.noms.get(nom), ()):
            if x["date"] == date:
                a_l_envers = "-".join(reversed(x["corners"].split("-")))      # corners donnes dans le mauvais sens
                v = valeur.strip()
                return v == x["corners"] or (v != a_l_envers and contient(x["texte"], v))
        return False
