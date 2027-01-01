"""Le bot sans Telegram : faux messages, fausse analyse."""
import asyncio
import threading
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agent_corner import base, bot, reglages


@pytest.fixture
def monde(tmp_path, monkeypatch):
    monkeypatch.setattr(reglages, "DATA", tmp_path)
    monkeypatch.setenv("TELEGRAM_UTILISATEUR", "42")
    appels = []
    monkeypatch.setattr(bot.graphe, "analyser", lambda league, suivi: appels.append(league) or suivi("calcul") or "la reponse")
    return SimpleNamespace(appels=appels, context=SimpleNamespace(bot_data={}))


def touche(utilisateur=42, data="italy/serie-a", genre="private"):
    chat = SimpleNamespace(type=genre, send_message=AsyncMock(return_value=SimpleNamespace(edit_text=AsyncMock())))
    return SimpleNamespace(effective_user=SimpleNamespace(id=utilisateur), effective_chat=chat, message=None,
                           callback_query=SimpleNamespace(data=data, answer=AsyncMock()))


def textes(update):
    return [a.args[0] for a in update.effective_chat.send_message.await_args_list]


def demandes():
    with closing(base.connect()) as con:
        return [tuple(r) for r in con.execute("SELECT league, etat FROM demandes")]


def test_une_demande_complete(monde):
    u = touche()
    asyncio.run(bot.choix(u, monde.context))
    assert monde.appels == ["italy/serie-a"] and textes(u)[-1] == "la reponse"
    assert demandes() == [("italy/serie-a", "terminee")] and not monde.context.bot_data["en_cours"]


@pytest.mark.parametrize("update", [touche(utilisateur=7), touche(genre="group"), touche(data="ligue/inconnue")])
def test_aucun_travail_pour_un_inconnu(monde, update):
    asyncio.run(bot.choix(update, monde.context))
    assert not monde.appels and not textes(update)


def test_sans_proprietaire_le_bot_donne_seulement_l_identifiant(monde, monkeypatch):
    monkeypatch.setattr(reglages, "lire", lambda nom, defaut=None: None)
    u = touche(utilisateur=7)
    u.message = SimpleNamespace(reply_text=AsyncMock())
    asyncio.run(bot.accueil(u, monde.context))
    asyncio.run(bot.choix(touche(utilisateur=7), monde.context))
    assert u.message.reply_text.await_count == 1 and "7" in u.message.reply_text.await_args.args[0]
    assert not monde.appels


def test_une_seule_analyse_a_la_fois(monde, monkeypatch):
    fin, appels = threading.Event(), []
    monkeypatch.setattr(bot.graphe, "analyser", lambda league, suivi: appels.append(league) or (fin.wait(10) and "ok"))
    a, b = touche(), touche(data="spain/laliga")

    async def scenario():
        premiere = asyncio.create_task(bot.choix(a, monde.context))
        while not appels:
            await asyncio.sleep(0.01)
        await bot.choix(b, monde.context)
        fin.set()
        await premiere
    asyncio.run(scenario())
    assert appels == ["italy/serie-a"] and "déjà" in textes(b)[0]


def test_un_echec_est_annonce_puis_on_peut_redemander(monde, monkeypatch):
    def panne(league, suivi):
        raise OSError("adresse secrete")
    monkeypatch.setattr(bot.graphe, "analyser", panne)
    u = touche()
    asyncio.run(bot.choix(u, monde.context))
    assert "échoué" in textes(u)[-1] and "secrete" not in textes(u)[-1]
    assert demandes() == [("italy/serie-a", "en echec")] and not monde.context.bot_data["en_cours"]


def test_saison_trop_jeune_n_est_pas_un_echec(monde, monkeypatch):
    def jeune(league, suivi):
        raise bot.SaisonJeune("Serie A : saison trop jeune")
    monkeypatch.setattr(bot.graphe, "analyser", jeune)
    u = touche()
    asyncio.run(bot.choix(u, monde.context))
    assert textes(u)[-1] == "🌱 Serie A : saison trop jeune" and demandes() == [("italy/serie-a", "terminee")]


def test_long_message_coupe_entre_deux_lignes():
    texte = "\n".join(f"ligne {n} " + "x" * 90 for n in range(100))
    parties = bot.morceaux(texte)
    assert len(parties) > 1 and max(map(len, parties)) <= bot.LIMITE and "\n".join(parties) == texte


def test_bouton_bilan(monde, monkeypatch):
    monkeypatch.setattr(bot.bilan, "produire", lambda suivi: "le bilan")
    u = touche(data="bilan")
    asyncio.run(bot.choix(u, monde.context))
    assert textes(u)[-1] == "le bilan" and not monde.appels and not demandes()


def test_bouton_tous_les_championnats(monde, monkeypatch):
    monkeypatch.setattr(bot.meilleurs, "analyser", lambda suivi: suivi("calcul") or "les meilleurs")
    u = touche(data="tous")
    asyncio.run(bot.choix(u, monde.context))
    assert textes(u)[-1] == "les meilleurs" and not monde.appels and demandes() == [("tous", "terminee")]
    assert "tous" in [b.callback_data for ligne in bot.boutons().inline_keyboard for b in ligne]
