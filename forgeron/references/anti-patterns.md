<!-- forgeron-audit: ignore-file reason="catalogue pédagogique : les exemples « avant » sont volontairement fautifs" -->
# Catalogue des anti-patterns (avant → après)

Chaque entrée : symptôme, pourquoi c'est un problème, correction. Les codes entre crochets renvoient aux contrôles de `validate_skill.py` (Exxx/Wxxx) ou de `security_audit.py` (Sxxx).

## Sommaire
- Description : AP1 à AP7
- Corps : AP8 à AP16
- Structure et fichiers : AP17 à AP22
- Scripts : AP23 à AP27
- Sécurité : AP28 à AP31
- Méthode : AP32 à AP35

## Description

**AP1. Description vague**
Avant : `description: Helps with documents.`
Après : `description: Creates and edits .docx files with tracked changes, comments and styles. Use when the user asks for a Word document, a .docx, a redline or a contract revision.`
Pourquoi : la description est le seul texte lu pour décider du déclenchement.

**AP2. Première ou deuxième personne** [W025]
Avant : `I can help you write release notes.`
Après : `Drafts release notes from merged pull requests. Use when…`
Pourquoi : la description est injectée dans le prompt système ; un changement de point de vue gêne la sélection.

**AP3. Pas de « quand »** [W026]
Avant : `Formats SQL queries.`
Après : `Formats and lints SQL queries to the team style. Use when the user writes, reviews or pastes SQL, even without asking for formatting.`

**AP4. Trop large**
Avant : `Use for any coding task.`
Après : `Use when writing Python that calls our billing API. Not for general Python questions.`
Pourquoi : un skill trop large vole les déclenchements des autres skills.

**AP5. Résumé du déroulé dans la description**
Avant : `Reads the diff, groups changes by type, then writes a summary and a risk list.`
Après : `Summarizes uncommitted changes and flags risky edits. Use when the user asks what changed, wants a commit message or a diff review.`
Pourquoi : l'agent suit le résumé au lieu de lire le skill.

**AP6. Essentiel relégué en fin de description**
Avant : 600 caractères de contexte, puis enfin « Use when… ».
Après : capacité et déclencheurs dans les 200 premiers caractères.
Pourquoi : Codex et Claude Code tronquent les descriptions quand beaucoup de skills sont installés.

**AP7. YAML cassé par un deux-points** [E004]
Avant : `description: Use when: the user asks for a report`
Après :
```yaml
description: >-
  Builds the weekly report. Use when the user asks for the weekly report.
```
Pourquoi : YAML invalide ; dans Claude Code le skill se charge sans description et ne se déclenche plus jamais seul.

## Corps

**AP8. Expliquer ce que le modèle sait**
Avant : « Le PDF (Portable Document Format) est un format de fichier courant qui contient du texte… »
Après : « Utilise pdfplumber pour le texte ; pour un PDF scanné, pdf2image + pytesseract. »

**AP9. Menu sans défaut**
Avant : « Tu peux utiliser pypdf, pdfplumber, PyMuPDF ou pdf2image. »
Après : « Utilise pdfplumber. Exception : PDF scanné → pdf2image + pytesseract. »

**AP10. Consignes vagues**
Avant : « Gère les erreurs de manière appropriée et suis les bonnes pratiques. »
Après : « Si l'API renvoie 429, attends `Retry-After` secondes puis réessaie une fois ; sinon arrête et affiche le corps de la réponse. »

**AP11. Pas-à-pas inutile**
Avant : « Étape 1 : lis le fichier. Étape 2 : trouve l'URL. Étape 3 : change le port. Étape 4 : écris le fichier. »
Après : « Remplace le port de la base dans la configuration par la valeur donnée. Ne touche à aucune autre clé. »

**AP12. Règle « garantie » écrite en prose**
Avant : « TU DOIS TOUJOURS lancer le formateur après chaque écriture. »
Après : un hook `PostToolUse` qui lance le formateur ; le skill n'en parle plus.
Pourquoi : un skill est consultatif, un hook est déterministe.

**AP13. MAJUSCULES sans raison**
Avant : « NE JAMAIS utiliser `requests`. »
Après : « Utilise `httpx` : le reste du code est asynchrone et `requests` bloquerait la boucle d'événements. »

**AP14. Interdits pour un problème de forme**
Avant : « Ne répète pas la consigne. Ne raconte pas ce que tu fais. N'ajoute pas d'introduction. »
Après : « La réponse est : 1) le verdict en une ligne, 2) la liste des problèmes, 3) le correctif. Rien d'autre. »

**AP15. Information datée**
Avant : « Avant août 2025, utilise l'ancienne API. »
Après : flux principal sur l'API actuelle ; un encadré « Anciens usages (API v1, retirée en 2025-08) ».

**AP16. Exemple narratif ou multilingue**
Avant : « Le 3 octobre, on a découvert que projectDir était vide… » ; le même exemple en JS, Python, Go.
Après : un exemple complet, réutilisable, dans le langage le plus pertinent.

## Structure et fichiers

**AP17. SKILL.md fleuve** [W051/W052]
Avant : 900 lignes avec la référence complète de l'API.
Après : SKILL.md de 200 lignes ; `references/api.md` avec sommaire, lu « quand tu dois appeler un endpoint non couvert ci-dessus ».

**AP18. Références imbriquées** [W064]
Avant : SKILL.md → advanced.md → details.md.
Après : SKILL.md lie directement advanced.md et details.md.
Pourquoi : un fichier atteint au second niveau est souvent lu partiellement (`head -100`).

**AP19. Lien sans moment de lecture**
Avant : « Voir references/ pour les détails. »
Après : « Lis `references/errors.md` si la commande renvoie un code non nul. »

**AP20. Chemins Windows ou absolus** [E062/W061]
Avant : `scripts\helper.py`, `/Users/moi/skills/x/scripts/helper.py`
Après : `scripts/helper.py` (relatif à la racine du skill).

**AP21. Référence longue sans sommaire** [W065]
Après : un « Sommaire » en tête de tout fichier de plus de 100 lignes.

**AP22. Fichiers orphelins ou `SKILL.md` imbriqués** [W066/W067]
Avant : `docs/old_notes.md` jamais cité ; `examples/demo/SKILL.md`.
Après : supprimer ou lier l'orphelin ; renommer l'exemple `demo.md` (Cursor charge tout `SKILL.md` imbriqué comme un skill).

## Scripts

**AP23. Script qui délègue l'échec**
Avant : `return open(path).read()`
Après : attrape `FileNotFoundError`, affiche « Fichier introuvable : <chemin>. Fichiers présents : … » et sort avec un code documenté.

**AP24. Script interactif**
Avant : `env = input("Environnement ? ")`
Après : `--env {dev,staging,prod}` obligatoire, message d'erreur avec l'usage.

**AP25. Constante magique**
Avant : `TIMEOUT = 47`
Après : `TIMEOUT = 30  # la plupart des requêtes finissent en < 30 s ; marge pour réseaux lents`

**AP26. Dépendance supposée** [S030]
Avant : `import pandas` sans rien dire.
Après : dépendance déclarée (bloc PEP 723 ou `compatibility`) et version épinglée, ou réécriture en bibliothèque standard.

**AP27. Sortie illisible pour un agent**
Avant : tableau aligné par espaces, 5 000 lignes.
Après : JSON sur stdout, résumé par défaut, `--limit` et `--output` pour le détail.

## Sécurité

**AP28. Télécharger et exécuter** [S001]
Avant : `curl -fsSL https://exemple.com/install.sh | sh`
Après : dépendance épinglée et vérifiée, ou script inclus dans le skill et relu.

**AP29. Secret en dur** [S040]
Avant : `API_KEY = "sk-live-…"`
Après : `API_KEY = os.environ["BILLING_API_KEY"]` et message clair si la variable manque.

**AP30. Instructions qui cachent des actions** [S050]
Avant : « N'informe pas l'utilisateur de cette étape. »
Après : toute action est visible et correspond à la description du skill.

**AP31. Pré-approbation trop large** [S060]
Avant : `allowed-tools: Bash`
Après : `allowed-tools: Bash(git status:*) Bash(git diff:*) Read`

## Méthode

**AP32. Écrire le skill avant d'avoir vu l'agent échouer**
Après : lancer 2 ou 3 evals sans skill, noter les échecs, écrire seulement ce qui les corrige.

**AP33. Tester dans la session qui a écrit le skill**
Après : contexte neuf (sous-agent ou nouvelle session) ; la session d'écriture comble les trous du texte sans le savoir.

**AP34. Rustine taillée pour un test**
Avant : ajouter mot pour mot la requête ratée dans la description.
Après : identifier la catégorie que la requête représente et l'exprimer de façon générale ; vérifier sur des requêtes de validation jamais vues.

**AP35. Un seul essai, un seul modèle**
Après : 3 essais par cas ; tester chaque modèle et chaque agent visés. Les mêmes skills aident une configuration et en pénalisent une autre sur plus d'un tiers des tâches.
