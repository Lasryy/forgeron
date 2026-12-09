<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="branding/forgeron-horizontal-on-dark.svg">
    <img src="branding/forgeron-horizontal.svg" alt="forgeron" width="420">
  </picture>
</p>

# forgeron

Méta-skill qui **crée, améliore, teste, audite et empaquette** des Agent Skills (dossiers `SKILL.md`) pour Claude Code, Codex, Gemini CLI et Cursor. Il est rédigé en français et se déclenche sur des demandes en français comme en anglais.

- Archive prête : `dist/forgeron.skill` (identique à `dist/forgeron.zip`), 36 fichiers, 106 Ko.
- Prérequis : Python 3.9+ (bibliothèque standard uniquement).
- Vérification : 0 erreur, 0 avertissement ; qualité 98/100 ; détail dans `docs/03-verification.md`.

## Installation

Décompresse l'archive dans le dossier de skills de l'agent. Elle contient le dossier `forgeron/` à sa racine.

**Claude Code**
```bash
mkdir -p ~/.claude/skills && unzip dist/forgeron.skill -d ~/.claude/skills
```
Pour un projet partagé avec l'équipe : `.claude/skills/` à la racine du dépôt. Vérifie ensuite avec `/skills`.

**Codex**
```bash
mkdir -p ~/.agents/skills && unzip dist/forgeron.skill -d ~/.agents/skills
```
Invocation explicite : `$forgeron`.

**Gemini CLI**
```bash
unzip dist/forgeron.skill -d /tmp/sf && gemini skills install /tmp/sf/forgeron
```
Ou décompresse l'archive dans `~/.agents/skills/`, puis lance `/skills reload` dans la session.

**Cursor**
```bash
mkdir -p ~/.cursor/skills && unzip dist/forgeron.skill -d ~/.cursor/skills
```
Cursor lit aussi `~/.agents/skills/` et `.claude/skills/`.

**Une seule copie pour les 4 agents** : décompresse dans `.agents/skills/`, lu par Codex, Gemini CLI et Cursor. Pour Claude Code, ajoute ensuite un lien :
```bash
mkdir -p .claude/skills && ln -s "$PWD/.agents/skills/forgeron" .claude/skills/forgeron
```

**claude.ai et API (pour information).** Sur claude.ai : Personnaliser → Skills → importer `forgeron.skill`. Le frontmatter respecte les 6 champs du standard, il est donc accepté. Sur claude.ai et via l'API, les scripts tournent sans réseau, ce dont ils n'ont pas besoin.

## Exemples de demandes

| Demande | Parcours |
|---|---|
| « Crée-moi un skill qui rédige nos comptes rendus de réunion au format maison » | A. Créer |
| « Fais un skill de ce qu'on vient de faire » | A, à partir de la conversation |
| « Turn our on-call runbook into a skill for Codex and Cursor » | A, multi-plateforme |
| « Améliore mon skill release-notes, il se déclenche sur tout » | B. Améliorer, puis E |
| « J'ai trouvé ce skill sur GitHub, je peux l'installer sans risque ? » | C. Auditer un skill tiers |
| « docx-writer et word-docs font la même chose, on fusionne ? » | D. Fusionner ou découper |
| « My pdf skill never triggers, why? » | E. Diagnostiquer |
| « Bump la version de mon skill et empaquette-le pour claude.ai » | B, étape 7, puis A, étape 11 |

Les scripts s'utilisent aussi seuls. Depuis le dossier du skill installé :
```bash
python3 scripts/validate_skill.py chemin/du/skill
python3 scripts/lint_quality.py chemin/du/skill --min 80
python3 scripts/security_audit.py skill-telecharge.skill
python3 scripts/find_conflicts.py
```

## Pourquoi il est supérieur (appuyé sur le comparatif de `docs/01-synthese-recherche.md` §11)

| Besoin | Anthropic | OpenAI | superpowers | agent-skill-creator | tessl | **forgeron** |
|---|---|---|---|---|---|---|
| Création guidée et adaptative (pas de question déjà résolue) | ✓ | partiel | ✓ | ✓ (entretien obligatoire) | — | **✓** |
| « Skill ou autre mécanisme ? » (hook, MCP, CLAUDE.md, sous-agent) | — | — | — | — | — | **✓** |
| Gabarits par type de skill | — | — | — | partiel | — | **✓ (7)** |
| Validateur complet (mots réservés, liens, ancres, orphelins, profondeur, encodage, SKILL.md imbriqués) | minimal | minimal | — | partiel | ✓ (en ligne) | **✓ (hors ligne)** |
| Note de qualité /100 sur 10 critères, seuils | — | — | — | — | ✓ (opaque) | **✓ (grille publiée)** |
| Audit de sécurité d'un skill tiers, archives comprises | — | — | — | ✓ | ✓ (en ligne) | **✓ (hors ligne, 19 contrôles)** |
| Evals avec et sans le skill, benchmark | ✓ | — | méthode | — | — | **✓** |
| Tests de déclenchement avec quasi-pièges et découpage 60/40 | ✓ (Claude Code seul) | — | — | — | — | **✓ (live, static, report)** |
| Conflits entre skills installés (4 agents) | — | — | — | — | — | **✓** |
| Portabilité Claude Code, Codex, Gemini CLI, Cursor | Claude | Codex | ✓ | ✓ | — | **✓** |
| Maintenance : non-régression, fusion/découpage, semver + CHANGELOG | partiel | — | — | — | — | **✓** |
| Aucune dépendance | — (PyYAML) | — (PyYAML) | n/a | — | — (compte) | **✓** |
| SKILL.md concis, conforme à ses propres règles | 485 lignes | 368 lignes | ✓ | ~50 Ko | n/a | **251 lignes, 98/100** |

**Ce qu'il fait de mieux, en bref**
- Il couvre **tout le cycle de vie** d'un skill : cadrer, créer, tester, auditer, maintenir, retirer.
- Il est **outillé localement sans aucune dépendance**.
- Il est **le seul à détecter les conflits** entre skills installés et à demander d'abord **si un skill est le bon mécanisme**.

Le skill-creator d'Anthropic reste la référence pour l'évaluation par sous-agents (visionneuse HTML, comparateur à l'aveugle). forgeron en reprend le protocole sans la visionneuse, qui sortait du périmètre validé.

## Contenu

```
forgeron/               le skill (voir SKILL.md)
dist/                   forgeron.skill / .zip + les 2 skills de test empaquetés
branding/               logo (SVG clair/sombre), icônes, planche de présentation, GUIDE.md
test-skills/            writing-python-cli-scripts (code), writing-meeting-minutes (document) + leurs evals exécutées
docs/                   01 synthèse de recherche · 02 analyse des manques · 03 rapport de vérification
```

## Sources

**Officielles Anthropic**
- [Agent Skills — Overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview)
- [Best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)
- [Skills for enterprise](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise)
- [Skills API guide](https://platform.claude.com/docs/en/build-with-claude/skills-guide)
- [Claude Code skills](https://code.claude.com/docs/en/skills)
- [Billet d'ingénierie](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- Support : [Using skills](https://support.claude.com/en/articles/12512180-using-skills-in-claude), [Creating custom skills](https://support.claude.com/en/articles/12512198-creating-custom-skills)
- [anthropics/skills](https://github.com/anthropics/skills) (skill-creator et ses scripts)

**Standard ouvert**
- [agentskills.io/specification](https://agentskills.io/specification) et ses pages de bonnes pratiques, d'optimisation des descriptions, d'évaluation et de scripts
- [skills-ref](https://github.com/agentskills/agentskills/tree/main/skills-ref)

**Autres agents**
- [Codex skills](https://developers.openai.com/codex/skills), [openai/skills](https://github.com/openai/skills)
- [Gemini CLI skills](https://geminicli.com/docs/cli/skills/)
- [Cursor skills](https://cursor.com/docs/skills)

**Communauté et recherche**
- [superpowers writing-skills](https://github.com/obra/superpowers/tree/main/skills/writing-skills)
- [agent-skill-creator](https://github.com/FrancyJGLisboa/agent-skill-creator)
- Destefanis, arXiv:2607.25032 ; « Empirical Study of Agent Skills' Downstream Utility », arXiv:2610.08875
- Philipp Schmid : [8 tips](https://www.philschmid.de/agent-skills-tips), [testing skills](https://www.philschmid.de/testing-skills)
- [Arize — 6 data-backed practices](https://arize.com/blog/how-to-write-effective-ai-agent-skills/)
- [tessl review](https://docs.tessl.io/improving-your-skills/reviewing-skills)
- skills.sh, listes awesome-agent-skills (via résultats de recherche)

Liste détaillée, avec ce qui a été lu, dans `docs/01-synthese-recherche.md` §12.
