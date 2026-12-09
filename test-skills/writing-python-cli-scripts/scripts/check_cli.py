#!/usr/bin/env python3
"""Statically check that a Python script follows agent-friendly CLI conventions.

Checks (AST, nothing is executed): module docstring with examples, argparse,
exit through sys.exit(main()), no input(), no shell=True / eval / exec /
os.system, no bare except, --dry-run when the script writes or deletes files,
errors printed to stderr.

Exit codes: 0 no error, 1 errors found, 2 usage (file missing or not Python).

Examples:
  python3 check_cli.py tools/rename_photos.py
  python3 check_cli.py tools/rename_photos.py --json
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

WRITE_CALLS = {"write_text", "write_bytes", "unlink", "rmtree", "remove", "rename", "replace", "move", "rmdir", "mkdir"}


def check(source: str) -> list:
    issues = []
    tree = ast.parse(source)
    doc = ast.get_docstring(tree)
    if not doc:
        issues.append(("error", "docstring de module absente : c'est la première chose que lit l'agent"))
    elif "example" not in doc.lower() and "exemple" not in doc.lower():
        issues.append(("warning", "docstring sans exemples d'appel"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    imports = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imports |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    if "argparse" not in imports:
        issues.append(("error", "pas d'argparse : --help et la validation des arguments manquent"))
    writes = False
    dry_run = "--dry-run" in source
    stderr_used = "stderr" in names
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            fname = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if fname == "input":
                issues.append(("error", f"ligne {node.lineno} : input() bloque un agent ou la CI"))
            if fname in ("eval", "exec") or (isinstance(fn, ast.Attribute) and fname == "system"):
                issues.append(("error", f"ligne {node.lineno} : {fname}() exécute du code arbitraire"))
            for kw in node.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    issues.append(("error", f"ligne {node.lineno} : shell=True (injection de commande) ; passe une liste d'arguments"))
            if fname in WRITE_CALLS:
                writes = True
            if fname == "open" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and any(c in str(node.args[1].value) for c in "wax"):
                writes = True
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append(("error", f"ligne {node.lineno} : except nu : attrape une exception précise"))
    if writes and not dry_run:
        issues.append(("error", "le script écrit ou supprime des fichiers sans option --dry-run"))
    if "exit" not in names:
        issues.append(("warning", "aucun sys.exit : le code de sortie n'est peut-être pas transmis"))
    if not stderr_used:
        issues.append(("warning", "rien n'est écrit sur stderr : les erreurs risquent de polluer stdout"))
    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="Vérifie les conventions CLI d'un script Python (analyse statique).",
                                 epilog="Codes : 0 aucune erreur · 1 erreurs · 2 usage.")
    ap.add_argument("script", type=Path, help="fichier .py à vérifier")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    if not args.script.is_file():
        print(f"Fichier introuvable : {args.script}", file=sys.stderr)
        return 2
    try:
        issues = check(args.script.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        print(f"Impossible d'analyser {args.script} : {exc}", file=sys.stderr)
        return 2
    errors = [m for s, m in issues if s == "error"]
    if args.json:
        print(json.dumps({"script": str(args.script), "errors": errors,
                          "warnings": [m for s, m in issues if s == "warning"]}, ensure_ascii=False, indent=2))
    else:
        for sev, msg in issues:
            print(f"[{sev}] {msg}")
        print(f"{len(errors)} erreur(s), {len(issues) - len(errors)} avertissement(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
