#!/usr/bin/env python3
"""Aggregate eval gradings into a with/without-skill benchmark.

Reads <iteration>/<eval-id>/<config>/grading.json (and optional timing.json),
or <iteration>/<eval-id>/<config>/run-*/grading.json for repeated runs.
Configs are discovered (with_skill, without_skill, old_skill, new_skill...).
Writes benchmark.json and benchmark.md in the iteration folder: pass rate,
tokens and time (mean ± stdev) per config, delta against the baseline, and
assertion diagnostics (non-discriminating, always failing, skill-specific).

grading.json: {"assertion_results": [{"text", "passed", "evidence"}], ...}
timing.json:  {"total_tokens": int, "duration_ms": int}

Exit codes: 0 written, 2 usage, 3 no grading found.

Examples:
  python3 benchmark.py my-skill-workspace/iteration-1
  python3 benchmark.py my-skill-workspace/iteration-2 --baseline old_skill --json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

BASELINE_PREFERENCE = ("without_skill", "old_skill", "baseline")


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _assertions(grading: dict) -> list:
    items = grading.get("assertion_results") or grading.get("expectations") or []
    out = []
    for a in items:
        if isinstance(a, dict) and "text" in a:
            out.append((str(a["text"]), bool(a.get("passed"))))
    return out


def collect(iteration: Path) -> dict:
    """Return {config: [run dict]} where run = {eval, pass_rate, tokens, duration_ms, assertions}."""
    data: dict = {}
    for eval_dir in sorted(p for p in iteration.iterdir() if p.is_dir()):
        for cfg_dir in sorted(p for p in eval_dir.iterdir() if p.is_dir()):
            run_dirs = sorted(p for p in cfg_dir.iterdir() if p.is_dir() and p.name.startswith("run-")) or [cfg_dir]
            for rd in run_dirs:
                g = _read(rd / "grading.json")
                if not isinstance(g, dict):
                    continue
                asserts = _assertions(g)
                summary = g.get("summary") or {}
                if asserts:
                    rate = sum(p for _, p in asserts) / len(asserts)
                elif isinstance(summary.get("pass_rate"), (int, float)):
                    rate = float(summary["pass_rate"])
                else:
                    continue
                t = _read(rd / "timing.json") or {}
                data.setdefault(cfg_dir.name, []).append({
                    "eval": eval_dir.name, "pass_rate": rate,
                    "tokens": t.get("total_tokens"), "duration_ms": t.get("duration_ms"),
                    "assertions": asserts,
                })
    return data


def stats(values: list) -> dict:
    vals = [v for v in values if isinstance(v, (int, float))]
    if not vals:
        return {"mean": None, "stdev": None, "n": 0}
    return {"mean": round(statistics.mean(vals), 3), "stdev": round(statistics.stdev(vals), 3) if len(vals) > 1 else 0.0, "n": len(vals)}


def analyse(data: dict, baseline: str | None, target: str | None) -> dict:
    configs = sorted(data)
    if baseline is None:
        baseline = next((b for b in BASELINE_PREFERENCE if b in data), None)
    if target is None:
        target = next((c for c in ("with_skill", "new_skill") if c in data), None) or next((c for c in configs if c != baseline), None)
    summary = {}
    for c in configs:
        runs = data[c]
        summary[c] = {"pass_rate": stats([r["pass_rate"] for r in runs]),
                      "tokens": stats([r["tokens"] for r in runs]),
                      "duration_s": stats([r["duration_ms"] / 1000 for r in runs if isinstance(r["duration_ms"], (int, float))]),
                      "runs": len(runs)}
    delta = {}
    if baseline in summary and target in summary:
        for k in ("pass_rate", "tokens", "duration_s"):
            a, b = summary[target][k]["mean"], summary[baseline][k]["mean"]
            delta[k] = round(a - b, 3) if a is not None and b is not None else None
    # assertion diagnostics, per (eval, assertion text)
    table: dict = {}
    for c in configs:
        for r in data[c]:
            for text, passed in r["assertions"]:
                table.setdefault((r["eval"], text), {}).setdefault(c, []).append(passed)
    non_disc, always_fail, skill_value, regressions = [], [], [], []
    for (ev, text), per in sorted(table.items()):
        rates = {c: sum(v) / len(v) for c, v in per.items()}
        item = {"eval": ev, "assertion": text, "rates": {c: round(r, 2) for c, r in rates.items()}}
        if len(rates) >= 2 and all(r == 1 for r in rates.values()):
            non_disc.append(item)
        elif all(r == 0 for r in rates.values()):
            always_fail.append(item)
        elif target in rates and baseline in rates:
            if rates[target] > rates[baseline]:
                skill_value.append(item)
            elif rates[target] < rates[baseline]:
                regressions.append(item)
    return {"configs": configs, "baseline": baseline, "target": target, "summary": summary, "delta": delta,
            "non_discriminating": non_disc, "always_failing": always_fail,
            "skill_specific": skill_value, "regressions": regressions}


def fmt(s: dict, pct: bool = False, digits: int = 1) -> str:
    if s["mean"] is None:
        return "—"
    if pct:
        return f"{s['mean'] * 100:.0f} % ± {s['stdev'] * 100:.0f}"
    return f"{s['mean']:.{digits}f} ± {s['stdev']:.{digits}f}"


def to_markdown(res: dict, iteration: Path) -> str:
    out = [f"# Benchmark — {iteration.name}", ""]
    out.append("| Config | Réussite | Tokens | Durée (s) | Exécutions |")
    out.append("|---|---|---|---|---|")
    for c in res["configs"]:
        s = res["summary"][c]
        mark = " (référence)" if c == res["baseline"] else ""
        out.append(f"| {c}{mark} | {fmt(s['pass_rate'], pct=True)} | {fmt(s['tokens'], digits=0)} | {fmt(s['duration_s'])} | {s['runs']} |")
    if res["delta"]:
        d = res["delta"]
        parts = []
        if d.get("pass_rate") is not None:
            parts.append(f"réussite {d['pass_rate'] * 100:+.0f} points")
        if d.get("tokens") is not None:
            parts.append(f"tokens {d['tokens']:+.0f}")
        if d.get("duration_s") is not None:
            parts.append(f"durée {d['duration_s']:+.1f} s")
        out += ["", f"**Delta {res['target']} vs {res['baseline']}** : " + ", ".join(parts)]
    for key, title, advice in (
        ("regressions", "Régressions", "à corriger avant livraison"),
        ("skill_specific", "Apport du skill", "assertions qui passent mieux avec le skill"),
        ("non_discriminating", "Assertions non discriminantes", "passent partout : à remplacer"),
        ("always_failing", "Assertions toujours en échec", "cas trop dur ou assertion fausse"),
    ):
        items = res[key]
        if items:
            out += ["", f"## {title} ({len(items)}) — {advice}"]
            for it in items:
                rates = ", ".join(f"{c} {r:.0%}" for c, r in it["rates"].items())
                out.append(f"- `{it['eval']}` : {it['assertion']} ({rates})")
    return "\n".join(out) + "\n"


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Agrège les grading.json d'une itération en benchmark avec/sans skill.",
        epilog="Codes : 0 écrit · 2 usage · 3 aucun grading.json trouvé.",
    )
    ap.add_argument("iteration", help="dossier de l'itération (ex. mon-skill-workspace/iteration-1)")
    ap.add_argument("--baseline", help="config de référence (défaut : without_skill ou old_skill)")
    ap.add_argument("--target", help="config évaluée (défaut : with_skill ou new_skill)")
    ap.add_argument("--json", action="store_true", help="affiche le JSON au lieu du résumé")
    ap.add_argument("--dry-run", action="store_true", help="n'écrit pas benchmark.json / benchmark.md")
    args = ap.parse_args()
    it = Path(args.iteration).expanduser()
    if not it.is_dir():
        L.die(f"dossier introuvable : {it}")
    data = collect(it)
    if not data:
        print(f"Aucun grading.json trouvé sous {it} (attendu : <eval>/<config>/grading.json).", file=sys.stderr)
        return 3
    res = analyse(data, args.baseline, args.target)
    md = to_markdown(res, it)
    if not args.dry_run:
        (it / "benchmark.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        (it / "benchmark.md").write_text(md, encoding="utf-8")
    if args.json:
        L.print_json(res)
    else:
        print(md)
        if not args.dry_run:
            print(f"Écrit : {it / 'benchmark.json'} et {it / 'benchmark.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
