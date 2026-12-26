# agent_corner

Un bot Telegram qui répond à une seule question pour les matchs de football du jour :
**y aura-t-il 5 corners ou moins en 1re mi-temps**, les deux équipes additionnées ?

Tu touches un championnat, il répond **OUI** ou **JE PASSE** pour chaque match, avec la raison.

Championnats : Serie A, Liga Portugal, La Liga, Premier League. Chacun est calculé avec ses seuls matchs.

> Ce projet étudie des statistiques. Il se trompe régulièrement et ne garantit aucun gain.

## Comment il décide

```mermaid
flowchart LR
    A[Collecte Flashscore] --> B[Calcul statistique]
    B -->|pas assez sûr| P[JE PASSE]
    B -->|OUI du calcul| F[Fiches des 2 équipes]
    F --> C[Analyste]
    F --> D[Contradicteur]
    C --> E{D'accord ?}
    D --> E
    E -->|oui| R[OUI ou JE PASSE]
    E -->|non| J[Juge] --> R
```

- **Calcul :** probabilité tirée de la saison en cours et de la précédente. Il retient environ un match sur trois.
- **Spécialiste :** une IA étudie toutes les 1res mi-temps de la saison d'une équipe et garde une fiche, complétée après chaque nouveau match.
- **Analyste et contradicteur :** deux IA étudient le match séparément. Un juge tranche si elles ne sont pas d'accord.
- **OUI** demande l'accord du calcul **et** du raisonnement. Une panne ne donne jamais un OUI.
- Chaque décision est enregistrée avant le coup d'envoi et n'est jamais refaite.
- **Bilan :** taux de réussite réel, et autopsie de chaque OUI raté.

L'orchestration utilise [LangGraph](https://github.com/langchain-ai/langgraph) : voir `src/agent_corner/graphe.py`.

## Installer

Il faut Python 3.12 ou plus. Par défaut, il faut aussi [Claude Code](https://claude.com/claude-code) installé et connecté à un compte Claude.

```
git clone https://github.com/yvongate/Corner.git
cd Corner/agent_corner
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e .
copy .env.example .env
```

Sous Linux ou macOS : `python3.12 -m venv .venv`, `.venv/bin/python` et `cp`.

## Régler le bot

1. Dans Telegram, demande un bot à **@BotFather** et copie le jeton dans `.env`, après `TELEGRAM_JETON=`.
2. Lance le bot : double-clic sur `lancer_bot.bat`, ou `python -m agent_corner bot`.
3. Écris-lui : il te donne ton identifiant. Copie-le dans `.env`, après `TELEGRAM_UTILISATEUR=`.
4. Envoie `/start`.

Le bot n'obéit qu'à cet identifiant. Il marche tant que la fenêtre est ouverte.

## Commandes

Avec le Python du projet (`.venv\Scripts\python` sous Windows) :

| Commande | Ce qu'elle fait |
|---|---|
| `python -m agent_corner bot` | Lance le bot Telegram |
| `python -m agent_corner analyser "Serie A"` | Analyse complète des matchs du jour |
| `python -m agent_corner fiches "Serie A"` | Prépare ou met à jour les fiches de toutes les équipes |
| `python -m agent_corner bilan` | Résultats réels et autopsies |
| `python -m agent_corner calcul "Serie A"` | Calcul seul, sans IA |

La première demande d'un championnat télécharge deux saisons, ce qui prend plusieurs minutes. Ensuite, seuls les nouveaux matchs sont téléchargés.

## Changer d'IA

Chaque rôle se règle dans `.env`, sous la forme `fournisseur:modele`. Voir `.env.example`.
Fournisseurs : `abonnement` (Claude Code, sans clé), `claude`, `openai`, `deepseek`, `deepinfra` (avec une clé, facturés à l'usage).

## Où sont les données

Matchs, fiches, décisions et bilans sont dans `data/corner.db`, une base SQLite locale. Elle n'est **jamais** publiée, comme `.env`. Pense à la sauvegarder. `AGENT_CORNER_DATA` permet de la placer ailleurs.

## À faire

Le bot tourne aujourd'hui sur un PC. Pour l'héberger sur un serveur (Render, par exemple) :

- [ ] **Garder les données :** un disque permanent, ou une base comme PostgreSQL. Sans cela, elles sont perdues à chaque redémarrage.
- [ ] **Un service toujours allumé :** le bot doit écouter Telegram en continu.
- [ ] **La connexion à Claude :** sur un PC, le bot utilise Claude Code connecté à un compte. Sur un serveur, il faudra adapter ce point ou passer à une clé API, facturée à l'usage.

## Tests

```
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

Ils n'utilisent ni réseau ni IA.

## Crédits

La lecture de Flashscore vient de [flashscore-scraper](https://github.com/omkarcloud/flashscore-scraper), sous licence MIT (`src/agent_corner/flashscore_scraper/LICENSE`).
