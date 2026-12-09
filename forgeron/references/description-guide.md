# L'art d'écrire la description

## Sommaire
1. Ce que fait la description
2. Formule
3. Règles
4. Bons et mauvais exemples
5. Descriptions bilingues
6. Atelier : variantes, tests, choix
7. Cas particuliers (Claude Code, Codex, Cursor)

## 1. Ce que fait la description

Au démarrage, l'agent ne voit de chaque skill que `name` et `description`. Il décide seul, de façon probabiliste, de charger un corps. La description porte donc **tout** le déclenchement : c'est à la fois la doc et la condition de sélection.

Deux faits à garder en tête :
- les agents **sous-déclenchent** plutôt qu'ils ne sur-déclenchent : sois explicite, voire un peu insistant ;
- un agent ne consulte un skill que pour une tâche qu'il ne sait pas déjà bien faire seul : une demande triviale ne déclenche rien, quelle que soit la description.

## 2. Formule

```
[Capacités concrètes, verbes à la 3e personne] + [objets, formats, outils nommés]
Use when [intentions de l'utilisateur, formulations réelles, cas où il ne nomme pas le domaine].
[Optionnel] Also for <langue> requests: [mots déclencheurs dans cette langue].
[Optionnel] Not for [voisins proches qui relèvent d'un autre skill].
```

## 3. Règles

| Règle | Pourquoi | Contrôle |
|---|---|---|
| ≤ 1 024 caractères, non vide | limite du standard | E022/E023 |
| Aucun `<`, `>` ni balise XML | refusé par Anthropic, mal affiché dans Claude Code | E024 |
| 3e personne (« Creates », « Génère ») | injectée dans le prompt système | W025 |
| Une clause « quand » (« Use when », « À utiliser quand ») | l'agent doit savoir quand agir | W026 |
| Essentiel dans les ~200 premiers caractères | troncatures Codex, Claude Code, claude.ai | lint |
| Intentions de l'utilisateur, pas mécanique interne | l'agent compare à la demande | relecture |
| Mots réellement tapés : termes métier, extensions (`.xlsx`), synonymes, abréviations | correspondance avec la demande | relecture |
| Bornes quand un voisin existe (« Not for… ») | évite de voler les déclenchements | `find_conflicts.py` |
| Pas de résumé du déroulé | l'agent suivrait le résumé au lieu du skill | relecture |
| Quelques phrases, pas un paragraphe-fleuve | coût payé à chaque requête, pour chaque skill | lint |

## 4. Bons et mauvais exemples

| ✗ À éviter | ✓ Mieux |
|---|---|
| `Helps with documents` | `Creates, edits and comments .docx files, including tracked changes. Use when the user asks for a Word document, a .docx, a redline or contract edits.` |
| `API helper` | `Writes code that calls the Gemini API for text, chat, image generation and streaming. Use when code imports google.genai or the user mentions Gemini.` |
| `I help you review code` | `Reviews Python changes against the team checklist (typing, errors, tests, security). Use when the user asks for a code review, a PR review or feedback on a diff.` |
| `Use for anything about data` | `Cleans and summarizes CSV/TSV exports from the CRM. Use when the user shares a CRM export or asks about leads, pipeline or churn in a spreadsheet. Not for Excel formula editing.` |
| `Génère des comptes rendus.` | `Rédige des comptes rendus de réunion au format maison (décisions, actions, responsables, échéances). À utiliser quand l'utilisateur colle des notes brutes, une transcription, ou demande un CR ou un compte rendu.` |
| `description: Use when: release` (YAML cassé) | `description: >-` suivi du texte sur les lignes suivantes |

## 5. Descriptions bilingues

- Si les utilisateurs écrivent en français **et** en anglais, la description contient les déclencheurs des deux langues. Phrase principale dans la langue dominante, puis : `Also for French requests: …` ou `Aussi pour les demandes en anglais : …`.
- Mets les mots-clés, pas des traductions complètes : « créer un skill, faire un skill de ce qu'on vient de faire, auditer un skill ».
- Les tests de déclenchement contiennent des requêtes dans chaque langue, avec registre familier et fautes de frappe.
- Garde les termes techniques tels que les gens les tapent (« PR », « commit », « release notes » sont souvent écrits en anglais par des francophones).

## 6. Atelier : variantes, tests, choix

```
Atelier description :
- [ ] 1. Écrire ~20 requêtes de test (8–10 positives, 8–10 quasi-pièges négatifs)
- [ ] 2. Séparer 60 % entraînement / 40 % validation
- [ ] 3. Rédiger 3 à 5 variantes structurellement différentes
- [ ] 4. Tester chaque variante (static puis live), 3 essais par requête
- [ ] 5. Corriger à partir des échecs d'entraînement seulement
- [ ] 6. Garder la meilleure variante sur la validation
- [ ] 7. Contrôle final sur 5–10 requêtes neuves
```

**1. Requêtes.** Réalistes : chemins de fichiers, contexte personnel (« mon chef veut… »), noms de colonnes, fautes, abréviations, longueurs variées. Les meilleures positives sont celles où le lien avec le skill n'est **pas** évident. Les meilleures négatives sont des **quasi-pièges** : mêmes mots, autre besoin. « Écris une fonction fibonacci » n'est pas un bon négatif pour un skill PDF : il ne teste rien.

Format (`evals/trigger_queries.json`) :
```json
[
  {"query": "mon chef m'a envoyé Q4_final_v2.xlsx, il veut une colonne marge en % (CA en C, coûts en D)", "should_trigger": true},
  {"query": "convertis ce json en yaml vite fait", "should_trigger": false}
]
```

**3. Variantes.** Change la structure, pas trois synonymes : (a) capacités puis « Use when » ; (b) intention d'abord (« When the user has… ») ; (c) liste de déclencheurs ; (d) version avec bornes « Not for » ; (e) version courte < 300 caractères.

**4. Tester.**
```bash
python3 "$FORGERON/scripts/trigger_eval.py" <skill> evals/trigger_queries.json --mode static --variants variantes.json
python3 "$FORGERON/scripts/trigger_eval.py" <skill> evals/trigger_queries.json --mode live --runs 3 --split 0.6
```
`variantes.json` est une liste de chaînes. Le mode `static` classe ta description parmi celles des skills installés : rapide, gratuit, approximatif. Le mode `live` lance `claude -p` et observe l'appel réel du skill. Pour Codex, Gemini CLI et Cursor, suis le protocole manuel de `evaluation.md`.

**5. Corriger.**
- Faux négatifs → description trop étroite : élargis la catégorie, ajoute le contexte d'usage (« même s'il ne dit pas… »).
- Faux positifs → trop large : précise ce que le skill ne fait pas, marque la frontière avec le voisin.
- N'ajoute **jamais** les mots exacts d'une requête ratée : c'est du sur-apprentissage. Cherche la catégorie qu'elle représente.
- Bloqué après plusieurs essais ? Change de structure plutôt que de retoucher.
- Revérifie la limite de 1 024 caractères : les descriptions grossissent pendant l'optimisation.

**6. Choisir** la variante au meilleur taux sur la **validation**, pas sur l'entraînement : la dernière n'est pas forcément la meilleure. Environ 5 itérations suffisent ; si rien ne bouge, ce sont peut-être les requêtes (trop faciles, trop dures, mal étiquetées).

## 7. Cas particuliers

- **Claude Code** : `when_to_use` s'ajoute à la description (plafond commun de 1 536 caractères), mais n'est pas portable ; préfère tout mettre dans `description`. Un skill avec `disable-model-invocation: true` n'a plus sa description dans le contexte : sa description sert alors au menu `/` et aux humains.
- **Codex** : implicite via la description, explicite via `$nom` ; `policy.allow_implicit_invocation: false` dans `agents/openai.yaml` coupe le déclenchement automatique.
- **Cursor** : `paths` limite le skill à certains fichiers ; un skill dans un sous-dossier du dépôt n'apparaît que pour les fichiers de ce dossier.
- **Gemini CLI** : chaque activation demande le consentement de l'utilisateur : une description qui sur-déclenche devient vite pénible.
