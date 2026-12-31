#!/usr/bin/env python3
"""Create a new Agent Skill folder from a type template.

Creates <path>/<name>/ with SKILL.md, evals/evals.json,
evals/trigger_queries.json, sources.json (where each fact comes from),
CHANGELOG.md and the folders the type needs. Templates exist in French and
English. Every blank is marked [À COMPLÉTER …] or [TO COMPLETE …], and an
optional one says when to delete its line; validate_skill.py refuses the
skill until none is left. A vague or one-word name is accepted, with a
warning: some agents only show the name. With --force, a folder that already
exists receives the files it lacks, and nothing in it is replaced.

Exit codes: 0 created, 1 refused (invalid or reserved name, folder not empty),
2 usage.

Examples:
  python3 init_skill.py drafting-release-notes --type file-generator --path .claude/skills
  python3 init_skill.py reviewing-sql --type code-conventions --lang en --license MIT
  python3 init_skill.py deploying-staging --profile claude-code --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402
import validate_skill  # noqa: E402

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
CLAUDE_CODE_EXTRA = {
    "fr": ("# [À COMPLÉTER : décommente les champs utiles (liste : spec.md de forgeron, section 4), puis supprime les autres lignes « # ».]\n"
           "# disable-model-invocation: true   # seul l'utilisateur déclenche, avec /nom (actions à effet de bord)\n"
           "# allowed-tools: Read Grep          # outils pré-approuvés, le plus étroit possible\n"
           "# argument-hint: \"[fichier]\"\n"),
    "en": ("# [TO COMPLETE: uncomment the useful fields (list: forgeron's spec.md, section 4), then delete the other \"#\" lines.]\n"
           "# disable-model-invocation: true   # only the user triggers it, with /name (side effects)\n"
           "# allowed-tools: Read Grep          # pre-approved tools, as narrow as possible\n"
           "# argument-hint: \"[file]\"\n"),
}
CHANGELOG = {
    "fr": "# Changelog\n\nFormat : Keep a Changelog ; versions : SemVer.\n\n## [0.1.0] - {day}\n### Ajouts\n- Squelette créé avec forgeron (type {kind}).\n",
    "en": "# Changelog\n\nFormat: Keep a Changelog; versions: SemVer.\n\n## [0.1.0] - {day}\n### Added\n- Skeleton created with forgeron ({kind} type).\n",
}


def check_name(name: str) -> list:
    problems = []
    if not L.NAME_RE.match(name):
        problems.append("minuscules sans accent, chiffres et tirets simples uniquement, sans tiret au début ni à la fin")
    if len(name) > L.NAME_MAX:
        problems.append(f"{len(name)} caractères (maximum {L.NAME_MAX})")
    problems += [f"contient le mot réservé « {w} »" for w in L.RESERVED_WORDS if w in name]
    if name in L.CLAUDE_RESERVED_DIRS + L.CLAUDE_RESERVED_NAMES:
        problems.append("réservé par Claude Code, qui ne charge pas un skill de ce nom")
    if L.kept_by_windows(name):
        problems.append("réservé par Windows, qui refuse un dossier de ce nom")
    return problems


def suggest_name(name: str) -> str:
    text = L.strip_accents(name.lower())
    for w in L.RESERVED_WORDS:
        text = text.replace(w, " ")
    words = "".join(c if c.isascii() and c.isalnum() else " " for c in text).split()
    return "-".join(words)[: L.NAME_MAX].strip("-")


def empty_ledger(name: str) -> dict:
    """Source ledger filled by sources.py: which source backs which fact of the skill."""
    return {"schema": 1, "skill": name, "needs": [], "sources": [], "facts": []}


def plan(name: str, kind: str, profile: str, lang: str, license_id: str | None) -> dict:
    """{relative path: content, or None for a folder}"""
    folder = TEMPLATES / lang
    title = " ".join(w.capitalize() for w in name.split("-"))
    values = {"{{name}}": name, "{{title}}": title, "{{license}}": f"license: {license_id}\n" if license_id else "",
              "{{extra_frontmatter}}": CLAUDE_CODE_EXTRA[lang] if profile == "claude-code" else ""}

    def render(filename: str) -> str:
        text = (folder / filename).read_text(encoding="utf-8")
        for mark, value in values.items():
            text = text.replace(mark, value)
        return text
    files: dict = {"SKILL.md": render(f"{kind}.md"), "evals/evals.json": render("evals.json"), "evals/trigger_queries.json": render("trigger_queries.json"),
                   "sources.json": json.dumps(empty_ledger(name), ensure_ascii=False, indent=2) + "\n",
                   "CHANGELOG.md": CHANGELOG[lang].format(day=dt.date.today().isoformat(), kind=kind)}
    files.update({d + "/": None for d in TYPES[kind]})
    return files


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Crée l'arborescence d'un nouveau skill à partir d'un gabarit de type.",
        epilog="Codes : 0 créé · 1 refusé (nom invalide ou réservé, dossier non vide) · 2 usage.")
    ap.add_argument("name", help="nom du skill, en minuscules avec des tirets (devient aussi le nom du dossier)")
    ap.add_argument("--type", choices=sorted(TYPES), default="workflow", help="type de skill (défaut : workflow)")
    ap.add_argument("--path", default=".", help="dossier parent où créer le skill (défaut : dossier courant)")
    ap.add_argument("--lang", choices=("fr", "en"), default="fr", help="langue du gabarit (défaut : fr)")
    ap.add_argument("--license", help="licence choisie par l'utilisateur, par ex. MIT (défaut : aucune, à décider)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable",
                    help="claude-code ajoute en commentaire les champs propres à Claude Code")
    ap.add_argument("--dry-run", action="store_true", help="affiche ce qui serait créé sans rien écrire")
    ap.add_argument("--force", action="store_true", help="complète un dossier existant : ajoute les fichiers qui manquent, ne remplace rien")
    args = ap.parse_args()

    problems = check_name(args.name)
    if problems:
        print(f"Nom refusé « {args.name} » : " + " ; ".join(problems), file=sys.stderr)
        better = suggest_name(args.name)
        if better and not check_name(better):
            print(f"Suggestion : {better}", file=sys.stderr)
        return 1
    if not (TEMPLATES / args.lang).is_dir():
        L.die(f"gabarits introuvables : {TEMPLATES / args.lang}")
    target = L.user_path(args.path) / args.name
    if target.exists() and any(target.iterdir()) and not args.force:
        print(f"Refusé : {target} existe et n'est pas vide. Avec --force, les fichiers qui manquent sont ajoutés et rien n'est remplacé.", file=sys.stderr)
        return 1

    for rel, content in plan(args.name, args.type, args.profile, args.lang, args.license).items():
        dest = target / rel
        if dest.exists():
            print(f"Gardé : {dest}")
            continue
        if not args.dry_run:
            dest.mkdir(parents=True) if content is None else L.replace_text(dest, content)
        print(f"{'Créerait' if args.dry_run else 'Créé'} : {dest}")
    if validate_skill.vague_name(args.name):
        print(f"\nNom vague ou d'un seul mot : « {args.name} ». {validate_skill.NAME_ADVICE}")
    if not args.dry_run:
        here = Path(__file__).resolve().parent
        py = L.python_command()
        print("\nÉtapes suivantes :")
        print(f"  1. Trouver les sources : {py} \"{here / 'sources.py'}\" scan <dossier-du-projet>")
        print("  2. Remplir chaque champ à compléter dans SKILL.md et evals/, puis supprimer les dossiers restés vides.")
        print(f"  3. Vérifier : {py} \"{here / 'validate_skill.py'}\" \"{target}\"{'' if args.profile == 'portable' else ' --profile ' + args.profile}")
        if not args.license:
            print("  Aucune licence n'est indiquée : demande à l'auteur laquelle choisir avant de partager le skill.")
    return 0


if __name__ == "__main__":
    L.run(main)
