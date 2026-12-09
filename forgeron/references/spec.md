# Spécification des Agent Skills

Vérifiée le **2026-12-09**. En cas de conflit, la documentation officielle la plus récente l'emporte ; les arbitrages sont marqués ⚠.

## Sommaire
1. Arborescence
2. Frontmatter du standard
3. Règles supplémentaires d'Anthropic
4. Champs propres à certains agents
5. Corps et fichiers
6. Divulgation progressive et budgets
7. Limites chiffrées
8. Sources

## 1. Arborescence

```
nom-du-skill/          # le dossier porte le même nom que `name`
├── SKILL.md           # obligatoire (nom exact, majuscules)
├── scripts/           # code exécuté ; seule sa sortie entre dans le contexte
├── references/        # documents lus à la demande
└── assets/            # gabarits, images, données utilisés dans la sortie
```
Tout autre fichier est permis. `evals/` (tests) et un éventuel `CHANGELOG.md` restent hors du flux de lecture.

## 2. Frontmatter du standard (agentskills.io)

Le fichier commence par `---` **sur la première ligne**, puis du YAML, puis `---`.

| Champ | Obligatoire | Règles |
|---|---|---|
| `name` | oui | 1–64 caractères ; `a-z`, `0-9`, `-` ; pas de tiret au début ou à la fin ; pas de `--` ; égal au nom du dossier |
| `description` | oui | 1–1 024 caractères ; dit ce que fait le skill et quand l'utiliser ; contient les mots-clés |
| `license` | non | nom court ou fichier de licence inclus |
| `compatibility` | non | 1–500 caractères ; exigences d'environnement (produit, paquets, réseau) ; à n'utiliser que si nécessaire |
| `metadata` | non | map chaîne → chaîne (`author`, `version`…) ; clés assez uniques |
| `allowed-tools` | non | chaîne séparée par des espaces, ex. `Bash(git:*) Read` ; expérimental |

Exemple minimal conforme :
```yaml
---
name: pdf-processing
description: Extracts text and tables from PDF files, fills forms and merges PDFs. Use when working with PDF documents or when the user mentions PDFs, forms or document extraction.
---
```

## 3. Règles supplémentaires d'Anthropic (API, claude.ai, best practices)

- `name` : **pas de balises XML**, **pas les mots réservés `anthropic` ni `claude`**.
- `description` : **pas de balises XML** ; évite `<` et `>` (refusés par le validateur officiel, affichés `&lt;`/`&gt;` dans Claude Code).
- Description **à la troisième personne** : elle est injectée dans le prompt système.
- Upload claude.ai, API `/v1/skills` et `package_skill.py` d'Anthropic : **uniquement les 6 champs du standard**, sinon erreur bloquante `Unexpected key(s) in SKILL.md frontmatter`.
- API : 20 skills au plus par requête ; 30 Mo au plus par skill (décompressé) ; pas de réseau ni d'installation de paquets à l'exécution.

⚠ **Longueur de description** : une page du support claude.ai indique 200 caractères maximum, la spécification et l'API 1 024. Règle retenue : ≤ 1 024 (bloquant), essentiel dans les ~200 premiers caractères.
⚠ **Caractères du nom** : `skills-ref` accepte les lettres Unicode minuscules, Anthropic seulement `a-z0-9-`. Règle retenue : ASCII strict.

## 4. Champs propres à certains agents

**Claude Code** (accepte tous les champs du standard, ignore sans erreur un champ inconnu) :

| Champ | Effet |
|---|---|
| `when_to_use` | texte ajouté à la description (plafond commun : 1 536 caractères) |
| `argument-hint`, `arguments` | aide à l'autocomplétion, arguments nommés `$nom` |
| `disable-model-invocation` | `true` : seul `/nom` déclenche ; description retirée du contexte |
| `user-invocable` | `false` : caché du menu `/`, seul le modèle l'invoque |
| `allowed-tools`, `disallowed-tools` | outils pré-approuvés / retirés pendant le skill |
| `model`, `effort` | modèle et effort pour le tour |
| `context: fork`, `agent`, `background` | exécution dans un sous-agent |
| `hooks` | hooks limités à la durée du skill |
| `paths` | globs : le skill ne s'active que sur ces fichiers |
| `shell` | `bash` ou `powershell` pour les commandes injectées |

Syntaxe du corps propre à Claude Code : `$ARGUMENTS`, `$0…$N`, `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_SESSION_ID}`, `${CLAUDE_EFFORT}`, injection `` !`commande` `` et blocs ```` ```! ````. Une commande injectée qui échoue annule tout le chargement du skill.

**Cursor** : `paths`, `disable-model-invocation`, `icon`, `color`, `metadata`. Exige `name` égal au dossier.
**Codex** : frontmatter du standard ; métadonnées d'interface et politique d'invocation dans `agents/openai.yaml` (`policy.allow_implicit_invocation: false`).
**Gemini CLI** : frontmatter du standard ; activation par l'outil `activate_skill` avec consentement de l'utilisateur.

## 5. Corps et fichiers

- Corps : **< 500 lignes** et **< 5 000 tokens** recommandés.
- Références **liées directement depuis SKILL.md** (un seul niveau). Une référence qui renvoie vers une autre risque d'être lue partiellement.
- Référence de plus de **100 lignes** : table des matières en tête.
- Chemins **relatifs à la racine du skill**, barres obliques `/` uniquement.
- Fichiers nommés par leur contenu (`form_validation_rules.md`, pas `doc2.md`).
- Scripts : autonomes ou dépendances documentées (PEP 723, `compatibility`), messages d'erreur utiles, aucune invite interactive.

## 6. Divulgation progressive et budgets

| Niveau | Chargé | Coût |
|---|---|---|
| Métadonnées (`name`, `description`) | au démarrage, pour tous les skills | ~100 tokens par skill |
| Corps de SKILL.md | quand le skill se déclenche | < 5 000 tokens visés |
| Références, scripts, assets | à la demande | 0 avant lecture ; un script exécuté ne coûte que sa sortie |

Budgets des agents :
- **Claude Code** : liste des skills ≈ 1 % de la fenêtre de contexte (`skillListingBudgetFraction`) ; chaque entrée tronquée à 1 536 caractères ; au-delà du budget, les descriptions des skills les moins utilisés disparaissent. Le corps reste dans la conversation sans être relu ; après compaction, seuls les 5 000 premiers tokens de chaque skill reviennent (25 000 au total).
- **Codex** : liste ≤ 2 % du contexte (8 000 caractères par défaut, `skills.max_context_tokens` jusqu'à 10 000 tokens) ; raccourcit d'abord les descriptions.

## 7. Limites chiffrées

| Limite | Valeur | Source |
|---|---|---|
| `name` | 64 caractères | spec, Anthropic |
| `description` | 1 024 caractères | spec, Anthropic |
| `compatibility` | 500 caractères | spec |
| Entrée de liste Claude Code | 1 536 caractères (`description` + `when_to_use`) | Claude Code |
| Corps | 500 lignes / 5 000 tokens (recommandé) | spec, Anthropic |
| Upload API | 30 Mo décompressé, 20 skills par requête | API |
| Table des matières | > 100 lignes | Anthropic |

## 8. Sources
- https://agentskills.io/specification
- https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- https://platform.claude.com/docs/en/build-with-claude/skills-guide
- https://code.claude.com/docs/en/skills
- https://developers.openai.com/codex/skills
- https://geminicli.com/docs/cli/skills/
- https://cursor.com/docs/skills
- https://github.com/agentskills/agentskills/tree/main/skills-ref
