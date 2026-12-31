# Écrire la description, et le nom

## Sommaire
1. Ce que l'agent voit vraiment
2. Formule
3. Règles
4. Avant → après
5. Plusieurs langues
6. Atelier : demandes, variantes, choix
7. Particularités par agent

## 1. Ce que l'agent voit vraiment

Avant de choisir un skill, l'agent lit son nom et, **au mieux**, sa description.

| Agent | Dans la liste des skills |
|---|---|
| Claude Code | nom et description, coupée à 1 536 caractères. Quand la liste déborde, la description des skills les moins utilisés disparaît **en entier**, sans rien afficher (sauf avec `--debug` ou `/doctor`) |
| Codex (depuis 0.176) | le nom seul, par défaut |
| Cursor | descriptions raccourcies, puis retirées quand il y a trop de skills ([réponse de l'éditeur](https://forum.cursor.com/t/skill-descriptions-are-truncated-in-initial-agent-context/163761), 22 juin 2026) |
| Les autres | nom et description |

Ce qu'il faut en tirer :
- Le **nom** doit se comprendre seul : une action et un objet (`write-release-notes`, pas `release`).
- Les **100 premiers caractères** portent l'objet et le déclencheur principal.
- Un skill ne part pas ? Vérifie que sa description est **visible** avant d'en changer les mots. Puis cherche toutes les causes à la fois : aucun mot de la demande, pas de « quand », autre langue, voisin plus précis. En corriger une seule le laisse souvent muet.
- Un agent ne charge pas un skill pour ce qu'il sait faire seul. Une demande triviale ne prouve rien.

## 2. Formule

```
[Ce que fait le skill : verbe, objet, formats et outils nommés].
Use when [la demande, avec les mots de l'utilisateur, même quand il ne nomme pas le sujet].
[Ce qu'il fait et que le skill voisin ne fait pas.]
Also for French requests: [mots-clés dans cette langue].
Not for [le besoin du voisin le plus proche] (see [son nom]).
```

Sans voisin, enlève la dernière ligne. Si aucun skill ne répond à ce besoin, enlève seulement la parenthèse.

**Si l'agent oublie le skill** (il fouille d'abord les fichiers, ou répond de tête), commence par dire quand le charger :

```
Load this skill first whenever the user talks about [l'objet, avec les mots qu'il tape], before [ce que l'agent fait à la place], even when [le cas où il l'oublie].
```

Mesuré sur Forgeron, avec des demandes neuves écrites sans voir la description, et sans aucun départ à tort :
- seul avec un petit modèle, 18 besoins reconnus sur 20 au lieu de 5 ; avec un modèle moyen, 20 au lieu de 18 ;
- avec le petit modèle, au milieu de 34 autres skills, les mots choisis comptent aussi : « whenever the user talks about a skill » donne 40 besoins reconnus sur 54, « for any request about an Agent Skill » 28 ;
- la même consigne placée vers la fin aide deux fois moins.

Réserve cette ouverture à un sujet étroit, quand un essai `live` montre l'oubli : si tous tes skills veulent passer en premier, aucun ne passe.

Quand des skills se ressemblent, trois choses aident à choisir, dans cet ordre : la différence avec le voisin, un nom clair, une exclusion qui vise un vrai voisin ([étude](https://arxiv.org/html/2611.00544) sur 731 skills : 36 % de bons choix au départ, 76 % avec les trois). `find_conflicts.py --skill <skill>` nomme les voisins et prépare la phrase.

## 3. Règles

| Règle | Pourquoi | Contrôle |
|---|---|---|
| 1 à 1 024 caractères ; vise 200 à 500 | limite du standard ; chaque skill installé coûte à chaque message | E022, E023, lint |
| Ni `<`, ni `>`, ni balise | refusés par Anthropic | E024 |
| 3e personne (« Creates », « Génère ») | le texte est inséré dans la consigne système | W025 |
| Une clause « quand » (« Use when », « À utiliser quand ») | l'agent doit savoir quand agir | W026 |
| Les mots réellement tapés : métier, extensions (`.xlsx`), abréviations | l'agent compare à la demande | relecture |
| Pas de résumé du déroulé | l'agent suivrait le résumé au lieu du skill | relecture |
| Un ton calme : ni majuscules, ni « ALWAYS » | insister aide peu, et fait partir le skill à tort sur les modèles récents ; dire **quand** le charger suffit | relecture |

## 4. Avant → après

| À éviter | Mieux |
|---|---|
| `Helps with documents` | `Creates, edits and comments .docx files, including tracked changes. Use when the user asks for a Word document, a .docx, a redline or contract edits.` |
| `API helper` | `Writes code that calls the Gemini API for text, chat, images and streaming. Use when code imports google.genai or the user mentions Gemini.` |
| `I help you review code` | `Reviews Python changes against the team checklist (typing, errors, tests, security). Use when the user asks for a code review, a PR review or feedback on a diff.` |
| `Use for anything about data` | `Cleans and summarizes CSV exports from the CRM. Use when the user shares a CRM export or asks about leads, pipeline or churn. Not for Excel formulas (see editing-spreadsheets).` |
| `Génère des comptes rendus.` | `Rédige des comptes rendus de réunion au format maison (décisions, actions, responsables, échéances). À utiliser quand l'utilisateur colle des notes brutes, une transcription, ou demande un CR.` |
| `description: Use when: release` (YAML cassé) | `description: >-` puis le texte à la ligne |

## 5. Plusieurs langues

Si les utilisateurs écrivent en français **et** en anglais, garde une phrase principale dans la langue dominante, puis ajoute les mots-clés de l'autre : `Also for French requests: créer un skill, auditer un skill`. Des mots-clés, pas une traduction. Garde les termes tels qu'on les tape : « PR », « commit », « release notes ». Teste avec des demandes dans chaque langue. Sur Forgeron, décrit ainsi, un modèle moyen reconnaît les demandes françaises aussi bien que les anglaises ; ce que ferait une description en une seule langue n'a pas été mesuré.

## 6. Atelier : demandes, variantes, choix

```
Atelier description :
- [ ] 1. Écrire 16 à 20 demandes : moitié à déclencher, moitié voisines
- [ ] 2. Mesurer la description actuelle (static)
- [ ] 3. Écrire 2 ou 3 variantes de structure différente
- [ ] 4. Comparer (static, puis live pour les deux meilleures)
- [ ] 5. Réécrire une fois à partir de toutes les erreurs
- [ ] 6. Choisir sur les demandes de validation
```

**1. Demandes** (`evals/trigger_queries.json`). Réalistes : chemins, contexte (« mon chef veut… »), fautes, longueurs variées.
- À déclencher : des **directes** et au moins 4 **indirectes**, qui décrivent le besoin sans reprendre les mots de la description. C'est là que les skills échouent.
- À ne pas déclencher : des **voisines**, avec les mêmes mots pour un autre besoin. « Écris une fonction fibonacci » n'apprend rien sur un skill PDF.

```json
[
  {"query": "mon chef m'a envoyé Q4_final_v2.xlsx, il veut une colonne marge en % (CA en C, coûts en D)", "should_trigger": true},
  {"query": "fais-moi trois diapos à partir de ce tableau excel de marges", "should_trigger": false}
]
```

**3. Variantes.** Change la structure, pas trois synonymes : capacités puis « Use when » ; intention d'abord (« When the user has… ») ; version deux fois plus courte ; version avec frontière (« Not for… (see …) »).

**4. Comparer.**
```bash
python3 "$FORGERON/scripts/trigger_eval.py" <skill> <skill>/evals/trigger_queries.json --mode static --variants variantes.json
python3 "$FORGERON/scripts/trigger_eval.py" <skill> <skill>/evals/trigger_queries.json --mode live --runs 3 --variants meilleure.json --with-installed
```
- `variantes.json` est une liste de textes. Une variante trop longue ou avec un chevron est écartée d'office.
- `static` compare des mots, gratuitement. Sur 34 demandes neuves, il n'a été d'accord avec de vrais essais qu'une fois sur deux, en ratant surtout les indirectes : sers-t'en pour trouver les mots absents et les voisins, jamais pour conclure. Il dit aussi ce que donnerait **le nom seul**, tout ce que Codex montre par défaut.
- `live` lance Claude Code et coûte des tokens : demande l'accord. Sans `--with-installed`, le skill est seul : c'est le meilleur cas, pas la réalité. Au milieu de 34 autres skills, sur les mêmes 20 demandes, Forgeron part encore 20 fois avec un modèle moyen, mais 8 fois au lieu de 18 avec un petit. Si une copie du skill est déjà installée, remplace cette option par `--competitors ~/.claude/skills`, sinon Claude Code testerait l'ancienne copie.
- Une variante n'est dite « meilleure » que si le hasard ne suffit pas à l'expliquer : il faut au moins 6 demandes qui changent dans le même sens. Sinon, « différence non prouvée » : garde la description actuelle, ou ajoute des demandes.
- Avec `--split 0.6`, un écart de 30 points ou plus entre entraînement et validation veut dire que le périmètre recouvre celui d'un voisin : revois la frontière, pas le texte.

**5. Réécrire.** Une réécriture à partir de toutes les erreurs suffit, deux au plus.
- Demandes manquées : élargis la catégorie, ajoute le contexte d'usage. Si `trigger_eval.py` dit que l'agent cherche d'abord dans les fichiers, change plutôt l'ouverture (section 2).
- Déclenchements à tort : dis ce que le skill ne fait pas, et quel voisin le fait.
- **N'ajoute jamais les mots exacts d'une demande ratée** : cherche la catégorie qu'elle représente.

**6. Choisir** la meilleure sur la **validation**, si l'écart est prouvé. Si l'entraînement dépasse encore nettement la validation une fois la frontière revue, les deux skills se recouvrent : fusionne ou redécoupe ([merging.md](merging.md)), ne retouche plus le texte.

## 7. Particularités par agent

- **Claude Code** : `when_to_use` s'ajoute à la description, mais n'est pas portable. Avec `disable-model-invocation: true`, la description ne sert plus qu'au menu `/`.
- **Codex** : choix d'après le nom par défaut, d'après la description si l'utilisateur la réactive ([platforms.md](platforms.md#codex)), appel direct par `$nom`. Teste dans le réglage réellement utilisé.
- **Cursor** : avec `paths`, le skill reste hors de la liste tant qu'aucun fichier concerné n'est lu.
- **Gemini CLI** : chaque activation demande l'accord de l'utilisateur. Une description trop large devient vite pénible.
