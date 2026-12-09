#!/usr/bin/env python3
"""Find skills that compete for the same requests.

Scans the skill folders of Claude Code, Codex, Gemini CLI and Cursor (project
folders from the current directory up to the repository root, user folders,
Claude Code plugins) plus any --roots. Reports duplicate names and pairs of
descriptions whose TF-IDF cosine similarity exceeds the threshold, with the
trigger words they share. A hint, not a proof: confirm with trigger_eval.py.

Exit codes: 0 no conflict, 1 conflicts found, 2 usage.

Examples:
  python3 find_conflicts.py
  python3 find_conflicts.py --skill path/to/my-skill
  python3 find_conflicts.py --roots ~/.claude/skills .agents/skills --threshold 0.3 --json
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

DEFAULT_THRESHOLD = 0.35  # cosine above which two descriptions usually compete (calibrated on public skill sets)


def collect(roots: list, extra: Path | None) -> list:
    entries, seen = [], set()
    paths = L.discover_skills(roots)
    if extra:
        paths.insert(0, extra / "SKILL.md")
    for p in paths:
        real = os.path.realpath(p)
        if real in seen:
            continue
        seen.add(real)
        name, desc = L.quick_meta(p)
        entries.append({"name": name, "description": desc, "path": str(p.parent)})
    return entries


def analyse(entries: list, threshold: float, focus: str | None) -> dict:
    by_name: dict = {}
    for e in entries:
        by_name.setdefault(e["name"], []).append(e["path"])
    duplicates = [{"name": n, "paths": ps} for n, ps in sorted(by_name.items()) if len(ps) > 1]
    docs = [e["description"] or e["name"] for e in entries]
    tfidf = L.TfIdf(docs) if entries else None
    pairs = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            a, b = entries[i], entries[j]
            if focus and focus not in (a["path"], b["path"]):
                continue
            if a["name"] == b["name"]:
                continue
            sim = L.TfIdf.cosine(tfidf.vectors[i], tfidf.vectors[j])
            if sim >= threshold:
                shared = set(tfidf.docs[i]) & set(tfidf.docs[j])
                top = sorted(shared, key=lambda t: -tfidf.idf.get(t, 0))[:8]
                pairs.append({"a": a["name"], "b": b["name"], "a_path": a["path"], "b_path": b["path"],
                              "similarity": round(sim, 3), "shared_terms": top})
    pairs.sort(key=lambda p: -p["similarity"])
    if focus:
        duplicates = [d for d in duplicates if focus in d["paths"]]
    return {"skills_scanned": len(entries), "duplicates": duplicates, "overlaps": pairs, "threshold": threshold}


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Repère les skills en concurrence (noms en double, descriptions qui se chevauchent).",
        epilog="Codes : 0 aucun conflit · 1 conflits · 2 usage. Indice seulement : confirme avec trigger_eval.py.",
    )
    ap.add_argument("--skill", help="ne compare que ce skill aux autres")
    ap.add_argument("--roots", nargs="*", help="dossiers de skills à analyser (remplace la détection automatique)")
    ap.add_argument("--add-roots", nargs="*", default=[], help="dossiers ajoutés à la détection automatique")
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help=f"similarité minimale signalée (défaut {DEFAULT_THRESHOLD})")
    ap.add_argument("--list", action="store_true", help="liste aussi tous les skills trouvés")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    if not 0 < args.threshold < 1:
        L.die("--threshold doit être entre 0 et 1")
    roots = [Path(r).expanduser() for r in args.roots] if args.roots else L.default_skill_roots()
    roots += [Path(r).expanduser() for r in args.add_roots]
    focus_path = None
    if args.skill:
        sp = Path(args.skill).expanduser().resolve()
        if not (sp / "SKILL.md").exists():
            L.die(f"SKILL.md introuvable dans {args.skill}")
        focus_path = sp
    entries = collect(roots, focus_path)
    focus = None
    if focus_path:
        # the focused skill may also be installed in a root: keep the given path as the reference
        focus = str(focus_path / "SKILL.md").rsplit("/SKILL.md", 1)[0]
        for e in entries:
            if os.path.realpath(e["path"]) == os.path.realpath(focus):
                e["path"] = focus
    res = analyse(entries, args.threshold, focus)
    res["roots"] = [str(r) for r in roots]
    if args.json:
        if args.list:
            res["skills"] = entries
        L.print_json(res)
    else:
        print(f"{res['skills_scanned']} skill(s) analysé(s) dans {len(roots)} dossier(s).")
        if args.list:
            for e in entries:
                print(f"  - {e['name']:<32} {e['path']}")
        if res["duplicates"]:
            print("\nNoms en double (l'agent n'en chargera qu'un, selon sa priorité) :")
            for d in res["duplicates"]:
                print(f"  • {d['name']}")
                for p in d["paths"]:
                    print(f"      {p}")
        if res["overlaps"]:
            print(f"\nDescriptions qui se chevauchent (similarité ≥ {args.threshold}) :")
            for p in res["overlaps"]:
                print(f"  • {p['a']} ↔ {p['b']} : {p['similarity']:.2f} — termes communs : {', '.join(p['shared_terms'])}")
            print("\n→ Précise chaque description et marque la frontière (« Not for … »), puis vérifie avec trigger_eval.py.")
        if not res["duplicates"] and not res["overlaps"]:
            print("Aucun conflit détecté.")
    return 1 if (res["duplicates"] or res["overlaps"]) else 0


if __name__ == "__main__":
    sys.exit(main())
