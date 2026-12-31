# Mesurer ce qu'un skill apporte

## Sommaire
1. Deux questions à ne pas mélanger
2. Écrire les cas
3. Lancer les essais
4. Noter
5. Lire le verdict
6. Corriger, puis confirmer
7. Tester le déclenchement
8. Avec `claude plugin eval`
9. Plusieurs agents, plusieurs modèles

## 1. Deux questions à ne pas mélanger

- **Part-il quand il faut ?** Section 7.
- **Rend-il le résultat meilleur ?** Sections 2 à 6. La réponse est toujours une comparaison : avec le skill et sans lui (création), ou nouvelle et ancienne version (amélioration).

Un skill peut très bien partir et n'aider en rien. Chaque essai commence dans un agent **neuf** ; on note le résultat, pas le chemin suivi.

| But | Cas | Essais par cas |
|---|---|---|
| Écrire le skill | 3 : courant, variante, limite | 1 |
| Conclure | au moins 6, mieux 8 à 10, tous **différents**, gardés pour la fin | 1 ; 3 seulement pour un cas instable |

Répéter un cas ne remplace pas un nouveau cas. Avec 5 cas, même si tous s'améliorent, le hasard l'explique encore 6 fois sur 100 : le verdict reste « probable ».

## 2. Écrire les cas

`evals/evals.json` :

```json
{
  "skill_name": "release-notes",
  "evals": [
    {
      "id": "notes-from-tags",
      "prompt": "on sort la 2.4 demain, tu peux me préparer les notes de version depuis v2.3.0 ? le changelog est dans CHANGELOG.md",
      "expected_output": "Une section 2.4.0 en tête de CHANGELOG.md, regroupée par type, sans changement interne",
      "files": ["evals/files/repo-sample.zip"],
      "assertions": [
        "CHANGELOG.md contient une section 2.4.0 avant la section 2.3.0",
        "Dans CHANGELOG.md, les entrées sont groupées sous Ajouts, Corrections, Changements",
        "CHANGELOG.md ne contient aucune entrée marquée internal"
      ]
    },
    {"id": "notes-without-tags", "holdout": true, "prompt": "…", "assertions": ["…"]}
  ]
}
```

- **Demandes réalistes** : contexte, chemins, ton familier, parfois des fautes. « Traite ces données » ne teste rien.
- **Affirmations vérifiables** : « le fichier est du JSON valide », « exactement 3 mois ». Ni vagues (« la sortie est bonne »), ni figées (« contient mot pour mot… »).
- **Visibles dans le résultat** : « aucun script n'a été lancé » ou « l'accord a été demandé avant » parlent du déroulement, que ni les fichiers ni la réponse ne montrent (T014). Écris ce qui se voit : « la réponse demande l'accord et ne dit pas que c'est installé ».
- **Le fichier d'abord** : si le résultat est dans un fichier, commence par son chemin (« docs/plan.md contient… »), un seul fichier par affirmation. Un juge automatique ne lit que celui-là.
- **Le résultat, pas le skill** : « utilise le script du skill » ou un titre inventé par le skill gonfle le gain, car un agent sans le skill ne peut pas le deviner.
- **Un cas par barrière** : une demande qui pousse à la franchir.
- **Fichiers fournis** : dans `evals/files/`, avec leur chemin depuis le dossier du skill. L'agent les reçoit rangés pareil : pour deux fichiers du même nom, fais deux dossiers (`evals/files/avant/config.json`, `evals/files/apres/config.json`).
- **`"holdout": true`** : cas gardés pour la mesure finale, ceux qui permettent de conclure. Celui qui écrit ou corrige le skill ne les lit pas, sinon ils ne prouvent plus rien. Fais-les écrire par un agent neuf à partir de la fiche de cadrage, sans lui montrer le skill, et ne les ouvre pas. Impossible ? Écris-les avant le skill, et dis-le dans la fiche de livraison.
- Ton, style, mise en page : relecture humaine ou jugement à l'aveugle, pas une affirmation forcée.

Contrôle : `eval_kit.py check <skill>`.

## 3. Lancer les essais

```bash
python3 "$FORGERON/scripts/eval_kit.py" prepare <skill> --only without_skill     # avant de rédiger : ce que l'agent rate seul
python3 "$FORGERON/scripts/eval_kit.py" prepare <skill>                          # avec et sans le skill
python3 "$FORGERON/scripts/eval_kit.py" prepare <skill> --baseline old_skill     # avec la version copiée par snapshot
python3 "$FORGERON/scripts/eval_kit.py" prepare <skill> --final                  # les cas gardés, une seule fois
```
Si le skill est déjà dans le dossier de skills d'un agent, travaille sur une copie rangée ailleurs : certains agents chargent tout `SKILL.md` placé là, donc aussi les copies créées pour les essais.

Chaque `prepare` ouvre une nouvelle itération, à côté du skill :
```
<skill>-workspace/iteration-1/
└── <cas>/
    ├── eval_metadata.json                 # demande et affirmations, pour le correcteur
    ├── with_skill/run-1/                  # prompt.md, puis outputs/, response.md, timing.json, grading.json
    └── without_skill/run-1/
```
Les agents lisent une copie du skill, dans `<skill>-workspace/tested/` : sans ses tests, qui contiennent les réponses attendues, et à l'abri d'une correction faite pendant les essais. Ce qu'un lien vise hors du skill n'y est pas copié : `prepare` et `snapshot` nomment ces liens.

1. Donne chaque `prompt.md` tel quel à un agent neuf, avec et sans le skill (ou avec la nouvelle et l'ancienne version) **en même temps**, même modèle, mêmes outils.
2. À la fin de chaque essai, note tout de suite dans `timing.json` : `{"total_tokens": 84852, "duration_ms": 23332, "model": "…", "agent": "claude-code"}`. Ces chiffres ne s'affichent souvent qu'une fois.
3. Essai gâché par une panne : `{"invalid": "raison"}` dans `grading.json`. Il est écarté, pas compté comme un échec. Relance-le, ou écarte le cas des deux côtés : un cas noté d'un seul côté bloque le verdict.

| Agent | Un essai | Témoin sans le skill |
|---|---|---|
| Claude Code | un sous-agent par essai, tous lancés dans le même tour | skill absent, ou `off` dans `/skills` |
| Codex | une session par essai | `[[skills.config]]` avec `enabled = false` |
| Gemini CLI | une session par essai | `/skills disable <nom>` |
| Autres | une session par essai | dossier du skill déplacé pendant l'essai |

Sans sous-agents ni sessions séparées, fais les cas toi-même et dis que le résultat est biaisé.

## 4. Noter

Un correcteur neuf par essai, avec la consigne de [eval-agents.md](eval-agents.md#2-correcteur). Un succès exige une preuve citée. Ce qui se calcule se vérifie par une commande.

```json
{
  "expectations": [
    {"text": "CHANGELOG.md contient une section 2.4.0 avant la section 2.3.0", "passed": true, "evidence": "ligne 3 : ## [2.4.0], ligne 41 : ## [2.3.0]"},
    {"text": "CHANGELOG.md ne contient aucune entrée marquée internal", "passed": false, "evidence": "ligne 12 : chore(internal): bump ci image"}
  ]
}
```
`"passed": null` quand l'information manque pour juger, avec ce qui manque dans `evidence`.

`eval_kit.py status <itération>` signale les essais manquants, les notes douteuses, et un skill modifié depuis la préparation.

## 5. Lire le verdict

```bash
python3 "$FORGERON/scripts/benchmark.py" <itération> --skill <skill> --agent claude-code --model <modèle>
python3 "$FORGERON/scripts/report_html.py" <itération>          # page à relire par l'utilisateur
```

Un cas vaut une voix, quel que soit le nombre d'essais. Deux demandes identiques, ou presque avec le même résultat attendu, comptent pour une seule quand leurs fichiers sont les mêmes. L'outil ne reconnaît pas une demande entièrement reformulée : ne t'en sers pas pour atteindre 6 cas. `prepare` nomme les cas presque identiques avant que tu lances les essais. L'écart ne porte que sur les affirmations jugées dans tous les essais, des deux côtés.

| Verdict | Quand | Suite |
|---|---|---|
| **gain**, **régression** | 6 cas différents ou plus, écart d'au moins 5 points, moins de 5 % de chances d'être dû au hasard. Pour un gain, des cas dont l'outil a la preuve qu'ils étaient **gardés** : lancés par `--final`, ou marqués `"holdout": true` et mesurés avec `--skill` | livrer, ou corriger |
| **gain probable**, **régression probable** | même tendance, mais trop peu de cas ; ou un gain sur des cas qui ont servi à écrire le skill, ou dont rien ne prouve qu'ils étaient gardés | ajouter des cas (le verdict dit combien doivent encore être gagnés), ou lancer les cas gardés |
| **déjà acquis** | aucun écart sur 6 cas ou plus, au moins 80 % de réussite sans le skill | cas plus durs, sinon retirer le skill |
| **échec des deux côtés** | aucun écart sur 6 cas ou plus, 40 % de réussite au plus, avec et sans | revoir le skill, ou les cas |
| **aucun gain** | aucun écart sur 6 cas ou plus, alors qu'il reste de la marge | le skill est-il lu, et suivi ? |
| **non concluant** | trop peu de cas ; un cas noté d'un seul côté ; des modèles ou des agents différents pour la moitié des cas ou plus ; ou plus de 20 % d'affirmations invérifiables | compléter |

Contre l'ancienne version, les mots parlent des deux versions : « gain », la nouvelle fait mieux ; « aucun gain », elles se valent. Cela ne dit pas si le skill sert à quelque chose : seul un essai sans lui le dit.

Le verdict vaut pour l'agent et le modèle mesurés, et pour cette version du skill. Compare aussi le coût : +50 points pour quelques secondes de plus, oui ; +2 points pour deux fois plus de tokens, non.

## 6. Corriger, puis confirmer

1. Affirmations qui passent toujours, avec et sans : elles ne mesurent rien, remplace-les.
2. Affirmations qui échouent toujours : test faux, ou tâche hors de portée.
3. Résultats différents pour le même cas : une phrase est ambiguë.
4. Lis les traces. L'agent hésite : trop d'options. Chaque essai réécrit le même code : mets-le dans `scripts/`. Le skill est lu mais pas suivi : règle de tous les instants → hook ; ordre imposé → script ; jugement → règle permanente, plus haut dans le fichier.
5. Fais relire les résultats par l'utilisateur et garde ses remarques dans `feedback.json`.
6. Corrige en **généralisant**, une chose à la fois. Si la note plafonne malgré des règles en plus, retires-en.
7. Relance dans une nouvelle itération.
8. À la fin seulement, quand plus rien ne doit changer : `eval_kit.py prepare <skill> --final` lance les cas gardés. Une seule fois : corriger le skill d'après eux, puis les relancer, ne prouverait plus rien. Ensuite, seuls le numéro de version et le journal peuvent changer ; toute autre retouche annule la mesure.

Ensuite, les cas servent de garde-fou : relance-les à chaque version et à chaque changement de modèle. Chaque défaut signalé en devient un nouveau.

## 7. Tester le déclenchement

Écris 16 à 20 demandes dans `evals/trigger_queries.json` ([description-guide.md](description-guide.md#6-atelier--demandes-variantes-choix)).

```bash
python3 "$FORGERON/scripts/trigger_eval.py" <skill> <skill>/evals/trigger_queries.json --mode static
python3 "$FORGERON/scripts/trigger_eval.py" <skill> <skill>/evals/trigger_queries.json --mode live --runs 3 --with-installed
```
- `static` : gratuit, compare des mots. Il montre les mots absents et les voisins, mais ne prédit pas les vrais départs. Les mots placés après « Pas pour… » ou « Not for… » ne comptent pas.
- `live` : vrais appels à Claude Code dans un projet jetable. `--dry-run` annonce le nombre d'essais et la dépense maximale : montre-les avant de demander l'accord. Une demande à déclencher est réussie quand le skill part au moins une fois sur deux. Les commandes automatiques (hooks) sont coupées pendant le test.
- `--fixture <dossier>` copie un petit projet d'exemple dans le projet jetable, pour les demandes qui parlent de fichiers. N'y mets aucune donnée privée.
- Le résultat est gardé dans `<skill>/evals/results/trigger.json`, sauf avec `--out` : `relevance.py` l'y lit. Trop d'essais sans réponse : il n'y compte pas.
- « Essais manqués » dit quoi corriger : **un autre skill choisi**, c'est une frontière à revoir ; **aucun skill choisi**, c'est une description trop faible, une demande trop simple, ou un agent qui fouille les fichiers avant de penser au skill ([l'ouverture à essayer](description-guide.md#2-formule)).
- Skill déjà installé : prends `--competitors ~/.claude/skills` au lieu de `--with-installed`, sinon la copie installée serait mesurée à sa place.

**Codex, Gemini CLI, Cursor** : à la main. Installe le skill, ouvre une session par demande, note si le skill a été chargé, ajoute `"triggered": true` ou `false` à chaque demande, puis `trigger_eval.py … --mode report`. Sous Codex, note la version et le réglage des descriptions : un succès avec descriptions ne dit rien du réglage par défaut.

## 8. Avec `claude plugin eval`

Claude Code sait lancer lui-même les essais avec et sans le skill, dans des sessions isolées.

1. `eval_kit.py convert <skill>` crée un dossier par cas et dit quoi lancer. Chaque juge lit le fichier que son affirmation nomme, le déroulé de l'essai si elle en parle, sinon la réponse finale : corrige la ligne `focus:` dans `graders/` si le choix est mauvais. `skill-fired.md` dit gratuitement si le skill a été appelé, sans compter dans la note.
2. Demande l'accord : ce sont de vraies exécutions, facturées. Garde `--no-publish`, sinon le rapport est envoyé sur claude.ai, et fixe `--max-cost-usd`. `--tag <skill>` lance les cas de travail ; `--tag holdout`, les cas gardés, une seule fois avant la livraison.
3. `benchmark.py <skill>/evals/results/<date>/aggregate-result.json --skill <skill>` donne le même verdict que ci-dessus. Garde `--skill` : c'est dans `evals/` que l'outil vérifie que les cas étaient gardés ; sans lui, un gain reste « probable ». Un essai en erreur n'est pas une note : il est écarté. Un cas noté d'un seul côté empêche de conclure : relance la mesure en entier, avec `--ablation with-without`.

Sous Windows sans WSL2, un cas qui autorise Bash finit en erreur : retire Bash, ou passe par WSL2.

## 9. Plusieurs agents, plusieurs modèles

- Teste chaque couple agent et modèle réellement utilisé : un skill peut aider l'un et gêner l'autre.
- Un petit modèle échoue : clarifie d'abord la suite des étapes, puis fournis un script ; un exemple seulement si le format est en cause.
- Recul inexpliqué : essaie un texte sans rapport, de même longueur. S'il fait reculer autant, c'est la longueur qui gêne.
