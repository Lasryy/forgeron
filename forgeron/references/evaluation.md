# Évaluer un skill

## Sommaire
1. Principes
2. Le jeu d'evals (`evals/evals.json`)
3. Exécuter avec et sans le skill
4. Noter (`grading.json`)
5. Agréger (`benchmark.py`)
6. Analyser et itérer
7. Tests de déclenchement
8. Plusieurs modèles, plusieurs agents
9. Cycle de vie des evals

## 1. Principes
- Voir un skill se déclencher prouve qu'il a été trouvé, pas qu'il marche. On mesure **séparément** le déclenchement et la qualité du résultat.
- Toute mesure se fait **contre une ligne de base** : sans skill (création) ou ancienne version figée (amélioration).
- Chaque exécution part d'un **contexte neuf**. La session qui a écrit le skill comble ses trous sans le savoir.
- Le résultat n'est pas déterministe : plusieurs essais, on regarde une distribution.
- On note les **résultats**, pas le chemin : une voie inattendue vers le bon résultat est un succès.
- Les dimensions : **résultat** (utilisable ?), **conformité** (suit les consignes et conventions ?), **efficacité** (tokens, temps, essais inutiles).

## 2. Le jeu d'evals (`evals/evals.json`)

Commence par 3 à 5 cas, dont un cas limite. Ajoute les assertions **après** la première exécution : c'est en voyant les sorties qu'on sait ce qu'est « bien ».

```json
{
  "skill_name": "release-notes",
  "evals": [
    {
      "id": "notes-from-tags",
      "prompt": "on sort la 2.4 demain, tu peux me préparer les notes de version depuis v2.3.0 ? le changelog est dans CHANGELOG.md",
      "expected_output": "Une section 2.4.0 ajoutée en tête de CHANGELOG.md, regroupée par type, sans PR interne",
      "files": ["evals/files/repo-sample.tar.gz"],
      "assertions": [
        "CHANGELOG.md contient une section 2.4.0 avant 2.3.0",
        "Les entrées sont groupées sous Ajouts / Corrections / Changements",
        "Aucune entrée étiquetée 'internal' n'apparaît"
      ]
    }
  ]
}
```
- **Prompts réalistes** : contexte, chemins, registre familier, parfois des fautes. « Traite ces données » ne teste rien.
- **Bonnes assertions** : vérifiables et précises (« le fichier est du JSON valide », « exactement 3 mois »). **Mauvaises** : vagues (« la sortie est bonne ») ou fragiles (« contient exactement la phrase X »).
- Ce qui ne se découpe pas en vrai/faux (style, design) passe par la relecture humaine, pas par une assertion forcée.

## 3. Exécuter avec et sans le skill

Espace de travail, à côté du skill :
```
<skill>-workspace/
└── iteration-1/
    ├── <eval-id>/
    │   ├── with_skill/     outputs/  transcript.md  timing.json  grading.json
    │   └── without_skill/  outputs/  transcript.md  timing.json  grading.json
    └── benchmark.json
```
Pour une amélioration : `cp -r <skill> <workspace>/skill-snapshot/` avant toute modification ; la ligne de base s'appelle `old_skill/`.

**Claude Code** : lance tous les sous-agents dans le même tour (avec ET sans), pour qu'ils finissent ensemble. Consigne type :
```
Exécute cette tâche dans un contexte neuf.
- Skill : <chemin absolu du skill>   (pour la ligne de base : « aucun skill »)
- Lis d'abord <chemin>/SKILL.md et suis-le.   (omis pour la ligne de base)
- Tâche : <prompt de l'eval>
- Fichiers d'entrée : <liste ou « aucun »>
- Enregistre les sorties dans : <workspace>/iteration-1/<eval-id>/with_skill/outputs/
- Termine par un résumé de ce que tu as fait dans transcript.md au même endroit.
```
Dès qu'une tâche se termine, recopie `total_tokens` et `duration_ms` de la notification dans `timing.json` : ces valeurs ne sont conservées nulle part ailleurs.
```json
{"total_tokens": 84852, "duration_ms": 23332}
```

**Codex, Gemini CLI, Cursor** : une nouvelle session par exécution. Pour la ligne de base, désactive le skill (Codex : `[[skills.config]] enabled = false` ; Gemini : `/skills disable <nom>` ; Cursor : déplace temporairement le dossier). Note les tokens si l'agent les affiche, sinon la durée.

**Sans sous-agents ni sessions séparées** : exécute toi-même chaque cas en suivant le SKILL.md, signale que c'est un contrôle de cohérence biaisé, et compense par la relecture humaine.

## 4. Noter (`grading.json`)

Un PASS exige une **preuve concrète** citée ; un titre « Résumé » suivi d'une phrase creuse est un FAIL. Ce qui se vérifie par code (fichier existe, JSON valide, nombre de lignes) se vérifie **par un script**, pas à l'œil.
```json
{
  "assertion_results": [
    {"text": "CHANGELOG.md contient une section 2.4.0 avant 2.3.0", "passed": true, "evidence": "ligne 3 : '## [2.4.0] - 2026-12-10', ligne 41 : '## [2.3.0]'"},
    {"text": "Aucune entrée 'internal'", "passed": false, "evidence": "ligne 12 : 'chore(internal): bump ci image'"}
  ],
  "summary": {"passed": 1, "failed": 1, "total": 2, "pass_rate": 0.5}
}
```
Note aussi les assertions elles-mêmes : trop faciles (passent même sans skill), impossibles, invérifiables. Pour départager deux versions, fais une **comparaison à l'aveugle** : un sous-agent reçoit les deux sorties sans savoir laquelle vient de quelle version et juge sur sa propre grille.

## 5. Agréger

```bash
python3 "$FORGERON/scripts/benchmark.py" <workspace>/iteration-1            # écrit benchmark.json et benchmark.md
python3 "$FORGERON/scripts/benchmark.py" <workspace>/iteration-1 --json
```
Le script calcule, pour chaque configuration, taux de réussite, tokens et temps (moyenne ± écart-type), le **delta** avec la ligne de base, et classe les assertions : *non discriminantes* (passent partout), *toujours en échec*, *apport du skill* (passent seulement avec). Lecture : +50 points pour +13 s, ça vaut le coup ; ×2 tokens pour +2 points, non.

## 6. Analyser et itérer

- Supprime ou remplace les assertions **non discriminantes** : elles gonflent le score sans rien mesurer.
- Répare ou retire les assertions **toujours en échec** (cas trop dur, assertion fausse).
- Étudie les assertions où **le skill fait la différence** : quelle consigne ou quel script a compté ?
- **Variance forte** : consigne ambiguë → ajoute un exemple ou précise.
- **Traces** : l'agent perd du temps ? Consigne trop vague, inutile pour ce cas, ou trop d'options. Chaque exécution réécrit le même script ? Intègre-le dans `scripts/`.
- Relecture humaine : montre chaque prompt et sa sortie, demande un retour précis par cas ; garde-le dans `feedback.json` (`{"<eval-id>": "retour"}`, vide = OK).
- Corrige en **généralisant**, garde le skill **court**, explique le **pourquoi** ; si les scores plafonnent malgré des règles en plus, essaie d'en **retirer**.
- Relance tout dans `iteration-N+1/`. Arrête quand les retours sont vides ou que les gains plafonnent.

## 7. Tests de déclenchement

Requêtes : ~20, moitié positives, moitié quasi-pièges, chaque langue, substantielles (voir `description-guide.md` §6).

```bash
# Approximation hors ligne : classe ta description parmi les skills installés
python3 "$FORGERON/scripts/trigger_eval.py" <skill> evals/trigger_queries.json --mode static
# Réel (Claude Code) : copie le skill dans un projet bac à sable et lance `claude -p`
python3 "$FORGERON/scripts/trigger_eval.py" <skill> evals/trigger_queries.json --mode live --runs 3 --split 0.6 --model <id>
```
Une requête positive passe si son taux de déclenchement est ≥ 0,5 ; une négative si < 0,5. Le mode `live` utilise un projet temporaire et ne touche pas à tes dossiers de skills. `--dry-run` montre les commandes sans les lancer.

**Protocole manuel (Codex, Gemini CLI, Cursor)** : installe le skill dans le dossier du projet de test ; pour chaque requête, nouvelle session, colle la requête, note si l'agent a chargé le skill (Codex : mention du skill ou lecture de son SKILL.md ; Gemini : demande d'activation `activate_skill` ; Cursor : badge du skill ou lecture du fichier). Reporte les résultats dans le même JSON avec un champ `triggered` et relance `trigger_eval.py --mode report` pour obtenir les métriques.

**Coexistence** : refais le test avec les skills réellement installés à côté. `find_conflicts.py --skill <skill>` liste les skills dont la description chevauche la tienne.

## 8. Plusieurs modèles, plusieurs agents
- Haiku : les consignes suffisent-elles ? Sonnet : clair et efficace ? Opus : rien de superflu ?
- Une configuration modèle + agent peut tirer profit d'un skill qui en pénalise une autre : teste chaque couple que tu vas réellement utiliser.
- Si un modèle plus petit échoue, ajoute un exemple ou un script plutôt que de la prose.

## 9. Cycle de vie des evals
- Une eval qui atteint ~100 % devient un **test de non-régression** : elle doit continuer à passer à chaque version.
- Chaque bogue signalé par un utilisateur devient une nouvelle eval.
- Si les evals passent **sans** le skill, le modèle a absorbé sa valeur : **retire le skill**.
- Relance les evals à chaque changement de modèle ou d'agent.
