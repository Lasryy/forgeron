#!/usr/bin/env python3
"""Find the rules, commands and prompts a project already has, and turn some of them into skills.

Reads AGENTS.md, CLAUDE.md, GEMINI.md, Cursor rules, Claude Code commands and
rules, Copilot instructions and prompts, Gemini and OpenCode commands, Codex
prompts, Windsurf and Cline rules.

  scan   what each file costs, and whether it should stay or become a skill
  draft  a skill made from one file, or from one section of it

A short rule that is always true belongs in the permanent instructions, and so
does what describes the project (architecture, structure, stack). A procedure,
a command or rules for some files are better as a skill, loaded only when
needed. The original files are never changed.

Exit codes: 0 done, 1 draft refused (folder already there, bad name, file that cannot be read), 2 usage.

Examples:
  python3 import_rules.py scan path/to/project
  python3 import_rules.py draft .cursor/rules/release-notes.mdc --out .agents/skills
  python3 import_rules.py draft AGENTS.md --section "Publier une version" --name publish-version
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402
import init_skill  # noqa: E402
import sources  # noqa: E402

PERMANENT, FILES, ASKED, COMMAND = "permanent", "fichiers", "sujet", "commande"

# (pattern on the relative path, tool, default loading)
KINDS = (
    (r"(?:^|/)(?:AGENTS|AGENTS\.override|CLAUDE|CLAUDE\.local|GEMINI)\.md$", "instructions du projet", PERMANENT),
    (r"(?:^|/)\.cursor/rules/.+\.mdc?$", "règle Cursor", ASKED),
    (r"(?:^|/)\.(?:cursorrules|windsurfrules)$", "ancienne règle Cursor ou Windsurf", PERMANENT),
    (r"(?:^|/)\.(?:claude|opencode)/commands?/.+\.md$", "commande", COMMAND),
    (r"(?:^|/)\.claude/rules/.+\.md$", "règle Claude Code", PERMANENT),
    (r"(?:^|/)\.github/copilot-instructions\.md$", "instructions Copilot", PERMANENT),
    (r"(?:^|/)\.github/instructions/.+\.instructions\.md$", "instructions Copilot", FILES),
    (r"(?:^|/)\.github/prompts/.+\.prompt\.md$", "prompt Copilot", COMMAND),
    (r"(?:^|/)\.gemini/commands/.+\.toml$", "commande Gemini", COMMAND),
    (r"(?:^|/)\.codex/prompts/.+\.md$", "prompt Codex", COMMAND),
    (r"(?:^|/)\.windsurf/(?:rules|workflows)/.+\.md$", "règle Windsurf", ASKED),
    (r"(?:^|/)\.clinerules(?:/.+\.md)?$", "règle Cline", PERMANENT),
)
_PROCEDURE = re.compile(r"\b(?:how to|comment|publi(?!c(?:s|ly)?\b|ques?\b)\w+|releas\w+|deploy\w*|déploy\w+|migrat\w+|procédure|procedure|étapes|steps|checklist|workflow|runbook|onboarding|debug\w*)\b", re.I)
_SIDE_EFFECT = re.compile(r"\b(?:deploy\w*|déploi\w*|déploy\w*|publish\w*|publi(?:e|er|ez|cation)\b|release|push|merge|delete|remove|supprim\w*|send|envo\w+|migrat\w*|drop|production|prod)\b", re.I)
_ORDERED = re.compile(r"^[ \t]*\d+[.)]\s", re.M)
_DESCRIPTIVE = re.compile(
    r"\b(?:overview|introduction|architecture(?! decision)|stack|technolog\w+|présentation|aperçu|vue d.ensemble|arborescence)\b|^\W*(?:about|à propos)\b|"
    r"(?:^\W*|\b(?:project|(?:mono)?repo\w*|code\w*|director\w+|folder|file|app\w*|source)\s+)(?:structure|layout|map|organi[sz]ation)\b(?! d.une?\b| of an?\b)", re.I)
_TOML = re.compile(r'^(\w+)[ \t]*=[ \t]*(?:"""(.*?)"""|\'\'\'(.*?)\'\'\'|"((?:[^"\\\n]|\\.)*)"|\'([^\'\n]*)\')', re.M | re.S)


def front_and_body(path: Path) -> tuple:
    """(settings, body). Rule files are often loose YAML ("globs: *.ts"): one "key: value" per line is enough.
    Raises ValueError when the file cannot be read: taken for an empty one, it would lose its rules without a word."""
    text = L.read_text(path)
    if text is None:
        raise ValueError(f"{path} n'est pas lisible en UTF-8 : convertis-le d'abord, ou ferme le programme qui l'utilise.")
    text = text.lstrip("\ufeff")
    settings: dict = {}
    key = ""
    if path.suffix == ".toml":
        for m in _TOML.finditer(text):
            settings.setdefault(m.group(1), m.group(m.lastindex))   # a table further down has its own keys
        return settings, settings.get("prompt", "").strip()
    front, body, _ = L.split_frontmatter(text)
    for line in (front or "").splitlines():
        m = re.match(r"([A-Za-z][\w-]*)\s*:(.*)", line)
        if m:
            key, value = m.group(1), m.group(2).strip()
            settings[key] = value.strip("\"'") if value not in ("|", ">", "|-", ">-") else ""
        elif key and line.strip():
            settings[key] = (settings[key] + (", " if line.strip().startswith("- ") else " ") + line.strip().lstrip("- ").strip("\"'")).strip(", ")
    return settings, body.strip()


def patterns(settings: dict) -> list:
    raw = settings.get("globs") or settings.get("applyTo") or settings.get("paths") or settings.get("glob") or ""
    return [g for g in (p.strip().strip("[]\"'") for p in re.findall(r"(?:\{[^{}]*\}|[^,])+", raw)) if g and g not in ("**", "**/*", "*")]


def loading(kind: str, settings: dict) -> str:
    if kind == COMMAND:
        return COMMAND
    if settings.get("alwaysApply", "").lower() == "true" or settings.get("trigger") == "always_on":
        return PERMANENT
    if patterns(settings):
        return FILES
    return ASKED if kind == FILES and settings.get("description") else PERMANENT if kind == FILES else kind


def procedures(body: str, first_line: int = 1) -> tuple:
    """(sections that only serve one task, sections that look like it but describe the project).

    A task has ordered steps, or is a "how to" with enough content. A numbered list under
    "Architecture" is no task, unless its title also says what to do.
    """
    tasks, descriptions, within = [], [], 0   # within: level of the description that holds the section
    for s in L.sections(body):
        if s.level <= within or not within:
            within = s.level if s.level >= 2 and _DESCRIPTIVE.search(s.title) else 0
        tokens, steps, named = L.estimate_tokens(s.text), len(_ORDERED.findall(s.text)) >= 3, bool(_PROCEDURE.search(s.title))
        if s.level >= 2 and (steps or named and tokens >= 120):
            (descriptions if within and not (steps and named) else tasks).append({"title": s.title, "line": s.start + first_line - 1, "tokens": tokens})
    return tasks, descriptions


def scan(root: Path) -> dict:
    files, unread = [], []
    for rel, path in sources.walk(root):
        kind = next(((label, mode) for rx, label, mode in KINDS if re.search(rx, rel)), None)
        if kind is None:
            continue
        try:
            settings, body = front_and_body(path)
        except ValueError:
            unread.append(rel)
            continue
        mode = loading(kind[1], settings)
        row = {"path": rel, "kind": kind[0], "loading": mode, "tokens": L.estimate_tokens(body), "advice": "skill", "sections": [], "descriptive": []}
        if mode == PERMANENT:
            row["advice"] = "garder"
            row["sections"], row["descriptive"] = procedures(body)
            row["why"] = "lu à chaque message : à garder court" if not row["sections"] else "à garder, sauf les procédures, lues à chaque message alors qu'elles servent à une seule tâche"
        elif mode == FILES:
            row["why"] = f"ne concerne que {', '.join(patterns(settings))} : cite ces fichiers dans la description (et dans paths pour Claude Code)"
        elif mode == COMMAND:
            row["why"] = "un skill fait la même chose dans tous les agents"
            if _SIDE_EFFECT.search(f"{path.stem} {settings.get('description', '')}"):
                row["why"] += " ; action à effet de bord : disable-model-invocation: true dans Claude Code, pour ne l'appeler qu'à la main"
        else:
            row["why"] = "chargé selon le sujet : c'est le rôle d'un skill"
        files.append(row)
    return {"root": str(root), "files": files, "unread": unread, "permanent_tokens": sum(f["tokens"] for f in files if f["loading"] == PERMANENT)}


# --------------------------------------------------------------------------
# draft
# --------------------------------------------------------------------------

_SPECIFIC = (
    (r"\$ARGUMENTS\b|\$\d\b|\{\{\s*args\s*\}\}|\$\{input:[^{}\n]+\}", "variable remplacée seulement par l'agent d'origine : écris « la version demandée par l'utilisateur »"),
    (r"!`[^`\n]+`|!\{(?:[^{}\n]|\{\{[^{}\n]*\}\})+\}", "commande lancée au chargement : demande plutôt à l'agent de l'exécuter"),
    (r"(?<![\w@`/])@[\w./-]+\.\w+", "fichier inclus par @ : fais un lien relatif, ou place le contenu dans references/"),
)
_TODO = {"fr": ("[À COMPLÉTER : ce que fait le skill, en une phrase.]", "[À COMPLÉTER : À utiliser quand l'utilisateur… (ses mots exacts, et ce que le skill ne couvre pas).]",
                "À utiliser quand l'utilisateur crée ou modifie des fichiers {}."),
         "en": ("[TO COMPLETE: what the skill does, in one sentence.]", "[TO COMPLETE: Use when the user… (their exact words, and what the skill does not cover).]",
                "Use when the user creates or edits {} files.")}


def pick_section(body: str, title: str) -> tuple:
    """(title, text) of a section with its sub-sections. Raises LookupError."""
    all_ = L.sections(body)
    wanted = " ".join(title.lower().split())
    for i, s in enumerate(all_):
        if s.level and " ".join(s.title.lower().split()) == wanted:
            text = [s.text]
            for sub in all_[i + 1:]:
                if sub.level <= s.level:
                    break
                text.append(f"{'#' * max(2, sub.level - s.level + 1)} {sub.title}\n\n{sub.text}")
            return s.title, "\n\n".join(t for t in text if t.strip())
    raise LookupError(", ".join(s.title for s in all_ if s.level))


def draft(path: Path, section: str, name: str, out: Path, lang: str) -> dict:
    settings, body = front_and_body(path)
    title = ""
    if section:
        title, body = pick_section(body, section)
    stem = re.sub(r"\.(?:instructions|prompt)$", "", path.stem)
    name = name or init_skill.suggest_name(title or stem)
    problems = init_skill.check_name(name)
    root = out / name
    if problems:
        raise ValueError(f"nom refusé « {name} » : {' ; '.join(problems)}. Choisis-en un avec --name.")
    if root.exists():
        raise ValueError(f"{root} existe déjà")
    description = " ".join(settings.get("description", "").split())   # on one line: a second one would add a field
    text = f"{description}\n{title}\n{body}"
    lang = lang or T.language(text) or T.request_language(text)
    what, when, on_files = _TODO[lang]
    globs = patterns(settings)
    parts = [description.rstrip(".") + "." if description else what]
    if globs:
        parts.append(on_files.format(", ".join(globs)))
    elif not L.has_when_clause(description):
        parts.append(when)
    first = L.sections(body)[:1]
    heading = "" if first and first[0].level == 1 else f"# {title or ' '.join(w.capitalize() for w in name.split('-'))}\n\n"
    files = {k: v for k, v in init_skill.plan(name, "knowledge", "portable", lang, None).items() if v is not None}
    files["SKILL.md"] = f"---\nname: {name}\ndescription: >-\n  {' '.join(parts)}\n---\n\n{heading}{body.strip()}\n"
    ledger = init_skill.empty_ledger(name)
    sources.merge_into(ledger, {"sources": [{"title": f"{path.name}{', ' + title if title else ''}", "kind": "project", "locator": str(path.resolve()), "usage": "facts", "used_in": ["SKILL.md"]}]}, root)
    with L.whole_folder(root) as new:
        for rel, content in files.items():
            L.write_text(new / rel, content)
        sources.save_ledger(new, ledger)

    adapt = [f"{', '.join(sorted({m.group(0) for m in re.finditer(rx, body)})[:4])} : {advice}" for rx, advice in _SPECIFIC if re.search(rx, body)]
    if settings.get("allowed-tools") or settings.get("tools"):
        adapt.append(f"allowed-tools retiré ({settings.get('allowed-tools') or settings.get('tools')}) : remets-le seulement si l'utilisateur veut pré-approuver ces outils")
    if _SIDE_EFFECT.search(f"{name} {description}"):
        adapt.append("action à effet de bord : ajoute disable-model-invocation: true pour Claude Code, ou demande une confirmation dans le texte")
    where = L.plain(path.name) + (f", section « {title} »" if title else "")
    return {"name": name, "path": str(root), "adapt": adapt, "next": [
        "complète la description et les tests (evals/), puis validate_skill.py",
        "sépare ce qui est vrai pour tout le projet (à laisser dans les instructions permanentes) de ce qui sert à cette tâche",
        f"quand le skill est testé, retire l'original : {where}" + (", et laisse une ligne qui renvoie au skill" if section else "")]}


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Repère les règles, commandes et prompts d'un projet, et en fait des skills quand c'est utile.",
                                 epilog="Codes : 0 fait · 1 refusé · 2 usage. Choix de la forme : references/relevance.md.")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scan", help="liste ce qui existe, son coût et ce qu'il vaut mieux en faire")
    p.add_argument("project", nargs="?", default=".", help="dossier du projet (défaut : le dossier courant)")
    p.add_argument("--json", action="store_true", help="sortie JSON")
    p = sub.add_parser("draft", help="prépare un skill à partir d'un fichier ou d'une de ses sections")
    p.add_argument("file", help="fichier de règle, de commande ou de prompt")
    p.add_argument("--section", default="", help="titre de la section à reprendre")
    p.add_argument("--name", default="", help="nom du skill (défaut : d'après le fichier ou la section)")
    p.add_argument("--out", default=".", help="dossier parent du nouveau skill (défaut : dossier courant)")
    p.add_argument("--lang", choices=("fr", "en"), default="", help="langue des parties à compléter (défaut : celle du fichier)")
    p.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()

    if args.command == "scan":
        root = L.user_path(args.project).resolve()
        if not root.is_dir():
            L.die(f"dossier introuvable : {args.project}")
        res = scan(root)
        if args.json:
            L.print_json(res)
            return 0
        unread = L.plain(f"Pas lu, donc pas compté : {', '.join(res['unread'])}. À convertir en UTF-8, ou à fermer dans le programme qui l'utilise.") if res["unread"] else ""
        if not res["files"]:
            print(unread or "Aucune règle, commande ni consigne d'agent dans ce projet.")
            return 0
        print(f"{len(res['files'])} fichier(s). Instructions permanentes : environ {res['permanent_tokens']} tokens à chaque message." + (f"\n{unread}" if unread else ""))
        for advice, title in (("skill", "À transformer en skill"), ("garder", "À garder")):
            rows = [f for f in res["files"] if f["advice"] == advice]
            if rows:
                print(f"\n{title} :")
            for f in rows:
                print(L.plain(f"  {f['path']} ({f['kind']}, {f['tokens']} tokens)"))
                print(f"      {f['why']}")
                for s in f["sections"]:
                    print(f"      → ligne {s['line']}, « {s['title']} » ({s['tokens']} tokens) : bonne candidate pour un skill")
                if f["descriptive"]:
                    titles = ", ".join(f"« {s['title']} »" for s in f["descriptive"])
                    print(f"      Pas proposé (description du projet) : {titles}. Toutes les tâches en ont besoin, alors qu'un skill n'est lu que pour certaines.")
        print("\nSuite : import_rules.py draft <fichier> [--section TITRE] --out <dossier de skills>")
        return 0

    path, out = L.user_path(args.file), L.user_path(args.out)
    if not path.is_file():
        L.die(f"fichier introuvable : {args.file}")
    file = next((p for p in (out, *out.parents) if p.is_file()), None)
    if file:
        L.die(f"{file} est un fichier : donne un dossier à --out")
    try:
        res = draft(path, args.section, args.name, out, args.lang)
    except LookupError as exc:
        L.die(f"section « {args.section} » introuvable (titres : {exc.args[0] or 'aucun'})")
    except ValueError as exc:
        print(f"Refusé : {exc}", file=sys.stderr)
        return 1
    if args.json:
        L.print_json(res)
        return 0
    print(f"Brouillon créé : {res['path']}")
    if res["adapt"]:
        print("\nÀ adapter, propre à l'agent d'origine :\n" + "\n".join(f"  · {a}" for a in res["adapt"]))
    print("\nSuite :\n" + "\n".join(f"  {i}. {s}" for i, s in enumerate(res["next"], 1)))
    return 0


if __name__ == "__main__":
    L.run(main)
