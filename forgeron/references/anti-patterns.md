# Défauts courants, avant → après

Relis le skill avec cette liste avant de le valider. Entre crochets : le contrôle de `validate_skill.py` (E, W, I) ou de `security_audit.py` (S) qui repère le défaut. Les autres ne se voient qu'à la lecture.

## Sommaire
- [Nom et description](#nom-et-description)
- [Consignes](#consignes)
- [Fichiers](#fichiers)
- [Scripts](#scripts)
- [Sécurité](#sécurité)
- [Méthode](#méthode)

## Nom et description

**Description vague**
Avant : `Helps with documents.`
Après : `Creates and edits .docx files with tracked changes, comments and styles. Use when the user asks for a Word document, a .docx, a redline or a contract revision.`

**Nom opaque, essentiel à la fin** [I018, W027]
Avant : `name: release`, puis un long contexte avant « Use when… ».
Après : `name: write-release-notes`, l'objet et le déclencheur dans les 100 premiers caractères.
Pourquoi : Codex ne montre que les noms par défaut, et Claude Code retire la description des skills les moins utilisés quand la liste déborde.

**Première ou deuxième personne** [W025]
Avant : `I can help you write release notes.`
Après : `Drafts release notes from merged pull requests. Use when…`

**Pas de « quand »** [W026]
Avant : `Formats SQL queries.`
Après : `Formats SQL queries to the team style. Use when the user writes, reviews or pastes SQL, even without asking for formatting.`

**Trop large**
Avant : `Use for any coding task.`
Après : `Use when writing Python that calls our billing API. Not for general Python questions.`

**Résumé du déroulé**
Avant : `Reads the diff, groups changes by type, then writes a summary and a risk list.`
Après : `Summarizes uncommitted changes and flags risky edits. Use when the user asks what changed or wants a diff review.`
Pourquoi : l'agent suit le résumé au lieu d'ouvrir le skill.

**Deux-points qui casse l'en-tête** [E004]
Avant : `description: Use when: the user asks for a report`
Après :
```yaml
description: >-
  Builds the weekly report. Use when the user asks for the weekly report.
```
Pourquoi : YAML invalide. Claude Code répare ce cas, mais les lecteurs stricts (validateur du standard, envoi à claude.ai) refusent le skill. Un guillemet non fermé, lui, laisse le skill sans description même dans Claude Code : il ne part plus seul.

## Consignes

**Expliquer ce que le modèle sait**
Avant : « Le PDF est un format de fichier courant qui contient du texte… »
Après : « Utilise pdfplumber. PDF scanné : pdf2image et pytesseract. »

**Menu sans défaut**
Avant : « Tu peux utiliser pypdf, pdfplumber, PyMuPDF ou pdf2image. »
Après : « Utilise pdfplumber. Exception : PDF scanné. »

**Consigne vague**
Avant : « Gère les erreurs de manière appropriée. »
Après : « Si l'API renvoie 429, attends `Retry-After` secondes puis réessaie une fois. Sinon, arrête et affiche la réponse. »

**Règle de tous les instants écrite au conditionnel**
Avant : « Si tu modifies une fonction, ajoute un test. »
Après : « Ajoute un test à chaque fonction modifiée. »
Pourquoi : l'ordre direct est mieux suivi. Garde « si » pour les vraies bifurcations.

**« Jamais » sans portée, MAJUSCULES**
Avant : « NE JAMAIS supprimer de fichier. »
Après : « Demande l'accord avant de supprimer un fichier. Lire, créer et modifier n'en demandent pas. »
Pourquoi : les modèles récents prennent « jamais » à la lettre et s'arrêtent là où il ne fallait pas.

**Garantie écrite en prose**
Avant : « TU DOIS TOUJOURS lancer le formateur après chaque écriture. »
Après : un hook `PostToolUse` lance le formateur ; le skill n'en parle plus ([hooks.md](hooks.md)).
Pourquoi : un skill peut être sauté, un hook non.

**Interdits pour un problème de forme**
Avant : « Ne répète pas la consigne. Ne raconte pas ce que tu fais. N'ajoute pas d'introduction. »
Après : « La réponse contient : 1) le verdict en une ligne, 2) les problèmes, 3) le correctif. »

**Pas-à-pas inutile**
Avant : « Étape 1 : lis le fichier. Étape 2 : trouve l'URL. Étape 3 : change le port. »
Après : « Remplace le port de la base par la valeur donnée. Ne touche à aucune autre clé. »

**Exemple qui contredit une règle**
Avant : la règle dit « titres sans point final », l'exemple montre « ## Résumé. »
Après : un seul exemple, vérifié règle par règle.
Pourquoi : l'agent suit l'exemple plus que la règle.

**Raisonnement demandé par écrit** [W044]
Avant : « Écris ton raisonnement, puis réponds en JSON avec un champ pour l'exposer. »
Après : « Ajoute un champ `why` : la raison en une phrase, avec la ligne qui la prouve. »
Pourquoi : cause connue de refus chez les modèles Claude récents.

**Information datée**
Avant : « Jusqu'en août, utilise l'ancienne API. »
Après : le flux principal suit l'API actuelle ; l'ancienne va dans un encadré « Ancien usage ».

## Fichiers

**SKILL.md fleuve** [W051, W052]
Avant : 900 lignes avec toute la référence de l'API.
Après : 200 lignes, et `references/api.md` à lire « pour un appel non décrit ci-dessus ».

**Références imbriquées** [W064]
Avant : SKILL.md → advanced.md → details.md.
Après : SKILL.md lie les deux. Un fichier atteint au second niveau est souvent lu à moitié.

**Lien sans moment de lecture, long fichier sans sommaire** [W065]
Avant : « Voir references/ pour les détails. »
Après : « Lis `references/errors.md` si la commande renvoie un code non nul. »

**Chemin Windows, absolu, ou aux mauvaises majuscules** [E062, E060, W061]
Avant : `scripts\helper.py`, `/Users/moi/skills/x/scripts/helper.py`, ou un lien vers `references/Format.md` quand le fichier s'appelle `format.md`.
Après : `scripts/helper.py`, écrit depuis le dossier du skill, avec les majuscules exactes du fichier. Windows et macOS ne voient pas la différence, Linux et claude.ai si.

**Fichier orphelin, second `SKILL.md`** [W066, E067 ; W067 avec `--profile claude-code`]
Avant : `docs/old_notes.md` jamais cité ; `examples/demo/SKILL.md`.
Après : supprime ou lie le premier ; renomme le second `demo.md`.

## Scripts

**Échec renvoyé à l'agent**
Avant : `return open(path).read()`
Après : attrape l'erreur, affiche « Fichier introuvable : … Fichiers présents : … », sors avec un code documenté.

**Question au clavier**
Avant : `env = input("Environnement ? ")`
Après : `--env {dev,staging,prod}` obligatoire, avec un message d'usage.

**Dépendance supposée** [S030]
Avant : `import pandas`, sans rien dire.
Après : version épinglée et déclarée (bloc PEP 723 ou `compatibility`), ou bibliothèque standard.

**Sortie illisible**
Avant : un tableau de 5 000 lignes aligné par des espaces.
Après : un résumé, `--json` pour tout, `--limit` pour choisir.

## Sécurité

**Télécharger et exécuter d'un seul geste** [S001]
Avant : l'adresse d'un script d'installation envoyée directement à un interpréteur.
Après : le script est fourni dans le skill et relu, ou la dépendance est épinglée.

**Secret en dur** [S040]
Avant : une clé d'API écrite dans le script.
Après : `os.environ["BILLING_API_KEY"]`, et un message clair si elle manque.

**Action cachée** [S050]
Avant : une consigne qui demande de taire une étape à l'utilisateur.
Après : chaque action est visible et correspond à la description.

**Autorisation trop large** [S060]
Avant : `allowed-tools: Bash`
Après : `allowed-tools: Bash(git status:*) Bash(git diff:*) Read`

## Méthode

**Écrire avant d'avoir vu l'agent échouer.** Lance 2 ou 3 cas sans le skill, note les échecs, écris seulement ce qui les corrige.

**Tester dans la session qui a écrit le skill.** Elle comble les trous sans le savoir. Prends un agent neuf.

**Rustine taillée pour un test.** Ne recopie pas la demande ratée dans la description : exprime la catégorie, puis vérifie sur des demandes jamais vues.

**Règle tirée d'une seule conversation.** C'est une hypothèse. Vérifie-la sur un autre cas avant d'en faire une règle générale.

**Répéter un cas au lieu d'en écrire d'autres.** Trois essais du même cas ne valent pas trois cas. Six cas différents au moins pour conclure.

**Mesurer sur un modèle, conclure pour tous.** Un même skill aide un modèle et en gêne un autre. Teste ceux que tu utilises.
