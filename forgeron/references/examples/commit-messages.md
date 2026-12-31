# Exemple 1 : `writing-commit-messages` (code, liberté guidée)

Type `code-conventions`. Montre : description précise avec bornes, format de sortie strict, règles motivées, paires entrée → sortie, pièges tirés d'échecs réels.

Arborescence :
```
writing-commit-messages/
├── SKILL.md
└── evals/evals.json
```

Contenu du fichier `SKILL.md` :

````markdown
---
name: writing-commit-messages
description: >-
  Writes Conventional Commits messages from staged changes, with a scoped
  subject line and a body that explains why. Use when the user asks for a
  commit message, wants to commit, or asks to describe staged changes. Also
  for French requests: message de commit, commiter, décrire les changements.
  Not for release notes or changelogs (see drafting-release-notes).
license: MIT
metadata:
  version: "1.2.0"
---

# Messages de commit

## Méthode
1. Lis `git diff --staged` (pas le diff non indexé). Si rien n'est indexé, dis-le et arrête.
2. Choisis **un** type ; si le diff en mélange plusieurs, propose de séparer le commit.
3. Écris le message au format ci-dessous, puis relis-le contre la checklist.

## Format (strict)
```
<type>(<portée>): <résumé à l'impératif, ≤ 72 caractères, sans point final>

<corps : pourquoi ce changement, pas comment ; lignes ≤ 72 caractères>

<pied : BREAKING CHANGE: … et/ou Refs: #123>
```
Types : `feat`, `fix`, `refactor`, `perf`, `docs`, `test`, `build`, `ci`, `chore`.
Portée : le dossier de premier niveau touché (`api`, `web`, `infra`) ; omets-la si plusieurs.

## Règles
- Corps obligatoire dès que le diff dépasse 20 lignes : le relecteur a besoin du pourquoi.
- `BREAKING CHANGE:` dès qu'une API publique, un format de fichier ou une variable d'environnement change : la publication automatique s'appuie dessus pour la version majeure.
- Langue des commits : l'anglais (convention du dépôt), même si la conversation est en français.

## Checklist
- [ ] Un seul type, cohérent avec le diff
- [ ] Résumé ≤ 72 caractères, impératif
- [ ] Corps présent si > 20 lignes modifiées
- [ ] BREAKING CHANGE signalé si nécessaire

## Exemples
Entrée : diff qui ajoute un paramètre `timeout` à `fetch_invoice()` et ses tests.
Sortie :
```
feat(api): add timeout parameter to fetch_invoice

Slow upstream responses blocked workers for minutes. The default
of 10 s matches the gateway limit.
```

Entrée : diff qui renomme la variable `DB_URL` en `DATABASE_URL`.
Sortie :
```
refactor(infra): rename DB_URL to DATABASE_URL

BREAKING CHANGE: deployments must set DATABASE_URL instead of DB_URL.
```

## Pièges
- `fix` n'est pas « petit changement » : c'est un bogue corrigé côté utilisateur.
- Ne recopie pas la liste des fichiers modifiés dans le corps : `git show` la donne déjà.
- Les fichiers générés (lockfiles) ne décident pas du type.
````

`evals/evals.json` (extrait) :
```json
{"skill_name": "writing-commit-messages", "evals": [
  {"id": "breaking-env", "prompt": "j'ai renommé DB_URL en DATABASE_URL partout, tu me fais le commit ?",
   "assertions": ["le message contient 'BREAKING CHANGE:'", "le type est refactor", "le résumé fait au plus 72 caractères"]}
]}
```

Pourquoi ce skill fonctionne : chaque règle vient d'un échec observé sans skill (oubli de `BREAKING CHANGE`, message en français, type `fix` abusif), et chaque règle importante dit pourquoi.
