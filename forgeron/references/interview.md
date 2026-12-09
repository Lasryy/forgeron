# Cadrage : entretien adaptatif et choix du mécanisme

## Sommaire
1. Entretien adaptatif
2. Skill ou autre mécanisme
3. Classer le skill
4. Transformer une conversation en skill
5. Exemples de cadrage

## 1. Entretien adaptatif

**Principe** : avant chaque question, cherche la réponse dans la conversation, les fichiers ouverts, le dépôt (README, CLAUDE.md, AGENTS.md, scripts existants) et les skills déjà installés. Ne pose que les questions dont la réponse change ce que tu vas écrire. Pose-les par lots de 4 au plus, à choix multiples quand c'est possible.

| Sujet | Question type | Passe-la si… |
|---|---|---|
| Objectif | « Quel résultat le skill doit-il produire, pour qui ? » | la demande nomme déjà le livrable |
| Déclencheurs | « Que dites-vous ou faites-vous quand vous en avez besoin ? Donnez 2 phrases réelles. » | la conversation contient ces demandes |
| Faux amis | « Quelles demandes voisines ne doivent PAS le déclencher ? » | aucun skill voisin n'est installé et le domaine est étroit |
| Entrées | « Que reçoit-il : fichiers (format), texte, dépôt, outil ? » | un fichier d'exemple est fourni |
| Sorties | « Format exact attendu ? Montrez un exemple réussi. » | un exemple de sortie existe |
| Exemples réels | « Avez-vous 2–3 cas réels, dont un difficile ? » | jamais : insiste, c'est la matière première |
| Contraintes | « Outils imposés ou interdits ? Données sensibles ? Étapes à ne jamais sauter ? » | la demande les donne |
| Public | « Qui l'utilisera : vous, une équipe, des non-techniciens ? » | usage personnel évident |
| Plateformes | « Claude Code seul, ou aussi Codex, Gemini CLI, Cursor, claude.ai ? » | déjà connu dans la session |
| Invocation | « L'agent doit-il le déclencher seul, ou seulement sur `/nom` ? » | aucune action à effet de bord |
| Evals | « Les sorties sont-elles vérifiables objectivement ? » | type évident (fichiers, code = oui ; style = surtout relecture humaine) |

**Sans réponse** : choisis l'option la plus prudente (portable, déclenchement automatique sauf effets de bord, evals légères), dis-le en une ligne et continue.

**Signaux d'alerte pendant l'entretien**
- Pas d'exemple réel disponible → propose de faire d'abord la tâche ensemble, puis d'en extraire le skill (section 4).
- L'objectif tient en une phrase que le modèle réussit déjà → le skill n'apportera rien ; vérifie avec un essai sans skill.
- Trois objectifs différents → probablement trois skills.

## 2. Skill ou autre mécanisme

Deux questions tranchent : **qui décide que ça s'exécute** et **quelle garantie faut-il** (Destefanis, arXiv:2607.25032).

| Mécanisme | Qui décide | Garantie | Choisis-le quand… |
|---|---|---|---|
| Prompt ponctuel | l'utilisateur, une fois | aucune réutilisation | le besoin ne reviendra pas |
| CLAUDE.md / AGENTS.md / GEMINI.md | le runtime, à chaque tour | toujours présent, consultatif | consigne courte, générale, vraie dans tout le projet |
| Skill | le modèle (description) ou l'utilisateur (`/nom`) | probabiliste, consultatif | procédure ou savoir métier, avec fichiers, que l'agent doit reconnaître seul |
| Commande / skill manuel | l'utilisateur, `/nom` | s'exécute quand on la tape | vous voulez choisir le moment (déploiement, envoi) |
| Sous-agent | le modèle ou l'utilisateur | contexte isolé | travail long ou bruyant à tenir hors du contexte principal |
| Connecteur MCP | le modèle, en appelant l'outil | accès à un système externe | il faut agir sur une API, une base, un service |
| Hook | le runtime, sur un événement | déterministe, peut bloquer | une étape doit se produire **à chaque fois** ou une action doit être **empêchée** |
| Plugin | l'utilisateur l'installe | distribution | regrouper skills, hooks, MCP pour une équipe |

**Règle de décision**
- Doit-on garantir que c'est fait à chaque fois (formatter après chaque écriture, bloquer `rm -rf`) ? → **hook**. Un skill est consultatif : même écrit en majuscules, il peut être sauté.
- Faut-il un accès que l'agent n'a pas ? → **MCP**, éventuellement accompagné d'un skill qui enseigne le bon usage des outils.
- Est-ce une consigne de 1 à 3 lignes valable partout ? → **fichier mémoire**.
- Faut-il de la procédure, des pièges, des gabarits ou des scripts, chargés seulement quand c'est pertinent ? → **skill**.

**Combinaisons fréquentes** : skill + hook (le skill guide, le hook garantit la vérification finale) ; skill + MCP (le skill dit quels outils appeler et dans quel ordre) ; skill avec `context: fork` (Claude Code) pour exécuter une tâche explicite dans un sous-agent.

**Comment l'annoncer** : « Ce besoin relève plutôt d'un hook : un skill est lu par le modèle et peut être ignoré, alors qu'un hook s'exécute à chaque événement. Je propose plutôt… »

## 3. Classer le skill

| Type | Reconnaître | Liberté typique | Contenu clé | Gabarit |
|---|---|---|---|---|
| `workflow` | suite d'étapes avec points de contrôle | moyenne | checklist, boucles de validation | `assets/templates/workflow.md` |
| `knowledge` | savoir métier, schémas, règles | haute | faits, pièges, références par domaine | `knowledge.md` |
| `file-generator` | produit un fichier (docx, pdf, csv, md) | basse sur le format | gabarit dans assets/, script de vérification | `file-generator.md` |
| `tool-integration` | outil, CLI, API ou MCP précis | moyenne à basse | commandes exactes, noms `Serveur:outil`, erreurs connues | `tool-integration.md` |
| `style-guide` | voix, ton, marque, rédaction | haute avec exemples | règles + paires avant/après | `style-guide.md` |
| `code-conventions` | conventions de code, revue | moyenne | règles motivées, exemples de code, checklist | `code-conventions.md` |
| `analysis` | analyser des données ou documents | moyenne | méthode, critères, format du rapport | `analysis.md` |

Un skill peut mêler deux types : prends le gabarit du type dominant et emprunte une section à l'autre.

## 4. Transformer une conversation en skill

Quand l'utilisateur dit « fais un skill de ce qu'on vient de faire » :

1. Relis la conversation et extrais :
   - **les étapes qui ont marché**, dans l'ordre réel ;
   - **les corrections** de l'utilisateur (« non, utilise X », « pense à Y ») : ce sont les futurs pièges ;
   - **les formats** d'entrée et de sortie observés ;
   - **le contexte fourni** que le modèle ne pouvait pas deviner (noms, chemins, conventions) ;
   - **les outils et commandes** réellement utilisés, et ceux qui ont échoué.
2. Retire ce qui est propre à cette instance (noms de fichiers ponctuels, valeurs du jour) : un skill enseigne une méthode, pas une réponse.
3. Présente le résumé sous forme de fiche de cadrage et demande seulement : ce qui manque, ce qui était accidentel, les déclencheurs.
4. Les échecs rencontrés pendant la conversation sont tes premiers evals.

## 5. Exemples de cadrage

**Demande** : « Je veux que l'agent suive toujours nos conventions de commit. »
**Analyse** : consigne courte et permanente → CLAUDE.md suffit. Si le format a des subtilités (types, portées, exemples) → skill `code-conventions` ; si le format doit être **garanti** → hook `commit-msg` en plus.

**Demande** : « Fais un skill qui génère nos comptes rendus de réunion au format maison. »
**Analyse** : `file-generator` + `style-guide`. Gabarit dans `assets/`, exemples avant/après dans SKILL.md, evals sur 3 vraies notes brutes.

**Demande** : « Un skill qui bloque toute commande qui touche la prod. »
**Analyse** : garantie exigée → hook `PreToolUse`, pas un skill. Le dire et proposer le hook.
