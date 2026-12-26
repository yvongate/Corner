"""Ce que le bot dit quand quelque chose ne va pas : connexion a Claude, forfait, Flashscore."""
import json
import shutil
import sqlite3
import subprocess
import tempfile
import urllib.error
from datetime import datetime, timedelta

from . import reglages
from .raisonnement import ia

# Claude donne une date limite, mais la connexion peut finir quelques jours plus tot : on previent large.
JOURS = 10
FLASHSCORE = ("flashscore", "scraper_errors", "scraper_utils", "identity_pool", "curl_cffi")


def expliquer(e):
    """La panne en clair. Le texte d'une erreur inconnue n'est jamais montre : il peut contenir une cle."""
    if isinstance(e, ia.ErreurIA):
        return str(e)
    if isinstance(e, sqlite3.OperationalError):
        return "La base de données est occupée ou illisible : ferme les autres programmes du projet, puis réessaie."
    if (isinstance(e, (ConnectionError, TimeoutError, urllib.error.URLError))
            or any(c.__module__.split(".")[0] in FLASHSCORE for c in type(e).__mro__)):
        return "Flashscore ne répond pas comme prévu, ou Internet est coupé : réessaie dans quelques minutes."
    return f"Erreur inattendue ({type(e).__name__})."


def connexion():
    """(etat, date de fin) : "ok", "perdue", "absente" (Claude Code introuvable), "inconnue" ou "inutile"."""
    if not any(reglages.ia(r).startswith("abonnement:") for r in reglages.ROLES):
        return "inutile", None
    exe = shutil.which("claude")
    if not exe:
        return "absente", None
    try:
        r = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, encoding="utf-8",
                           cwd=tempfile.gettempdir(), env=ia.environnement(), timeout=60)
        d = json.loads(r.stdout)
        fin = d.get("loginExpiresAt")
        return "ok" if d["loggedIn"] else "perdue", datetime.fromisoformat(fin.replace("Z", "+00:00")) if fin else None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return "inconnue", None


def sur_connexion(etat, fin, maintenant):
    """L'alerte a envoyer, avec quoi faire ; None = rien a signaler."""
    if etat == "absente":
        return "⛔ Claude Code est introuvable sur cet ordinateur : aucune analyse possible."
    if etat == "perdue" or (fin and fin <= maintenant):
        return f"⛔ Claude n'est plus connecté : aucune analyse possible.\nPour réparer : {ia.RECONNEXION}."
    if fin and fin - maintenant <= timedelta(days=JOURS):
        jours = (fin - maintenant).days
        reste = f"dans {jours} jour{'s' * (jours > 1)}" if jours else "dans moins d'un jour"
        return (f"⚠️ Ta connexion à Claude se termine au plus tard le {jour(fin)} ({reste}), peut-être un peu avant.\n"
                f"Pour la renouveler : {ia.RECONNEXION}.")
    return None


def demarrage(etat, fin, maintenant):
    """Le message envoye quand le bot demarre."""
    if not (suite := sur_connexion(etat, fin, maintenant)):
        suite = {"ok": "Claude est connecté" + (f", jusqu'au {jour(fin)} au plus tard." if fin else "."),
                 "inconnue": "⚠️ Je n'ai pas pu vérifier la connexion à Claude."}.get(etat, "")
    return f"✅ Bot démarré.\n{suite}".strip()


def jour(quand):
    return quand.astimezone().strftime("%d/%m/%Y")
