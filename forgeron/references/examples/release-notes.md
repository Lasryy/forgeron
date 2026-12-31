# Exemple 3 : `drafting-release-notes` (document, gabarit + boucle de validation)

Type `file-generator` + `workflow`. Montre : gabarit dans `assets/`, boucle valider → corriger, règles de tri par public, cas limite traité.

Arborescence :
```
drafting-release-notes/
├── SKILL.md
├── assets/
│   └── release-notes-template.md
├── scripts/
│   └── collect_changes.py       # liste les PR fusionnées entre deux tags, en JSON
└── evals/evals.json
```

Contenu du fichier `SKILL.md` :

````markdown
---
name: drafting-release-notes
description: >-
  Drafts user-facing release notes and CHANGELOG entries from merged pull
  requests between two tags. Use when the user prepares a release, asks for
  release notes, a changelog entry, or what changed since the last version.
  Also for French requests: notes de version, préparer une release, mettre à
  jour le CHANGELOG. Not for commit messages (see writing-commit-messages).
license: MIT
compatibility: Requires git; the gh CLI improves PR titles but is optional.
metadata:
  version: "1.0.0"
---

# Notes de version

## Workflow
```
- [ ] 1. Identifier les tags : dernier tag publié → HEAD (ou ceux donnés)
- [ ] 2. Collecter, depuis le dossier du projet : python3 <dossier du skill>/scripts/collect_changes.py --from <tag> --to HEAD
- [ ] 3. Trier et réécrire pour l'utilisateur final
- [ ] 4. Remplir assets/release-notes-template.md
- [ ] 5. Valider contre la checklist ; corriger ; revalider
- [ ] 6. Insérer en tête de CHANGELOG.md si l'utilisateur le demande
```

## Trier (étape 3)
| Étiquette ou préfixe | Rubrique |
|---|---|
| `feat` | Nouveautés |
| `fix` | Corrections |
| `perf`, `refactor` visibles | Améliorations |
| `BREAKING CHANGE` | **À lire avant de mettre à jour** (en premier) |
| `chore`, `ci`, `test`, étiquette `internal` | exclus |

Réécris chaque entrée du point de vue de l'utilisateur : « Les exports CSV gardent les accents » plutôt que « fix encoding in csv_writer ».

## Checklist (étape 5)
- [ ] Aucune entrée interne
- [ ] Chaque changement cassant dit quoi faire pour migrer
- [ ] Chaque entrée renvoie à sa PR (#123)
- [ ] Version et date au format du CHANGELOG existant

Si un point échoue : corrige, puis repasse toute la checklist.

## Exemple
Entrée : PR #412 `fix(export): keep utf-8 in csv writer`, PR #415 `chore(ci): bump node`.
Sortie :
```markdown
## [2.4.0] - 2026-12-10
### Corrections
- Les exports CSV conservent les caractères accentués (#412)
```

## Pièges
- Aucun tag : demande la plage plutôt que de remonter tout l'historique.
- PR sans étiquette ni préfixe : classe selon le contenu et signale-la dans ta réponse.
- Ne reformule pas les entrées déjà publiées dans le CHANGELOG.
````

Contenu de `assets/release-notes-template.md` :
```markdown
## [{version}] - {date}
### À lire avant de mettre à jour
### Nouveautés
### Améliorations
### Corrections
```

Pourquoi ce skill fonctionne : la collecte est un script (fiable, peu coûteux), la réécriture reste au modèle avec une règle claire (« point de vue de l'utilisateur »), la boucle de checklist rattrape les oublis observés sans skill (entrées internes, migration non expliquée).
