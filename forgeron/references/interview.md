# Cadrage : savoir quoi construire avant d'écrire

## Sommaire
1. Entretien adaptatif
2. Partir de ce qui existe déjà
3. Classer le skill
4. Transformer une conversation en skill
5. Fiche de cadrage
6. Exemples de cadrage

## 1. Entretien adaptatif

**Principe** : avant chaque question, cherche la réponse dans la conversation, les fichiers ouverts, le dépôt (README, CLAUDE.md, AGENTS.md, scripts existants) et les skills déjà installés. Ne pose que les questions dont la réponse change ce que tu vas écrire. Pose-les par lots de 4 au plus, à choix multiples quand c'est possible.

| Sujet | Question type | Passe-la si… |
|---|---|---|
| Objectif | « Quel résultat le skill doit-il produire, pour qui ? » | la demande nomme déjà le livrable |
| Déclencheurs | « Que dites-vous ou faites-vous quand vous en avez besoin ? Donnez 2 phrases réelles. » | la conversation contient ces demandes |
| Faux amis | « Quelles demandes voisines ne doivent PAS le déclencher ? » | aucun skill voisin n'est installé et le domaine est étroit |
| Entrées | « Que reçoit-il : fichiers (format), texte, dépôt, outil ? » | un fichier d'exemple est fourni |
| Sorties | « Format exact et langue du résultat ? Montrez un exemple réussi. » | un exemple de sortie existe |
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

## 2. Partir de ce qui existe déjà

Un bon skill vient rarement d'une page blanche. Avant de poser une question, regarde ce que l'utilisateur a déjà :

| Matière | Commande ou geste | Ce qu'on en tire |
|---|---|---|
| Règles Cursor, commandes, prompts, consignes Copilot, `AGENTS.md` | `import_rules.py scan <projet>` | ce qui mérite un skill, ce qui doit rester une règle ; `draft` prépare le brouillon. La présentation du projet reste dans `AGENTS.md` : elle sert à chaque tâche |
| Un skill proche déjà installé | `relevance.py --idea "<l'idée>"` | à compléter plutôt qu'à doubler |
| Le projet | `sources.py scan <projet> --topic "<sujet>"` | documents, scripts, versions, exemples |
| Cette conversation | section 4 | étapes, corrections, formats |
| Un document ou un site fourni | lis-le en entier avant toute question | règles, vocabulaire, exemples |

Skill, hook, connecteur ou simple règle : le tableau qui aide à choisir est dans [relevance.md](relevance.md#1-choisir-la-bonne-forme). Une règle n'a qu'une forme : le hook demandé ne s'accompagne pas d'un skill qui répète la même chose.

## 3. Classer le skill

| Type | Reconnaître | Liberté typique | Contenu clé |
|---|---|---|---|
| `workflow` | suite d'étapes avec points de contrôle | moyenne | checklist, boucles de validation |
| `knowledge` | savoir métier, schémas, règles | haute | faits, pièges, références par domaine |
| `file-generator` | produit un fichier (docx, pdf, csv, md) | basse sur le format | gabarit dans `assets/`, script de vérification |
| `tool-integration` | outil, CLI, API ou MCP précis | moyenne à basse | commandes exactes, noms `Serveur:outil`, erreurs connues |
| `style-guide` | voix, ton, marque, rédaction | haute avec exemples | règles et paires avant/après |
| `code-conventions` | conventions de code, revue | moyenne | règles motivées, exemples de code, checklist |
| `analysis` | analyser des données ou documents | moyenne | méthode, critères, format du rapport |

`init_skill.py --type` part du gabarit de ce type, en français ou en anglais. Un skill peut mêler deux types : prends le dominant et emprunte une section à l'autre.

## 4. Transformer une conversation en skill

Quand l'utilisateur dit « fais un skill de ce qu'on vient de faire » :

1. Relis la conversation et extrais :
   - **les étapes qui ont marché**, dans l'ordre réel ;
   - **les corrections** de l'utilisateur (« non, utilise X », « pense à Y ») : ce sont les futurs pièges ;
   - **les formats** d'entrée et de sortie observés ;
   - **le contexte fourni** que le modèle ne pouvait pas deviner (noms, chemins, conventions) ;
   - **les outils et commandes** réellement utilisés, et ceux qui ont échoué.
2. Retire ce qui est propre à cette fois (noms de fichiers ponctuels, valeurs du jour) : un skill enseigne une méthode, pas une réponse.
   - **Change les noms, les clients, les montants et les dates** dans les exemples et les tests : le skill sera partagé, la conversation non. Une date devient un modèle (`AAAA-MM-JJ`) ou une date inventée.
   - **Vérifie l'exemple contre chaque règle** du skill : celui de la conversation a souvent été écrit avant la dernière correction.
3. Présente le résumé sous forme de fiche de cadrage (section 5) et demande seulement : ce qui manque, ce qui était accidentel, les déclencheurs. Une correction faite une fois est une hypothèse : demande si elle vaut toujours.
4. Les échecs rencontrés pendant la conversation sont tes premiers evals.

## 5. Fiche de cadrage

Montre-la à l'utilisateur avant de continuer :

```markdown
**Skill** : <nom : action et objet> · <une phrase>
**Se déclenche quand** : <mots de l'utilisateur> · **Pas pour** : <voisins>
**Reçoit** : <…> · **Produit** : <format exact, et sa langue> · **Exemples réels** : <2 ou 3>
**Contraintes** : <…> · **Agents visés** : <…> · **À trouver** : <questions ouvertes>
```

## 6. Exemples de cadrage

**Demande** : « Je veux que l'agent suive toujours nos conventions de commit. »
**Analyse** : consigne courte et permanente → CLAUDE.md suffit. Si le format a des subtilités (types, portées, exemples) → skill `code-conventions` ; si le format doit être **garanti** → hook `commit-msg` en plus.

**Demande** : « Fais un skill qui génère nos comptes rendus de réunion au format maison. »
**Analyse** : `file-generator` + `style-guide`. Gabarit dans `assets/`, exemples avant/après dans SKILL.md, evals sur 3 vraies notes brutes.

**Demande** : « Un skill qui bloque toute commande qui touche la prod. »
**Analyse** : garantie exigée → un hook, pas un skill. Le dire, puis partir des modèles de [hooks.md](hooks.md), et montrer qu'il bloque.
