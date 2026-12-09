---
name: writing-python-cli-scripts
description: >-
  Writes robust standard-library Python command-line scripts that agents and CI
  can call safely: argparse with --help, distinct exit codes, JSON on stdout,
  diagnostics on stderr, --dry-run for writes, no interactive prompts. Use when
  the user asks for a Python script, a CLI tool, a helper script for a skill or
  repository, or wants an existing script made safer or agent-friendly. Also
  for French requests: écrire un script Python, un outil en ligne de commande,
  rendre un script robuste. Not for web apps, notebooks or library APIs.
license: MIT
compatibility: Python 3.9+ standard library.
metadata:
  version: "1.0.0"
---

# Scripts CLI Python robustes

Un script appelé par un agent ou par la CI doit pouvoir être lancé sans humain, échouer clairement et ne rien casser par surprise.

## Règles

| Règle | Pourquoi |
|---|---|
| `argparse`, docstring de module avec 2–3 exemples d'appel, `epilog` qui liste les codes de sortie | `--help` est la seule doc que l'agent lira |
| Codes de sortie distincts et documentés : 0 succès, 1 échec métier, 2 mauvais usage, autres codes au besoin | l'appelant décide de la suite sans lire la sortie |
| Résultat sur stdout (JSON avec `--json`), diagnostics et erreurs sur stderr | stdout reste exploitable par un autre programme |
| Jamais `input()` ni question interactive : tout passe par arguments, variables d'environnement ou stdin | un agent ne peut pas répondre à une invite et reste bloqué |
| `--dry-run` pour tout ce qui écrit, déplace ou supprime | l'agent peut montrer le plan avant d'agir |
| Bibliothèque standard ; sinon dépendances dans un bloc PEP 723 avec versions épinglées | aucun paquet n'est garanti sur la machine cible |
| Messages d'erreur qui disent quoi faire (« Fichier introuvable : X. Fichiers présents : … ») | l'agent corrige sans deviner |
| Constantes commentées (`TIMEOUT = 30  # …`) | pas de valeur magique impossible à ajuster |
| Liste d'arguments pour `subprocess.run`, jamais `shell=True` ni `eval` | injection de commande |
| Si le script importe un module voisin : `sys.path.insert(0, str(Path(__file__).resolve().parent))` | `python3 -I` n'ajoute plus le dossier du script au chemin d'import |

Squelette de départ :
```python
#!/usr/bin/env python3
"""<Ce que fait le script, en une phrase.>

Exit codes: 0 ok, 1 <échec métier>, 2 usage.

Examples:
  python3 script.py input.csv --json
  python3 script.py input.csv --out result.csv --dry-run
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 epilog="Codes : 0 ok · 1 échec · 2 usage.")
    ap.add_argument("input", type=Path)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.input.exists():
        print(f"Fichier introuvable : {args.input}", file=sys.stderr)
        return 2
    result = {"input": str(args.input)}
    print(json.dumps(result, ensure_ascii=False) if args.json else result["input"])
    return 0

if __name__ == "__main__":
    sys.exit(main())
```

## Checklist avant de rendre le script
- [ ] `python3 scripts/check_cli.py <script.py>` ne signale aucune erreur (lance-le depuis le dossier de ce skill)
- [ ] `python3 -I <script.py> --help` fonctionne
- [ ] Chaque chemin d'échec renvoie un code non nul et un message sur stderr
- [ ] `--dry-run` n'écrit réellement rien (vérifie le dossier avant/après)
- [ ] Si une case échoue : corriger, puis relancer toute la checklist

## Pièges
- `sys.exit(main())` et non `main()` seul : sinon le code de retour est perdu.
- `print(..., file=sys.stderr)` pour les erreurs : un message d'erreur sur stdout casse le JSON de l'appelant.
- Sous Windows, la console n'est pas toujours en UTF-8 : `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` si la sortie contient des accents.
- Extraire une archive non fiable : refuse les chemins absolus et les `..` (zip-slip) avant d'écrire.
- Un motif de recherche écrit en clair dans un scanner se détecte lui-même : construis-le autrement (`-{5}` plutôt que cinq tirets).

## Exemples
**Entrée** : « écris-moi un script qui renomme les photos d'un dossier par date EXIF »
**Sortie** : script avec `folder` positionnel, `--dry-run` (affiche « ancien → nouveau »), `--json`, code 1 si une photo n'a pas de date, aucune dépendance (lecture EXIF minimale en stdlib ou dépendance déclarée en PEP 723), message clair si le dossier est vide.

**Entrée** : « ce script plante en CI sans message, tu peux le rendre propre ? »
**Sortie** : `input()` remplacé par un argument obligatoire, `except: pass` remplacé par une erreur précise sur stderr avec code 1, `--help` ajouté avec exemples, résultat de `check_cli.py` avant/après.
