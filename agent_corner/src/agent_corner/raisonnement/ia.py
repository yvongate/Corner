"""Envoie des messages a une IA et recupere son texte. L'IA est interchangeable : "fournisseur:modele".

"abonnement" n'a pas de cle : il passe par Claude Code (claude -p) connecte au compte
Claude, et compte dans les limites du forfait. Les autres lisent leur cle dans
l'environnement ou dans .env ; elle n'est jamais affichee ni enregistree.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import reglages

# nom : (adresse, variable de la cle), au format "chat completions"
FOURNISSEURS = {
    "abonnement": (None, None),
    "claude": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "deepinfra": ("https://api.deepinfra.com/v1/openai", "DEEPINFRA_API_KEY"),
}
EN_MEME_TEMPS = threading.BoundedSemaphore(3)    # appels simultanes, tous matchs confondus
JOURNAL = threading.Lock()
EPUISE = re.compile(r"hit your\b.*\blimit|(usage|session|weekly|5-hour|daily) limit|limit (was )?reached|out of (extra )?usage", re.I)
DECONNECTE = re.compile(r"not logged in|run /login|login (has )?expired|login reached its time limit"
                        r"|oauth token .*(expired|revoked)|invalid authentication credentials", re.I)
RECONNEXION = "ouvre un terminal, tape claude, puis /login"
REPOS = 60           # secondes sans nouvel appel apres une limite atteinte
_limite = {"quand": None, "texte": ""}


class ErreurIA(RuntimeError):
    """L'IA n'a pas donne de reponse utilisable."""


class ArretIA(ErreurIA):
    """Inutile d'essayer les appels suivants."""


class LimiteForfait(ArretIA):
    def __str__(self):
        return f"Limite de ton forfait Claude atteinte, attends la remise à zéro ({super().__str__()})."


class ConnexionPerdue(ArretIA):
    def __str__(self):
        return f"Claude n'est plus connecté : {RECONNEXION}."


def _refuser(texte, nom="IA"):
    """L'erreur qui convient a un refus de Claude Code."""
    if DECONNECTE.search(texte):
        return ConnexionPerdue(texte)
    if EPUISE.search(texte):
        _limite.update(quand=time.monotonic(), texte=texte)
        return LimiteForfait(texte)
    return ErreurIA(f"{nom} : {texte}")


def environnement():
    """Sans ces variables, Claude Code n'herite pas d'une session ouverte et ne facture jamais une cle API."""
    return {k: v for k, v in os.environ.items()
            if k == "CLAUDE_CONFIG_DIR" or not k.upper().startswith(("ANTHROPIC", "CLAUDE"))}


class IA:
    def __init__(self, nom, reflexion=None):
        self.reflexion = reflexion or reglages.reflexion()
        fournisseur, _, self.modele = nom.partition(":")
        if fournisseur not in FOURNISSEURS or not self.modele:
            raise ErreurIA(f"IA inconnue : {nom}. Format : fournisseur:modele, avec {', '.join(FOURNISSEURS)}")
        self.nom = nom
        self.adresse, variable = FOURNISSEURS[fournisseur]
        self.cle = reglages.lire(variable) if variable else None
        if variable and not self.cle:
            raise ErreurIA(f"Cle absente : ajoute {variable}=... dans {reglages.RACINE / '.env'}")

    def demander(self, messages):
        with EN_MEME_TEMPS:
            if not self.adresse and _limite["quand"] is not None and time.monotonic() - _limite["quand"] < REPOS:
                raise LimiteForfait(_limite["texte"])
            return self._api(messages) if self.adresse else self._claude_code(messages)

    def _noter(self, fin, usage):
        """Garde la trace de chaque appel, meme si la reponse est refusee ensuite."""
        ligne = json.dumps({"le": time.strftime("%Y-%m-%d %H:%M:%S"), "ia": self.nom, "fin": fin, "usage": usage})
        with JOURNAL, open(reglages.DATA / "couts_ia.jsonl", "a", encoding="utf-8") as f:
            print(ligne, file=f)

    def _claude_code(self, messages):
        """Un appel neuf : ni outils, ni memoire, ni projet ; seulement les messages."""
        exe = shutil.which("claude")
        if not exe:
            raise ErreurIA("Claude Code (commande claude) est introuvable")
        env = {**environnement(), "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
        texte = "\n\n".join([messages[1]["content"]] + [
            ("Ta reponse precedente :\n" if m["role"] == "assistant" else "") + m["content"] for m in messages[2:]])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as vide, tempfile.TemporaryDirectory() as autre:
            consignes = Path(autre) / "consignes.md"
            consignes.write_text(messages[0]["content"], encoding="utf-8")
            try:
                r = subprocess.run(
                    [exe, "-p", "--model", self.modele, "--effort", self.reflexion, "--system-prompt-file", str(consignes),
                     "--tools", "", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
                     "--output-format", "json"],
                    input=texte, capture_output=True, encoding="utf-8", cwd=vide, env=env, timeout=1800)
            except subprocess.TimeoutExpired:
                raise ErreurIA(f"{self.nom} : pas de reponse apres 30 minutes") from None
        try:
            data = json.loads(r.stdout)
        except json.JSONDecodeError:
            raise _refuser((r.stderr or r.stdout).strip()[:300] or "reponse vide", self.nom) from None
        self._noter(data.get("subtype"), {**(data.get("usage") or {}), "modeles": data.get("modelUsage"),
                                          "equivalent_api": data.get("total_cost_usd")})
        if data.get("is_error"):       # limite du forfait atteinte, connexion expiree...
            raise _refuser(str(data.get("result"))[:300], self.nom)
        return data.get("result") or ""

    def _api(self, messages, essais=4):
        corps = json.dumps({"model": self.modele, "messages": messages}).encode()
        for n in range(essais):
            demande = urllib.request.Request(self.adresse + "/chat/completions", corps, {
                "Authorization": f"Bearer {self.cle}", "Content-Type": "application/json",
                "User-Agent": "agent-corner"})
            try:
                with urllib.request.urlopen(demande, timeout=600) as r:
                    data = json.load(r)
                choix = data["choices"][0]
                self._noter(choix.get("finish_reason"), data.get("usage") or {})
                return choix["message"]["content"] or ""
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise ErreurIA(f"{self.nom} : cle refusee ({e.code})") from None
                if e.code not in (408, 409, 429) and e.code < 500:
                    detail = e.read().decode(errors="replace")[:300].replace(self.cle, "***")
                    raise ErreurIA(f"{self.nom} : erreur {e.code} : {detail}") from None
                erreur = f"erreur {e.code}"
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
                erreur = type(e).__name__
            if n < essais - 1:
                time.sleep(5 * 2 ** n)
        raise ErreurIA(f"{self.nom} ne repond pas ({erreur})")
