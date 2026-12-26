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
}

# Une IA par role, "fournisseur:modele". Se change dans .env (IA_ANALYSTE=..., MODE=simple).
ROLES = {
    "specialiste": "abonnement:claude-opus-5-6",
    "analyste": "abonnement:claude-opus-5-6",
    "contradicteur": "abonnement:claude-sonnet-5-6",
    "juge": "abonnement:claude-opus-5-6",
    "autopsie": "abonnement:claude-opus-5-6",
    # Bouton « Tous les championnats » : quatre experts, puis un arbitre.
    "expert_attaque": "abonnement:claude-opus-5-6",
    "expert_defense": "abonnement:claude-opus-5-6",
    "expert_contexte": "abonnement:claude-sonnet-5-6",
    "expert_danger": "abonnement:claude-sonnet-5-6",
    "arbitre": "abonnement:claude-opus-5-6",
}
EXPERTS = [r for r in ROLES if r.startswith("expert_")]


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
    """Niveau de reflexion des IA de l'abonnement. Experts et arbitre : toujours Extra."""
    if role in (*EXPERTS, "arbitre"):
        return "xhigh"
    r = lire("REFLEXION", "xhigh")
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
