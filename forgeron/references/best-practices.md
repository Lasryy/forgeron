# Écrire le corps d'un skill

Règles tirées des guides d'Anthropic et d'agentskills.io, complétées par des études récentes. Ces études sont souvent petites : prends leurs chiffres comme des indices. En cas de désaccord, la documentation officielle l'emporte.

## Sommaire
1. Matière première
2. Ce qu'on écrit, ce qu'on coupe
3. Degrés de liberté
4. Donner la bonne forme à une consigne
5. Répartir entre SKILL.md et les fichiers
6. Étapes, contrôles, exemples
7. Scripts
8. Langue
9. Taille

## 1. Matière première

- Pars d'une **tâche réelle** menée avec l'agent, puis extrais : étapes qui ont marché, corrections, formats, contexte fourni.
- Ou des **documents du projet** : procédures, guides de style, commentaires de revue, incidents, schémas. Ils valent mieux que n'importe quel article général.
- L'agent rédige, l'expert et les essais décident. Un skill que l'agent écrit seul juste avant la tâche fait 8 à 11,5 points de **moins** que pas de skill du tout ; un skill préparé avec soin en gagne 18 à 25 ([SkillsBench](https://arxiv.org/html/2602.12670v4), trois configurations). Les causes relevées : skill jamais ouvert, temps perdu à l'écrire, contenu faux dit avec assurance.

## 2. Ce qu'on écrit, ce qu'on coupe

- **Test de chaque phrase** : « l'agent se tromperait-il sans elle ? » Sinon, coupe.
- **Écris** : conventions du projet, pièges, valeurs par défaut, outils précis, format de sortie, critères de réussite.
- **Coupe** : ce qu'est un PDF, comment marche HTTP, les généralités (« gère les erreurs correctement »).
- **Pièges** : une section à part dans SKILL.md. Chaque correction faite à l'agent y entre.
- **Méthode, pas réponse** : enseigne à traiter une famille de demandes, pas la solution d'un cas.
- **Un défaut, pas un menu** : « Utilise pdfplumber. Pour un PDF scanné, pdf2image et pytesseract. »
- **Un seul mot par notion**, du début à la fin.
- **Rien de daté** dans le flux principal : l'ancien usage va dans un encadré à part.

## 3. Degrés de liberté

Règle chaque partie séparément, selon sa fragilité.

| Liberté | Quand | Forme |
|---|---|---|
| Haute | plusieurs approches valables | objectif, contraintes, critères de réussite |
| Moyenne | une façon préférée, des variations acceptables | gabarit, pseudo-code, script à options |
| Basse | opération fragile, ordre imposé | commande exacte : « Lance exactement `python3 <dossier du skill>/scripts/migrate.py --verify --backup` » |

Un skill écrit pour un ancien modèle est souvent trop directif pour un récent, et fait baisser la qualité ([Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5)). Pour une tâche que l'agent sait mener, donne l'objectif et les contraintes, pas « Étape 1, Étape 2… ». Si l'ordre exact compte vraiment, écris un **script**.

## 4. Donner la bonne forme à une consigne

Observe l'échec sans le skill, puis choisis :

| Échec observé | Forme qui marche | Forme qui échoue |
|---|---|---|
| La règle est connue, mais violée sous pression (« c'est urgent », « c'est simple ») | interdiction nette, puis tableau « excuse → réalité » | conseil mou (« privilégie… ») |
| Le résultat n'a pas la bonne forme | recette : ce que la sortie **est**, ses parties, dans l'ordre | liste de « ne fais pas » |
| Un élément est oublié | champ **obligatoire** dans le gabarit à remplir | rappel en prose |
| Une action protégée part trop tôt | **barrière** sur sa propre ligne : ce qui doit être vrai, comment le vérifier, quoi faire sinon | « sauf si… » en fin de phrase |
| Le parcours bifurque vraiment | condition sur un fait observable : « si `CHANGELOG.md` existe, … » | règle générale suivie d'exceptions |

Exemple de barrière :
```markdown
**Avant d'envoyer** : le total du devis est égal à celui du tableau (`python3 <dossier du skill>/scripts/check_total.py`). Sinon, arrête-toi et montre l'écart.
```

Formulation :
- **L'action d'abord.** « Ajoute un test à chaque fonction modifiée », pas « Si tu modifies une fonction, ajoute un test ». La même règle a été suivie à 78 % en ordre direct contre 64 % au conditionnel par Opus 5, 72 % contre 36 % par Sonnet 5 ([étude](https://arxiv.org/html/2611.04367v1) sur une seule règle).
- **La raison ensuite**, en quelques mots, quand elle aide à décider dans un cas non prévu : « Utilise `httpx` : `requests` bloquerait la boucle d'événements. »
- **« Fais Y à chaque X »**, plutôt que « ne fais jamais X sans Y ».
- **« Jamais » et « toujours »** pour un vrai invariant seulement : les modèles récents les appliquent à la lettre. Ailleurs, donne l'action et sa portée : « demande l'accord avant de supprimer un fichier ; lire et créer n'en demandent pas ».
- **Deux règles qui se croisent** : écris laquelle l'emporte.
- **Aucune demande de raisonnement écrit** (balise `<thinking>`, champ `reasoning`) : c'est une cause connue de refus chez les modèles Claude récents. Demande une explication courte ou les preuves.
- **Teste la phrase** : 5 essais, et un témoin sans la consigne. Si le témoin ne commet pas l'erreur, la consigne est inutile.

## 5. Répartir entre SKILL.md et les fichiers

- **Dans SKILL.md** : flux principal, choix par défaut, pièges, barrières, et toute valeur exigée (seuils, noms de champs, format de sortie). Les règles critiques vont en haut : après compaction, Claude Code ne garde que le début.
- **Dans `references/`** : ce qui ne sert que dans un cas, un fichier par sujet ou variante (`aws.md`, `gcp.md`). Dis **quand** le lire : « Lis `references/api-errors.md` si l'API répond autre chose que 200. »
- Liens **directs** depuis SKILL.md, jamais A → B → C. Sommaire en tête de tout fichier de plus de 100 lignes ; motif de recherche (`grep`) pour un très gros fichier.
- Dis si un script doit être **lancé** (cas courant) ou **lu**.
- Une information vit à un seul endroit.
- Écris des règles permanentes (« après chaque modification, lance les tests ») : le fichier n'est pas relu à chaque étape.
- Une liste courte par défaut ; un tableau pour croiser deux dimensions.

## 6. Étapes, contrôles, exemples

- **Plus de 4 étapes** : une checklist que l'agent recopie et coche. Ce qu'il doit inspecter, changer et confirmer, puis **quoi faire en cas d'échec ou de reprise** : sans ces deux parties, l'agent met le plus de temps à agir ([étude](https://arxiv.org/html/2612.12725v1), 24 tâches). Écris la seconde pour relancer l'action (« essaie la correction la plus probable »), pas pour faire analyser l'erreur.
- **Boucle** : faire → vérifier → corriger → revérifier. Donne la commande qui exerce vraiment le résultat, ce qui ne compte pas comme vérification (un contrôle de syntaxe seul, une commande qui n'a pas démarré), et quoi dire si aucun contrôle n'est possible.
- **Opération en lot ou destructrice** : l'agent écrit un plan (`changes.json`), un script le compare à la source de vérité, puis on exécute.
- **Messages d'erreur précis** : « Champ `signature_date` introuvable. Champs disponibles : customer_name, order_total. »
- **Exemples** : un pour fixer un format ou un ton, aucun pour ce que l'agent fait déjà bien. L'agent suit l'exemple plus que les règles : il doit toutes les respecter. Tiré d'un cas réel, change les noms, les clients et les montants.

## 7. Scripts

Écris-en un quand l'opération est fragile, toujours la même, ou réécrite à chaque essai.
- Gère les erreurs dans le script, avec un message qui dit quoi faire.
- Aucune question au clavier : arguments, variables d'environnement ou entrée standard.
- `--help` avec exemples ; JSON sur la sortie standard, diagnostics sur la sortie d'erreur ; codes de sortie documentés ; `--dry-run` pour ce qui écrit ou supprime ; sortie de taille prévisible.
- Dépendances déclarées (`compatibility` ou bloc PEP 723), versions épinglées.
- Appel depuis le dossier du projet, par l'interpréteur et avec le chemin complet : le script est dans le dossier du skill, pas dans le projet où l'agent travaille. Écris-le dans le skill, et ajoute : « essaie `python`, puis `py -3`, si `python3 --version` échoue » (fréquent sous Windows).
- Avant de livrer, lance chaque script deux fois : sur un exemple réel, puis sur une erreur (fichier absent, valeur fausse). Regarde le résultat, le message et le code de sortie. Aucun contrôle de Forgeron ne le fait à ta place.
- Outil MCP : nom complet, `Serveur:outil`.

## 8. Langue

- Corps dans **une seule langue**, celle des utilisateurs. Description avec les mots de chaque langue qu'ils emploient.
- Dis la langue du résultat si elle peut différer : « réponds dans la langue de la demande ».
- Garde les termes que les gens tapent (« pull request », « commit »).

## 9. Taille

- Court bat complet : +19 à +21,5 points pour les skills compacts ou standards, +14,5 pour les détaillés, +0,7 pour les exhaustifs (SkillsBench ; 5 tâches seulement pour ces derniers).
- De 1 à 3 skills utiles à la fois : +18 à +19 points. À partir de 4 : +10.
- Une unité de travail cohérente par skill. Trop étroit, plusieurs se chargent et se contredisent ; trop large, la description devient floue.
- **Pour raccourcir, supprime des phrases entières** et ne reformule pas celles qui restent, puis contrôle avec `merge_skills.py verify <nouveau> --from <ancien>`. Dans une [étude](https://arxiv.org/abs/2607.03048) sur 40 tâches, avec un petit modèle, supprimer a gardé le taux de réussite (44,2 % contre 42,5 %), réécrire l'a fait baisser (37,5 ou 29,2 % selon la méthode). Le coût, lui, n'a pas bougé : raccourcis pour la clarté, pas pour la facture.
