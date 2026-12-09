#!/usr/bin/env python3
"""Validate a skill, then package it as a .skill or .zip ready to upload or share.

The archive contains the skill folder at its root (my-skill/SKILL.md), as
claude.ai and the API expect. Excluded: evals/, *-workspace/, .git/,
__pycache__/, *.pyc, .DS_Store, node_modules/, README files at the root.
Entries are sorted with a fixed timestamp, so the same input gives the same
archive. Refuses to package an invalid skill or one above 30 MB.

Exit codes: 0 packaged, 1 invalid skill or too large, 2 usage.

Examples:
  python3 package_skill.py path/to/my-skill
  python3 package_skill.py path/to/my-skill --out dist --format zip
  python3 package_skill.py path/to/my-skill --dry-run
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402
import validate_skill  # noqa: E402

FIXED_TIME = (1980, 1, 1, 0, 0, 0)
EXCLUDED_DIRS = {"evals", ".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache", ".mypy_cache"}
EXCLUDED_ROOT_FILES = re.compile(r"^README(\.\w+)?$", re.I)


def select_files(root: Path) -> list:
    out = []
    for rel, p in L.iter_skill_files(root, include_ignored=True):
        parts = Path(rel).parts
        if any(part in EXCLUDED_DIRS or part.endswith("-workspace") for part in parts[:-1]):
            continue
        if parts[0] in EXCLUDED_DIRS:
            continue
        name = parts[-1]
        if name in L.IGNORED_FILES or name.endswith((".pyc", ".pyo")):
            continue
        if len(parts) == 1 and EXCLUDED_ROOT_FILES.match(name):
            continue
        if p.is_symlink():
            continue  # validated separately; never followed into the archive
        out.append((rel, p))
    return out


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Valide puis empaquette un skill en .skill ou .zip (dossier du skill à la racine).",
        epilog="Codes : 0 empaqueté · 1 skill invalide ou trop gros · 2 usage.",
    )
    ap.add_argument("skill", help="dossier du skill")
    ap.add_argument("--out", default="dist", help="dossier de sortie (défaut : dist)")
    ap.add_argument("--format", choices=("skill", "zip"), default="skill", help="extension de l'archive (même contenu)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable",
                    help="profil de validation (portable exigé pour claude.ai et l'API)")
    ap.add_argument("--dry-run", action="store_true", help="liste les fichiers sans écrire l'archive")
    args = ap.parse_args()

    root = Path(args.skill).expanduser().resolve()
    if not root.is_dir():
        L.die(f"dossier introuvable : {args.skill}")
    sk, findings = validate_skill.validate(root, args.profile)
    errors = [f for f in findings if f.severity == "error"]
    if errors:
        print(L.format_findings(errors), file=sys.stderr)
        print(f"\nRefusé : {len(errors)} erreur(s) de validation. Corrige puis relance.", file=sys.stderr)
        return 1
    warnings = [f for f in findings if f.severity == "warning"]
    if warnings:
        print(f"{len(warnings)} avertissement(s) de validation (non bloquants) : lance validate_skill.py pour le détail.")
    if args.profile == "claude-code":
        print("Note : profil claude-code — l'upload claude.ai/API refusera les champs hors standard.")

    files = select_files(root)
    total = sum(p.stat().st_size for _, p in files)
    if total > L.UPLOAD_MAX_BYTES:
        print(f"Refusé : {total / 1e6:.1f} Mo (> 30 Mo, limite claude.ai/API).", file=sys.stderr)
        return 1
    name = sk.name
    out_dir = Path(args.out).expanduser()
    archive = out_dir / f"{name}.{args.format}"
    if args.dry_run:
        print(f"[dry-run] {archive} contiendrait {len(files)} fichier(s), {total / 1024:.0f} Ko :")
        for rel, _ in files:
            print(f"  {name}/{rel}")
        return 0
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = archive.with_suffix(archive.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, p in sorted(files):
            info = zipfile.ZipInfo(f"{name}/{rel}", date_time=FIXED_TIME)
            executable = p.stat().st_mode & 0o111 or rel.startswith("scripts/") and p.suffix in (".py", ".sh")
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, p.read_bytes())
    # verify before replacing
    with zipfile.ZipFile(tmp) as zf:
        bad = zf.testzip()
        names = zf.namelist()
    if bad or f"{name}/SKILL.md" not in names:
        tmp.unlink(missing_ok=True)
        print("Refusé : l'archive produite est invalide.", file=sys.stderr)
        return 1
    tmp.replace(archive)
    print(f"Empaqueté : {archive} ({len(files)} fichiers, {archive.stat().st_size / 1024:.0f} Ko compressés)")
    print("Installation : claude.ai → Personnaliser → Skills → importer ; ou décompresser dans le dossier de skills de l'agent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
