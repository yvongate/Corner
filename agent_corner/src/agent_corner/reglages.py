"""Reglages du projet. Rien de secret ici : les cles vont dans .env."""
import os
from pathlib import Path

RACINE = Path(__file__).parents[2]
DATA = Path(os.environ.get("AGENT_CORNER_DATA") or RACINE / "data")

# Chaque championnat est calcule avec ses seuls matchs.
CHAMPIONNATS = {
    "italy/serie-a": "Serie A",
    "portugal/liga-portugal": "Liga Portugal",
    "spain/laliga": "La Liga",
    "england/premier-league": "Premier League",
    # Ajoutes le 31/12/2026 : les meilleurs des 15 championnats essayes sur deux saisons (voir README).
    "spain/laliga2": "La Liga 2",
    "greece/super-league": "Grèce",
    "egypt/premier-league": "Égypte",
    "turkey/super-lig": "Turquie",
}

# Une IA par role, "fournisseur:modele". Se change dans .env (IA_ANALYSTE=..., MODE=simple).
ROLES = {
    "specialiste": "abonnement:claude-sonnet-5-6",
    "analyste": "abonnement:claude-opus-5-6",
    "contradicteur": "abonnement:claude-sonnet-5-6",
    "juge": "abonnement:claude-opus-5-6",
    "autopsie": "abonnement:claude-opus-5-6",
    # Bouton « Tous les championnats » : deux IA imaginent les scenarios du match.
    "scenarios_1": "abonnement:claude-opus-5-6",
    "scenarios_2": "abonnement:claude-sonnet-5-6",
}
SCENARIOS = ["scenarios_1", "scenarios_2"]

# Effort de reflexion : Extra, sauf pour ces roles. Teste le 31/12/2026 pour menager le forfait : memes decisions
# sur 13 matchs passes sur 14, et des mises a jour de fiches deux fois moins cheres. Une fiche creee de zero est plus courte.
EFFORT, EFFORTS = "xhigh", {"specialiste": "medium", "contradicteur": "medium", "scenarios_2": "medium"}


def lire(nom, defaut=None):
    """Un reglage de l'environnement, sinon du fichier .env."""
    if os.environ.get(nom):
        return os.environ[nom]
    fichier = RACINE / ".env"
    for ligne in fichier.read_text(encoding="utf-8-sig").splitlines() if fichier.exists() else []:
        cle, _, valeur = ligne.partition("=")
        if cle.strip() == nom and valeur.strip():
            return valeur.strip().strip("'\"")
    return defaut


def ia(role):
    return lire(f"IA_{role.upper()}", ROLES[role])


def mode():
    m = lire("MODE", "profond")
    if m not in ("simple", "profond"):
        raise ValueError(f"MODE doit etre simple ou profond, pas {m}")
    return m


def reflexion(role=None):
    """Niveau de reflexion des IA de l'abonnement. REFLEXION remplace celui de tous les roles, sauf les scenarios."""
    prevu = EFFORTS.get(role, EFFORT)
    r = prevu if role in SCENARIOS else lire("REFLEXION", prevu)
    if r not in ("low", "medium", "high", "xhigh", "max"):
        raise ValueError(f"REFLEXION doit etre low, medium, high, xhigh ou max, pas {r}")
    return r


def championnat(texte):
    """Accepte "Serie A", "serie-a" ou "italy/serie-a"."""
    simple = lambda t: t.lower().replace(" ", "").replace("-", "")
    for cle, nom in CHAMPIONNATS.items():
        if simple(texte) in (simple(cle), simple(cle.split("/")[1]), simple(nom)):
            return cle
    raise ValueError(f"Championnat inconnu : {texte}. Choix : {', '.join(CHAMPIONNATS.values())}")
