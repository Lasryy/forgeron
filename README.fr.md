<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/forgeron-logo-dark.svg">
    <img src=".github/assets/forgeron-logo.svg" alt="forgeron" width="440">
  </picture>
</p>

<p align="center">
  <strong>Le skill qui forge les Agent Skills.</strong><br>
  Crée, teste, audite et empaquette des skills <code>SKILL.md</code> pour Claude Code, Codex, Gemini CLI et Cursor.
</p>

<p align="center">
  <img alt="Version 1.0.0" src="https://img.shields.io/badge/version-1.0.0-E8590C?style=flat-square">
  <img alt="Licence MIT" src="https://img.shields.io/badge/licence-MIT-1D1B18?style=flat-square">
  <img alt="Python 3.9+, bibliothèque standard uniquement" src="https://img.shields.io/badge/python-3.9%2B%20%C2%B7%20stdlib%20seule-1D1B18?style=flat-square">
  <img alt="Qualité 98/100" src="https://img.shields.io/badge/auto--lint-98%2F100-E8590C?style=flat-square">
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Français</b>
  <br><br>
  <a href="#-démarrage-rapide">Démarrage rapide</a> ·
  <a href="#-ce-quil-fait">Ce qu'il fait</a> ·
  <a href="#-ce-qui-se-passe-quand-tu-demandes-un-skill">Étape par étape</a> ·
  <a href="#-demande-simplement">Exemples</a> ·
  <a href="#️-comment-demander-un-skill">Bien demander</a> ·
  <a href="#-la-boîte-à-outils">Outils</a> ·
  <a href="#-comparatif">Comparatif</a> ·
  <a href="#-sources">Sources</a>
</p>

---

La plupart des skills échouent en silence : ils ne se déclenchent jamais, se déclenchent sur tout, ou ont été écrits de mémoire par le modèle au lieu de partir d'une vraie expertise. **forgeron** prend en charge tout le cycle de vie d'un skill, de *« un skill est-il seulement le bon outil ? »* jusqu'à une archive `.skill` testée, auditée et versionnée. Chaque étape est vérifiée par un script fourni, et aucun n'a besoin de dépendance.

> [!NOTE]
> Les instructions du skill sont rédigées en français. Il se déclenche sur des demandes **en français et en anglais**, et il écrit chaque nouveau skill dans la langue de ses futurs utilisateurs.

## ⚡ Démarrage rapide

```bash
git clone --depth 1 https://github.com/Lasryy/forgeron.git
cp -r forgeron/forgeron ~/.claude/skills/
```

Ensuite, dans Claude Code, demande *« crée un skill qui rédige nos notes de version »*. Lance `/skills` pour vérifier qu'il est chargé.

<details>
<summary><b>Codex</b></summary>

```bash
mkdir -p ~/.agents/skills && cp -r forgeron/forgeron ~/.agents/skills/
```
Invocation explicite : `$forgeron`.
</details>

<details>
<summary><b>Gemini CLI</b></summary>

```bash
gemini skills install forgeron/forgeron
```
Ou copie le dossier dans `~/.agents/skills/`, puis lance `/skills reload` dans la session.
</details>

<details>
<summary><b>Cursor</b></summary>

```bash
mkdir -p ~/.cursor/skills && cp -r forgeron/forgeron ~/.cursor/skills/
```
Cursor lit aussi `~/.agents/skills/` et `.claude/skills/`.
</details>

<details>
<summary><b>Une seule copie pour les quatre agents</b></summary>

Place-le dans `.agents/skills/`, lu par Codex, Gemini CLI et Cursor, puis ajoute un lien pour Claude Code :
```bash
mkdir -p .agents/skills .claude/skills
cp -r forgeron/forgeron .agents/skills/
ln -s "$PWD/.agents/skills/forgeron" .claude/skills/forgeron
```
</details>

<details>
<summary><b>claude.ai, l'API ou une installation hors ligne</b></summary>

Télécharge [`forgeron.skill`](https://github.com/Lasryy/forgeron/releases/latest/download/forgeron.skill) depuis la [dernière release](https://github.com/Lasryy/forgeron/releases/latest) (36 fichiers, 106 Ko). Sur claude.ai : *Personnaliser → Skills → Importer*. Le frontmatter n'utilise que les six champs du standard, il est donc accepté partout. Les scripts n'ont jamais besoin du réseau.
```bash
curl -LO https://github.com/Lasryy/forgeron/releases/latest/download/forgeron.skill
unzip forgeron.skill -d ~/.claude/skills
```
</details>

## 🔨 Ce qu'il fait

```mermaid
flowchart TB
    subgraph r1 [" "]
        direction LR
        Q{"Skill ou<br>autre chose ?"} -->|skill| A[Cadrer] --> B[Créer depuis<br>un des 7 gabarits] --> C[Valider<br>et noter /100]
    end
    subgraph r2 [" "]
        direction LR
        D[Evals avec et<br>sans le skill] --> E[Tests de déclenchement<br>et conflits] --> F[Versionner<br>et empaqueter] -. plus tard .-> G[Améliorer · fusionner<br>découper · retirer]
    end
    r1 --> r2
    style r1 fill:none,stroke:none
    style r2 fill:none,stroke:none
```

Si un hook, un connecteur MCP, une ligne de `CLAUDE.md` ou un sous-agent convient mieux qu'un skill, forgeron le dit avant de construire quoi que ce soit.

forgeron choisit l'un des cinq parcours selon ta demande :

| Parcours | Quand |
|---|---|
| **A · Créer** | Un nouveau skill, ou *« fais un skill de ce qu'on vient de faire »* |
| **B · Améliorer** | Corriger, enrichir ou raccourcir un skill, avec contrôle de non-régression |
| **C · Auditer** | Vérifier un skill tiers **avant** de l'installer, sans exécuter son code |
| **D · Fusionner ou découper** | Deux skills se chevauchent, ou un seul en fait trop |
| **E · Diagnostiquer** | Un skill ne se déclenche jamais, ou se déclenche sur tout |

## 🔬 Ce qui se passe quand tu demandes un skill

forgeron ne se contente pas d'écrire un `SKILL.md`. Il prouve que le skill vaut la peine, en 11 étapes qu'il te montre sous forme de checklist :

1. **Cadrer** : l'objectif, les mots qui doivent le déclencher, les entrées et sorties, des exemples réels, les agents visés. Si la démarche est déjà dans la conversation, il l'extrait et ne pose de questions que sur les trous.
2. **Vérifier le mécanisme** : si un hook, une ligne de `CLAUDE.md`, un connecteur MCP ou un sous-agent convient mieux, il le dit et s'arrête là.
3. **Concevoir** : il choisit l'un des 7 types de skill et répartit le contenu entre `SKILL.md`, les références, les scripts et les gabarits.
4. **Échafauder** le dossier à partir du gabarit correspondant.
5. **Les evals d'abord** : il écrit 3 à 5 scénarios réalistes et un cas limite, et en fait traiter une partie par l'agent **sans** le skill. Seuls les échecs observés justifient le contenu du skill.
6. **Rédiger** la description et les consignes.
7. **Valider** jusqu'à 0 erreur (frontmatter, longueurs, liens, fichiers orphelins, encodage…).
8. **Tester avec et sans le skill** : chaque eval tourne dans un contexte neuf, des deux façons, et elle est notée avec preuves. Si le skill ne fait pas mieux que l'agent seul, il itère.
9. **Tester le déclenchement** : une vingtaine de requêtes, moitié qui doivent déclencher le skill, moitié de *quasi-pièges* qui y ressemblent mais ne doivent pas le déclencher, dans chaque langue des utilisateurs. Puis il cherche les conflits avec les skills déjà installés.
10. **Contrôle qualité et sécurité** : au moins 80/100 sur la grille publiée, aucun risque de sécurité critique ou élevé.
11. **Livrer** : numéro de version, CHANGELOG, archive `.skill`, installation pour tes agents.

Les autres parcours suivent la même logique :
- **Améliorer** : il garde une copie de l'ancienne version, te montre le diff avant de l'appliquer, puis relance les evals ancienne contre nouvelle. Un test qui passait ne doit pas échouer.
- **Auditer** : il analyse un skill tiers *sans l'exécuter*, lit chaque script, puis rend un verdict (installer / corriger d'abord / refuser) avec les preuves `fichier:ligne`.
- **Diagnostiquer** : il passe en revue les causes habituelles dans l'ordre : YAML invalide, invocation désactivée, description sans les mots des utilisateurs, trop de skills installés, un autre skill qui capte la demande.

## 💬 Demande simplement

| Tu dis | forgeron |
|---|---|
| *« Crée-moi un skill qui rédige nos comptes rendus de réunion au format maison »* | A · te pose les bonnes questions, choisit un gabarit, construit et teste |
| *« Fais un skill de ce qu'on vient de faire »* | A · extrait la démarche de la conversation |
| *« Transforme notre procédure d'astreinte en skill pour Codex et Cursor »* | A · structure portable entre plusieurs agents |
| *« Mon skill release-notes se déclenche sur tout »* | B + E · réécrit la description, reteste le déclenchement |
| *« J'ai trouvé ce skill sur GitHub, je peux l'installer sans risque ? »* | C · audit de sécurité hors ligne, archives comprises |
| *« docx-writer et word-docs font la même chose, on fusionne ? »* | D · rapport de chevauchement, puis plan de fusion |
| *« Mon skill pdf ne se déclenche jamais, pourquoi ? »* | E · tests de déclenchement avec des quasi-pièges |
| *« Monte la version de mon skill et empaquette-le pour claude.ai »* | B · semver + CHANGELOG, puis `.skill` |

## ✍️ Comment demander un skill

**Un prompt court, mais de la vraie matière.** forgeron mène l'entretien lui-même (4 questions au plus à la fois, jamais une dont la réponse est déjà dans ton message ou tes fichiers), puis choisit la structure, écrit et teste la description, valide et empaquette. Ce qu'il ne peut pas inventer, c'est ton savoir-faire : un skill écrit de mémoire par le modèle fait moins bien que pas de skill du tout.

| Utile à donner | Inutile d'écrire |
|---|---|
| 2 ou 3 **exemples réels** de bon résultat | De longues descriptions du format |
| Les **erreurs** que fait l'agent aujourd'hui sans skill | *« Sois rigoureux et professionnel »* |
| Tes **règles maison** : toujours ceci, jamais cela | Ce que tout agent sait déjà |
| Les fichiers, gabarits ou scripts que tu utilises déjà | |

**Le plus simple :** fais la tâche une fois avec l'agent, corrige-le en chemin, puis dis *« fais un skill de ce qu'on vient de faire »*. Tes corrections deviennent le skill.

**Sinon, quatre lignes suffisent :** quoi, des exemples, ce qui coince aujourd'hui, pour quels agents.

```text
Crée un skill qui rédige nos notes de version à partir des commits.
Voici 2 notes qu'on a publiées et qui sont bien : [colle-les ou donne les fichiers].
Sans skill, l'agent liste tous les commits techniques au lieu de résumer ce qui change pour l'utilisateur.
C'est pour Claude Code et Cursor.
```

Ensuite, réponds à ses questions et relis les résultats de ses tests : c'est là que la précision paie.

## 🧰 La boîte à outils

Neuf scripts Python. Ils n'utilisent que la bibliothèque standard, tournent sous `python3 -I` et acceptent `--json` avec des codes de sortie distincts : ils se branchent aussi en CI.

| Script | Ce qu'il vérifie ou fait | Codes de sortie |
|---|---|---|
| `init_skill.py` | Crée l'arborescence d'un skill depuis un gabarit de type | 0 ok · 1 refus |
| `validate_skill.py` | Frontmatter, longueurs, noms, liens, ancres, orphelins, encodage, `SKILL.md` imbriqués | 0 ok · 1 erreurs · 3 avertissements (`--strict`) |
| `lint_quality.py` | Note sur 100 selon 10 critères publiés | 0 ≥ seuil · 1 sous le seuil |
| `security_audit.py` | Réseau, suppressions, exfiltration, secrets, injection de prompt, Unicode caché, zip-slip | 0 sûr · 1 élevé · 4 critique |
| `find_conflicts.py` | Noms en double et descriptions qui se chevauchent entre skills installés | 0 aucun · 1 conflits |
| `trigger_eval.py` | Taux de déclenchement, faux positifs et négatifs (modes live, static ou report) | 0 tout passe · 1 échecs |
| `benchmark.py` | Agrège les `grading.json` avec et sans le skill | 0 ok · 3 rien trouvé |
| `bump_version.py` | Version semver + entrée de CHANGELOG | 0 ok · 1 refus |
| `package_skill.py` | Valide, puis crée un `.skill` / `.zip` reproductible | 0 ok · 1 invalide |

```bash
python3 forgeron/scripts/validate_skill.py chemin/du/skill
python3 forgeron/scripts/lint_quality.py chemin/du/skill --min 80
python3 forgeron/scripts/security_audit.py skill-telecharge.skill
python3 forgeron/scripts/find_conflicts.py
```

## 📊 Comparatif

| Besoin | Anthropic | OpenAI | superpowers | agent-skill-creator | tessl | **forgeron** |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Création guidée et adaptative | ✓ | partiel | ✓ | ✓ | — | **✓** |
| *« Skill ou autre mécanisme ? »* | — | — | — | — | — | **✓** |
| Gabarits par type de skill | — | — | — | partiel | — | **7** |
| Validateur complet (liens, ancres, orphelins, imbrication…) | minimal | minimal | — | partiel | en ligne | **hors ligne** |
| Note de qualité avec grille publiée | — | — | — | — | opaque | **✓** |
| Audit de sécurité des skills tiers | — | — | — | ✓ | en ligne | **hors ligne** |
| Evals avec et sans le skill | ✓ | — | méthode | — | — | **✓** |
| Tests de déclenchement avec quasi-pièges, découpage 60/40 | Claude Code | — | — | — | — | **3 modes** |
| Conflits entre skills installés | — | — | — | — | — | **✓** |
| Claude Code · Codex · Gemini CLI · Cursor | Claude | Codex | ✓ | ✓ | — | **✓** |
| Maintenance : non-régression, fusion/découpage, semver | partiel | — | — | — | — | **✓** |
| Aucune dépendance | PyYAML | PyYAML | n/a | — | compte | **✓** |
| `SKILL.md` concis, conforme à ses propres règles | 485 lignes | 368 lignes | ✓ | ~50 Ko | n/a | **251 lignes · 98/100** |

Le skill-creator d'Anthropic reste la référence pour l'évaluation par sous-agents, avec sa visionneuse HTML et son comparateur à l'aveugle. forgeron suit le même protocole, mais sans visionneuse.

## 🗂 Contenu

```
forgeron/
├── SKILL.md             la démarche : 5 parcours, règles, pièges, exemples
├── references/          chargées seulement au besoin : spec, bonnes pratiques, évaluation, sécurité…
├── assets/templates/    7 gabarits de types de skill + gabarits d'evals et de requêtes de déclenchement
├── scripts/             les 9 outils ci-dessus, bibliothèque standard uniquement
├── evals/               les cas de test de forgeron lui-même (exclus de l'archive .skill)
├── CHANGELOG.md
└── LICENSE.txt
```

forgeron passe ses propres contrôles. Vérifie-le toi-même :
```bash
python3 forgeron/scripts/validate_skill.py forgeron --strict        # 0 erreur, 0 avertissement
python3 forgeron/scripts/lint_quality.py forgeron                   # 98/100
python3 forgeron/scripts/security_audit.py forgeron --honor-suppressions   # 0 constat
```

## 📚 Sources

<details>
<summary>Documentation officielle, standard ouvert, autres agents, recherche communautaire</summary>

**Anthropic**
- [Agent Skills — Overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview) · [Best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) · [Skills for enterprise](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise) · [Skills API guide](https://platform.claude.com/docs/en/build-with-claude/skills-guide)
- [Claude Code skills](https://code.claude.com/docs/en/skills) · [Billet d'ingénierie](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- Support : [Using skills](https://support.claude.com/en/articles/12512180-using-skills-in-claude) · [Creating custom skills](https://support.claude.com/en/articles/12512198-creating-custom-skills)
- [anthropics/skills](https://github.com/anthropics/skills) (skill-creator et ses scripts)

**Standard ouvert**
- [agentskills.io/specification](https://agentskills.io/specification), avec ses pages sur les bonnes pratiques, les descriptions, l'évaluation et les scripts
- [skills-ref](https://github.com/agentskills/agentskills/tree/main/skills-ref)

**Autres agents**
- [Codex skills](https://developers.openai.com/codex/skills) · [openai/skills](https://github.com/openai/skills)
- [Gemini CLI skills](https://geminicli.com/docs/cli/skills/) · [Cursor skills](https://cursor.com/docs/skills)

**Communauté et recherche**
- [superpowers writing-skills](https://github.com/obra/superpowers/tree/main/skills/writing-skills) · [agent-skill-creator](https://github.com/FrancyJGLisboa/agent-skill-creator)
- Destefanis, arXiv:2607.25032 · *Empirical Study of Agent Skills' Downstream Utility*, arXiv:2610.08875
- Philipp Schmid : [8 tips](https://www.philschmid.de/agent-skills-tips) · [Testing skills](https://www.philschmid.de/testing-skills)
- [Arize — 6 data-backed practices](https://arize.com/blog/how-to-write-effective-ai-agent-skills/) · [tessl review](https://docs.tessl.io/improving-your-skills/reviewing-skills)

</details>

## Licence

[MIT](LICENSE)
