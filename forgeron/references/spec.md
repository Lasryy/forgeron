# Spécification des Agent Skills

Vérifiée le **2026-12-31**. Si la documentation officielle a changé depuis, elle l'emporte.

## Sommaire
1. Arborescence
2. En-tête du standard
3. Règles supplémentaires d'Anthropic
4. Champs propres à certains agents
5. Corps et fichiers
6. Ce qui est chargé, et quand
7. Limites chiffrées
8. Sources

## 1. Arborescence

```
nom-du-skill/          # même nom que le champ `name`
├── SKILL.md           # obligatoire, nom exact
├── references/        # documents lus à la demande
├── scripts/           # code exécuté ; seule sa sortie entre dans le contexte
├── assets/            # gabarits, images et données copiés dans le résultat
├── sources.json       # d'où vient chaque fait (Forgeron)
├── evals/             # tests, jamais lus en usage normal
└── CHANGELOG.md       # jamais lié depuis SKILL.md : il ne coûte rien
```

Seul `SKILL.md` est obligatoire. Tout autre fichier est permis. Un seul fichier porte le nom `SKILL.md` : l'importation dans claude.ai en refuse un deuxième, Cursor le charge comme un skill à part.

## 2. En-tête du standard (agentskills.io)

Le fichier commence par `---` **dès la première ligne**, puis du YAML, puis `---`.

YAML invalide : les lecteurs stricts (validateur du standard, envoi à claude.ai et à l'API) refusent le skill. Claude Code met lui-même les guillemets qui manquent à une valeur d'une seule ligne (`description: Use when: …`), mais pas dans les autres cas (guillemet non fermé, indentation fausse, valeur sur plusieurs lignes) : il charge alors le skill **sans aucun champ**. `claude plugin validate <dossier de skills>` dit ce qu'il lira, sans rien lancer.

| Champ | Obligatoire | Règles |
|---|---|---|
| `name` | oui | 1 à 64 caractères parmi `a-z`, `0-9`, `-` ; ni tiret au début ou à la fin, ni double tiret ; égal au nom du dossier |
| `description` | oui | 1 à 1 024 caractères : ce que fait le skill **et** quand l'utiliser. Forgeron met l'essentiel dans les 100 premiers : certains agents coupent la suite |
| `license` | non | nom court, ou nom du fichier de licence fourni |
| `compatibility` | non | 1 à 500 caractères : produit, paquets ou réseau nécessaires |
| `metadata` | non | clés et valeurs, toutes en texte : `version: "1.0"` |
| `allowed-tools` | non | outils approuvés d'avance, séparés par des espaces, pas par des virgules : `Bash(git status:*) Read` ; expérimental |

```yaml
---
name: pdf-processing
description: >-
  Extracts text and tables from PDF files, fills forms and merges PDFs.
  Use when the user works with a PDF, a form or a scanned document.
---
```

## 3. Règles supplémentaires d'Anthropic

- `name` : ni `anthropic`, ni `claude`, ni balise.
- `description` : à la troisième personne, sans `<` ni `>`.
- claude.ai, l'API et l'outil d'empaquetage officiel refusent **tout champ hors des six du standard**.
- Nom conseillé : une action (`processing-pdfs`), pas un mot vague (`helper`, `utils`).

**Lettres accentuées dans le nom** : l'outil de référence du standard les accepte, Anthropic non. Règle suivie : pas d'accent.

## 4. Champs propres à certains agents

**Claude Code** accepte les six champs, et ignore sans erreur ceux qu'il ne connaît pas.

| Champ | Effet |
|---|---|
| `when_to_use` | texte ajouté à la description ; 1 536 caractères au plus pour les deux |
| `argument-hint`, `arguments` | aide à la saisie, arguments nommés |
| `disable-model-invocation` | `true` : seul l'utilisateur l'appelle ; la description sort du contexte |
| `user-invocable` | `false` : absent du menu, seul le modèle l'appelle |
| `allowed-tools`, `disallowed-tools` | outils approuvés d'avance, ou retirés, pendant le skill |
| `model`, `effort` | modèle et effort pour ce tour ; `model` ne joue que si l'utilisateur appelle le skill par `/nom` |
| `context: fork`, `agent`, `background` | exécution dans un sous-agent |
| `paths` | motifs de fichiers : le skill reste hors de la liste tant qu'aucun fichier concerné n'a été lu [I038] |
| `hooks` | hooks actifs pendant le skill |
| `shell` | interpréteur des commandes lancées au chargement |

Dans le corps, il remplace `$ARGUMENTS`, `$ARGUMENTS[N]`, `$N` (le premier argument est `$0`), `$nom`, `${CLAUDE_SKILL_DIR}`, `${CLAUDE_PROJECT_DIR}`, `${CLAUDE_SESSION_ID}`, `${CLAUDE_EFFORT}`, et, dans un plugin, `${CLAUDE_PLUGIN_ROOT}` et `${CLAUDE_PLUGIN_DATA}`. Il exécute aussi des commandes **au chargement** : un point d'exclamation suivi d'une commande entre accents graves, ou un bloc de code dont la langue est `!`. Si l'une échoue, le skill ne se charge pas.

Noms à éviter : `ship`, `ship-local` et `steward` ne sont pas chargés, `synced` et `anthropic-skills` sont des dossiers réservés [E016, W016] ; Windows refuse un dossier nommé `con`, `aux`, `nul` ou `com1` [E017] ; un skill qui porte le nom d'une commande ou d'un skill fourni (`init`, `loop`, `changelog`…) peut prendre sa place [I019].

**Autres agents** : Cursor ajoute `paths`, `disable-model-invocation`, `icon`, `color` ; Codex lit `agents/openai.yaml` ; OpenCode lit `metadata`. Détails : [platforms.md](platforms.md).

## 5. Corps et fichiers

- Moins de 500 lignes et de 5 000 tokens : c'est la limite conseillée par le standard. Forgeron vise 300 lignes.
- Références liées **directement depuis SKILL.md**. Une référence qui n'est citée que par une autre est souvent lue à moitié.
- Sommaire en tête de toute référence de plus de 100 lignes.
- Chemins relatifs au dossier du skill, avec `/`.
- Noms de fichiers explicites : `form-rules.md`, pas `doc2.md`.
- Scripts : dépendances déclarées (`compatibility`, ou bloc PEP 723), erreurs qui disent quoi faire, aucune question posée au clavier.
- Outils MCP : nom complet, `Serveur:outil`.

## 6. Ce qui est chargé, et quand

| Niveau | Quand | Coût |
|---|---|---|
| Nom et description | à chaque conversation, pour chaque skill | environ 100 tokens |
| Corps de SKILL.md | quand le skill est choisi | jusqu'à 5 000 tokens |
| Références, scripts, fichiers | quand l'agent les ouvre | nul avant ; un script ne coûte que sa sortie |

- **Claude Code** réserve à la liste des skills 1 % du contexte, compté en tokens (à régler avec `skillListingBudgetFraction`). Au-delà, il retire en entier la description des skills les moins utilisés : seul leur nom reste. Après compaction, il remet les 5 000 premiers tokens de chaque skill utilisé, 25 000 en tout.
- **Codex** réserve 2 % du contexte, et n'affiche plus les descriptions par défaut depuis la 0.176.
- **Antigravity** coupe à 24 Ko le corps d'un skill chargé d'avance.

## 7. Limites chiffrées

| Limite | Valeur | Origine |
|---|---|---|
| `name` | 64 caractères | standard |
| `description` | 1 024 caractères | standard |
| `compatibility` | 500 caractères | standard |
| `description` + `when_to_use` | 1 536 caractères | Claude Code |
| Corps | 500 lignes, 5 000 tokens (conseil) | standard, Anthropic |
| Archive envoyée à l'API | 30 Mo décompressée, 20 skills par requête | API Claude |
| Chaque lecture d'un fichier | 800 lignes ou 45 Kio | Antigravity |

## 8. Sources

- https://agentskills.io/specification
- https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- https://platform.claude.com/docs/en/build-with-claude/skills-guide
- https://code.claude.com/docs/en/skills
- https://learn.chatgpt.com/docs/build-skills
- https://geminicli.com/docs/cli/skills/
- https://docs.grok.com/build/agents-window/skills
- https://github.com/agentskills/agentskills/tree/main/skills-ref
