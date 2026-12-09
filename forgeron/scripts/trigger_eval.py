#!/usr/bin/env python3
"""Measure whether a skill's description triggers on the right requests.

Input: a JSON list of {"query": str, "should_trigger": bool}.

Modes:
  static  Offline approximation: ranks the description among competing skill
          descriptions (installed skills + --competitors) by TF-IDF similarity
          to each query. Fast and free, but lexical only: use it to compare
          variants, never as proof.
  live    Real test with Claude Code: copies the skill into a throwaway
          project, runs `claude -p <query>` --runs times per query and detects
          a Skill tool call (or a read of its SKILL.md). Needs the claude CLI.
  report  Computes metrics from results you recorded by hand (Codex, Gemini
          CLI, Cursor): each item adds "triggered": bool or [bool, ...].

A positive query passes if its trigger rate >= 0.5; a negative one if < 0.5.
--split holds out part of the queries (validation) to choose a variant
without overfitting. --variants takes a JSON list of alternative descriptions.

Exit codes: 0 all queries pass, 1 some fail, 2 usage / claude CLI missing.

Examples:
  python3 trigger_eval.py my-skill evals/trigger_queries.json --mode static
  python3 trigger_eval.py my-skill evals/trigger_queries.json --mode static --variants variants.json --split 0.6
  python3 trigger_eval.py my-skill evals/trigger_queries.json --mode live --runs 3 --model claude-sonnet-5-5
  python3 trigger_eval.py my-skill manual_results.json --mode report
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

STATIC_MIN_SIM = 0.08  # below this cosine the description shares too little with the query (calibrated on 79 public skills)


# ----------------------------------------------------------------------------- data

def load_queries(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        L.die(f"fichier de requêtes illisible ({path}) : {exc}")
    if isinstance(data, dict):
        data = data.get("queries") or data.get("evals") or []
    out = []
    for i, q in enumerate(data):
        if not isinstance(q, dict) or not isinstance(q.get("query"), str) or not isinstance(q.get("should_trigger"), bool):
            L.die(f"élément {i} invalide : attendu {{\"query\": str, \"should_trigger\": bool}}")
        if "À COMPLÉTER" in q["query"]:
            continue
        out.append(q)
    if not out:
        L.die("aucune requête exploitable (les gabarits [À COMPLÉTER] sont ignorés)")
    return out


def split_queries(queries: list, ratio: float, seed: int) -> tuple:
    """Stratified split: keeps the positive/negative balance in both sets."""
    if ratio >= 1:
        return list(range(len(queries))), []
    rng = random.Random(seed)
    train, test = [], []
    for flag in (True, False):
        idx = [i for i, q in enumerate(queries) if q["should_trigger"] is flag]
        rng.shuffle(idx)
        k = max(1, round(len(idx) * ratio)) if idx else 0
        train += idx[:k]
        test += idx[k:]
    return sorted(train), sorted(test)


def metrics(results: list, indices: list | None = None) -> dict:
    rs = [results[i] for i in indices] if indices is not None else results
    tp = sum(1 for r in rs if r["should_trigger"] and r["rate"] >= 0.5)
    fn = sum(1 for r in rs if r["should_trigger"] and r["rate"] < 0.5)
    tn = sum(1 for r in rs if not r["should_trigger"] and r["rate"] < 0.5)
    fp = sum(1 for r in rs if not r["should_trigger"] and r["rate"] >= 0.5)
    n = len(rs) or 1
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return {"n": len(rs), "tp": tp, "fn": fn, "tn": tn, "fp": fp, "accuracy": round((tp + tn) / n, 3),
            "precision": round(prec, 3), "recall": round(rec, 3)}


# ----------------------------------------------------------------------------- static

def static_eval(name: str, description: str, queries: list, competitors: list, top_k: int, min_sim: float) -> list:
    docs = [description] + [c["description"] for c in competitors]
    tfidf = L.TfIdf(docs)
    results = []
    for q in queries:
        qv = tfidf.vector(q["query"])
        sims = [L.TfIdf.cosine(qv, v) for v in tfidf.vectors]
        own = sims[0]
        rank = 1 + sum(1 for s in sims[1:] if s > own)
        best_i = max(range(1, len(sims)), key=lambda i: sims[i]) if len(sims) > 1 else None
        hit = own >= min_sim and rank <= top_k
        results.append({
            "query": q["query"], "should_trigger": q["should_trigger"], "rate": 1.0 if hit else 0.0,
            "similarity": round(own, 3), "rank": rank,
            "best_competitor": competitors[best_i - 1]["name"] if best_i else None,
            "best_competitor_similarity": round(sims[best_i], 3) if best_i else None,
        })
    return results


def load_competitors(roots: list, exclude_name: str, exclude_path: Path) -> list:
    comps, seen = [], set()
    for p in L.discover_skills(roots):
        if os.path.realpath(p.parent) == os.path.realpath(exclude_path):
            continue
        name, desc = L.quick_meta(p)
        if name == exclude_name or not desc or (name, desc) in seen:
            continue
        seen.add((name, desc))
        comps.append({"name": name, "description": desc})
    return comps


# ----------------------------------------------------------------------------- live

def with_description(skill_md_text: str, new_desc: str) -> str:
    """Return SKILL.md text with its description replaced (as a JSON-escaped YAML string)."""
    fm, body, _ = L.split_frontmatter(skill_md_text)
    if fm is None:
        L.die("frontmatter introuvable : impossible de remplacer la description")
    lines = fm.split("\n")
    out, skipping = [], False
    for ln in lines:
        if skipping:
            if ln.startswith((" ", "\t")) or not ln.strip():
                continue
            skipping = False
        if ln.startswith("description:"):
            out.append("description: " + json.dumps(new_desc, ensure_ascii=False))
            skipping = True
            continue
        out.append(ln)
    return "---\n" + "\n".join(out) + "\n---\n" + body


def run_claude_once(query: str, name: str, project: Path, model: str | None, timeout: int) -> bool:
    cmd = ["claude", "-p", query, "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
    if model:
        cmd += ["--model", model]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}  # allow running from inside a Claude Code session
    proc = subprocess.Popen(cmd, cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    deadline = time.time() + timeout
    triggered = False
    try:
        for line in proc.stdout:  # type: ignore[union-attr]
            if time.time() > deadline:
                break
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "assistant":
                for item in ev.get("message", {}).get("content", []):
                    if item.get("type") != "tool_use":
                        continue
                    tool, inp = item.get("name", ""), item.get("input", {}) or {}
                    if tool == "Skill" and name in str(inp.get("skill", "")) or tool == "Read" and f"/{name}/SKILL.md" in str(inp.get("file_path", "")):
                        triggered = True
                    return triggered  # first tool call decides, like Anthropic's run_eval
            if ev.get("type") == "result":
                break
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    return triggered


def live_eval(skill_root: Path, name: str, description: str | None, queries: list, runs: int, workers: int,
              model: str | None, timeout: int, dry_run: bool) -> list:
    if shutil.which("claude") is None and not dry_run:
        L.die("CLI « claude » introuvable dans le PATH. Utilise --mode static, ou le protocole manuel puis --mode report.")
    with tempfile.TemporaryDirectory(prefix="trigger-eval-") as tmp:
        project = Path(tmp)
        dest = project / ".claude" / "skills" / name
        if dry_run:
            print(f"[dry-run] copierait {skill_root} → {dest}")
            for q in queries:
                print(f"[dry-run] {runs} × claude -p {json.dumps(q['query'], ensure_ascii=False)} --output-format stream-json --verbose --include-partial-messages"
                      + (f" --model {model}" if model else ""))
            return [{"query": q["query"], "should_trigger": q["should_trigger"], "rate": 0.0, "runs": []} for q in queries]
        shutil.copytree(skill_root, dest, ignore=shutil.ignore_patterns("evals", "*-workspace", ".git", "__pycache__"))
        if description is not None:
            md = dest / "SKILL.md"
            md.write_text(with_description(md.read_text(encoding="utf-8"), description), encoding="utf-8")
        jobs = [(i, q["query"]) for i, q in enumerate(queries) for _ in range(runs)]
        outcomes: dict = {i: [] for i in range(len(queries))}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(run_claude_once, qtext, name, project, model, timeout): i for i, qtext in jobs}
            for fut, i in futs.items():
                try:
                    outcomes[i].append(bool(fut.result()))
                except Exception as exc:  # a failed run counts as "not triggered" and is reported
                    print(f"avertissement : exécution échouée pour la requête {i} : {exc}", file=sys.stderr)
                    outcomes[i].append(False)
    return [{"query": q["query"], "should_trigger": q["should_trigger"], "runs": outcomes[i],
             "rate": round(sum(outcomes[i]) / len(outcomes[i]), 3) if outcomes[i] else 0.0}
            for i, q in enumerate(queries)]


# ----------------------------------------------------------------------------- report

def report_eval(queries_raw: list) -> list:
    res = []
    for q in queries_raw:
        t = q.get("triggered")
        runs = t if isinstance(t, list) else ([t] if isinstance(t, bool) else [])
        if not runs:
            L.die(f"résultat manquant (« triggered ») pour : {q['query'][:60]}")
        res.append({"query": q["query"], "should_trigger": q["should_trigger"], "runs": runs,
                    "rate": round(sum(bool(r) for r in runs) / len(runs), 3)})
    return res


# ----------------------------------------------------------------------------- main

def print_results(label: str, results: list, train: list, test: list, verbose: bool) -> None:
    m_all = metrics(results)
    print(f"\n== {label}")
    if verbose:
        for i, r in enumerate(results):
            ok = (r["rate"] >= 0.5) == r["should_trigger"]
            tag = "OK  " if ok else ("FN  " if r["should_trigger"] else "FP  ")
            extra = ""
            if "similarity" in r:
                extra = f" sim={r['similarity']:.2f} rang={r['rank']}"
                if not ok and r.get("best_competitor"):
                    extra += f" (devant : {r['best_competitor']} {r['best_competitor_similarity']:.2f})"
            elif r.get("runs"):
                extra = f" taux={r['rate']:.2f} ({sum(r['runs'])}/{len(r['runs'])})"
            split = " [val]" if i in test else ""
            print(f"  {tag}{'+' if r['should_trigger'] else '-'} {r['query'][:90]}{extra}{split}")
    print(f"  Global : exactitude {m_all['accuracy']:.0%} · précision {m_all['precision']:.0%} · rappel {m_all['recall']:.0%} "
          f"(VP {m_all['tp']}, FN {m_all['fn']}, VN {m_all['tn']}, FP {m_all['fp']})")
    if test:
        mt, mv = metrics(results, train), metrics(results, test)
        print(f"  Entraînement {mt['accuracy']:.0%} ({mt['n']}) · Validation {mv['accuracy']:.0%} ({mv['n']})")


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Teste le déclenchement d'un skill sur des requêtes positives et négatives.",
        epilog="Codes : 0 tout passe · 1 échecs · 2 usage ou CLI claude absente. Le mode static n'est qu'une approximation lexicale.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("skill", help="dossier du skill")
    ap.add_argument("queries", help="JSON : liste de {query, should_trigger} (+ triggered en mode report)")
    ap.add_argument("--mode", choices=("static", "live", "report"), default="static")
    ap.add_argument("--variants", help="JSON : liste de descriptions alternatives à comparer")
    ap.add_argument("--split", type=float, default=1.0, help="part d'entraînement, ex. 0.6 (défaut 1 = pas de validation)")
    ap.add_argument("--seed", type=int, default=42, help="graine du découpage (défaut 42)")
    ap.add_argument("--competitors", nargs="*", default=None,
                    help="static : dossiers de skills concurrents (défaut : skills installés détectés)")
    ap.add_argument("--top-k", type=int, default=1, help="static : rang maximal pour compter un déclenchement (défaut 1)")
    ap.add_argument("--min-sim", type=float, default=STATIC_MIN_SIM, help=f"static : similarité minimale (défaut {STATIC_MIN_SIM})")
    ap.add_argument("--runs", type=int, default=3, help="live : essais par requête (défaut 3)")
    ap.add_argument("--workers", type=int, default=4, help="live : exécutions parallèles (défaut 4)")
    ap.add_argument("--timeout", type=int, default=90, help="live : secondes par exécution (défaut 90)")
    ap.add_argument("--model", help="live : modèle à utiliser (ex. claude-sonnet-5-5)")
    ap.add_argument("--dry-run", action="store_true", help="live : affiche les commandes sans les lancer")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--quiet", action="store_true", help="n'affiche que les métriques")
    args = ap.parse_args()

    root = Path(args.skill).expanduser().resolve()
    sk = L.load_skill(root)
    if not sk.skill_md.exists():
        L.die(f"SKILL.md introuvable dans {args.skill}")
    if not 0 < args.split <= 1:
        L.die("--split doit être dans ]0, 1]")
    qpath = Path(args.queries).expanduser()
    raw = json.loads(qpath.read_text(encoding="utf-8")) if args.mode == "report" and qpath.exists() else None
    queries = load_queries(qpath)
    train, test = split_queries(queries, args.split, args.seed)

    candidates = [("description actuelle", sk.description)]
    if args.variants:
        try:
            vs = json.loads(Path(args.variants).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            L.die(f"variantes illisibles : {exc}")
        if not isinstance(vs, list) or not all(isinstance(v, str) for v in vs):
            L.die("--variants attend une liste JSON de chaînes")
        for i, v in enumerate(vs, 1):
            if len(v) > L.DESCRIPTION_MAX:
                print(f"avertissement : variante {i} dépasse {L.DESCRIPTION_MAX} caractères ({len(v)})", file=sys.stderr)
            candidates.append((f"variante {i}", v))

    competitors = []
    if args.mode == "static":
        roots = [Path(r).expanduser() for r in args.competitors] if args.competitors is not None else L.default_skill_roots()
        competitors = load_competitors(roots, sk.name, root)

    outputs = []
    for label, desc in candidates:
        if args.mode == "static":
            res = static_eval(sk.name, desc, queries, competitors, args.top_k, args.min_sim)
        elif args.mode == "live":
            res = live_eval(root, sk.name, None if label == "description actuelle" else desc, queries,
                            args.runs, args.workers, args.model, args.timeout, args.dry_run)
        else:
            if label != "description actuelle":
                break
            res = report_eval([q for q in raw if "À COMPLÉTER" not in q.get("query", "")])
        outputs.append({"label": label, "description": desc, "results": res, "metrics": metrics(res),
                        "train": metrics(res, train) if test else None, "validation": metrics(res, test) if test else None})
        if args.dry_run:
            break

    best = max(outputs, key=lambda o: ((o["validation"] or o["metrics"])["accuracy"], o["metrics"]["accuracy"]))
    if args.json:
        L.print_json({"skill": sk.name, "mode": args.mode, "competitors": len(competitors), "split": args.split,
                      "best": best["label"], "candidates": outputs})
    else:
        if args.mode == "static":
            print(f"Mode static (approximation lexicale) : {len(competitors)} skill(s) concurrent(s), top-k {args.top_k}, "
                  f"similarité min {args.min_sim}.")
        for o in outputs:
            print_results(o["label"], o["results"], train, test, not args.quiet)
        if len(outputs) > 1:
            print(f"\nMeilleure sur {'la validation' if test else 'l’ensemble'} : {best['label']}")
    if args.dry_run:
        return 0
    m = outputs[0]["metrics"]
    return 0 if m["fn"] == 0 and m["fp"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
