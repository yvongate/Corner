"""Les alertes : connexion a Claude, forfait, Flashscore. Ni reseau, ni Claude, ni Telegram."""
import asyncio
import json
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.error import NetworkError

from agent_corner import alertes, bot, presentation, reglages
from agent_corner.collecte import source  # noqa: F401  (rend le scraper importable)
from agent_corner.raisonnement import ia

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


@pytest.fixture
def claude(monkeypatch):
    """Choisit ce que repond `claude auth status`."""
    monkeypatch.setattr(alertes.shutil, "which", lambda _: "claude")
    vus = []

    def repondre(sortie):
        def run(cmd, **k):
            vus.append(k["env"])
            if isinstance(sortie, Exception):
                raise sortie
            return subprocess.CompletedProcess(cmd, 0, sortie if isinstance(sortie, str) else json.dumps(sortie), "")
        monkeypatch.setattr(alertes.subprocess, "run", run)
        return vus
    return repondre


def test_etat_de_la_connexion(claude, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    vus = claude({"loggedIn": True, "loginExpiresAt": "2027-01-07T04:25:42.252Z"})
    etat, fin = alertes.connexion()
    assert etat == "ok" and (fin.month, fin.day, fin.hour) == (1, 7, 4) and "ANTHROPIC_API_KEY" not in vus[0]
    claude({"loggedIn": True, "loginExpiresAt": None})
    assert alertes.connexion() == ("ok", None)
    claude({"loggedIn": False, "loginExpiresAt": None})
    assert alertes.connexion() == ("perdue", None)


@pytest.mark.parametrize("sortie", ["", "pas du json", "[]", {"autre": 1}, OSError(), subprocess.TimeoutExpired("claude", 60)])
def test_connexion_illisible_n_est_pas_une_deconnexion(claude, sortie):
    claude(sortie)
    assert alertes.connexion() == ("inconnue", None)


def test_claude_absent_ou_inutile(monkeypatch):
    monkeypatch.setattr(alertes.shutil, "which", lambda _: None)
    assert alertes.connexion() == ("absente", None) and "introuvable" in alertes.sur_connexion("absente", None, NOW)
    monkeypatch.setattr(reglages, "ia", lambda role: "deepinfra:x")
    assert alertes.connexion() == ("inutile", None) and alertes.demarrage("inutile", None, NOW) == "✅ Bot démarré."


@pytest.mark.parametrize("etat, reste, attendu", [
    ("ok", timedelta(days=11), None), ("ok", timedelta(days=10), "dans 10 jours"), ("ok", timedelta(days=1, hours=5), "dans 1 jour)"),
    ("ok", timedelta(hours=5), "moins d'un jour"), ("ok", timedelta(0), "n'est plus connecté"), ("ok", None, None),
    ("perdue", None, "n'est plus connecté"), ("inconnue", None, None)])
def test_alerte_avant_la_fin(etat, reste, attendu):
    texte = alertes.sur_connexion(etat, None if reste is None else NOW + reste, NOW)
    assert (texte is None) if attendu is None else (attendu in texte and "/login" in texte)


def test_message_de_demarrage():
    dit = lambda etat, jours=None: alertes.demarrage(etat, jours and NOW + timedelta(days=jours), NOW)
    assert dit("ok", 60).startswith("✅ Bot démarré.\nClaude est connecté, jusqu'au ") and "⚠️" not in dit("ok", 60)
    assert "⚠️" in dit("ok", 3) and "⛔" in dit("perdue") and "pas pu vérifier" in dit("inconnue")


@pytest.mark.parametrize("texte, genre, dit", [
    ("Not logged in · Please run /login", ia.ConnexionPerdue, "n'est plus connecté"),
    ("Login expired · Please run /login", ia.ConnexionPerdue, "/login"),
    ("Login reached its time limit", ia.ConnexionPerdue, "n'est plus connecté"),
    ("You've hit your session limit · resets 5pm", ia.LimiteForfait, "resets 5pm")])
def test_refus_de_claude_en_clair(monkeypatch, texte, genre, dit):
    monkeypatch.setitem(ia._limite, "quand", None)
    e = ia._refuser(texte, "abonnement:x")
    assert type(e) is genre and dit in str(e) and alertes.expliquer(e) == str(e)


def test_pannes_expliquees_sans_texte_brut():
    from flashscore.fetch import FlashscoreNotFound, FlashscoreUpstreamError
    for e in (ConnectionError("secret"), TimeoutError("secret"), FlashscoreNotFound("secret"), FlashscoreUpstreamError("secret")):
        assert "Flashscore ne répond pas" in alertes.expliquer(e) and "secret" not in alertes.expliquer(e)
    assert "base de données" in alertes.expliquer(sqlite3.OperationalError("secret"))
    assert alertes.expliquer(KeyError("secret")) == "Erreur inattendue (KeyError)."


def test_la_meme_panne_n_est_dite_qu_une_fois():
    assert presentation.a_savoir(["limite", "limite", "autre"])[2:] == ["- limite", "- autre"]


# ---- l'envoi dans Telegram -------------------------------------------------------

def application(monkeypatch, etats, envoi=None):
    monkeypatch.setenv("TELEGRAM_UTILISATEUR", "42")
    suite = iter(etats)
    monkeypatch.setattr(alertes, "connexion", lambda: next(suite))
    return SimpleNamespace(bot=SimpleNamespace(send_message=envoi or AsyncMock()), bot_data={})


def test_demarrage_annonce_au_proprietaire_puis_veille_arretee(monkeypatch):
    app = application(monkeypatch, [("ok", None)])

    async def scenario():
        await bot.demarrer(app)
        veille = app.bot_data["veille"]
        await bot.arreter(app)
        await asyncio.gather(veille, return_exceptions=True)
        return veille.cancelled()
    assert asyncio.run(scenario())
    envoi, = app.bot.send_message.await_args_list
    assert envoi.args == ("42", "✅ Bot démarré.\nClaude est connecté.") and envoi.kwargs["reply_markup"]


def test_telegram_en_panne_ou_sans_proprietaire_n_arrete_pas_le_bot(monkeypatch):
    app = application(monkeypatch, [], AsyncMock(side_effect=NetworkError("x")))
    assert asyncio.run(bot.prevenir(app, "a")) is False
    monkeypatch.setattr(reglages, "lire", lambda nom, defaut=None: None)
    assert asyncio.run(bot.prevenir(app, "a")) is False and app.bot.send_message.await_count == 1


def veiller(monkeypatch, heures, etats, envoi=None):
    """Fait defiler `heures` ; rend les messages envoyes et le nombre de verifications."""
    app, faites = application(monkeypatch, [], envoi), []
    suite = iter(etats)

    def connexion():
        faites.append(1)
        etat = next(suite)
        if isinstance(etat, Exception):
            raise etat
        return etat
    monkeypatch.setattr(alertes, "connexion", connexion)
    restantes = list(heures)

    async def dormir(_):
        if not restantes:
            raise asyncio.CancelledError
        horloge.maintenant = restantes.pop(0)
    horloge = SimpleNamespace(maintenant=None, now=lambda: SimpleNamespace(astimezone=lambda: horloge.maintenant))
    monkeypatch.setattr(bot, "datetime", horloge)
    monkeypatch.setattr(bot, "asyncio", SimpleNamespace(sleep=dormir, to_thread=asyncio.to_thread))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(bot.veiller(app, NOW.date()))
    return [a.args[1] for a in app.bot.send_message.await_args_list], len(faites)


def heure(jour, h):
    return datetime(2026, 12, jour, h, tzinfo=timezone.utc)


def test_une_seule_alerte_par_jour_et_pas_la_nuit(monkeypatch):
    bientot = ("ok", heure(31, 12))
    heures = [heure(28, 20), heure(29, 3), heure(29, 9), heure(29, 10), heure(30, 8), heure(30, 11)]
    messages, faites = veiller(monkeypatch, heures, [bientot, bientot])
    assert faites == 2 and len(messages) == 2 and "dans 2 jours" in messages[0] and "dans 1 jour)" in messages[1]


def test_rien_a_signaler_puis_nouvel_essai_si_verification_impossible(monkeypatch):
    messages, faites = veiller(monkeypatch, [heure(29, 9), heure(29, 10), heure(29, 11), heure(29, 12)],
                               [("inconnue", None), RuntimeError("x"), ("ok", None)])
    assert not messages and faites == 3


def test_alerte_renvoyee_si_telegram_ne_repondait_pas(monkeypatch):
    envoi = AsyncMock(side_effect=[NetworkError("x"), None])
    messages, _ = veiller(monkeypatch, [heure(29, 9), heure(29, 10), heure(29, 11)], [("perdue", None)] * 2, envoi)
    assert len(messages) == 2 and "n'est plus connecté" in messages[1]
