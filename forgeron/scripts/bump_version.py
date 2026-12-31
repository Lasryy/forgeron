#!/usr/bin/env python3
"""Bump a skill's semantic version (metadata.version) and log it in CHANGELOG.md.

The version lives in metadata.version, the only place every agent accepts.
Only the version changes in SKILL.md: line endings, byte order mark, comments
and quoting are kept; a header that cannot be edited that way is refused. The
dated Keep-a-Changelog entry goes above the last release and follows the
language of the file, or of the skill when the file does not tell.

Exit codes: 0 done, 1 refused (bad version, unreadable header or file), 2 usage,
or a file that cannot be written: neither of the two has changed then.

Examples:
  python3 bump_version.py my-skill patch -m "Fix French trigger words"
  python3 bump_version.py my-skill minor -m "Add PDF output" --dry-run
  python3 bump_version.py my-skill set 2.0.0 -m "Rename output fields" --section Changements
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
SECTIONS = {
    "fr": {"patch": "Corrections", "minor": "Ajouts", "major": "Changements", "set": "Changements"},
    "en": {"patch": "Fixed", "minor": "Added", "major": "Changed", "set": "Changed"},
}
INTRO = {"fr": "Format : Keep a Changelog ; versions : SemVer.", "en": "Format: Keep a Changelog; versions: SemVer."}


def next_version(current: str, level: str, explicit: str | None) -> str:
    if level == "set":
        if not explicit or not SEMVER.match(explicit):
            raise ValueError("« set » attend une version de la forme 1.2.3")
        return explicit
    m = SEMVER.match(current)
    if not m:
        raise ValueError(f"la version actuelle « {current} » n'a pas la forme 1.2.3 ; utilise « set »")
    major, minor, patch = map(int, m.groups())
    return {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0", "patch": f"{major}.{minor}.{patch + 1}"}[level]


def set_version(frontmatter: str, new: str) -> str:
    """Frontmatter text with metadata.version set to `new`, quoted as before; everything else untouched."""
    def put(m) -> str:
        key, gap, old = m.groups()
        quote = old[0] if old[:1] in ("'", '"') else "" if old else '"'
        return f"{key}{gap}{quote}{new}{quote}" if old else f"{key} {quote}{new}{quote}{gap}"

    version = r"[\"']?version[\"']?\s*:)(\s*)(\"[^\"]*\"|'[^']*'|[^\s,#}]*)"
    lines = frontmatter.split("\n")
    at = next((i for i, ln in enumerate(lines) if re.match(r"metadata\s*:", ln)), None)
    if at is None:
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join(lines + ["metadata:", f'  version: "{new}"'])
    inline = re.match(r"(metadata\s*:\s*\{)(.*)", lines[at])
    if inline:
        rest, n = re.subn(r"((?<![\w-])" + version, put, inline.group(2), count=1)
        lines[at] = inline.group(1) + (rest if n else f'version: "{new}"' + (", " if rest.strip() != "}" else "") + rest)
        return "\n".join(lines)
    if lines[at].split(":", 1)[1].split("#")[0].strip():
        raise ValueError("« metadata » doit contenir une liste de clés, pas une valeur simple")
    indent = ""
    for j in range(at + 1, len(lines)):
        if not lines[j].strip() or lines[j].lstrip().startswith("#"):
            continue
        if not lines[j].startswith((" ", "\t")):
            break
        indent = indent or re.match(r"\s*", lines[j]).group()   # a deeper « version » belongs to something else
        lines[j], n = re.subn("^(" + indent + version, put, lines[j])
        if n:
            return "\n".join(lines)
    lines.insert(at + 1, f'{indent or "  "}version: "{new}"')
    return "\n".join(lines)


def reads_as(frontmatter: str, expected: dict) -> bool:
    try:
        return L.parse_yaml(frontmatter) == expected
    except L.YamlError:
        return False


def language(log: str, skill: str) -> str:
    """The headings of a changelog tell its language, then its words; else it is the language of the skill."""
    for lang, sign in (("en", r"###\s+(?:Added|Changed|Fixed|Removed|Deprecated|Security)\b|Format: Keep"), ("fr", r"###\s+(?:Ajouts|Changements|Corrections)\b|Format : Keep")):
        if re.search(f"^(?:{sign})", log, re.M):
            return lang
    return T.language(log) or T.language(skill) or "fr"


def changelog(text: str | None, version: str, level: str, section: str | None, message: str, skill: str = "") -> tuple:
    """(new text, entry): the entry goes above the last release, below any [Unreleased] block. `skill` gives the language when the file does not."""
    lang = language(text or "", skill)
    entry = f"## [{version}] - {dt.date.today().isoformat()}\n### {section or SECTIONS[lang][level]}\n- {message}\n"
    if text is None:
        return f"# Changelog\n\n{INTRO[lang]}\n\n{entry}", entry
    m = re.search(r"^(?:## \[?v?\d|#{1,3} \[?(?:version )?v?\d+\.\d)", text, re.M | re.I)
    if m:
        return text[: m.start()] + entry + "\n" + text[m.start():], entry
    return text.rstrip("\n") + "\n\n" + entry, entry


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Incrémente metadata.version et ajoute une entrée au CHANGELOG.",
        epilog="Codes : 0 fait · 1 refusé · 2 usage, ou fichier impossible à écrire (rien n'a changé). patch = correction ; minor = ajout ; major = changement de comportement.")
    ap.add_argument("skill", help="dossier du skill")
    ap.add_argument("level", choices=("patch", "minor", "major", "set"))
    ap.add_argument("version", nargs="?", help="version explicite avec « set »")
    ap.add_argument("-m", "--message", required=True, help="résumé du changement pour le CHANGELOG")
    ap.add_argument("--section", help="rubrique du CHANGELOG (défaut selon le niveau et la langue du fichier)")
    ap.add_argument("--dry-run", action="store_true", help="affiche le résultat sans écrire")
    args = ap.parse_args()

    if args.version and args.level != "set":
        L.die(f"une version se donne avec « set » : bump_version.py {args.skill} set {args.version} -m \"…\"")

    sk = L.load_skill(args.skill)
    if not sk.skill_md.exists():
        L.die(f"SKILL.md introuvable dans {args.skill}")
    skill_md, log = sk.skill_md.resolve(), (sk.root / "CHANGELOG.md").resolve()      # a link stays a link
    log_data = log.read_bytes() if log.exists() else None
    log_text = L.decode_text(log_data)
    meta = sk.frontmatter.get("metadata")
    meta = meta if isinstance(meta, dict) else {}
    current = L.plain(meta.get("version") or "0.0.0")
    eol = "\r\n" if sk.has_crlf else "\n"
    before = "---" + eol + sk.frontmatter_text.replace("\n", eol)
    try:
        if sk.decode_error or log_data and log_text is None:
            raise ValueError(f"{'SKILL.md' if sk.decode_error else 'CHANGELOG.md'} n'est pas en UTF-8, convertis-le d'abord")
        if sk.frontmatter_error or not sk.frontmatter_found:
            raise ValueError(f"frontmatter invalide ({sk.frontmatter_error or 'absent'}). Corrige-le d'abord (validate_skill.py).")
        if "version" in sk.frontmatter:
            raise ValueError("« version » est écrit hors de « metadata ». Déplace-le dans metadata.version, puis relance.")
        data = skill_md.read_bytes().decode("utf-8")   # exact bytes: BOM and line endings included
        if data.count(before, 0, len(before) + 1) != 1:
            raise ValueError("fins de ligne mélangées dans SKILL.md, convertis-les d'abord")
        new = next_version(current, args.level, args.version)
        updated = set_version(sk.frontmatter_text, new)
        if not reads_as(updated, {**sk.frontmatter, "metadata": {**meta, "version": new}}):
            raise ValueError(f"impossible de changer la version sans toucher au reste de l'en-tête. Écris metadata.version toi-même : \"{new}\"")
    except ValueError as exc:
        print(f"Refusé : {exc}", file=sys.stderr)
        return 1
    log_text, entry = changelog(log_text, new, args.level, args.section, args.message, sk.raw)
    if args.dry_run:
        print(f"[essai] {sk.name} : {current} → {new}\n[essai] CHANGELOG.md recevrait :\n{entry}")
        return 0
    draft = skill_md.with_name(f".{skill_md.name}.{os.getpid()}.tmp")
    try:
        draft.write_bytes(data.replace(before, "---" + eol + updated.replace("\n", eol), 1).encode("utf-8"))
        L.replace_text(log, log_text, "\r\n" if b"\r\n" in (log_data or b"") else "\n")
        try:
            L.move(draft, skill_md, replace=True)
        except OSError:      # no entry for a version that does not exist
            log.unlink() if log_data is None else log.write_bytes(log_data)
            raise
    except OSError as exc:
        L.die(f"la version reste {current} : {L.trouble(exc)}")
    finally:
        with contextlib.suppress(OSError):
            draft.unlink()
    print(f"{sk.name} : {current} → {new} (CHANGELOG.md mis à jour)")
    return 0


if __name__ == "__main__":
    L.run(main)
