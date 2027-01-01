"""Le bot Telegram : un bouton par championnat, un pour tous, le bilan et la mise a jour, puis la reponse.

Le bot interroge Telegram (aucun port ouvert) et n'obeit qu'a TELEGRAM_UTILISATEUR.
Une seule analyse a la fois ; elle tourne a part pour que le bot reste joignable.
"""
import asyncio
import logging
import time
from contextlib import closing
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import Conflict, InvalidToken, TelegramError
from telegram.ext import Application, CallbackQueryHandler, MessageHandler, filters

from . import alertes, base, bilan, decisions, graphe, meilleurs, mise_a_jour, reglages
from .calcul.prediction import SaisonJeune

log = logging.getLogger(__name__)
LIMITE = 4000         # Telegram refuse un message de plus de 4096 caracteres
CHOIX = "Quel championnat ? J'analyse seulement les matchs d'aujourd'hui."
TOUS = "Tous les championnats"
MAJ = "Mettre à jour"
CHOIX_MAJ = ("Quel championnat mettre à jour ? Je télécharge les résultats, j'étudie les OUI ratés et je refais les fiches en "
             "retard. Cela utilise ton forfait : fais-le plusieurs heures avant une analyse.")
VEILLE, MATIN = 3600, 9      # verification toutes les heures ; au plus une alerte par jour, a partir de 9 h


def championnats(prefixe=""):
    b = [InlineKeyboardButton(nom, callback_data=prefixe + cle) for cle, nom in reglages.CHAMPIONNATS.items()]
    return [b[i:i + 2] for i in range(0, len(b), 2)]


def boutons():
    return InlineKeyboardMarkup(championnats() + [[InlineKeyboardButton(f"🌍 {TOUS}", callback_data="tous")],
                                                  [InlineKeyboardButton("📊 Bilan", callback_data="bilan"),
                                                   InlineKeyboardButton(f"🔄 {MAJ}", callback_data="maj")]])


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
    chat = update.effective_chat
    if q.data == "maj":
        await chat.send_message(CHOIX_MAJ, reply_markup=InlineKeyboardMarkup(championnats("maj:")))
        return
    analyses = {**reglages.CHAMPIONNATS, "tous": TOUS}
    nom = {**analyses, "bilan": "Bilan", **{f"maj:{c}": f"Mise à jour {n}" for c, n in reglages.CHAMPIONNATS.items()}}.get(q.data)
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
        elif q.data.startswith("maj:"):
            texte = await asyncio.to_thread(mise_a_jour.produire, q.data[4:], suivi=dire)
        elif q.data == "tous":
            texte = await asyncio.to_thread(meilleurs.analyser, suivi=dire)
        else:
            dire("je télécharge les derniers matchs…")
            texte = await asyncio.to_thread(graphe.analyser, q.data, suivi=dire)
        etat = "terminee"
        await montrer(suivi, f"✔️ {nom} : terminé.")
    except SaisonJeune as e:
        etat, texte = "terminee", f"🌱 {e}"
        await montrer(suivi, f"✔️ {nom} : terminé.")
    except Exception as e:
        log.error("%s : %s", nom, type(e).__name__)
        texte = texte or f"⚠️ {nom} : la demande a échoué.\n{alertes.expliquer(e)}\nRien n'est perdu : redemande plus tard."
    finally:
        context.bot_data["en_cours"] = None
        if q.data in analyses:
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


async def prevenir(app, texte, **options):
    """Ecrit au proprietaire sans qu'il ait rien demande ; Faux si le message n'est pas parti."""
    proprietaire = reglages.lire("TELEGRAM_UTILISATEUR")
    if not proprietaire:
        return False
    try:
        await app.bot.send_message(proprietaire, texte, **options)
        return True
    except TelegramError as e:
        log.error("alerte non envoyee : %s", type(e).__name__)
        return False


async def demarrer(app):
    etat = await asyncio.to_thread(alertes.connexion)
    await prevenir(app, alertes.demarrage(*etat, datetime.now().astimezone()), reply_markup=boutons())
    app.bot_data["veille"] = asyncio.create_task(veiller(app, datetime.now().date()))


async def veiller(app, fait):
    """Previent une fois par jour si la connexion a Claude est perdue ou bientot finie. `fait` : dernier jour verifie."""
    while True:
        await asyncio.sleep(VEILLE)
        maintenant = datetime.now().astimezone()
        if maintenant.date() == fait or maintenant.hour < MATIN:
            continue
        try:
            etat, fin = await asyncio.to_thread(alertes.connexion)
            texte = alertes.sur_connexion(etat, fin, maintenant)
            if etat != "inconnue" and (not texte or await prevenir(app, texte)):
                fait = maintenant.date()          # sinon, nouvel essai dans une heure
        except Exception as e:                    # la veille ne doit jamais s'arreter
            log.error("veille : %s", type(e).__name__)


async def arreter(app):
    if veille := app.bot_data.pop("veille", None):
        veille.cancel()


async def erreur(update, context):
    if isinstance(context.error, Conflict):
        log.error("Le bot est deja lance ailleurs : ferme l'autre fenetre.")
    else:                                     # pas le texte complet : il peut contenir l'adresse avec le jeton
        log.error("Telegram : %s", type(context.error).__name__)


def construire(jeton, **options):
    b = Application.builder().token(jeton).post_init(demarrer).post_shutdown(arreter)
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
