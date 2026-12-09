#!/usr/bin/env python3
"""Check a meeting-minutes Markdown file against the house format.

Checks: title with an ISO date, participants line, the three sections in
order (Décisions, Actions, Points ouverts), every action as a checkbox with
an infinitive-looking verb, an @owner and a due date (ISO or "à définir"),
no template placeholder left.

Exit codes: 0 compliant, 1 problems found, 2 usage.

Examples:
  python3 check_minutes.py 2026-03-12-produit.md
  python3 check_minutes.py 2026-03-12-produit.md --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SECTIONS = ["Décisions", "Actions", "Points ouverts"]
ACTION_RE = re.compile(r"^- \[[ x]\] (?P<what>.+?) — @(?P<who>[\w\-À-ÿ]+(?: [\w\-À-ÿ]+)?) — (?P<due>échéance (?:\d{4}-\d{2}-\d{2}|à définir))\s*$")
INFINITIVE_RE = re.compile(r"^(\w+(?:er|ir|re|oir))\b", re.I)


def check(text: str) -> list:
    problems = []
    lines = text.splitlines()
    if not lines or not re.match(r"^# .+ — \d{4}-\d{2}-\d{2}\s*$", lines[0]):
        problems.append("ligne 1 : titre attendu « # Réunion <sujet> — AAAA-MM-JJ »")
    if not any(l.startswith("**Participants** :") for l in lines[:4]):
        problems.append("ligne « **Participants** : … » manquante en tête")
    found = [l[3:].strip() for l in lines if l.startswith("## ")]
    if found != SECTIONS:
        problems.append(f"sections attendues {SECTIONS}, trouvées {found}")
    if re.search(r"<[^>]+>|AAAA-MM-JJ", text):
        problems.append("marqueur du gabarit non remplacé (<…> ou AAAA-MM-JJ)")
    in_actions = False
    for no, l in enumerate(lines, 1):
        if l.startswith("## "):
            in_actions = l[3:].strip() == "Actions"
            continue
        if in_actions and l.startswith("- "):
            m = ACTION_RE.match(l)
            if not m:
                problems.append(f"ligne {no} : action au mauvais format (attendu « - [ ] Verbe … — @Responsable — échéance AAAA-MM-JJ »)")
            elif not INFINITIVE_RE.match(m.group("what")):
                problems.append(f"ligne {no} : l'action ne commence pas par un verbe à l'infinitif")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description="Vérifie un compte rendu de réunion au format maison.",
                                 epilog="Codes : 0 conforme · 1 problèmes · 2 usage.")
    ap.add_argument("file", type=Path, help="fichier Markdown du compte rendu")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    if not args.file.is_file():
        print(f"Fichier introuvable : {args.file}", file=sys.stderr)
        return 2
    problems = check(args.file.read_text(encoding="utf-8"))
    if args.json:
        print(json.dumps({"file": str(args.file), "ok": not problems, "problems": problems}, ensure_ascii=False, indent=2))
    else:
        for p in problems:
            print(f"- {p}")
        print("Conforme." if not problems else f"{len(problems)} problème(s).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
