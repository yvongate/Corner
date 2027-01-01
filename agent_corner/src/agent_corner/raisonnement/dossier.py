"""Le dossier d'un match : tout ce qui est connu avant, en texte, pour l'IA."""
import re
from collections import defaultdict

import numpy as np

from ..calcul import affiche
from ..calcul.analyse import PRESSURE, SIDES
from ..calcul.niveaux import PRESS, Book
from ..collecte import source

KINDS = ("dominant", "moyen", "domine")
STATE = {1: "mene", 0: "egalite", -1: "est mene"}
ABSENTS, DEFAVORABLES = "titulaires habituels annonces absents", "CHIFFRES DEFAVORABLES"
NON_PUBLIES = "non publies"
SEMBLABLES = 15
ASSEZ, MARGE = 4, .05   # matchs minimum, et retard sur le championnat, pour qu'une serie soit dite defavorable


def role(formation, position):
    """Poste approximatif d'apres le systeme ; les couloirs comptent pour les corners."""
    if position == 0:
        return "gardien"
    try:
        lines = [int(x) for x in formation.split("-")]
    except (AttributeError, ValueError):
        return "?"
    k, left = 0, position - 1
    while k < len(lines) and left >= lines[k]:
        left -= lines[k]
        k += 1
    if k == len(lines):
        return "?"
    edge, last = left in (0, lines[k] - 1), k == len(lines) - 1
    if k == 0:
        return "LATERAL" if edge and lines[0] >= 4 else "defenseur"
    if edge and lines[k] >= 4:
        return "COULOIR"
    if edge and lines[k] == 3 and (last or k >= 2):
        return "AILIER"
    return "attaquant" if last else "milieu"


class Dossier:
    """Tout ce qui est connu a la date `cut`."""

    def __init__(self, lg, cut, season):
        self.lg, self.cut, self.season = lg, cut, season
        self.book = Book(lg)
        self.r = self.book.ratings(cut, season)
        self.ranks = lg.table(cut, season)
        self.attack, self.stakes = lg.attack(cut, season), lg.stakes(cut, season)
        self.tables = lg.tables(cut, season)
        power = self.r["style"][:, 0] - self.r["style"][:, 1]
        now = sorted(self.ranks, key=lambda t: -power[self.book.index[t]])
        self.kind = {t: KINDS[min(3 * n // len(now), 2)] for n, t in enumerate(now)}
        self.pos = {k: n for n, k in enumerate(self.r["past"])}
        self.row = {(m["id"], i): k for k, (m, i) in enumerate(self.book.rows)}
        past = lg.before(cut, season=season)
        self.mean = np.array([np.nanmean([self.book.x[self.row[m["id"], i]] for m in past], 0) for i in (0, 1)])

    def expect(self, home, away):
        """Niveaux prevus, corriges de l'adversaire : (domicile, exterieur) par statistique."""
        h, a = self.book.index[home], self.book.index[away]
        return (self.mean[0] * self.r["att"][h] * self.r["def"][a],
                self.mean[1] * self.r["att"][a] * self.r["def"][h])

    def team(self, m, i, absents):
        lg, t, o = self.lg, m[f"{SIDES[i]}_id"], m[f"{SIDES[1 - i]}_id"]
        past = lg.before(self.cut, t, self.season)
        out = [f"  == {m[SIDES[i]]} | rang {self.ranks.get(t, '-')} | equipe {self.kind.get(t, '?')} | "
               f"{'domicile' if i == 0 else 'exterieur'} | repos {lg.rest(t, {**m, 'start_time': m['start_time']})} j"]
        groups, here, states = defaultdict(list), [], defaultdict(int)
        for x in past:
            st, j = lg.study(x), int(x["away_id"] == t)
            me, opp = st["teams"][j], st["teams"][1 - j]
            e, f = (self.r["expected"][self.pos[self.row[x["id"], s]]] for s in (j, 1 - j))
            kind = self.kind.get(opp["id"], "?")
            groups[kind].append((me["observed"], e, opp["observed"], f))
            if j == i:
                here.append(st["observed"])
            for k, n in (me["corner_states"] or {}).items():
                states[k] += n
            goals = " ".join(f"{g}'{(h, a)[j]}-{(h, a)[1 - j]}" for g, h, a in st["goals"])
            notes = [f"buts {goals}"] if goals else []
            if st["red_cards"]:
                notes.append("ROUGE " + " ".join(f"{g}'{'pour elle' if SIDES[j] == s else 'adverse'}"
                                                 for g, s in st["red_cards"]))
            if me["new_system"]:
                notes.append(f"systeme {me['formation']}")
            if me["corner_minutes"] is not None and st["observed"] >= 6:
                notes.append(f"minutes {me['corner_minutes']} / {opp['corner_minutes']}")
            if abs(st["observed"] - e - f) >= 2:
                notes.append(f"lecture: {st['verdict']}")
            out.append(f"   {st['date'][5:]} {'DE'[j]} {opp['name']}({opp['rank'] or '-'},{kind}) "
                       f"{me['observed']}-{opp['observed']} (prevu {e:.1f}-{f:.1f}) pression {me['pressure']:+.1f}/"
                       f"{opp['pressure']:+.1f}" + (f" | {'; '.join(notes)}" if notes else ""))
        for k in KINDS:
            if groups[k]:
                a = np.array(groups[k])
                mark = " <-- genre de l'adversaire du jour" if k == self.kind.get(o) else ""
                out.append(f"   face a {k:8s}: obtient {a[:, 0].mean():.1f} (prevu {a[:, 1].mean():.1f}), concede "
                           f"{a[:, 2].mean():.1f} (prevu {a[:, 3].mean():.1f}), <=5 "
                           f"{(a[:, 0] + a[:, 2] <= 5).sum()}/{len(a)}{mark}")
        totals = [sum(lg.by_id[x["id"]][k] for k in ("ck1_home", "ck1_away")) for x in past]
        out.append(f"   totaux: <=5 {sum(v <= 5 for v in totals)}/{len(totals)}, ici "
                   f"{sum(v <= 5 for v in here)}/{len(here)}"
                   + (f" | corners obtenus quand elle: " + ", ".join(f"{STATE[k]} {n}" for k, n in states.items())
                      if states else ""))
        out.append(self.eleven(t, past, absents[i], any(absents)))
        return "\n".join(out)

    def eleven(self, t, past, absents, publies):
        """La composition du jour n'est jamais utilisee : un seul avis par match.

        `publies` : faux si la source n'annonce aucun absent pour ce match, d'aucun cote ; on ne sait alors pas qui manque."""
        lg, usual = self.lg, self.lg.usual(t, self.cut, self.season)
        roles = {}
        for x in past[-8:]:
            side = SIDES[x["away_id"] == t]
            line = lg.lineups.get((x["id"], side))
            for p in lg.players[x["id"], side]:
                roles[p["player_id"]] = role(line and line["formation"], p["position"])
        gone = [f"{usual['eleven'][pid]} [{roles.get(pid, '?')}, {reason}{', incertain' if unsure else ''}]"
                for pid, _, reason, unsure in absents if pid in usual["eleven"]]
        return (f"   equipe: systeme habituel {usual['system']} ({usual['coach']})"
                f" | {ABSENTS}: {', '.join(gone) or ('aucun' if publies else NON_PUBLIES)}")

    def proches(self, m):
        """Les matchs de la saison dont les deux equipes ressemblent le plus a celles du jour, dans le meme sens."""
        style = lambda t: self.r["style"][self.book.index[t]]
        ecart = lambda x: sum(((style(x[f"{s}_id"]) - style(m[f"{s}_id"])) ** 2).sum() for s in SIDES)
        return sorted(self.lg.before(self.cut, season=self.season), key=lambda x: (ecart(x), x["id"]))[:SEMBLABLES]

    def defavorables(self, m):
        """Les series de matchs qui parlent contre un petit total, numerotees : les IA repondent a chacune."""
        petits = lambda matchs: sum(x["ck1_home"] + x["ck1_away"] <= 5 for x in matchs)
        tous, series = self.lg.before(self.cut, season=self.season), []
        for i, s in enumerate(SIDES):
            t, genre = m[f"{s}_id"], self.kind.get(m[f"{SIDES[1 - i]}_id"])
            past = self.lg.before(self.cut, t, self.season)
            series += [(f"{m[s]} sur la saison", past),
                       (f"{m[s]} {('a domicile', 'a l exterieur')[i]}", [x for x in past if x[f"{s}_id"] == t]),
                       (f"{m[s]} sur ses 5 derniers matchs", past[-5:]),
                       (f"{m[s]} face a une equipe du genre {genre}",
                        [x for x in past if self.kind.get(x["away_id" if x["home_id"] == t else "home_id"]) == genre])]
        series.append((f"les {SEMBLABLES} matchs aux styles les plus proches", self.proches(m)))
        habituel = petits(tous) / len(tous)
        mauvais = [f"{nom} {petits(v)}/{len(v)}" for nom, v in series
                   if len(v) >= ASSEZ and petits(v) / len(v) <= habituel - MARGE]
        return (f"   {DEFAVORABLES} (matchs a 5 corners ou moins ; championnat {100 * habituel:.0f} %): "
                + (" | ".join(f"D{n} {x}" for n, x in enumerate(mauvais, 1)) or "aucun"))

    def trous(self, m):
        """Ce que la source n'a pas publie sur les matchs de la saison ; rien si tout est la."""
        out = []
        for s in SIDES:
            past = self.lg.before(self.cut, m[f"{s}_id"], self.season)
            inconnus = [x for x in past if not self.lg.corners_ok(x)]
            sans = sum(not self.lg.comments.get(x["id"]) for x in inconnus)
            if inconnus:
                out.append(f"{m[s]} : minutes des corners inconnues pour {len(inconnus)} match(s) sur {len(past)}"
                           + (f", dont {sans} sans aucun commentaire" if sans else ""))
        return [f"   DONNEES MANQUANTES: {' | '.join(out)}"] if out else []

    def match(self, m, p, absents, calcul=True):
        """`p` : prediction du calcul, cachee sans `calcul` ; `absents` : [domicile, exterieur], voir `missing`."""
        exp, lg = self.expect(m["home_id"], m["away_id"]), self.lg
        ids = [self.book.index[m[f"{s}_id"]] for s in SIDES]
        adapt = [self.book.adapt(self.r, ids[i], ids[1 - i], c)[0] for i in (0, 1) for c in (False, True)]
        pair = {m["home_id"], m["away_id"]}
        h2h = [f"{x['start_time'][:10]} {x['home']} {x['ck1_home']}-{x['ck1_away']}" for x in lg.before(self.cut)
               if {x["home_id"], x["away_id"]} == pair]
        short = ("centres", "tirs", "touches surface", "passes dernier tiers")
        out = [f"{m['home']} - {m['away']} ({m['start_time'][:10]}) | " + (
                   f"calcul {100 * p['proba']:.1f} % (habituel {100 * p['reference']:.1f} %, "
                   f"ecart {100 * (p['proba'] - p['reference']):+.1f} points), total attendu {p['attendu']}" if calcul
                   else f"frequence habituelle du championnat {100 * p['reference']:.1f} %"),
               self.team(m, 0, absents), self.team(m, 1, absents), "  == scenario prevu (moyenne du championnat)"]
        for i in (0, 1):
            out.append(f"   {m[SIDES[i]]}: corners {exp[i][0]:.1f} ({self.mean[i][0]:.1f}), " + ", ".join(
                f"{n} {exp[i][k]:.0f} ({self.mean[i][k]:.0f})" for n, k in zip(short, PRESS)))
        out.append("   ecart face a ce genre d'adversaire (0 = comme prevu): " + ", ".join(
            f"{m[SIDES[i]]} {w} {adapt[2 * i + c]:+.2f}" for i in (0, 1) for c, w in enumerate(("obtient", "concede"))))
        for i, s in enumerate(SIDES):
            t = m[f"{s}_id"]
            if t not in self.attack or t not in self.stakes:
                continue
            rank, goals, _ = self.attack[t]
            played = [x for x in lg.before(self.cut, t, self.season) if (x["away_id"] == t) == (i == 1)]
            press = [lg.block(x, i, PRESSURE) for x in played]
            pts, first, fourth, safe = self.stakes[t]
            out.append(f"   {m[s]}: attaque {rank}e/{len(self.attack)} ({goals:.1f} but/match), pression "
                       f"{'a domicile' if i == 0 else 'a l exterieur'} "
                       + (f"{np.mean(press):+.2f}" if press else "-")
                       + f" | {pts} pts, a {first} du 1er, "
                       + (f"a {fourth} du 4e" if fourth > 0 else "dans le top 4")
                       + (f", {safe} d'avance sur la zone des 3 derniers" if safe > 0 else ", dans les 3 derniers"))
        out.append("  == tableaux (rang, moyenne par match ; defense 1er = encaisse le moins)")
        for i, s in enumerate(SIDES):
            where = ("saison", "8 derniers", ("domicile", "exterieur")[i])
            out.append(f"   {m[s]}: " + " | ".join(f"{what} " + ", ".join(
                f"{w} {self.tables[what, w][m[f'{s}_id']][0]}e ({self.tables[what, w][m[f'{s}_id']][1]:.1f})"
                for w in where if m[f"{s}_id"] in self.tables[what, w]) for what in ("points", "attaque", "defense")))
        out.append("   AFFICHE: " + " | ".join(
            affiche.decrire(lg, self.cut, self.season, m["home_id"], m["away_id"])))
        warn = lg.alerts(m["home_id"], m["away_id"], self.cut, self.season)
        out.append(f"   ALERTES: {', '.join(warn) or 'aucune'} (indicatif, ne decide pas)")
        out.append(f"   confrontations: {', '.join(h2h) or 'aucune'}")
        out += [self.defavorables(m), *self.trous(m)]
        return "\n".join(out)


def a_traiter(texte):
    """Ce dont les IA doivent parler, d'apres un dossier ecrit : (noms des absents, codes des chiffres defavorables)."""
    lignes = lambda titre: re.findall(rf"{titre}[^:\n]*: (.*)", texte)
    return ([n for x in lignes(ABSENTS) for n in re.findall(r"([^\[\]]+?) \[[^\]]*\](?:, )?", x)],
            [c for x in lignes(DEFAVORABLES) for c in re.findall(r"\bD\d+\b", x)])


def missing(match_id):
    """Blesses et suspendus annonces : [domicile, exterieur], chacun [(id, nom, raison, incertain)]."""
    rows = source.absents(match_id)
    return [[r[1:] for r in rows if r[0] == side] for side in SIDES]
