"""Le bilan : ce que les decisions enregistrees ont donne, d'apres les vrais corners.

Il ne change aucune decision. Un match sans resultat publie reste « en attente ».
"""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone

from . import alertes, autopsie, base, lecons, notes, reglages
from .collecte import collecte
from .decisions import finale, fort

LIMITE = 5              # 5 corners ou moins en 1re mi-temps = reussi
OBJECTIF, VOLUME = 0.75, 50
DERNIERS = 10
RATES = 5
ESSAI = 200             # OUI du calcul a attendre : a 50, le hasard seul cree environ 5 points d'ecart entre deux calculs


def iso(quand):
    return quand.strftime("%Y-%m-%dT%H:%M:%SZ")


def actualiser(maintenant=None):
    """Telecharge les resultats qui manquent ; rend les erreurs."""
    fini = iso((maintenant or datetime.now(timezone.utc)) - timedelta(hours=2))
    with closing(base.connect()) as con:
        ligues = [r["league"] for r in con.execute(
            "SELECT DISTINCT p.league FROM predictions p LEFT JOIN matches m ON m.id=p.match_id "
            "WHERE p.start_time<? AND m.ck1_home IS NULL", (fini,))]
    erreurs = []
    for ligue in ligues:
        try:
            n = collecte.run(ligue)
            if n:
                erreurs.append(f"{reglages.CHAMPIONNATS[ligue]} : {n} match(s) non téléchargé(s)")
        except Exception as e:       # un championnat en panne n'empeche pas le bilan des autres
            erreurs.append(f"{reglages.CHAMPIONNATS[ligue]} : résultats indisponibles. {alertes.expliquer(e)}")
    return erreurs


def lire():
    """Predictions avec leur decision, si c'est un OUI fort, leur total de corners (None = pas encore connu) et l'avis
    de l'analyste."""
    with closing(base.connect()) as con:
        return [{**dict(r), "finale": finale(r), "fort": fort(r), "corners": f"{r['ck1_home']}-{r['ck1_away']}",
                 "total": None if r["ck1_home"] is None else r["ck1_home"] + r["ck1_away"]}
                for r in con.execute(
                    "SELECT p.*, m.ck1_home, m.ck1_away, a.decision AS analyste, c.decision AS contradicteur, "
                    "x.decision AS arbitre, s.decision AS scenarios, e.decision AS essai, e.proba AS essai_proba "
                    "FROM predictions p LEFT JOIN matches m ON m.id=p.match_id "
                    "LEFT JOIN avis a ON a.match_id=p.match_id AND a.role='analyste' "
                    "LEFT JOIN avis c ON c.match_id=p.match_id AND c.role='contradicteur' "
                    "LEFT JOIN avis x ON x.match_id=p.match_id AND x.role='arbitre' "
                    "LEFT JOIN avis s ON s.match_id=p.match_id AND s.role='scenarios_1' "
                    "LEFT JOIN essais e ON e.match_id=p.match_id "
                    "ORDER BY p.start_time, p.match_id")]


def taux(rows):
    bons = sum(r["total"] <= LIMITE for r in rows)
    return f"{bons}/{len(rows)}" + (f" ({100 * bons / len(rows):.0f} %)" if rows else "")


def rates(rows):
    return [r for r in rows if r["finale"] == "OUI" and r["total"] is not None and r["total"] > LIMITE]


def essai(rows):
    """Le second calcul contre le calcul actuel, sans les IA, sur les seuls matchs ou les deux ont repondu."""
    vus = [r for r in rows if r.get("essai")]
    finis = [r for r in vus if r["total"] is not None]
    if not vus:
        return []
    out = ["", "🧪 Essai : un second calcul, pour info (il ne décide rien)"]
    if not finis:
        return out + [f"   Pas encore de résultat, {len(vus)} match(s) en attente."]
    actuel, second = ([r for r in finis if r[cle] == "OUI"] for cle in ("decision", "essai"))
    out += [f"   Calcul actuel, sans les IA : {taux(actuel)}", f"   Essai : {taux(second)}",
            f"   Les deux disent OUI : {taux([r for r in actuel if r['essai'] == 'OUI'])}"]
    if len(actuel) < ESSAI:
        out.append(f"   Trop tôt pour choisir : encore {ESSAI - len(actuel)} OUI du calcul actuel avant de conclure.")
    if contraires := [r for r in finis if r["decision"] != r["essai"]]:
        out.append(f"   Derniers matchs où ils ne sont pas d'accord ({min(RATES, len(contraires))} sur {len(contraires)})")
        for r in contraires[:-RATES - 1:-1]:
            out += [f"   {'✅' if r['total'] <= LIMITE else '❌'} {r['home']} - {r['away']} : {r['total']} corners",
                    f"      actuel {r['decision']} ({100 * r['proba']:.0f} %), essai {r['essai']} ({100 * r['essai_proba']:.0f} %)"]
    return out


def texte(rows, erreurs=(), autopsies=None, des_ia=()):
    finis = [r for r in rows if r["total"] is not None]
    oui = [r for r in finis if r["finale"] == "OUI"]
    evites = [r for r in finis if r["decision"] == "OUI" and r["finale"] == "JE PASSE"]
    passes = [r for r in finis if r["decision"] != "OUI"]
    attente = [r for r in rows if r["total"] is None and r["finale"] == "OUI"]
    out = ["📊 Bilan : 5 corners ou moins en 1re mi-temps", ""]
    if not oui:
        out.append("Aucun OUI terminé pour le moment.")
    else:
        out.append(f"✅ OUI réussis : {taux(oui)}")
        if forts := [r for r in oui if r.get("fort")]:
            out.append(f"   ⭐ OUI forts : {taux(forts)}")
            if autres := [r for r in oui if not r.get("fort")]:
                out.append(f"   Autres OUI : {taux(autres)}")
        ligues = defaultdict(list)
        for r in oui:
            ligues[r["league"]].append(r)
        if len(ligues) > 1:
            out += [f"   {reglages.CHAMPIONNATS[k]} : {taux(v)}" for k, v in ligues.items()]
        etudies = [(nom, [r for r in oui if r.get(cle)]) for cle, nom in (
            ("scenarios", "🌍 Étudiés par scénarios"), ("arbitre", "🌍 Étudiés par les 4 experts (ancienne méthode)"))]
        out += [f"   {nom} : {taux(v)}" for nom, v in etudies if v]
        if any(v for _, v in etudies) and (autres := [r for r in oui if not (r.get("scenarios") or r.get("arbitre"))]):
            out.append(f"   Étudiés par championnat : {taux(autres)}")
        if avec := [r for r in oui if r.get("lecons")]:
            out.append(f"   📓 Décidés avec des leçons : {taux(avec)}")
            if sans := [r for r in oui if not r.get("lecons")]:
                out.append(f"   Décidés sans leçon : {taux(sans)}")
        if len(oui) < VOLUME:
            out.append(f"   Objectif {100 * OBJECTIF:.0f} % sur {VOLUME} OUI : encore {VOLUME - len(oui)} avant de conclure.")
        else:
            bon = sum(r["total"] <= LIMITE for r in oui) / len(oui) >= OBJECTIF
            out.append(f"   Objectif {100 * OBJECTIF:.0f} % : {'atteint' if bon else 'pas atteint'}.")
    out.append(f"⏳ OUI en attente de résultat : {len(attente)}")
    if evites:
        raison = sum(r["total"] > LIMITE for r in evites)
        out += ["", f"🛡 OUI du calcul évités : {len(evites)}",
                f"   {raison} évité(s) à raison, {len(evites) - raison} qui aurai(en)t réussi"]
    deux = [r for r in oui + evites if r["analyste"] and r["contradicteur"]]
    contre = [r for r in deux if r["analyste"] != r["contradicteur"]]
    if contre:
        juste = sum((r["finale"] == "OUI") == (r["total"] <= LIMITE) for r in contre)
        out += ["", f"⚖️ Désaccords entre les IA : {len(contre)} sur {len(deux)} matchs, le juge a eu raison {juste} fois"]
    out += des_ia
    if oui or evites or passes:
        out += ["", "Pour comparer"]
        if evites:
            out.append(f"   Calcul seul, sans les IA : {taux(oui + evites)}")
        if passes:
            out.append(f"   Matchs refusés par le calcul : {taux(passes)}")
        out.append(f"   Tous les matchs terminés : {taux(finis)}")
    if oui:
        out += ["", f"Derniers OUI ({min(DERNIERS, len(oui))})"]
        for r in oui[:-DERNIERS - 1:-1]:
            jour = f"{r['start_time'][8:10]}/{r['start_time'][5:7]}"
            out.append(f"{'✅' if r['total'] <= LIMITE else '❌'} {jour} {r['home']} - {r['away']} : "
                       f"{r['total']} corners ({r['corners']}){' ⭐' if r.get('fort') else ''}")
    vues = [(r, autopsies[r["match_id"]]) for r in rates(rows) if r["match_id"] in (autopsies or {})]
    if vues:
        compte = [(nom, sum(a["verdict"] == v for _, a in vues)) for v, nom in lecons.VERDICTS.items()]
        out += ["", "🔍 Pourquoi des OUI ont raté", "   " + ", ".join(f"{nom} : {n}" for nom, n in compte)]
        for r, a in vues[:-RATES - 1:-1]:
            out.append(f"• {r['home']} - {r['away']} : {lecons.VERDICTS[a['verdict']]}. "
                       + a['raison'][:1].upper() + a['raison'][1:])
            if a["verdict"] != "MALCHANCE":
                out.append(f"   Leçon : {a['lignes']['lecon']}")
    out += essai(rows)
    if erreurs:
        out += ["", "⚠️ À savoir"] + [f"- {e}" for e in erreurs]
    return "\n".join(out)


def produire(suivi=None):
    if suivi:
        suivi("je cherche les derniers résultats…")
    erreurs = actualiser()
    rows = lire()
    erreurs += autopsie.completer(rates(rows), suivi)
    if autopsies := autopsie.toutes():
        lecons.ecrire_fichier()
    return texte(rows, erreurs, autopsies, notes.bilan())
