#!/usr/bin/env python3
"""Create a new Agent Skill folder from a type template.

Creates <path>/<name>/ with SKILL.md (from assets/templates/<type>.md),
evals/evals.json, evals/trigger_queries.json, CHANGELOG.md and the folders
the type needs. Every placeholder is marked [À COMPLÉTER …]; validate_skill.py
refuses the skill until all are filled.

Exit codes: 0 created, 1 refused (invalid name, folder not empty), 2 usage.

Examples:
  python3 init_skill.py drafting-release-notes --type file-generator --path .claude/skills
  python3 init_skill.py reviewing-sql --type code-conventions --profile claude-code --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

TEMPLATES = Path(__file__).resolve().parent.parent / "assets" / "templates"
TYPES = {
    "workflow": ["scripts", "references"],
    "knowledge": ["references"],
    "file-generator": ["scripts", "assets"],
    "tool-integration": ["scripts", "references"],
    "style-guide": ["references"],
    "code-conventions": ["references"],
    "analysis": ["scripts", "references"],
}
CLAUDE_CODE_EXTRA = (
    "# Champs Claude Code : décommente seulement ceux dont tu as besoin (liste : référence spec.md de forgeron, §4).\n"
    "# disable-model-invocation: true   # seul /nom déclenche (actions à effet de bord)\n"
    "# allowed-tools: Read Grep          # outils pré-approuvés, le plus étroit possible\n"
    "# argument-hint: \"[fichier]\"\n"
)


def check_name(name: str) -> list:
    problems = []
    if not L.NAME_RE.match(name):
        problems.append("minuscules ASCII, chiffres et tirets simples uniquement, sans tiret au début ni à la fin")
    if len(name) > L.NAME_MAX:
        problems.append(f"{len(name)} caractères (max {L.NAME_MAX})")
    for w in L.RESERVED_WORDS:
        if w in name:
            problems.append(f"contient le mot réservé « {w} »")
    if name in L.CLAUDE_RESERVED_DIRS:
        problems.append("nom réservé par Claude Code")
    return problems


def render(template: str, name: str, extra: str) -> str:
    title = " ".join(w.capitalize() for w in name.split("-"))
    return template.replace("{{name}}", name).replace("{{title}}", title).replace("{{extra_frontmatter}}", extra)


def plan(name: str, skill_type: str, profile: str) -> dict:
    """Return {relative path: content or None for directory}."""
    files: dict = {}
    skill_tpl = (TEMPLATES / f"{skill_type}.md").read_text(encoding="utf-8")
    extra = CLAUDE_CODE_EXTRA if profile == "claude-code" else ""
    files["SKILL.md"] = render(skill_tpl, name, extra)
    files["evals/evals.json"] = render((TEMPLATES / "evals.json").read_text(encoding="utf-8"), name, "")
    files["evals/trigger_queries.json"] = (TEMPLATES / "trigger_queries.json").read_text(encoding="utf-8")
    today = dt.date.today().isoformat()
    files["CHANGELOG.md"] = (
        "# Changelog\n\nFormat : Keep a Changelog ; versions : SemVer.\n\n"
        f"## [0.1.0] - {today}\n### Ajouts\n- Squelette créé avec forgeron (type {skill_type}).\n"
    )
    for d in TYPES[skill_type]:
        files[d + "/"] = None
    return files


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Crée l'arborescence d'un nouveau skill à partir d'un gabarit de type.",
        epilog="Codes : 0 créé · 1 refusé (nom invalide, dossier non vide) · 2 usage.",
    )
    ap.add_argument("name", help="nom du skill en kebab-case (devient aussi le nom du dossier)")
    ap.add_argument("--type", choices=sorted(TYPES), default="workflow", help="type de skill (défaut : workflow)")
    ap.add_argument("--path", default=".", help="dossier parent où créer le skill (défaut : dossier courant)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable",
                    help="claude-code ajoute en commentaire les champs propres à Claude Code")
    ap.add_argument("--dry-run", action="store_true", help="affiche ce qui serait créé sans rien écrire")
    ap.add_argument("--force", action="store_true", help="accepte un dossier existant non vide (n'écrase que les fichiers du gabarit)")
    args = ap.parse_args()

    problems = check_name(args.name)
    if problems:
        print(f"Nom refusé « {args.name} » : " + " ; ".join(problems), file=sys.stderr)
        suggestion = "-".join(filter(None, "".join(c if c.isalnum() else "-" for c in L.strip_accents(args.name.lower())).split("-")))
        for w in L.RESERVED_WORDS:
            suggestion = suggestion.replace(w, "").strip("-").replace("--", "-")
        if suggestion and not check_name(suggestion):
            print(f"Suggestion : {suggestion}", file=sys.stderr)
        return 1
    if not TEMPLATES.is_dir():
        L.die(f"gabarits introuvables : {TEMPLATES}")
    target = Path(args.path).expanduser() / args.name
    if target.exists() and any(target.iterdir()) and not args.force:
        print(f"Refusé : {target} existe et n'est pas vide. Utilise --force pour compléter un dossier existant.", file=sys.stderr)
        return 1

    files = plan(args.name, args.type, args.profile)
    action = "Créerait" if args.dry_run else "Créé"
    for rel, content in files.items():
        dest = target / rel
        if args.dry_run:
            print(f"{action} : {dest}")
            continue
        if content is None:
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        print(f"{action} : {dest}")
    if not args.dry_run:
        print()
        print("Étapes suivantes :")
        print(f"  1. Remplis chaque [À COMPLÉTER …] dans {target / 'SKILL.md'} et evals/.")
        print("  2. Supprime les dossiers vides inutiles (scripts/, references/, assets/).")
        print(f"  3. python3 {Path(__file__).parent / 'validate_skill.py'} {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
