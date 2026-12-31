#!/usr/bin/env python3
"""Validate and audit a skill, then package it as a .skill or .zip archive.

The archive holds the skill folder at its root (my-skill/SKILL.md), as
claude.ai and the API expect. Left out: evals/, *-workspace/, node_modules/,
virtual environments, caches, links and .env files, which may hold passwords.
Text files get LF line endings, entries are sorted, with a fixed date and no
compression: the same skill gives the same archive on any system. Prints the
SHA-256 of the archive and the content fingerprint to check at install time.

Exit codes: 0 packaged, 1 refused (invalid, dangerous or too large), 2 usage, or
a file that cannot be read or written.

Examples:
  python3 package_skill.py path/to/my-skill
  python3 package_skill.py path/to/my-skill --out dist --format zip
  python3 package_skill.py path/to/my-skill --dry-run
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402
import security_audit  # noqa: E402
import validate_skill  # noqa: E402

FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def select_files(root: Path) -> tuple:
    """(kept, left out): what goes in the archive, and what stays out and deserves a notice."""
    kept, left_out = [], set()
    for rel, p in L.iter_skill_files(root, include_ignored=True):
        parts = Path(rel).parts
        out = next((d for d in parts[:-1] if d in L.IGNORED_DIRS or d.endswith("-workspace")), None) or ("evals" if parts[0] == "evals" else None)
        if out:
            if out not in L.CACHE_DIRS:
                left_out.add(out + "/")
        elif L.is_link(p):
            left_out.add(f"{rel} (lien)")
        elif not (parts[-1] in L.IGNORED_FILES or parts[-1].endswith((".pyc", ".pyo"))):
            kept.append((rel, p))
    return kept, sorted(left_out)


def may_hold_passwords(rel: str) -> bool:
    """.env, .env.local… but not their empty models, such as .env.example. An installation on this machine keeps them: the skill may need them."""
    name = rel.rsplit("/", 1)[-1].lower()
    return (name + ".").startswith(".env.") and not name.endswith((".example", ".sample", ".template", ".dist"))


def read_kept(files: list) -> dict:
    """{relative path: bytes} to deliver: LF line endings in text, any other file as it is. Windows needs its own endings to find a label in a .cmd."""
    contents = L.read_files(files)
    unreadable = [rel for rel, data in contents.items() if data is None]
    if unreadable:
        raise OSError("fichier illisible : " + ", ".join(unreadable))
    return {rel: data if rel.lower().endswith((".cmd", ".bat")) or L.decode_text(data) is None else data.replace(b"\r\n", b"\n") for rel, data in contents.items()}


def build(contents: dict, name: str, archive: Path) -> None:
    with zipfile.ZipFile(archive, "w") as zf:   # not compressed: the result would depend on the zlib of the machine
        for rel, data in contents.items():
            info = zipfile.ZipInfo(f"{name}/{rel}", date_time=FIXED_TIME)
            info.create_system = 3   # Unix, or the permissions below are ignored
            info.external_attr = (0o100755 if rel.endswith((".py", ".sh")) or data.startswith(L.STARTS_ALONE) else 0o100644) << 16
            zf.writestr(info, data)


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Valide, audite puis empaquette un skill en .skill ou .zip (dossier du skill à la racine).",
        epilog="Codes : 0 empaqueté · 1 refusé (invalide, dangereux ou trop gros) · 2 usage, ou fichier impossible à lire ou à écrire.")
    ap.add_argument("skill", help="dossier du skill")
    ap.add_argument("--out", default="dist", help="dossier de sortie (défaut : dist)")
    ap.add_argument("--format", choices=("skill", "zip"), default="skill", help="extension de l'archive (même contenu)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable",
                    help="profil de validation (portable exigé pour claude.ai et l'API)")
    ap.add_argument("--accept-risks", action="store_true", help="empaquette malgré un risque élevé ou critique, déjà relu et expliqué à l'utilisateur")
    ap.add_argument("--dry-run", action="store_true", help="fait les mêmes contrôles et liste les fichiers, sans écrire l'archive")
    args = ap.parse_args()

    root = L.user_path(args.skill).resolve()
    if not root.is_dir():
        L.die(f"dossier introuvable : {args.skill}")
    out = (Path.cwd() / L.user_path(args.out)).resolve()
    if root in (out, *out.parents):
        L.die(f"le dossier de sortie est dans le skill : l'archive suivante contiendrait celle-ci. Choisis-en un autre, par exemple --out \"{root.parent / 'dist'}\"")
    sk, findings = validate_skill.validate(root, args.profile)
    errors = [f for f in findings if f.severity == "error"]
    if errors:
        print(L.format_findings(errors), file=sys.stderr)
        print(f"\nRefusé : {len(errors)} erreur(s) de validation. Corrige puis relance.", file=sys.stderr)
        return 1
    warnings = sum(f.severity == "warning" for f in findings)
    if warnings:
        print(f"{warnings} avertissement(s) de validation, non bloquants : lance validate_skill.py pour le détail.")
    outside = [f for f in findings if f.code == "W063"]
    if outside:
        print(L.format_findings(outside), "Un fichier hors du skill n'est pas dans l'archive : install_skill.py la refusera, pour lien cassé. "
              "Copie ce fichier dans le skill, ou retire le lien.", sep="\n")
    if args.profile == "claude-code":
        print("Note : profil claude-code. claude.ai et l'API refuseront les champs hors standard.")

    files, left_out = select_files(root)
    private = [rel for rel, _ in files if may_hold_passwords(rel)]
    files = [(rel, p) for rel, p in files if rel not in private]
    if left_out or private:
        print(L.plain("Laissé hors de l'archive : " + ", ".join(left_out + private)))
    if private:
        print("Un fichier .env peut contenir des mots de passe : celui qui installera le skill devra créer le sien.")
    archive = out / f"{sk.name}.{args.format}"
    with tempfile.TemporaryDirectory(prefix="forgeron-") as box:
        draft = Path(box, archive.name) if args.dry_run else archive.with_name(archive.stem + ".tmp" + archive.suffix)
        try:   # the previous archive is replaced last, once the new one has been read back the way an installer would
            contents = read_kept(files)
            draft.parent.mkdir(parents=True, exist_ok=True)
            build(contents, sk.name, draft)
            result = security_audit.audit(draft)
            risks = [f for f in result.findings if f.severity in ("critical", "high")]
            if risks and not args.accept_risks:
                print(L.format_findings(risks), file=sys.stderr)
                print("\nRefusé : risque élevé ou critique (détail : security_audit.py). Corrige. Sinon, explique chaque constat à l'utilisateur et, avec son accord, "
                      "relance avec --accept-risks : une mention « forgeron-audit: ignore » ne suffit pas.", file=sys.stderr)
                return 1
            if not args.dry_run:
                draft.replace(archive)
        except ValueError as exc:
            print(f"Refusé : l'archive produite est illisible ({exc}).", file=sys.stderr)
            return 1
        except OSError as exc:
            L.die(f"archive non créée : {L.trouble(exc)}")
        finally:
            with contextlib.suppress(OSError):
                draft.unlink()
    if args.dry_run:
        print(f"[essai] {archive} contiendrait {len(files)} fichier(s), {sum(map(len, contents.values())) / 1024:.0f} Ko :")
        for rel in contents:
            print(L.plain(f"  {sk.name}/{rel}"))
        return 0
    data = archive.read_bytes()
    print(f"Empaqueté : {archive} ({len(files)} fichier(s), {len(data) / 1024:.0f} Ko)")
    print(f"SHA-256 de l'archive : {hashlib.sha256(data).hexdigest()}")
    print(f"Empreinte du contenu : {result.fingerprint}")
    print("Installer : install_skill.py (agents locaux), ou claude.ai → Plugins → Ajouter → Télécharger un plugin "
          "(ancien menu : Personnaliser → Compétences → + → Créer une compétence → Télécharger une compétence).")
    return 0


if __name__ == "__main__":
    L.run(main)
