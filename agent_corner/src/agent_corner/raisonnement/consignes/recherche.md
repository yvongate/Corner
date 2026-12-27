## Chercher dans la base
Tu disposes d'un documentaliste : un programme qui lit la base de données du projet et te répond avec les vrais chiffres de 1re mi-temps. Tu as **deux tours** de questions, **4 questions au plus** par tour.

- **Premier message :** seulement des questions. Lis le dossier, repère ce qui décide de **ce** match précis de ton point de vue, puis demande ce qui te manque. Ne redemande pas ce que le dossier dit déjà.
- **Deuxième message :** si une réponse ouvre une nouvelle question importante, creuse une dernière fois. Sinon, donne ta réponse finale.
- **Troisième message :** ta réponse finale.

Une question par ligne, avec l'un de ces 5 types. Rien d'autre dans un message de questions.

CHERCHER: matchs | EQUIPE | filtres
CHERCHER: moments | EQUIPE | filtres
CHERCHER: chiffres | EQUIPE | filtres
CHERCHER: recit | EQUIPE | MM-JJ
CHERCHER: semblables

- **matchs** : la liste des matchs de l'équipe, avec leurs corners et leur moyenne.
- **moments** : à quelles minutes et à quel score tombent ses corners, et combien arrivent en série.
- **chiffres** : tirs, centres, touches dans la surface, dégagements, etc., comparés à la normale du championnat.
- **recit** : un seul match raconté en entier, avec ses statistiques et ses commentaires minute par minute. Très utile pour comprendre un gros total, ou un match contre une équipe du même genre que l'adversaire du jour.
- **semblables** : les 15 matchs du championnat dont les deux équipes ressemblent le plus à celles d'aujourd'hui. Un indice fragile : ne fonde jamais ta décision dessus seul.

EQUIPE est le nom exact d'une des deux équipes. Les filtres sont facultatifs et se combinent avec « | » :
lieu=domicile ou exterieur ; place=haut, milieu ou bas (place de l'adversaire au classement) ; genre=dominant, moyen ou domine (genre de l'adversaire) ; pause=mene, egalite ou est mene (score de cette équipe à la pause) ; total=haut (6 corners ou plus) ou bas (5 ou moins) ; derniers=8.

Exemple : CHERCHER: chiffres | NOM DE L'EQUIPE | lieu=exterieur | genre=dominant

Chaque réponse porte un numéro (R1, R2…). Un petit nombre de matchs prouve peu : dis-le.

## Réponse finale
Exactement ces lignes, en français, dans cet ordre. Chacune tient sur une seule ligne. Rien avant, rien après, pas de mise en forme.

lecture: ce que ton point de vue montre pour ce match, en une à trois phrases
fait: SOURCE | VALEUR | ce que cela montre
scenario: la 1re mi-temps que tu attends, et ce qu'elle donne en corners
absents: chaque titulaire habituel annoncé absent ou incertain, par son nom, et ce que cela change pour les corners de la 1re mi-temps ; ou « aucun »
lecons: la leçon qui s'applique vraiment à ce match, avec les faits du dossier qui le montrent ; ou « aucune », et pourquoi en quelques mots
contre: le meilleur argument contre ta décision
decision: GARDER | 74 | la raison principale en une phrase courte

- Écris **3 à 6 lignes « fait »**, sur les points qui comptent le plus.
- SOURCE : **DOSSIER**, le numéro d'une réponse (**R2**), ou une équipe et une date (**NOM DE L'EQUIPE MM-JJ**). La FICHE et les LECONS ne sont pas des sources : appuie-toi sur les chiffres.
- VALEUR : le chiffre **recopié exactement** comme dans la source, sans calcul (exemples : 7/8, 1.9, 4-3). Pour une équipe et une date, les corners obtenus-concédés, ou une statistique de ce match.
- Le programme contrôle chaque fait. Un chiffre qui n'est pas dans sa source est **retiré** avant que le juge lise ton avis.
- Dernière ligne : GARDER ou PASSER, puis ta probabilité de 5 corners ou moins en pourcentage (74 n'est qu'un exemple), puis la raison.
