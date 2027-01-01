"""L'article publie par Flashscore avant un match : du contexte pour les IA, qui ne decide rien a lui seul.

Il n'existe pas pour tous les matchs, et Flashscore l'efface apres le match. Il est donc garde en base :
l'autopsie d'un OUI rate relit ainsi ce que les IA avaient lu.
"""
from contextlib import closing

from . import base, decisions
from .collecte import source


def chercher(match_id):
    """Lit l'article et le garde ; une nouvelle lecture remplace la precedente."""
    if article := source.avant_match(match_id):
        with closing(base.connect()) as con:
            con.execute("INSERT OR REPLACE INTO avant_matchs (match_id, publie_le, texte, lu_le) VALUES (?,?,?,?)",
                        (match_id, *article, decisions.maintenant()))
            con.commit()


def ecrire(match_id):
    """La partie AVANT-MATCH, a coller a la fin du dossier ; vide s'il n'y a pas d'article."""
    with closing(base.connect()) as con:
        r = con.execute("SELECT publie_le, texte FROM avant_matchs WHERE match_id=?", (match_id,)).fetchone()
    if not r:
        return ""
    return f"\n  == AVANT-MATCH : article de Flashscore du {r['publie_le']}, en anglais" + "".join(f"\n   {x}" for x in r["texte"].splitlines())
