# Bonnes pratiques consolidées

Sources : Anthropic (best practices, Claude Code, Enterprise), agentskills.io, superpowers `writing-skills`, Schmid, Arize/SkillsBench, Destefanis. Ce qui contredit la doc officielle a été arbitré en sa faveur.

## Sommaire
1. Matière première
2. Ce qu'on écrit, ce qu'on coupe
3. Degrés de liberté
4. Choisir la forme d'une consigne selon l'échec
5. Structure et divulgation progressive
6. Workflows, checklists, boucles de rétroaction
7. Scripts
8. Langue et multilinguisme
9. Taille et nombre de skills

## 1. Matière première
- Pars d'une **tâche réelle** menée avec l'agent, puis extrais : étapes gagnantes, corrections, formats, contexte fourni.
- Ou synthétise des **artefacts du projet** : runbooks, guides de style, commentaires de revue, incidents, schémas d'API. Ce matériau spécifique bat n'importe quel article générique.
- Le modèle rédige, l'expert et les evals décident. Les skills générés sans expertise font en moyenne **8 à 11 points de moins** que pas de skill (SkillsBench).

## 2. Ce qu'on écrit, ce qu'on coupe
- **Test de chaque phrase** : « l'agent se tromperait-il sans elle ? » Sinon, coupe.
- **Écris** : conventions du projet, pièges, valeurs par défaut, API ou outils précis, format de sortie, critères de réussite.
- **Coupe** : ce qu'est un PDF, comment marche HTTP, les généralités (« gère les erreurs correctement »).
- **Pièges** : une section dédiée dans SKILL.md (pas en référence) ; chaque correction faite à l'agent y entre.
- **Méthode, pas réponse** : enseigne à traiter une classe de problèmes, pas la solution d'un cas.
- **Un défaut, pas un menu** : « Utilise pdfplumber. Pour un PDF scanné, pdf2image + pytesseract. »
- **Explique le pourquoi** des règles qui comptent : « Utilise le modèle X ; Y est retiré et renvoie des erreurs. » Le modèle généralise mieux.
- **Directives plutôt qu'informations** : « Utilise toujours `interactions.create()` » plutôt que « l'API Interactions est recommandée ».
- **Terminologie constante** : un seul mot par notion.
- **Rien de daté** dans le flux principal ; l'historique va dans une section « anciens usages ».

## 3. Degrés de liberté

Règle chaque partie du skill séparément, selon sa fragilité.

| Liberté | Quand | Forme |
|---|---|---|
| Haute | plusieurs approches valides, dépend du contexte | objectifs + contraintes + critères de réussite |
| Moyenne | un motif préféré, variations acceptables | pseudo-code, gabarit, script paramétré |
| Basse | opération fragile, ordre imposé, cohérence critique | commande exacte : « Lance exactement `python3 scripts/migrate.py --verify --backup`, sans changer d'option » |

Une suite « Étape 1, Étape 2… » pour une tâche que l'agent sait mener ôte sa capacité d'adaptation : donne l'objectif et les contraintes. Si l'ordre exact compte vraiment, c'est un **script**.

## 4. Choisir la forme d'une consigne selon l'échec

Observe d'abord l'échec sans skill, puis choisis la forme (superpowers) :

| Échec observé | Forme qui marche | Forme qui échoue |
|---|---|---|
| L'agent connaît la règle mais la viole sous pression (délai, « c'est simple ») | Interdiction nette + tableau « excuse → réalité » + signaux d'alerte | Conseil mou (« privilégie… ») |
| Bonne intention, mauvaise forme de sortie | Recette positive : ce que la sortie **est**, ses parties, dans l'ordre | Liste de « ne fais pas » |
| Oublie un élément | Champ **obligatoire** dans le gabarit à remplir | Rappel en prose |
| Le comportement dépend d'une situation | Condition sur un fait observable (« si `CHANGELOG.md` existe, … ») | Règle générale + exceptions |

Pièges de formulation :
- Une clause de nuance (« sauf si c'est important ») rouvre la négociation : exprime l'exception comme une condition à part.
- Les interdits aggravent les problèmes de **forme** : décris plutôt la forme attendue.
- MAJUSCULES et MUST en série : réserve-les aux vraies règles de discipline ; ailleurs, explique le pourquoi.
- Teste la formulation : 5 essais ou plus, toujours avec un **témoin sans consigne**. Si le témoin ne commet pas l'erreur, n'écris pas la consigne.

## 5. Structure et divulgation progressive
- SKILL.md = sommaire opérationnel : flux principal, défauts, pièges, exemples courts, liens.
- Un fichier de référence **par domaine ou variante** (`references/aws.md`, `references/gcp.md`) : l'agent ne lit que le bon.
- Dis **quand** lire chaque fichier : « Lis `references/api-errors.md` si l'API renvoie un code différent de 200. »
- Liens **directs** depuis SKILL.md ; aucune chaîne A → B → C.
- Table des matières en tête de toute référence de plus de 100 lignes ; pour un très gros fichier, donne des motifs `grep` dans SKILL.md.
- Dis si un script doit être **exécuté** (cas courant) ou **lu** comme référence.
- Une information vit à un seul endroit : SKILL.md **ou** une référence.
- Les consignes critiques vont **en haut** de SKILL.md (troncature après compaction) et s'écrivent comme règles permanentes (« après chaque modification, lance les tests ») : Claude Code ne relit pas le fichier.

## 6. Workflows, checklists, boucles de rétroaction
- Workflow de plus de 4 étapes ou avec points de contrôle : **checklist copiable** que l'agent recopie et coche.
- **Boucle** : faire → valider (script, checklist ou référence) → corriger → revalider ; « n'avance que si la validation passe ».
- **Plan → validation → exécution** pour les opérations en lot ou destructives : l'agent écrit un plan structuré (`changes.json`), un script le vérifie contre la source de vérité, puis on exécute.
- Messages de validation **précis** : « Champ `signature_date` introuvable. Champs disponibles : customer_name, order_total, signature_date_signed. »
- Workflow conditionnel : « Création ? → section A. Modification ? → section B. »
- Gabarit de sortie : strict (« utilise exactement cette structure ») ou souple (« structure par défaut, adapte ») selon le besoin.
- Exemples entrée → sortie : 2 ou 3 suffisent pour fixer un style ; un excellent exemple vaut mieux que plusieurs moyens.

## 7. Scripts
- Écris un script quand : l'opération est déterministe, fragile, ou quand chaque essai réécrit le même code (signal repéré dans les traces d'evals).
- **Résous, ne délègue pas** : gère les erreurs dans le script.
- **Aucune invite interactive** : tout passe par arguments, variables d'environnement ou stdin.
- `--help` court avec exemples ; erreurs qui disent quoi faire ; **JSON sur stdout**, diagnostics sur stderr ; **codes de sortie distincts** documentés ; `--dry-run` pour ce qui écrit ou supprime ; idempotence ; sortie de taille prévisible (`--limit`, `--output`).
- Pas de constante magique : commente chaque valeur.
- Dépendances déclarées (PEP 723 ou `compatibility`) et versions épinglées ; ne suppose jamais qu'un paquet est installé.
- Appelle-les via l'interpréteur (`python3 scripts/x.py`).
- MCP : nom complet `Serveur:outil`.

## 8. Langue et multilinguisme
- Corps : **une seule langue**, celle des utilisateurs. Ne mélange pas les langues dans les consignes.
- Description : mots déclencheurs de **chaque** langue des utilisateurs (« Use when… Also for French requests: … »). Garde la phrase principale en anglais si le skill doit vivre parmi des skills anglophones ; sinon, rédige tout dans la langue d'usage.
- Termes techniques : garde la forme que les utilisateurs tapent (« pull request », « commit »), même dans un texte français.
- Evals de déclenchement : requêtes dans chaque langue, avec fautes et registres familiers.

## 9. Taille et nombre de skills
- Compact ou standard bat exhaustif : **+19 à +21,5 points** contre **+0,7** pour une documentation exhaustive (SkillsBench).
- 1 à 3 skills pertinents chargés à la fois donnent les meilleurs résultats ; au-delà, le gain baisse.
- Une unité de travail cohérente par skill : trop étroit, plusieurs skills se chargent et se contredisent ; trop large, la description devient floue.
- Commence étroit, fusionne plus tard **si** les evals du skill fusionné égalent les originaux.
- Retire un skill dont les evals passent aussi bien sans lui.
