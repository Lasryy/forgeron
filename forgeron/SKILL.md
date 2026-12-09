---
name: forgeron
description: >-
  Creates, improves, tests, audits and packages Agent Skills (SKILL.md folders)
  for Claude Code, Codex, Gemini CLI and Cursor. Use when the user wants to
  create or write a skill, turn a workflow or the current conversation into a
  skill, fix a SKILL.md or its description, run evals on a skill with and
  without it, benchmark a skill, find why a skill does not trigger or triggers
  too often, check that a third-party skill is safe before installing it, merge
  or split overlapping skills, or version and package a skill. Also for French
  requests: créer un skill, faire un skill de ce qu'on vient de faire, améliorer
  ou tester un skill, vérifier qu'un skill est sûr avant de l'installer,
  fusionner deux skills, empaqueter un skill. Not for building MCP servers,
  hooks or plugins themselves.
license: MIT
compatibility: Bundled scripts need Python 3.9+ (standard library only). Built for Claude Code; portable to Codex, Gemini CLI and Cursor.
metadata:
  version: "1.0.0"
  spec-verified: "2026-12-09"
---

# Forgeron

Crée, améliore, teste, audite et empaquette des Agent Skills conformes au standard ouvert (agentskills.io) et aux règles d'Anthropic.

**Avant tout** : repère le chemin absolu du dossier qui contient ce fichier et appelle-le `$FORGERON`. Toutes les commandes s'écrivent `python3 "$FORGERON/scripts/<script>.py" …`. Lance toujours les scripts via `python3` : certains empaqueteurs retirent le bit exécutable.

## Règles permanentes (valables pendant toute la tâche)

- **Ne pose jamais une question dont la réponse est déjà connue** (conversation, fichiers, dépôt). Au plus 4 questions à la fois, à choix multiples quand c'est possible. Sans réponse : prends un choix raisonnable et dis lequel.
- **Annonce à chaque étape** où on en est et ce qui reste, avec la checklist du parcours.
- **Pars d'une expertise réelle** : exemples, documents, corrections de l'utilisateur. N'invente jamais le contenu métier : un skill écrit de mémoire par le modèle fait moins bien que pas de skill du tout.
- **Valide après chaque modification** du skill (`validate_skill.py`), puis corrige et revalide jusqu'à 0 erreur.
- **N'exécute jamais un script d'un skill tiers** en cours d'audit. Lis-le.
- Écris le skill dans la langue de ses utilisateurs ; la description contient les mots déclencheurs de **chaque** langue qu'ils emploient.
- Le skill produit respecte toutes les règles de ce fichier : c'est le critère de livraison.

## Choisir le parcours

| L'utilisateur veut… | Parcours |
|---|---|
| un nouveau skill, ou « fais un skill de ce qu'on vient de faire » | **A. Créer** |
| corriger, enrichir, raccourcir un skill existant | **B. Améliorer** |
| savoir si un skill trouvé en ligne est sûr | **C. Auditer un skill tiers** |
| regrouper ou séparer des skills qui se chevauchent | **D. Fusionner ou découper** |
| comprendre pourquoi un skill ne se déclenche pas (ou trop) | **E. Diagnostiquer** |

## A. Créer un skill

Copie cette checklist dans ta réponse et mets-la à jour à chaque étape :

```
Progression forgeron :
- [ ] 1. Cadrer : objectif, déclencheurs, entrées/sorties, exemples réels, contraintes, public, plateformes
- [ ] 2. Vérifier qu'un skill est le bon mécanisme
- [ ] 3. Concevoir : type, degré de liberté, répartition SKILL.md / references / scripts / assets
- [ ] 4. Échafauder avec init_skill.py
- [ ] 5. Écrire 3 à 5 evals et observer l'agent SANS skill
- [ ] 6. Rédiger la description et le corps
- [ ] 7. Valider jusqu'à 0 erreur
- [ ] 8. Tester avec et sans le skill, itérer
- [ ] 9. Tester le déclenchement et les conflits
- [ ] 10. Qualité ≥ 80/100, aucun risque critique ou élevé
- [ ] 11. Versionner, empaqueter, installer
```

**1. Cadrer.** Si la conversation contient déjà le workflow, extrais d'abord : étapes qui ont marché, corrections faites par l'utilisateur, formats d'entrée et de sortie, contexte fourni, outils utilisés. Présente ce résumé et ne demande que les trous. Sinon, mène l'entretien adaptatif de [references/interview.md](references/interview.md). Termine par la fiche de cadrage de ce fichier.

**2. Vérifier le mécanisme.** Deux questions : *qui doit décider que ça s'exécute ?* et *quelle garantie faut-il ?*

| Besoin | Mécanisme |
|---|---|
| Consigne courte, toujours vraie dans ce projet | CLAUDE.md / AGENTS.md |
| Doit se produire à chaque fois, ou bloquer une action | Hook |
| Accéder à un système externe (API, base, outil) | Connecteur MCP (un skill peut enseigner à s'en servir) |
| Travail isolé pour garder le contexte principal propre | Sous-agent |
| Besoin ponctuel, pas réutilisé | Simple prompt |
| Procédure ou savoir métier que l'agent doit reconnaître seul, avec fichiers à l'appui | **Skill** |
| Action à effet de bord que seul l'utilisateur déclenche | Skill avec `disable-model-invocation: true` (Claude Code, Cursor) |

Si ce n'est pas un skill, dis-le, explique la différence et propose le bon mécanisme. Détails et cas limites : [references/interview.md](references/interview.md#2-skill-ou-autre-mécanisme).

**3. Concevoir.**
- Choisis le **type** : `workflow`, `knowledge`, `file-generator`, `tool-integration`, `style-guide`, `code-conventions`, `analysis`. Il fixe le gabarit.
- Règle le **degré de liberté** pour chaque partie : objectifs et contraintes si plusieurs approches sont valides ; script paramétré si un motif est préféré ; script exact si l'opération est fragile ou si l'ordre compte.
- Répartis le contenu :

| Où | Quoi |
|---|---|
| `SKILL.md` | flux principal, défauts, pièges, exemples courts, liens vers le reste |
| `references/` | détails > ~50 lignes ou utiles seulement dans un cas ; un fichier par domaine |
| `scripts/` | opérations déterministes, fragiles ou réécrites à chaque fois |
| `assets/` | gabarits et fichiers copiés dans la sortie |

Pour choisir la forme d'une consigne selon l'échec observé, lis [references/best-practices.md](references/best-practices.md).

**4. Échafauder.**
```bash
python3 "$FORGERON/scripts/init_skill.py" mon-skill --type workflow --path <dossier-parent>
```
Ajoute `--profile claude-code` seulement si le skill utilise des champs propres à Claude Code. L'emplacement d'installation de chaque agent est dans [references/platforms.md](references/platforms.md).

**5. Evals d'abord.** Écris 3 à 5 scénarios réalistes plus un cas limite dans `evals/evals.json`. Fais traiter 2 ou 3 d'entre eux par l'agent **sans** skill et note où il échoue : ces échecs, et eux seuls, justifient le contenu du skill. Protocole : [references/evaluation.md](references/evaluation.md).

**6. Rédiger.**
- Description : 3e personne ; d'abord ce que fait le skill, puis « Use when… » ; mots que l'utilisateur dirait vraiment ; essentiel dans les 200 premiers caractères ; ≤ 1 024 caractères ; aucun `<` ni `>`. Pour générer et départager plusieurs variantes, suis l'atelier de [references/description-guide.md](references/description-guide.md).
- Corps : impératif ; uniquement ce que l'agent ignore ; < 500 lignes (vise < 300) ; section « Pièges » ; au moins un exemple entrée → sortie ; checklist copiable si le workflow dépasse 4 étapes ; boucle valider → corriger → revalider ; chaque référence liée directement depuis SKILL.md avec le moment où la lire ; barres obliques `/` uniquement.
- Avant de livrer, compare ton texte au catalogue [references/anti-patterns.md](references/anti-patterns.md).

**7. Valider.**
```bash
python3 "$FORGERON/scripts/validate_skill.py" <chemin-du-skill>            # profil portable (défaut)
python3 "$FORGERON/scripts/validate_skill.py" <chemin-du-skill> --profile claude-code
```
Corrige chaque erreur et relance. Un avertissement est soit corrigé, soit justifié à l'utilisateur. Spécification complète : [references/spec.md](references/spec.md).

**8. Tester et itérer.** Lance chaque eval dans un **contexte neuf**, avec puis sans le skill (sous-agents dans Claude Code, sessions séparées ailleurs). Note avec preuve dans `grading.json`, puis :
```bash
python3 "$FORGERON/scripts/benchmark.py" <workspace>/iteration-1
```
Lis les traces, pas seulement les résultats. Corrige en généralisant, sans rustine taillée pour un test. Relance dans `iteration-2/`. Arrête quand les retours sont vides ou que les gains plafonnent. Teste avec chaque modèle visé (Haiku, Sonnet, Opus).

**9. Déclenchement et conflits.** Écris environ 20 requêtes (moitié positives, moitié quasi-pièges négatifs, dans chaque langue), puis :
```bash
python3 "$FORGERON/scripts/trigger_eval.py" <skill> evals/trigger_queries.json --mode static
python3 "$FORGERON/scripts/trigger_eval.py" <skill> evals/trigger_queries.json --mode live --runs 3   # Claude Code
python3 "$FORGERON/scripts/find_conflicts.py" --skill <skill>
```
Le mode `static` n'est qu'une approximation lexicale : il ne remplace pas le mode `live` ni le protocole manuel des autres agents décrit dans [references/evaluation.md](references/evaluation.md).

**10. Qualité et sécurité.**
```bash
python3 "$FORGERON/scripts/lint_quality.py" <skill> --min 80
python3 "$FORGERON/scripts/security_audit.py" <skill> --honor-suppressions
```
Seuils et lecture de la note : [references/quality-rubric.md](references/quality-rubric.md). Lecture du rapport de sécurité : [references/security.md](references/security.md). Pas de livraison avec une erreur de validation ou un risque critique/élevé non expliqué, quelle que soit la note.

**11. Livrer.**
```bash
python3 "$FORGERON/scripts/bump_version.py" <skill> minor -m "Première version"
python3 "$FORGERON/scripts/package_skill.py" <skill> --out dist/
```
Installe ou explique l'installation pour chaque plateforme visée ([references/platforms.md](references/platforms.md)). Termine par un récapitulatif : chemin, note de qualité, résultats des evals, plateformes.

### Fiche de cadrage (sortie de l'étape 1)

```markdown
**Skill** : <nom-kebab-case> — <une phrase>
**Déclencheurs** : <ce que l'utilisateur dit ou fait> · **Ne pas déclencher pour** : <voisins>
**Entrées** : <…> · **Sorties** : <format exact>
**Exemples réels** : <2–3 cas fournis par l'utilisateur>
**Contraintes** : <outils, sécurité, conventions> · **Public** : <…> · **Plateformes** : <…>
**Type** : <type> · **Liberté** : <haute|moyenne|basse par partie>
```

## B. Améliorer un skill existant

```
- [ ] 1. Copier le skill dans <skill>-workspace/skill-snapshot/ (ligne de base)
- [ ] 2. Auditer : validate, lint_quality, security_audit, find_conflicts
- [ ] 3. Lister les problèmes par gravité, avec l'action proposée
- [ ] 4. Montrer le diff proposé (diff -ru) et attendre l'accord
- [ ] 5. Appliquer, valider, relancer les evals : ancienne version contre nouvelle
- [ ] 6. Non-régression : aucune eval qui passait ne doit échouer
- [ ] 7. bump_version.py + entrée CHANGELOG
```
Garde le `name` et le nom du dossier. Si le skill est installé en lecture seule, travaille sur une copie. Détails : [references/maintenance.md](references/maintenance.md).

## C. Auditer un skill tiers avant installation

1. `python3 "$FORGERON/scripts/security_audit.py" <dossier|.zip|.skill>`, **sans** `--honor-suppressions`.
2. Lis toi-même SKILL.md, chaque référence et chaque script : le script trouve des motifs, la lecture trouve l'intention. Vérifie que chaque action correspond à la description.
3. Rends un verdict : **installer**, **installer après corrections** (liste-les) ou **refuser**, avec les preuves (fichier:ligne).

Checklist complète et grille de risque : [references/security.md](references/security.md).

## D. Fusionner ou découper

Lance `find_conflicts.py` sur les skills concernés, puis suis [references/maintenance.md](references/maintenance.md#2-fusionner-ou-découper). Règle : un skill = une unité de travail cohérente. Fusionne seulement si les evals du skill fusionné égalent celles des skills d'origine.

## E. Diagnostiquer le déclenchement

Dans cet ordre :
1. `validate_skill.py` : un YAML invalide fait charger le skill **sans** description dans Claude Code, donc il ne se déclenche jamais tout seul.
2. `disable-model-invocation: true` ou une option de l'agent qui désactive le skill ?
3. La description contient-elle les mots que l'utilisateur emploie vraiment, dans sa langue ?
4. Trop de skills installés ? Les descriptions sont alors tronquées ou retirées de la liste (Claude Code, Codex).
5. `find_conflicts.py` : un autre skill capte-t-il la demande ?
6. La requête de test est-elle assez substantielle ? Une tâche triviale ne déclenche aucun skill.

Puis reprends l'atelier de [references/description-guide.md](references/description-guide.md).

## Scripts

| Script | Rôle | Sortie (codes) |
|---|---|---|
| `init_skill.py` | Crée l'arborescence depuis un gabarit de type | 0 ok · 1 refus · 2 usage |
| `validate_skill.py` | Frontmatter, longueurs, noms, liens, orphelins, encodage, chemins | 0 ok · 1 erreurs · 3 avertissements avec `--strict` |
| `lint_quality.py` | Note /100 sur 10 critères | 0 ≥ seuil · 1 sous le seuil |
| `security_audit.py` | Réseau, suppressions, exfiltration, secrets, injections, Unicode caché | 0 sûr · 1 risque élevé · 4 critique |
| `find_conflicts.py` | Noms en double et descriptions qui se chevauchent | 0 aucun · 1 conflits |
| `trigger_eval.py` | Taux de déclenchement, faux positifs et négatifs | 0 tout passe · 1 échecs |
| `benchmark.py` | Agrège les `grading.json` avec/sans skill | 0 ok · 3 rien trouvé |
| `bump_version.py` | Version semver + entrée CHANGELOG | 0 ok · 1 refus |
| `package_skill.py` | Valide puis crée le `.skill` ou le `.zip` | 0 ok · 1 invalide |

Tous les scripts acceptent `--help` ; ceux qui produisent un rapport acceptent `--json` ; ceux qui écrivent des fichiers acceptent `--dry-run`. Code 2 = mauvais arguments.

## Pièges

- **Champs hors standard** : l'upload claude.ai, l'API et `package_skill.py` d'Anthropic refusent tout champ autre que `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`. Le profil `portable` le vérifie.
- **Deux-points dans une description non entre guillemets** (`Use when: …`) : YAML invalide. Utilise `>-` ou des guillemets.
- **`SKILL.md` imbriqué** : Cursor charge tout `SKILL.md` trouvé sous un dossier de skills. Ne nomme jamais ainsi un exemple ou un gabarit.
- **Compaction (Claude Code)** : seuls les 5 000 premiers tokens d'un skill sont réattachés. Les consignes critiques vont en haut.
- **Troncature** : Codex et Claude Code raccourcissent les descriptions quand beaucoup de skills sont installés. L'essentiel va en tête.
- **Noms réservés** : `claude` et `anthropic` sont interdits dans `name` ; `synced` et `anthropic-skills` ne se chargent pas dans Claude Code.
- **Syntaxe propre à Claude Code** (substitution d'arguments, variables de chemin, injection de commandes au chargement) : elle ne marche nulle part ailleurs ; liste dans [references/spec.md](references/spec.md#4-champs-propres-à-certains-agents).
- **Biais de l'auteur** : la session qui a écrit le skill connaît ce qui manque au texte. Teste dans un contexte neuf.
- **Règle à garantir à chaque fois** : c'est un hook, pas une phrase en majuscules.

## Exemples

**Entrée** : « fais un skill de ce qu'on vient de faire pour rédiger les notes de version »
**Sortie** : résumé du workflow extrait de la conversation (étapes, corrections, format de sortie) ; deux questions seulement (déclencheurs, plateformes) ; puis le parcours A à partir de l'étape 2, checklist affichée.

**Entrée** : « j'ai trouvé ce skill sur GitHub, je peux l'installer ? »
**Sortie** : rapport de `security_audit.py`, lecture de chaque fichier, tableau des constats (gravité, fichier:ligne, preuve), verdict argumenté.

**Entrée** : « mon skill de revue de code ne se déclenche jamais »
**Sortie** : parcours E point par point avec ce qui a été vérifié, cause trouvée, nouvelle description, résultat de `trigger_eval.py` avant et après.

## Références (à lire seulement au moment indiqué)

| Fichier | À lire quand… |
|---|---|
| [references/interview.md](references/interview.md) | tu cadres un nouveau skill ou hésites sur le mécanisme |
| [references/spec.md](references/spec.md) | un doute sur un champ, une limite ou une plateforme se pose |
| [references/best-practices.md](references/best-practices.md) | tu rédiges le corps ou choisis la forme d'une consigne |
| [references/anti-patterns.md](references/anti-patterns.md) | tu relis un skill avant livraison ou en améliores un |
| [references/description-guide.md](references/description-guide.md) | tu écris ou corriges une description |
| [references/evaluation.md](references/evaluation.md) | tu écris des evals ou testes le déclenchement |
| [references/quality-rubric.md](references/quality-rubric.md) | tu interprètes la note de `lint_quality.py` |
| [references/security.md](references/security.md) | tu audites un skill ou en écris un qui exécute du code |
| [references/platforms.md](references/platforms.md) | tu installes ou rends un skill portable |
| [references/maintenance.md](references/maintenance.md) | tu améliores, fusionnes, découpes ou versionnes |
| [references/examples/commit-messages.md](references/examples/commit-messages.md) | il te faut un modèle de skill de code à liberté guidée |
| [references/examples/reviewing-python-code.md](references/examples/reviewing-python-code.md) | il te faut un modèle avec checklist et script |
| [references/examples/release-notes.md](references/examples/release-notes.md) | il te faut un modèle de skill de document avec gabarit |
| [references/examples/brand-voice.md](references/examples/brand-voice.md) | il te faut un modèle de skill de style ou de rédaction |

Les gabarits de `init_skill.py` sont dans `assets/templates/`.
