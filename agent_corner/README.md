# agent_corner

Un bot Telegram qui répond à une seule question pour les matchs de football du jour :
**y aura-t-il 5 corners ou moins en 1re mi-temps**, les deux équipes additionnées ?

Tu touches un championnat, il répond **OUI** ou **JE PASSE** pour chaque match, avec la raison.

Championnats : Serie A, Liga Portugal, La Liga, Premier League, La Liga 2, Grèce, Égypte, Turquie. Chacun est calculé avec ses seuls matchs.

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
- **Spécialiste :** une IA étudie toutes les 1res mi-temps de la saison d'une équipe et garde une fiche, complétée après chaque nouveau match. Chaque match y est raconté et rangé selon la place de l'adversaire (haut, milieu ou bas du classement). Les moyennes, les places et les corners selon le score sont calculés par le programme, pas par l'IA.
- **Analyste et contradicteur :** deux IA étudient le match séparément. Un juge tranche si elles ne sont pas d'accord.
- **Rien d'oublié :** le programme liste les titulaires annoncés absents et les chiffres défavorables du match. Une IA qui en oublie un doit refaire sa réponse. Si Flashscore n'a publié aucun absent pour un match, le dossier le dit, au lieu d'écrire « aucun ».
- **OUI** demande l'accord du calcul **et** du raisonnement. Une panne ne donne jamais un OUI.
- **⭐ OUI FORT :** un OUI qui dépasse d'au moins 7 points la moyenne de son championnat. C'est environ un OUI sur trois. L'étoile montre les plus solides, elle ne change aucune décision (voir ci-dessous).
- Chaque décision est enregistrée avant le coup d'envoi et n'est jamais refaite.
- **Début de saison :** pas de réponse avant environ 50 matchs joués dans le championnat, puis JE PASSE tant qu'une équipe a joué moins de 10 matchs. Sur 19 championnats rejoués, les OUI donnés plus tôt ne valaient presque pas mieux que les JE PASSE (71 % contre 68 %).
- **Bilan :** taux de réussite réel, avec les OUI forts à part, autopsie de chaque OUI raté, et notes de chaque IA (décisions justes, confiance annoncée contre réalité).
- **Leçons :** voir ci-dessous.

L'orchestration utilise [LangGraph](https://github.com/langchain-ai/langgraph) : voir `src/agent_corner/graphe.py`.

### Pourquoi « fort » à partir de 7 points ?

Deux saisons rejouées avec le calcul seul, semaine par semaine :

| | OUI forts | Autres OUI |
|---|---|---|
| Les 8 championnats du bot | 210/258 (81 %) | 413/557 (74 %) |
| 14 championnats absents du bot, pour vérifier | 400/538 (74 %) | 681/1001 (68 %) |

La différence ne se voit pas en Égypte ni en Turquie, où il y a encore peu de matchs. Un OUI fort rate quand même environ une fois sur cinq.

## Apprendre de ses erreurs

Chaque OUI raté est étudié une fois : ce qui s'est passé, pourquoi, ce que les IA ont manqué, et la leçon. Tout est rangé dans `data/lecons.md`, et **toutes les IA le lisent avant chaque décision**, quel que soit le bouton.

Une liste d'échecs peut rendre une IA trop méfiante. D'où ces règles :

- Une leçon sert à tous les championnats, mais les chiffres ne se mélangent pas : les matchs semblables sont toujours comptés dans le championnat du match du jour. Une IA lit 12 leçons au plus, les plus proches du match d'abord. Le fichier les garde toutes.
- L'autopsie choisit un **signe** connu avant le match (par exemple : l'équipe qui reçoit concède beaucoup de corners). Le programme compte combien d'anciens matchs portaient ce signe et sont quand même restés à 5 corners ou moins, puis dit si le signe est présent aujourd'hui. S'il ne l'est pas, l'IA reçoit la leçon en court : la consigne et le signe, sans l'histoire du match raté.
- Une leçon ne suffit jamais à refuser un match. Chaque IA doit écrire laquelle s'applique, avec des faits du dossier, ou « aucune ».
- La malchance est notée, sans consigne.
- Des matchs passés, refaits à l'aveugle avec les seules données d'avant ce jour-là, complètent les leçons. Ils portent la mention « rejeu de la saison » et ne comptent jamais dans le bilan.

Le bilan sépare les OUI décidés avec et sans leçons. Le juge lit aussi les notes des IA, à partir de 20 matchs terminés.

Le bouton **🔄 Mettre à jour** prépare un championnat avant l'analyse : résultats, OUI ratés, puis fiches en retard ou manquantes. Compte environ 11 minutes pour 20 fiches. S'il s'arrête en route, relance-le : il reprend où il en était.

Ce bouton fait gagner du temps, mais l'oublier ne fausse rien. Chaque analyse vérifie elle-même, avant de décider, que les résultats du championnat, ses leçons et les fiches des équipes étudiées sont à jour, et fait ce qui manque. Si une mise à jour échoue, la réponse le dit.

## Tous les championnats

Le bouton **🌍 Tous les championnats** calcule tous les championnats du jour, chacun avec ses seuls matchs. Il garde **2 OUI** du calcul, et jusqu'à **4** si les suivants le valent vraiment : ceux qui dépassent le plus la moyenne de leur championnat. Il fait imaginer leurs scénarios par deux IA.

```mermaid
flowchart LR
    A[Calcul de chaque championnat] --> B[Les meilleurs matchs, 4 au plus]
    B --> S1[Scénarios de l'IA 1]
    B --> S2[Scénarios de l'IA 2]
    S1 & S2 --> D[Le programme additionne le danger] --> R[OUI ou JE PASSE]
```

- Chaque IA travaille de son côté, **sans voir le calcul**. Elle donne une chance et des corners à cinq déroulements de la 1re mi-temps : match fermé, match équilibré, l'équipe qui reçoit pousse, le visiteur pousse, les deux poussent.
- Elle part de ce qui est vraiment arrivé dans le championnat et aux deux équipes, compté par le programme (`raisonnement/scenarios.py`).
- **Danger** = chance d'avoir 6 corners ou plus, en moyenne sur les deux IA. S'il dépasse celui d'un match ordinaire du championnat, c'est JE PASSE.
- La réponse montre chaque scénario, sa chance et le danger à surveiller.
- Ces scénarios servent à **comprendre** le match, pas à gagner plus souvent. Testés à l'aveugle sur 14 matchs passés, ils n'ont refusé aucun des 7 ratés et ont refusé 1 des 7 réussis. Les quatre experts qu'ils remplacent n'avaient pas fait mieux, pour plus d'appels.
- 4 matchs par jour au plus, souvent 1 ou 2, et parfois aucun. Un match refusé n'est pas remplacé.
- **Le 3e et le 4e match ont une barre à passer :** au moins 7 points au-dessus de la moyenne de leur championnat, comme un OUI fort. Par exemple, 80 % quand la moyenne est de 73 %.
- Pourquoi cette barre ? Sur deux saisons rejouées avec le calcul seul, dans 11 championnats absents du bot, les 3es et 4es choix du jour ont réussi à 81 % (83/103) au-dessus de la barre et à 66 % (128/193) en dessous. Dans les 8 championnats du bot, cette règle aurait réussi 311/385 (81 %), au lieu de 265/329 (81 %) avec 2 matchs au plus. C'est un indice, pas une preuve.
- Le bilan compte ces matchs à part.

## L'essai : un second calcul, pour info

À chaque analyse, un second calcul répond aussi aux matchs du jour. **Il ne décide rien**, les IA ne le voient pas, et il n'utilise pas le forfait. Sa réponse s'affiche sous chaque match avec la mention « pour info seulement ».

- **La différence :** le calcul actuel apprend l'importance de chaque critère (pression, classement…) dans un seul championnat, sur environ 500 matchs. L'essai l'apprend sur les quatre premiers championnats du bot, sur environ 2 000 matchs. Il ne répond pas pour ceux ajoutés ensuite, pour que la comparaison reste juste. Les chiffres des équipes restent comparés à leur propre championnat.
- **Sa réponse est enregistrée avant le coup d'envoi** et n'est jamais refaite, comme les vraies décisions. S'il tombe en panne, l'analyse continue.
- **Le bilan compare les deux :** leurs OUI réussis, ceux où ils sont d'accord, et les derniers matchs où ils ne le sont pas.
- **Il faut environ 200 OUI pour conclure.** À 50, le hasard seul crée environ 5 points d'écart.

Rejoués sur deux saisons (1 287 matchs), les deux calculs réussissent chacun 75 % de leurs OUI. Quand ils disent OUI tous les deux, c'est 77 % (235/305), contre 71 % (184/260) quand un seul le dit. Cet écart n'est pas prouvé.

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

Il t'écrit de lui-même :

- **au démarrage**, pour confirmer qu'il tourne et que Claude est connecté ;
- **une fois par jour**, si la connexion à Claude est perdue ou se termine dans les 10 jours, avec la marche à suivre.

Pendant une demande, il dit en clair ce qui bloque : limite du forfait, connexion perdue, Flashscore injoignable. Si l'ordinateur est éteint ou sans Internet, il ne peut pas prévenir.

## Commandes

Avec le Python du projet (`.venv\Scripts\python` sous Windows) :

| Commande | Ce qu'elle fait |
|---|---|
| `python -m agent_corner bot` | Lance le bot Telegram |
| `python -m agent_corner analyser "Serie A"` | Analyse complète des matchs du jour |
| `python -m agent_corner tous` | Les meilleurs matchs du jour, 4 au plus, étudiés par scénarios |
| `python -m agent_corner fiches "Serie A"` | Prépare ou met à jour les fiches de toutes les équipes |
| `python -m agent_corner fiches "Premier League" Chelsea Arsenal` | Seulement les équipes nommées |
| `python -m agent_corner maj "Serie A"` | Résultats, leçons et fiches en retard (bouton 🔄) |
| `python -m agent_corner bilan` | Résultats réels, autopsies et notes des IA |
| `python -m agent_corner calcul "Serie A"` | Calcul seul, sans IA |

La première demande d'un championnat télécharge deux saisons, ce qui prend plusieurs minutes. Ensuite, seuls les nouveaux matchs sont téléchargés.

## Ajouter un championnat

Un championnat s'ajoute dans `CHAMPIONNATS` (`src/agent_corner/reglages.py`), avec son adresse Flashscore. **Teste-le d'abord sur le passé :** le calcul ne marche pas partout.

Le 31/12/2026, 17 championnats ont été rejoués sur deux saisons avec le calcul seul, semaine par semaine. Quatre ont été gardés :

| Championnat | OUI réussis | JE PASSE à 5 corners ou moins |
|---|---|---|
| Égypte | 69/85 (81 %) | 116/157 (74 %) |
| Grèce | 45/56 (80 %) | 76/111 (68 %) |
| Turquie | 67/87 (77 %) | 111/165 (67 %) |
| La Liga 2 | 112/150 (75 %) | 208/296 (70 %) |

Avec eux, et 2 matchs par jour au plus, le bouton 🌍 aurait réussi 265/329 (80,5 %) sur 189 jours, au lieu de 186/234 (79,5 %) sur 137 jours. Ces chiffres sont un peu flatteurs, car ce sont les meilleurs parmi 17. En Ligue 1, au contraire, les OUI ont fait moins bien (65 %) que les JE PASSE (70 %) : elle n'est pas dans le bot.

Flashscore ne publie presque pas de commentaires pour ces quatre championnats, donc pas la minute des corners. Leurs fiches d'équipe sont moins détaillées.

## Changer d'IA

Chaque rôle se règle dans `.env`, sous la forme `fournisseur:modele`. Voir `.env.example`.

| Rôle | IA par défaut | Effort |
|---|---|---|
| Fiches d'équipe | Sonnet 5.6 | normal (`medium`) |
| Premier avis : analyste, ou 1re IA à scénarios | Opus 5.6 | Extra (`xhigh`) |
| Deuxième avis : contradicteur, ou 2e IA à scénarios | Sonnet 5.6 | normal (`medium`) |
| Juge et autopsie | Opus 5.6 | Extra (`xhigh`) |

Pourquoi un effort normal ? Sur 14 matchs passés, refaits à l'aveugle, Sonnet 5.6 en effort normal décide comme les IA en effort Extra 13 fois sur 14. Aucune des IA testées, même la plus chère, n'a évité un seul des 7 matchs ratés : c'est le calcul qui trie. Les fiches étaient la plus grosse dépense du bot : leur mise à jour coûte ainsi environ deux fois moins. Une fiche créée de zéro par Sonnet est en revanche plus courte que celles d'Opus. Pour un nouveau championnat, tu peux remettre Opus le temps de les créer (`IA_SPECIALISTE` et `REFLEXION`).

Fournisseurs : `abonnement` (Claude Code, sans clé), `claude`, `openai`, `deepseek`, `deepinfra` (avec une clé, facturés à l'usage).

## Où sont les données

Matchs, fiches, décisions et bilans sont dans `data/corner.db`, une base SQLite locale. Elle n'est **jamais** publiée, comme `.env`. Pense à la sauvegarder. `AGENT_CORNER_DATA` permet de la placer ailleurs.

## À faire

Le bot tourne aujourd'hui sur un PC. Pour l'héberger sur un serveur (Render, par exemple), PC éteint :

- [ ] **Installer Claude Code** sur le serveur.
- [ ] **Créer un jeton** avec `claude setup-token`. Il dure un an et demande un forfait payant. Il se met dans les réglages secrets du serveur, jamais dans le dépôt.
- [ ] **Adapter le code :** aujourd'hui, `raisonnement/ia.py` ignore volontairement ce jeton (`CLAUDE_CODE_OAUTH_TOKEN`).
- [ ] **Un disque permanent**, ou une base comme PostgreSQL, pour ne pas perdre la base et les fiches à chaque redémarrage.
- [ ] **Un service toujours allumé :** le bot doit écouter Telegram en continu.

Le forfait convient à un usage individuel. Pour ouvrir le bot à d'autres personnes, il faut une clé API, facturée à l'usage ([conditions](https://code.claude.com/docs/en/legal-and-compliance)).

## Tests

```
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

Ils n'utilisent ni réseau ni IA.

## Crédits

La lecture de Flashscore vient de [flashscore-scraper](https://github.com/omkarcloud/flashscore-scraper), sous licence MIT (`src/agent_corner/flashscore_scraper/LICENSE`).
