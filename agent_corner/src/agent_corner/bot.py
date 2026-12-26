"""Le bot Telegram : un bouton par championnat, un pour tous, un pour le bilan, puis la reponse.

Le bot interroge Telegram (aucun port ouvert) et n'obeit qu'a TELEGRAM_UTILISATEUR.
Une seule analyse a la fois ; elle tourne a part pour que le bot reste joignable.
"""
import asyncio
import logging
import time
from contextlib import closing

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import Conflict, InvalidToken, TelegramError
from telegram.ext import Application, CallbackQueryHandler, MessageHandler, filters

from . import base, bilan, decisions, graphe, meilleurs, reglages

log = logging.getLogger(__name__)
LIMITE = 4000         # Telegram refuse un message de plus de 4096 caracteres
CHOIX = "Quel championnat ? J'analyse seulement les matchs d'aujourd'hui."
TOUS = "Tous les championnats"


def boutons():
    b = [InlineKeyboardButton(nom, callback_data=cle) for cle, nom in reglages.CHAMPIONNATS.items()]
    return InlineKeyboardMarkup([b[i:i + 2] for i in range(0, len(b), 2)]
                                + [[InlineKeyboardButton(f"🌍 {TOUS}", callback_data="tous")],
                                   [InlineKeyboardButton("📊 Bilan", callback_data="bilan")]])


def morceaux(texte):
    """Coupe un long texte entre deux lignes."""
    out = [""]
    for ligne in texte.split("\n"):
        ligne = ligne[:LIMITE]
        if len(out[-1]) + len(ligne) + 1 > LIMITE:
            out.append("")
        out[-1] += ("\n" if out[-1] else "") + ligne
    return out


def noter(championnat, etat, duree):
    with closing(base.connect()) as con:
        con.execute("INSERT INTO demandes (league, le, etat, duree_s) VALUES (?,?,?,?)",
                    (championnat, decisions.maintenant(), etat, round(duree)))
        con.commit()


async def autorise(update):
    """Vrai pour le proprietaire. Tant qu'il n'est pas regle, le bot donne seulement l'identifiant."""
    proprietaire = reglages.lire("TELEGRAM_UTILISATEUR")
    if not update.effective_user or not update.effective_chat or update.effective_chat.type != "private":
        return False
    if not proprietaire and update.message:
        await update.message.reply_text(f"Ton identifiant Telegram : {update.effective_user.id}\n"
                                        "Ajoute cette ligne dans .env, puis relance le bot :\n"
                                        f"TELEGRAM_UTILISATEUR={update.effective_user.id}")
    return str(update.effective_user.id) == proprietaire


async def accueil(update, context):
    if await autorise(update):
        await update.message.reply_text(CHOIX, reply_markup=boutons())


async def choix(update, context):
    q = update.callback_query
    if not await autorise(update):
        return
    await q.answer()
    nom, chat = {**reglages.CHAMPIONNATS, "tous": TOUS, "bilan": "Bilan"}.get(q.data), update.effective_chat
    if not nom:
        return
    if context.bot_data.get("en_cours"):
        await chat.send_message(f"Je travaille déjà : {context.bot_data['en_cours']}. Attends sa réponse, puis redemande {nom}.")
        return
    context.bot_data["en_cours"] = nom        # aucun `await` depuis la verification : deux touches ne lancent jamais deux analyses
    debut, etat, texte = time.monotonic(), "en echec", None
    try:
        suivi = await chat.send_message(f"⏳ {nom} : je commence…")
        boucle = asyncio.get_running_loop()

        def dire(etape):                      # appele depuis l'autre fil
            asyncio.run_coroutine_threadsafe(montrer(suivi, f"⏳ {nom} : {etape}"), boucle)
        if q.data == "bilan":
            texte = await asyncio.to_thread(bilan.produire, suivi=dire)
        elif q.data == "tous":
            texte = await asyncio.to_thread(meilleurs.analyser, suivi=dire)
        else:
            dire("je télécharge les derniers matchs…")
            texte = await asyncio.to_thread(graphe.analyser, q.data, suivi=dire)
        etat = "terminee"
        await montrer(suivi, f"✔️ {nom} : terminé.")
    except Exception as e:
        log.error("%s : %s", nom, type(e).__name__)
        texte = texte or f"⚠️ {nom} : la demande a échoué ({type(e).__name__}).\nRien n'est perdu : redemande plus tard."
    finally:
        context.bot_data["en_cours"] = None
        if q.data != "bilan":
            await asyncio.to_thread(noter, q.data, etat, time.monotonic() - debut)
    parties = morceaux(texte)
    for i, partie in enumerate(parties):
        await chat.send_message(partie, reply_markup=boutons() if i == len(parties) - 1 else None)


async def montrer(message, texte):
    """Le suivi est un confort : s'il echoue, l'analyse continue."""
    try:
        await message.edit_text(texte)
    except TelegramError:
        pass


async def erreur(update, context):
    if isinstance(context.error, Conflict):
        log.error("Le bot est deja lance ailleurs : ferme l'autre fenetre.")
    else:                                     # pas le texte complet : il peut contenir l'adresse avec le jeton
        log.error("Telegram : %s", type(context.error).__name__)


def construire(jeton, **options):
    b = Application.builder().token(jeton)
    for nom, valeur in options.items():
        b = getattr(b, nom)(valeur)
    app = b.build()
    app.add_handler(CallbackQueryHandler(choix, block=False))
    app.add_handler(MessageHandler(filters.ALL & filters.UpdateType.MESSAGE, accueil))
    app.add_error_handler(erreur)
    return app


def lancer():
    logging.getLogger("httpx").setLevel(logging.WARNING)      # ses lignes contiennent le jeton
    jeton = reglages.lire("TELEGRAM_JETON")
    if not jeton:
        raise ValueError(f"Jeton absent : ajoute TELEGRAM_JETON=... dans {reglages.RACINE / '.env'}")
    reglages.mode(), reglages.reflexion()                     # un reglage faux se voit au demarrage
    print("Le bot demarre. Laisse cette fenetre ouverte ; Ctrl+C pour l'arreter.", flush=True)
    try:
        construire(jeton).run_polling(allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY], drop_pending_updates=True)
    except InvalidToken:
        raise ValueError("Telegram refuse le jeton : verifie TELEGRAM_JETON dans .env") from None
