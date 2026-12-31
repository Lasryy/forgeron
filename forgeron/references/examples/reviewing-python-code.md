# Exemple 2 : `reviewing-python-code` (code, checklist + script + référence)

Type `code-conventions` + `analysis`. Montre : script déterministe pour ce qui se vérifie par code, jugement laissé à l'agent pour le reste, référence chargée seulement si besoin, rapport au format fixe.

Arborescence :
```
reviewing-python-code/
├── SKILL.md
├── references/
│   └── security-checks.md      # lu seulement si le diff touche auth, SQL, fichiers ou réseau
├── scripts/
│   └── check_diff.py           # signale print(), except nus, TODO, fichiers > 400 lignes
└── evals/evals.json
```

Contenu du fichier `SKILL.md` :

````markdown
---
name: reviewing-python-code
description: >-
  Reviews Python changes against the team checklist (typing, error handling,
  tests, security, readability) and returns a prioritized report. Use when the
  user asks for a code review, a PR review, feedback on a diff, or whether a
  Python change is ready to merge. Also for French requests: relire le code,
  revue de code, revue de PR. Not for reviewing non-Python code.
license: MIT
compatibility: Requires git and Python 3.9+.
metadata:
  version: "2.0.1"
---

# Revue de code Python

## Workflow
Copie et coche :
```
- [ ] 1. Obtenir le diff (git diff <base>...HEAD, ou le fichier fourni)
- [ ] 2. Lancer le contrôle automatique
- [ ] 3. Lire le diff selon la grille
- [ ] 4. Si le diff touche auth, SQL, fichiers ou réseau : lire references/security-checks.md
- [ ] 5. Rédiger le rapport ; vérifier que chaque constat cite fichier:ligne
```

**Étape 2** — depuis le dossier du projet, lance le script avec son chemin complet (il est dans le dossier de ce skill) :
```bash
python3 <dossier du skill>/scripts/check_diff.py --base origin/main --json
```
Le script renvoie la liste des constats mécaniques. S'il échoue (pas de dépôt git), passe à l'étape 3 et signale-le dans le rapport.

## Grille (étape 3)
| Axe | Ce qui compte ici |
|---|---|
| Typage | fonctions publiques annotées ; pas de `Any` sans commentaire |
| Erreurs | exceptions précises ; jamais d'erreur avalée en silence |
| Tests | chaque branche nouvelle a un test ; les tests nomment le comportement |
| Lisibilité | fonctions < 50 lignes ; noms métier, pas `data2` |

## Format du rapport (strict)
```markdown
**Verdict** : prêt | prêt après corrections | à reprendre
### Bloquant
- `chemin.py:42` — problème — correction proposée
### À corriger
### Suggestions
```
Rubrique vide : écris « aucun ».

## Exemple
Entrée : « tu peux relire ma PR ? c'est la branche feat/retry »
Sortie : verdict « prêt après corrections » ; Bloquant : `client.py:88 — except: pass avale les erreurs réseau — attraper httpx.TimeoutException et relancer` ; À corriger : `client.py:12 — retry() sans annotation de type`.

## Pièges
- Ne commente pas le style que le formateur corrige déjà (`ruff format` tourne en CI).
- Un constat sans fichier:ligne n'est pas actionnable : supprime-le.
- Ne propose pas de refactorisation hors du diff.
````

Pourquoi ce skill fonctionne : le script fait ce qui est mécanique (et ne coûte que sa sortie), l'agent juge le reste ; la référence de sécurité n'est chargée que pour les diffs concernés ; le rapport a une forme fixe, donc les evals sont vérifiables.
