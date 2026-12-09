# Plateformes : installer et rendre un skill portable

Vérifié le 2026-12-09. Le format SKILL.md est commun ; seuls les emplacements, l'invocation et quelques champs diffèrent.

## Sommaire
1. Tableau comparatif
2. Claude Code
3. Codex (OpenAI)
4. Gemini CLI
5. Cursor
6. claude.ai et API Claude
7. Règles de portabilité

## 1. Tableau comparatif

| | Claude Code | Codex | Gemini CLI | Cursor |
|---|---|---|---|---|
| Projet | `.claude/skills/` | `.agents/skills/` (du dossier courant à la racine du dépôt) | `.agents/skills/` ou `.gemini/skills/` | `.agents/skills/`, `.cursor/skills/` (+ `.claude/skills/`, `.codex/skills/`) |
| Utilisateur | `~/.claude/skills/` | `~/.agents/skills/` | `~/.agents/skills/` ou `~/.gemini/skills/` | `~/.agents/skills/`, `~/.cursor/skills/` |
| Invocation manuelle | `/nom` | `$nom` ou `/skills` | demande explicite | `/nom` |
| Invocation automatique | description | description | description + consentement | description |
| Couper l'auto | `disable-model-invocation: true` | `agents/openai.yaml` : `policy.allow_implicit_invocation: false` | `/skills disable` | `disable-model-invocation: true` |
| Champs propres | nombreux (voir spec.md §4) | aucun dans le frontmatter | aucun | `paths`, `icon`, `color` |
| Rechargement | direct (nouveau dossier racine : redémarrer) | auto, sinon redémarrer | `/skills reload` | auto |

## 2. Claude Code
```bash
mkdir -p ~/.claude/skills && cp -r mon-skill ~/.claude/skills/        # personnel
mkdir -p .claude/skills && cp -r mon-skill .claude/skills/            # projet (versionné)
```
- Priorité : entreprise > personnel > projet ; un skill de plugin est `plugin:nom`.
- Vérifier : `/skills` (liste et budget), `/skill-doctor` (diagnostic), demander « quels skills sont disponibles ? ».
- Plugin : dossier `skills/` à la racine du plugin ; `claude plugin validate` puis `claude plugin eval`.
- Désactiver sans supprimer : `skillOverrides` dans les réglages (`"off"`, `"user-invocable-only"`, `"name-only"`).
- Les sous-dossiers `.claude/skills/` du dépôt sont chargés quand on travaille dans ces sous-dossiers (monorepos).

## 3. Codex (OpenAI)
```bash
mkdir -p ~/.agents/skills && cp -r mon-skill ~/.agents/skills/
```
- Admin : `/etc/codex/skills` ; skills système intégrés.
- Fichier optionnel `agents/openai.yaml` dans le skill : nom affiché, icône, couleur, prompt par défaut, dépendances MCP, `policy.allow_implicit_invocation`.
- Désactiver : dans `~/.codex/config.toml`
  ```toml
  [[skills.config]]
  path = "/chemin/vers/mon-skill/SKILL.md"
  enabled = false
  ```
- Budget : liste initiale ≤ 2 % du contexte (8 000 caractères par défaut) ; les descriptions sont raccourcies en premier.

## 4. Gemini CLI
```bash
gemini skills install ./mon-skill            # ou un dépôt git / un sous-dossier
gemini skills link ./mon-skill               # lien symbolique, pratique en développement
gemini skills list
```
- `.agents/skills/` prime sur `.gemini/skills/` au même niveau.
- Chaque activation (`activate_skill`) affiche une demande de consentement ; le dossier du skill devient accessible à l'agent.
- Commandes dans la session : `/skills list`, `/skills reload`, `/skills enable|disable <nom>`.

## 5. Cursor
```bash
mkdir -p .agents/skills && cp -r mon-skill .agents/skills/
```
- **Parcourt les dossiers de skills récursivement et charge tout `SKILL.md` trouvé**, y compris dans `examples/` ou `templates/`. N'en laisse jamais un qui ne soit pas un vrai skill.
- `name` doit égaler le dossier.
- Un skill dans un sous-dossier du dépôt ne s'active que pour les fichiers de ce sous-dossier ; `paths` restreint encore.
- Champs : `paths`, `disable-model-invocation`, `icon`, `color`, `metadata`.

## 6. claude.ai et API Claude
- **claude.ai** : Personnaliser → Skills → importer un `.zip` ou `.skill` contenant le dossier du skill à la racine. Frontmatter : **seulement les 6 champs du standard**.
- **API** : `POST /v1/skills` (en-têtes bêta `skills-2025-10-02`, `code-execution-2025-08-25`) ; ≤ 30 Mo ; ≤ 20 skills par requête ; pas de réseau ni d'installation de paquets dans le conteneur.
- Les skills ne se synchronisent pas entre claude.ai, l'API et Claude Code : installe-les sur chaque surface.

## 7. Règles de portabilité
- **Frontmatter** : uniquement les 6 champs du standard (`validate_skill.py`, profil `portable`). Les besoins propres à un agent passent par son mécanisme (`agents/openai.yaml` pour Codex) ou par une variante.
- **Corps** : pas de `$ARGUMENTS`, `${CLAUDE_SKILL_DIR}`, `` !`cmd` `` dans un skill portable. Écris « exécute `python3 scripts/x.py` depuis le dossier du skill ».
- **Outils** : nomme l'action (« lis le fichier », « lance la commande »), pas l'outil d'un agent précis ; si tu dois nommer un outil, donne l'équivalent pour chaque agent.
- **Scripts** : Python 3 de la bibliothèque standard ou Bash POSIX ; appel via l'interpréteur.
- **Un seul exemplaire** du skill : installe-le dans `.agents/skills/` (lu par Codex, Gemini CLI et Cursor) et, pour Claude Code, copie-le ou relie-le dans `.claude/skills/` :
  ```bash
  ln -s "$PWD/.agents/skills/mon-skill" .claude/skills/mon-skill
  ```
- `find_conflicts.py` parcourt tous ces dossiers et signale un même nom installé à deux endroits.
