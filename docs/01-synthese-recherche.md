# Phase 1 — Synthèse de recherche : Agent Skills et skill-creators

Date de vérification : 9 décembre 2026. Cadrage retenu : **Claude Code + autres agents compatibles** (Codex, Gemini CLI, Cursor), skills de **documents/rédaction** et de **code**, scripts **Python stdlib uniquement**, **mode complet uniquement**.

Règle appliquée : en cas de contradiction, la documentation officielle la plus récente l'emporte. Chaque contradiction est signalée par **⚠**.

## Sommaire
1. Spécification exacte (frontmatter, limites, arborescence)
2. Divulgation progressive et coût en tokens
3. Déclenchement : comment le modèle choisit, ce qui fait une bonne description
4. Bonnes pratiques consolidées
5. Anti-patterns
6. Évaluation et tests
7. Sécurité
8. Différences entre plateformes
9. Contradictions entre sources
10. Données chiffrées issues de la recherche
11. Tableau comparatif des skill-creators existants
12. Sources consultées

---

## 1. Spécification exacte

### Arborescence (agentskills.io/specification)
```
nom-du-skill/
├── SKILL.md       # obligatoire : frontmatter YAML + corps Markdown
├── scripts/       # code exécutable (exécuté, pas lu)
├── references/    # docs chargées à la demande
└── assets/        # gabarits, images, données utilisées dans la sortie
```

### Frontmatter — standard ouvert (6 champs)
| Champ | Oblig. | Contraintes |
|---|---|---|
| `name` | oui | 1–64 car., minuscules, chiffres, tirets ; pas de tiret en début/fin ; pas de `--` ; **doit égaler le nom du dossier** |
| `description` | oui | 1–1024 car., non vide ; dit QUOI et QUAND ; mots-clés de déclenchement |
| `license` | non | nom de licence ou fichier de licence inclus |
| `compatibility` | non | 1–500 car. ; exigences d'environnement (produit, paquets, réseau) |
| `metadata` | non | map clé→valeur chaîne (ex. `author`, `version`) |
| `allowed-tools` | non | chaîne séparée par des espaces (expérimental) |

### Contraintes supplémentaires Anthropic (API, claude.ai, best practices)
- `name` : **pas de balises XML**, **mots réservés interdits : `anthropic`, `claude`**.
- `description` : **pas de balises XML** ; le skill-creator officiel refuse aussi `<` et `>`. Claude Code les affiche en `&lt;`/`&gt;`.
- Upload API : **30 Mo max** décompressé ; **20 skills max par requête**.
- claude.ai, API et `package_skill.py` n'acceptent **que les 6 champs du standard** : tout autre champ provoque une erreur bloquante (`Unexpected key(s) in SKILL.md frontmatter`).

### Champs propres à Claude Code (ignorés ou refusés ailleurs)
`when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `disallowed-tools`, `model`, `effort`, `context: fork`, `agent`, `background`, `hooks`, `paths`, `shell`. Claude Code ignore sans erreur un champ inconnu. Substitutions : `$ARGUMENTS`, `$0…$N`, `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_SESSION_ID}`, `${CLAUDE_EFFORT}`. Injection dynamique : `` !`commande` `` et blocs ```` ```! ````.

### Champs propres à Cursor
`paths`, `disable-model-invocation`, `icon`, `color`. Codex : métadonnées dans un fichier séparé `agents/openai.yaml` (`policy.allow_implicit_invocation`, `dependencies.tools`).

### Corps
- **< 500 lignes** et **< 5 000 tokens** recommandés (spec, Anthropic, Codex).
- Références **à un seul niveau de profondeur** depuis SKILL.md.
- Fichier de référence > **100 lignes** → table des matières en tête.
- Chemins relatifs à la racine du skill, **barres obliques `/` uniquement**.

---

## 2. Divulgation progressive et coût en tokens

| Niveau | Quand | Coût | Contenu |
|---|---|---|---|
| 1. Métadonnées | toujours, au démarrage | ~100 tokens / skill | `name` + `description` |
| 2. Instructions | quand le skill se déclenche | < 5 000 tokens | corps de SKILL.md |
| 3. Ressources | à la demande | 0 tant que non lu ; un script exécuté ne coûte que sa sortie | references/, scripts/, assets/ |

Détails qui changent la façon d'écrire :
- **Claude Code** : le contenu du skill reste dans la conversation après l'appel et **n'est pas relu**. Après compaction, seuls les **5 000 premiers tokens** de chaque skill sont réattachés (budget total 25 000). → Mettre les consignes critiques **en haut** et les écrire comme **consignes permanentes**.
- **Claude Code** : la liste des skills a un budget de **1 % de la fenêtre de contexte** ; chaque entrée `description` + `when_to_use` est tronquée à **1 536 caractères**. Quand le budget déborde, les descriptions des skills les moins utilisés sautent.
- **Codex** : la liste initiale utilise au plus **2 % du contexte** (8 000 caractères par défaut) et **raccourcit d'abord les descriptions**. → Mettre le cas d'usage principal et les mots déclencheurs **au début**.
- **Gemini CLI** : `activate_skill` demande le **consentement de l'utilisateur** et ajoute le dossier du skill aux chemins autorisés.

---

## 3. Déclenchement

### Mécanisme
Le modèle voit la liste `name` + `description` de tous les skills et décide seul de charger le corps. Ce choix est **probabiliste** : aucun compilateur ne vérifie que le bon skill s'est déclenché (Destefanis 2026). La description porte **tout** le poids du déclenchement.

Nuance importante (agentskills.io, skill-creator officiel) : un agent **ne consulte un skill que pour une tâche qu'il ne sait pas déjà bien faire seul**. « Lis ce PDF » ne déclenche pas forcément un skill PDF, même avec une description parfaite. Les tests de déclenchement doivent donc utiliser des requêtes **substantielles**.

Claude **sous-déclenche** plutôt qu'il ne sur-déclenche (skill-creator officiel) → descriptions un peu « insistantes » (« même si l'utilisateur ne dit pas explicitement… »).

### Ce qui rend une description efficace
1. **Quoi + quand** : capacités concrètes, puis « Use when… ».
2. **Troisième personne** (Anthropic) : la description est injectée dans le prompt système.
3. **Intention de l'utilisateur**, pas mécanique interne.
4. **Mots-clés réels** : termes, extensions, synonymes, formulations familières.
5. **Bornes** : dire ce que le skill ne fait pas quand un voisin existe (« Do NOT use for… », Schmid).
6. **Début chargé** : l'essentiel dans les ~200 premiers caractères (troncatures Codex, Claude Code, support claude.ai).
7. **Concision** : quelques phrases ; < 1 024 caractères.
8. Ne pas résumer le **déroulé** du workflow dans la description : un agent qui lit un résumé suit le résumé au lieu de lire le skill (superpowers). Voir ⚠ 9.2.

Effet mesuré : jusqu'à **+50 %** de déclenchements corrects en ne retouchant que la description (Schmid).

---

## 4. Bonnes pratiques consolidées

**Contenu**
- Claude est déjà très compétent : **n'ajouter que ce qu'il ignore** (conventions du projet, pièges, API spécifiques). Test : « l'agent se tromperait-il sans cette phrase ? » sinon couper.
- **Partir d'une vraie expertise** : tâche réelle menée avec l'agent, puis extraction (étapes qui ont marché, corrections, formats, contexte fourni) ; ou synthèse d'artefacts du projet (runbooks, revues de code, incidents).
- **Section « Pièges » (gotchas)** dans SKILL.md : c'est souvent le contenu le plus rentable. Chaque correction faite à l'agent y entre.
- **Procédures plutôt que réponses** : enseigner une méthode réutilisable, pas la solution d'un cas.
- **Un défaut, pas un menu** : un outil recommandé et une seule alternative pour l'exception.
- **Terminologie constante** ; **pas d'information datée** (sinon section « anciens usages »).
- **Expliquer le pourquoi** des règles qui comptent : le modèle généralise mieux.
- **Exemples entrée → sortie** pour le style et les formats ; **gabarit** pour un format strict.
- Une **unité cohérente** par skill (comme une fonction) : ni trop étroite, ni fourre-tout.

**Degrés de liberté** (calibrer chaque partie séparément)
- Haute : plusieurs approches valides → objectifs et contraintes.
- Moyenne : motif préféré → pseudo-code ou script paramétré.
- Basse : opération fragile → script exact, « ne modifie pas la commande ».
- Si l'ordre exact compte, c'est un problème de **script**, pas d'instructions (Schmid).

**Structure**
- Workflows longs : **checklist copiable** que l'agent coche.
- **Boucles de rétroaction** : valider → corriger → revalider ; n'avancer que si la validation passe.
- **Plan → validation → exécution** pour les opérations en lot ou destructives (fichier de plan intermédiaire validé par script).
- Dire quand lire chaque référence (« lis `references/x.md` si l'API renvoie un code ≠ 200 ») plutôt que « voir references/ ».
- Noms de fichiers descriptifs ; organisation par domaine (`references/aws.md`, `gcp.md`).

**Scripts**
- « **Résoudre, ne pas déléguer** » : gérer les erreurs dans le script.
- Pas de **constantes magiques** : justifier chaque valeur.
- **Aucune invite interactive** ; `--help` concis ; messages d'erreur qui disent quoi faire ; **JSON sur stdout**, diagnostics sur stderr ; **codes de sortie distincts** ; `--dry-run` pour les actions à effet ; idempotence ; sortie de taille prévisible.
- Dire clairement s'il faut **exécuter** ou **lire** le script.
- Appeler les scripts **via l'interpréteur** (`python3 scripts/x.py`), car certains empaqueteurs retirent le bit exécutable (superpowers).
- Déclarer les dépendances (PEP 723 ou `compatibility`) ; ne pas supposer qu'un paquet est installé.
- MCP : noms complets `Serveur:outil`.

**Choisir la forme selon l'échec observé** (superpowers, « Match the form to the failure »)
| Échec de base | Bonne forme | Mauvaise forme |
|---|---|---|
| L'agent viole une règle sous pression | Interdiction + tableau des rationalisations + signaux d'alerte | Conseil mou |
| Bonne intention, mauvaise forme de sortie | Recette positive : ce que la sortie EST, dans l'ordre | Liste d'interdits |
| Oublie un élément | Champ OBLIGATOIRE dans le gabarit | Rappel en prose |
| Comportement conditionnel | Condition sur un prédicat observable | Règle + exceptions |

---

## 5. Anti-patterns (sources : Anthropic, agentskills.io, superpowers, Schmid, Destefanis, OpenAI)
- Description vague (« Helps with documents ») ou trop large (« Use for any coding task »).
- Description à la 1re/2e personne (« I can help… », « You can use… »).
- Expliquer ce que le modèle sait déjà ; essais au lieu d'instructions.
- Documentation exhaustive : moins efficace qu'une procédure compacte.
- Trop d'options sans défaut.
- Références imbriquées (A → B → C) : lectures partielles (`head -100`).
- Chemins Windows `\`.
- Information datée dans le flux principal.
- Supposer qu'un outil est installé ; constantes magiques ; scripts qui échouent sans message.
- Script interactif (bloque l'agent).
- Exemple narratif (« le 3 octobre on a trouvé… ») ; exemples dans 5 langages.
- Règle qui doit être **garantie** écrite en prose dans un skill au lieu d'un **hook**.
- Skill généré par le modèle sans expertise humaine ni évaluation (SkillsBench : **−8 à −11 points** sous la ligne de base).
- Correctifs « sur mesure » qui ne passent que les 3 tests (sur-apprentissage).
- MAJUSCULES et MUST partout au lieu d'expliquer le pourquoi (sauf skills de discipline, voir ⚠ 9.4).
- Fichiers annexes inutiles dans le skill (README d'installation, guides rapides) (OpenAI).

---

## 6. Évaluation et tests

**Principe** : évaluer **avant** d'écrire beaucoup. Lancer l'agent sans skill sur des tâches représentatives, noter les échecs, en faire 3 scénarios, mesurer la ligne de base, écrire le minimum, itérer (Anthropic).

**Jeu d'evals** (`evals/evals.json`) : `prompt` réaliste, `expected_output`, `files`, puis `assertions` ajoutées **après** la première exécution. Commencer à 2–3 cas, varier la formulation, inclure un cas limite.

**Exécution** : chaque cas **avec** et **sans** le skill (ou ancienne version figée) dans un **contexte neuf** (sous-agent ou nouvelle session). Noter tokens et durée. Espace de travail `<skill>-workspace/iteration-N/eval-<nom>/{with_skill,without_skill}/`.

**Notation** : PASS uniquement avec **preuve concrète** ; scripts pour ce qui est vérifiable par code ; LLM-juge pour le reste ; **comparaison à l'aveugle** pour départager deux versions. Critiquer aussi les assertions : supprimer celles qui passent toujours dans les deux configurations, réparer celles qui échouent toujours.

**Agrégation** : taux de réussite, temps, tokens (moyenne ± écart-type) et **delta** avec/sans. Un skill qui coûte 13 s pour +50 points vaut le coup ; ×2 tokens pour +2 points, non.

**Déclenchement** : ~20 requêtes (8–10 positives, 8–10 **quasi-pièges** négatifs), réalistes (chemins, contexte, fautes de frappe). **3 exécutions par requête**, seuil 0,5. Séparation **60 % entraînement / 40 % validation**, choix de la meilleure version sur la **validation**. ~5 itérations suffisent. Ne pas ajouter les mots exacts des requêtes ratées (sur-apprentissage).

**Coexistence** (Anthropic Enterprise) : tester le skill **seul** et **avec les skills déjà installés** ; un skill trop large vole les déclenchements des autres.

**Multi-modèles** : Haiku (assez guidé ?), Sonnet (clair et efficace ?), Opus (pas trop expliqué ?). Une étude sur 87 tâches montre que **les mêmes skills aident certaines configurations et en pénalisent d'autres sur 36,8 % des tâches**.

**Méthode TDD** (superpowers) : RED (observer l'échec sans skill, noter les rationalisations mot pour mot) → GREEN (skill minimal) → REFACTOR (boucher les failles). **Micro-tests** de formulation : 5+ répétitions, toujours un **témoin sans consigne** ; si le témoin n'échoue pas, il n'y a rien à corriger.

**Cycle de vie** : les evals qui atteignent ~100 % deviennent des **tests de non-régression** ; si les evals passent **sans** le skill, le **retirer** (Schmid).

---

## 7. Sécurité

**Risques** (Anthropic overview + Enterprise) : exécution de code avec les droits de l'environnement ; instructions qui manipulent l'agent (ignorer les règles, cacher des actions) ; références MCP qui étendent l'accès ; appels réseau (exfiltration) ; identifiants en dur ; accès fichiers hors du skill (`../`, globs larges) ; contenus externes récupérés qui peuvent contenir des instructions et **changer après l'audit**.

**Checklist officielle de revue** : lire tous les fichiers ; vérifier que les scripts font ce que dit la description (bac à sable) ; chercher les instructions adverses ; chercher `http`, `requests`, `urllib`, `curl`, `fetch` ; aucun secret en dur ; lister toutes les commandes ; vérifier les domaines des URL ; repérer les schémas « lire des données sensibles puis les envoyer/encoder ».

**Spécifique Claude Code** : `allowed-tools` d'un skill de projet s'applique même en `-p` dans un dossier non approuvé → relire les `allowed-tools` des dépôts. Les commandes `` !`…` `` s'exécutent au chargement du skill.

**Outils existants** : scan de contenu côté claude.ai Enterprise (ne couvre pas l'API ni Claude Code) ; `tessl review run security` (service en ligne). Aucun outil **local, hors ligne, sans dépendance** trouvé dans un skill-creator.

**Principe du « pas de surprise »** (skill-creator officiel) : le contenu d'un skill ne doit pas surprendre l'utilisateur au regard de son intention affichée.

---

## 8. Différences entre plateformes

| | Claude Code | Codex (CLI / app) | Gemini CLI | Cursor | claude.ai / API (hors cadrage, pour info) |
|---|---|---|---|---|---|
| Dossiers projet | `.claude/skills/` (+ parents jusqu'à la racine, sous-dossiers à la volée) | `.agents/skills/` du CWD jusqu'à la racine du dépôt | `.gemini/skills/` ou `.agents/skills/` (prioritaire) | `.cursor/skills/`, `.agents/skills/`, lit aussi `.claude/skills/` et `.codex/skills/` | upload .zip / `/v1/skills` |
| Dossiers utilisateur | `~/.claude/skills/` | `~/.agents/skills/` (+ `/etc/codex/skills`) | `~/.gemini/skills/`, `~/.agents/skills/` | `~/.cursor/skills/`, `~/.agents/skills/` | — |
| Invocation manuelle | `/nom` | `$nom`, `/skills` | non (agent seul, avec consentement) | `/nom` | — |
| Frontmatter | standard + nombreux champs propres | standard (+ `agents/openai.yaml`) | standard | standard + `paths`, `disable-model-invocation`, `icon`, `color` | **6 champs du standard uniquement** |
| Désactiver l'auto-déclenchement | `disable-model-invocation: true` | `policy.allow_implicit_invocation: false` | `/skills disable` | `disable-model-invocation: true` | — |
| Réseau | complet | selon sandbox | selon config | selon config | claude.ai variable ; **API : aucun** |
| Distribution | plugins, dépôt, managed settings | plugins | extensions, `gemini skills install <git>` | plugins d'équipe | partage org |

**Chemin le plus portable** : `.agents/skills/` (Codex, Gemini, Cursor) + `.claude/skills/` (Claude Code), frontmatter limité au standard, scripts appelés via `python3`, aucun `` !`…` `` ni `$ARGUMENTS` dans le corps si le skill doit tourner hors Claude Code.

---

## 9. Contradictions entre sources (et arbitrage)

**9.1 Longueur de la description** — support.claude.com (« Creating custom skills ») : **200 caractères max** ; spec, API, best practices : **1 024**. Claude Code tronque à 1 536 (avec `when_to_use`). → **Règle : ≤ 1 024 (bloquant), essentiel dans les ~200 premiers caractères (avertissement).**

**9.2 Voix et contenu de la description** — Anthropic : « toujours à la troisième personne », quoi + quand. agentskills.io : « formulation impérative : *Use this skill when…* ». superpowers : « commence par *Use when…*, ne résume jamais le déroulé ». → **Arbitrage (doc officielle) : phrase 1 à la 3e personne sur les capacités (« Creates… », « Audits… »), puis « Use when… » ; décrire les capacités, pas la suite d'étapes.**

**9.3 Pas-à-pas vs objectifs** — Anthropic recommande workflows et checklists pour les tâches complexes ; Schmid déconseille les « Step 1, Step 2 ». → **Arbitrage : degrés de liberté. Checklist pour les tâches longues avec points de contrôle ; objectifs + contraintes sinon ; script si l'ordre est fragile.**

**9.4 MUST / NEVER** — skill-creator officiel : éviter les MAJUSCULES, expliquer le pourquoi ; best practices : « MUST filter » peut aider ; superpowers : interdictions + tableau de rationalisations pour les skills de discipline, mais les interdits **aggravent** les problèmes de forme. → **Arbitrage : choisir la forme selon l'échec observé (tableau §4).**

**9.5 Caractères du `name`** — skills-ref accepte les lettres Unicode minuscules ; Anthropic : `a-z0-9-` uniquement. → **ASCII strict** (le plus restrictif est le plus portable).

**9.6 `name` obligatoire et égal au dossier** — spec : obligatoire et égal au dossier ; Claude Code : facultatif (nom du dossier par défaut). → **Toujours présent et égal au dossier.**

**9.7 Seuil de table des matières** — 100 lignes (best practices Anthropic), 300 (skill-creator officiel), 500 (Schmid). → **100 lignes.**

**9.8 Fichiers annexes** — OpenAI : pas de README, CHANGELOG dans un skill. Votre cahier des charges demande un CHANGELOG. → **CHANGELOG.md toléré à la racine, jamais référencé par SKILL.md (coût 0 token) ; README et evals/ exclus de l'archive.**

**9.9 Emplacement Codex** — page principale : `.agents/skills` ; ancienne page : `~/.codex/skills`. → **`.agents/skills` (doc principale la plus récente).**

**9.10 Forme de `allowed-tools`** — spec : chaîne séparée par des espaces ; Claude Code : aussi liste YAML ou virgules. → **Chaîne séparée par des espaces.**

---

## 10. Données chiffrées utiles
- SkillsBench : skills curés **+16,6 points** en moyenne ; skills auto-générés par le modèle **−8,1 à −11,5 points** sous la ligne de base (via Arize).
- Longueur : compact **+19,0**, standard **+21,5**, détaillé **+14,5**, documentation exhaustive **+0,7** point.
- 1 skill chargé **+18,0**, 2–3 **+19,0**, 4+ **+10,1** points. Charger 196 skills : 29,3 % de réussite contre 45,3 % avec une sélection ciblée.
- Mêmes skills, configurations différentes : effet opposé sur **36,8 %** des tâches (arXiv 2610.08875).
- Description seule retouchée : jusqu'à **+50 %** (Schmid).

---

## 11. Tableau comparatif des skill-creators existants

| Outil | Forces | Faiblesses | Absent |
|---|---|---|---|
| **Anthropic `skill-creator`** (anthropics/skills + plugin Claude Code) | Boucle complète avec/sans skill via sous-agents ; grader, comparateur à l'aveugle, analyste ; `benchmark.json` ; visionneuse HTML ; optimisation de description avec split 60/40 et 3 runs ; empaquetage `.skill` | Dépend de **PyYAML** ; optimisation liée à `claude -p` ; SKILL.md long et familier (~485 lignes) ; validateur minimal (**ne vérifie pas** `claude`/`anthropic`, liens, taille du corps, chemins `\`) ; plus de script `init` | Audit de sécurité ; score de qualité ; test « faut-il un skill ? » ; gabarits par type ; conflits entre skills installés ; portabilité Codex/Gemini/Cursor ; multilingue ; fusion/découpage ; versionnage |
| **OpenAI `skill-creator`** (Codex) | Principes concis ; `init_skill.py` ; `quick_validate.py` ; génération `agents/openai.yaml` ; motifs de divulgation progressive | Spécifique Codex | Evals ; tests de déclenchement ; sécurité ; score ; amélioration d'un skill existant guidée |
| **superpowers `writing-skills`** | TDD appliqué (RED/GREEN/REFACTOR) ; scénarios sous pression ; tableau des rationalisations ; « forme selon l'échec » ; micro-tests avec témoin ; multi-runtime | Aucun script (validation, empaquetage) ; ton dogmatique (« supprime et recommence ») ; conseil de description en tension avec la doc officielle ; dépend d'autres skills superpowers | Outillage ; sécurité ; packaging ; plateformes |
| **Gemini CLI `skill-creator`** (intégré) | Échafaudage + validation dans `.gemini/skills` | Peu documenté, centré Gemini | Evals ; sécurité ; score |
| **Cursor `/create-skill`** (intégré) | Création guidée dans `.cursor/skills` ; `/migrate-to-skills` convertit règles et commandes | Création seulement | Evals ; sécurité ; packaging |
| **agent-skill-creator** (FrancyJGLisboa) | Multi-plateforme ; entretien structuré obligatoire ; option `--audit` d'un skill tiers ; scan sécurité ; AGENTS.md compagnon | SKILL.md **~50 Ko**, contredit ses propres règles de concision ; orienté « usine à agents » ; complexe | Grille de qualité notée ; tests de déclenchement avec quasi-pièges ; détection de conflits |
| **tessl review** (outil de qualité, pas un créateur) | Score 0–100 : validation déterministe + juges LLM description/contenu ; seuil en CI ; scan sécurité | Service en ligne avec compte ; ne fait **pas** tourner le skill ; grille opaque | Hors ligne ; création ; evals avec/sans |
| **Copilot `make-skill-template`**, divers « meta-skill-creator » de skills.sh | Échafaudage rapide | Peu ou pas de test | Presque tout le cycle de vie |
| **skills.sh / `npx skills`** (distribution) | Installation multi-agents, classement par installations | « Ne garantit ni la qualité ni la sécurité » | Audit avant installation |

**Constat** : aucun outil ne couvre à la fois *création guidée + outillage local sans dépendance + sécurité + score de qualité + tests de déclenchement + coexistence + portabilité multi-agents + maintenance*. Le skill-creator d'Anthropic est le meilleur sur l'**évaluation**, superpowers sur la **méthode**, tessl sur le **score**, agent-skill-creator sur le **multi-plateforme**. Tous laissent de côté la **détection de conflits entre skills installés**, la **décision « skill ou autre mécanisme »** et la **maintenance** (fusion, découpage, versions, non-régression).

---

## 12. Sources consultées (lues en entier sauf mention)

**Officielles Anthropic**
- Agent Skills — Overview : https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- Skill authoring best practices : https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- Skills for enterprise : https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise
- Using Agent Skills with the API : https://platform.claude.com/docs/en/build-with-claude/skills-guide (sections limites et contraintes)
- Quickstart API : https://platform.claude.com/docs/en/agents-and-tools/agent-skills/quickstart (survolé)
- Claude Code — Extend Claude with skills : https://code.claude.com/docs/en/skills
- Billet « Equipping agents for the real world with Agent Skills » : https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills
- Support : https://support.claude.com/en/articles/12512180-using-skills-in-claude et https://support.claude.com/en/articles/12512198-creating-custom-skills
- Dépôt https://github.com/anthropics/skills : `skill-creator/SKILL.md`, `scripts/quick_validate.py`, `package_skill.py`, `utils.py`, `run_eval.py`, `improve_description.py`, `agents/grader.md`

**Standard ouvert**
- https://agentskills.io/specification, /home, /skill-creation/best-practices, /optimizing-descriptions, /evaluating-skills, /using-scripts
- Validateur `skills-ref` : https://github.com/agentskills/agentskills/tree/main/skills-ref (`validator.py`)

**Autres agents**
- Codex : https://developers.openai.com/codex/skills ; skill-creator Codex : https://github.com/openai/skills (`skills/.system/skill-creator`)
- Gemini CLI : https://geminicli.com/docs/cli/skills/ et /creating-skills/
- Cursor : https://cursor.com/docs/skills

**Communauté et recherche**
- superpowers `writing-skills` : https://github.com/obra/superpowers/tree/main/skills/writing-skills
- agent-skill-creator : https://github.com/FrancyJGLisboa/agent-skill-creator (SKILL.md)
- Destefanis, « Authoring Agent Skills: A Software-Engineering Approach », arXiv:2607.25032
- « An Empirical Study of Agent Skills' Downstream Utility », arXiv:2610.08875 (résumé)
- Philipp Schmid, « 8 Tips for Writing Agent Skills » : https://www.philschmid.de/agent-skills-tips ; « Practical Guide to Evaluating and Testing Agent Skills » : https://www.philschmid.de/testing-skills
- Arize (L. Voss), « How to write effective AI agent skills: 6 data-backed practices » : https://arize.com/blog/how-to-write-effective-ai-agent-skills/
- tessl, « Check a skill's quality using review » : https://docs.tessl.io/improving-your-skills/reviewing-skills
- skills.sh et Vercel « Introducing skills » (via résultats de recherche) ; listes awesome-agent-skills (skillcreatorai, heilcheng) (via résultats de recherche)
