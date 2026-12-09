# Phase 2 — Analyse des manques, périmètre et arborescence

## 1. Le socle : ce que font tous les bons skill-creators
- Frontmatter conforme (`name` kebab-case ≤ 64, `description` ≤ 1 024, quoi + quand).
- Divulgation progressive expliquée ; SKILL.md < 500 lignes ; références à un niveau.
- Concision (« Claude sait déjà »), degrés de liberté, un défaut plutôt qu'un menu.
- Échafaudage (script `init` ou gabarit) et validation de base du frontmatter.

## 2. Ce que seuls les meilleurs font
- Evals **avec / sans** le skill en contexte neuf, notation avec preuve, agrégation (Anthropic).
- Optimisation de la description avec quasi-pièges, 3 runs, split entraînement/validation (Anthropic).
- Empaquetage `.skill` validé (Anthropic).
- Méthode TDD : observer l'échec d'abord, rationalisations, micro-tests avec témoin (superpowers).
- Entretien structuré et audit d'un skill tiers (agent-skill-creator).
- Score de qualité chiffré et seuil (tessl, en ligne).

## 3. Ce qu'aucun ne fait correctement → nos points de différence
| # | Manque | Ce que forgeron apporte |
|---|---|---|
| 1 | Décider si un **skill** est le bon mécanisme | Test en 2 questions (qui décide ? quelle garantie ?) vs prompt, CLAUDE.md/AGENTS.md, commande, sous-agent, MCP, hook, plugin |
| 2 | **Coexistence** : conflits de déclenchement entre skills installés (exigée par la doc Enterprise, outillée nulle part) | `find_conflicts.py` scanne les dossiers de Claude Code, Codex, Gemini, Cursor et signale noms en double et descriptions qui se chevauchent |
| 3 | **Audit de sécurité local**, sans dépendance, pour ses skills ET les skills tiers (.zip/.skill compris, sans rien exécuter) | `security_audit.py` : réseau, suppressions, exfiltration, secrets, injection de prompt, Unicode caché, commentaires HTML, `allowed-tools` trop larges, `` !`cmd` ``, dépendances non déclarées |
| 4 | **Score de qualité transparent** et hors ligne | `lint_quality.py` + `quality-rubric.md` : 10 critères × 10 points, partie automatique + partie relue par l'agent, seuil de livraison |
| 5 | **Validateur complet** (l'officiel oublie `claude`/`anthropic`, liens, orphelins, `\`, taille, encodage) | `validate_skill.py`, 2 profils : `portable` (6 champs du standard) et `claude-code` |
| 6 | **Portabilité** multi-agents | `platforms.md` + profils de validation + alerte sur les pièges de découverte (ex. Cursor ramasse tout `SKILL.md` imbriqué) |
| 7 | **Déclenchement bilingue** FR/EN | Guide + requêtes de test dans les deux langues |
| 8 | **Maintenance** : améliorer sans régresser, fusionner/découper, versionner | Mode « améliorer » (audit → diff → non-régression), `bump_version.py` (metadata.version + CHANGELOG), `maintenance.md` |
| 9 | **Gabarits par type** de skill + choix de la forme selon l'échec | 7 gabarits + tableau « forme selon l'échec » |
| 10 | Tests de déclenchement **honnêtes** hors `claude -p` | `trigger_eval.py` : mode `live` (Claude Code) et mode `static` (approximation lexicale hors ligne, présentée comme telle) + protocole manuel pour Codex/Gemini/Cursor |
| 11 | Un méta-skill qui **respecte ses propres règles** (l'officiel ~485 lignes, agent-skill-creator ~50 Ko) | SKILL.md < 300 lignes, ≥ 90/100 à son propre lint |

## 4. Périmètre fonctionnel final
**Un seul mode, complet et adaptatif** (votre choix) : le cycle entier, mais chaque étape dont la réponse est déjà connue est sautée et signalée.

Le SKILL.md oriente vers 5 parcours :
1. **Créer** (y compris « fais un skill de ce qu'on vient de faire ») : cadrage → décision skill ou non → conception → rédaction → outils → evals → déclenchement → qualité/sécurité → empaquetage/installation.
2. **Améliorer** un skill existant : instantané → audit (validate, lint, sécurité, conflits) → propositions avec diff → evals ancienne vs nouvelle version → version + CHANGELOG.
3. **Auditer** un skill tiers avant installation (sans l'exécuter).
4. **Fusionner ou découper** des skills qui se chevauchent.
5. **Diagnostiquer** un skill qui ne se déclenche pas ou trop souvent.

Hors périmètre volontaire : serveurs MCP, hooks, plugins complets (le skill aiguille vers le bon mécanisme mais ne les construit pas) ; visionneuse HTML d'evals (la synthèse `benchmark.md` et la relecture dans la conversation suffisent, sans dépendance).

## 5. Arborescence prévue
```
forgeron/
├── SKILL.md                    # < 300 lignes, français, description FR+EN
├── CHANGELOG.md                # non référencé (0 token)
├── LICENSE.txt
├── references/                 # lus à la demande, tous liés depuis SKILL.md
│   ├── interview.md            # entretien adaptatif + test « skill ou autre mécanisme ? »
│   ├── spec.md                 # spécification complète, sources, date de vérification
│   ├── best-practices.md
│   ├── anti-patterns.md        # avant/après pour chaque erreur
│   ├── description-guide.md    # atelier description, bons/mauvais exemples, bilingue
│   ├── evaluation.md           # evals avec/sans, déclenchement, multi-modèles, itération
│   ├── quality-rubric.md       # grille /100 et seuils
│   ├── security.md             # checklist + lecture du rapport d'audit
│   ├── platforms.md            # Claude Code, Codex, Gemini CLI, Cursor (+ claude.ai/API)
│   ├── maintenance.md          # améliorer, fusionner/découper, versions, conflits
│   └── examples/               # 4 skills complets, un fichier .md chacun
│       ├── commit-messages.md          # code, liberté guidée, exemples entrée→sortie
│       ├── reviewing-python-code.md    # code, checklist + script
│       ├── release-notes.md            # document, gabarit + script de collecte
│       └── brand-voice.md              # rédaction/style
├── assets/
│   └── templates/              # utilisés par init_skill.py
│       ├── workflow.md  knowledge.md  file-generator.md  tool-integration.md
│       ├── style-guide.md  code-conventions.md  analysis.md
│       └── evals.json
└── scripts/                    # Python 3.9+ stdlib, --help, --json, codes de sortie distincts
    ├── _skilllib.py            # parseur de frontmatter YAML sans PyYAML, utilitaires
    ├── init_skill.py           # --type --path --profile --dry-run
    ├── validate_skill.py       # --profile portable|claude-code --strict --json
    ├── lint_quality.py         # score /100, --min, --json
    ├── security_audit.py       # dossier, .zip ou .skill ; n'exécute rien
    ├── find_conflicts.py       # skills installés : doublons et chevauchements
    ├── trigger_eval.py         # live (claude -p) ou static ; split 60/40 ; N runs
    ├── benchmark.py            # agrège grading.json → benchmark.json/.md
    ├── bump_version.py         # semver dans metadata.version + entrée CHANGELOG
    └── package_skill.py        # valide puis zippe (.skill/.zip), --dry-run
```

Choix à noter :
- **Gabarits dans `assets/`** (et non `references/templates/`) : la spécification range les gabarits de sortie dans `assets/`.
- **Exemples et gabarits ne s'appellent jamais `SKILL.md`** : Cursor parcourt les dossiers de skills récursivement et chargerait chaque `SKILL.md` imbriqué comme un skill à part.
- **Frontmatter du méta-skill limité au standard** (`name`, `description`, `license`, `compatibility`, `metadata`) : il se charge tel quel dans Claude Code, Codex, Gemini CLI et Cursor.
- Le parseur YAML maison couvre le sous-ensemble utilisé par les frontmatters (scalaires, chaînes entre guillemets, blocs `>`/`|`, une map `metadata`, listes) ; un YAML plus exotique est signalé, pas deviné.
