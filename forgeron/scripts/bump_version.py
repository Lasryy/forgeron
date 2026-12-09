#!/usr/bin/env python3
"""Bump a skill's semantic version (metadata.version) and log it in CHANGELOG.md.

The version lives in metadata.version, the only place every agent accepts.
Adds metadata/version if missing. Inserts a dated Keep-a-Changelog entry at
the top of CHANGELOG.md (created if missing). The rest of SKILL.md is kept
byte for byte.

Exit codes: 0 done, 1 refused (bad version, unparseable frontmatter), 2 usage.

Examples:
  python3 bump_version.py my-skill patch -m "Fix French trigger words"
  python3 bump_version.py my-skill minor -m "Add PDF output" --dry-run
  python3 bump_version.py my-skill set 2.0.0 -m "Rename output fields" --section Changements
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+][\w.-]+)?$")
DEFAULT_SECTION = {"patch": "Corrections", "minor": "Ajouts", "major": "Changements", "set": "Changements"}


def next_version(current: str, level: str, explicit: str | None) -> str:
    if level == "set":
        if not explicit or not SEMVER.match(explicit):
            raise ValueError("« set » attend une version X.Y.Z")
        return explicit
    m = SEMVER.match(current)
    if not m:
        raise ValueError(f"version actuelle « {current} » non semver")
    ma, mi, pa = map(int, m.groups())
    return {"major": f"{ma + 1}.0.0", "minor": f"{ma}.{mi + 1}.0", "patch": f"{ma}.{mi}.{pa + 1}"}[level]


def set_version(raw: str, new: str) -> str:
    fm, body, _ = L.split_frontmatter(raw)
    if fm is None:
        raise ValueError("frontmatter introuvable")
    lines = fm.split("\n")
    meta_i = next((i for i, ln in enumerate(lines) if re.match(r"^metadata:\s*(#.*)?$", ln)), None)
    if meta_i is None:
        lines += ["metadata:", f'  version: "{new}"']
    else:
        j, indent, done = meta_i + 1, "  ", False
        while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
            m = re.match(r"^(\s+)version:\s*.*$", lines[j])
            if m:
                lines[j] = f'{m.group(1)}version: "{new}"'
                done = True
                break
            if lines[j].strip():
                indent = re.match(r"^(\s+)", lines[j]).group(1)
            j += 1
        if not done:
            lines.insert(meta_i + 1, f'{indent}version: "{new}"')
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def changelog_entry(path: Path, version: str, section: str, message: str) -> str:
    today = dt.date.today().isoformat()
    entry = f"## [{version}] - {today}\n### {section}\n- {message}\n"
    if not path.exists():
        return "# Changelog\n\nFormat : Keep a Changelog ; versions : SemVer.\n\n" + entry
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^## \[", text, re.M)
    if m:
        return text[: m.start()] + entry + "\n" + text[m.start():]
    return text.rstrip("\n") + "\n\n" + entry


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Incrémente metadata.version (semver) et ajoute une entrée au CHANGELOG.",
        epilog="Codes : 0 fait · 1 refusé · 2 usage. patch = correction ; minor = ajout ; major = changement de comportement.",
    )
    ap.add_argument("skill", help="dossier du skill")
    ap.add_argument("level", choices=("patch", "minor", "major", "set"))
    ap.add_argument("version", nargs="?", help="version explicite avec « set »")
    ap.add_argument("-m", "--message", required=True, help="résumé du changement pour le CHANGELOG")
    ap.add_argument("--section", help="rubrique du CHANGELOG (défaut : Corrections / Ajouts / Changements selon le niveau)")
    ap.add_argument("--dry-run", action="store_true", help="affiche le résultat sans écrire")
    args = ap.parse_args()

    sk = L.load_skill(args.skill)
    if not sk.skill_md.exists():
        L.die(f"SKILL.md introuvable dans {args.skill}")
    if sk.frontmatter_error:
        print(f"Refusé : frontmatter invalide ({sk.frontmatter_error}). Corrige-le d'abord (validate_skill.py).", file=sys.stderr)
        return 1
    meta = sk.frontmatter.get("metadata") if isinstance(sk.frontmatter.get("metadata"), dict) else {}
    current = str(meta.get("version", "0.0.0"))
    try:
        new = next_version(current, args.level, args.version)
        new_raw = set_version(sk.raw, new)
    except ValueError as exc:
        print(f"Refusé : {exc}", file=sys.stderr)
        return 1
    fm, _, _ = L.split_frontmatter(new_raw)
    try:
        L.parse_yaml(fm or "")
    except L.YamlError as exc:
        print(f"Refusé : la mise à jour produirait un YAML invalide ({exc}).", file=sys.stderr)
        return 1
    section = args.section or DEFAULT_SECTION[args.level]
    cl_path = sk.root / "CHANGELOG.md"
    cl = changelog_entry(cl_path, new, section, args.message)
    if args.dry_run:
        print(f"[dry-run] {sk.name} : {current} → {new}")
        print(f"[dry-run] CHANGELOG.md recevrait :\n## [{new}] - {dt.date.today().isoformat()}\n### {section}\n- {args.message}")
        return 0
    sk.skill_md.write_text(new_raw, encoding="utf-8")
    cl_path.write_text(cl, encoding="utf-8")
    print(f"{sk.name} : {current} → {new} (CHANGELOG.md mis à jour)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
