#!/usr/bin/env python3
"""Compare eval results with and without a skill, and say whether it helps.

Reads <iteration>/<case>/<config>/[run-N/]grading.json, with timing.json when
present. Configs are discovered: with_skill, without_skill, old_skill...
Writes benchmark.json (the format of Anthropic's skill-creator, plus a
"forgeron" block) and benchmark.md. Also reads the aggregate-result.json of
"claude plugin eval": the score of each case and its gap with the baseline.

Cases are compared in pairs, each with its own baseline, on the statements that
every run of both sides judged. One case is one vote, however many times it was
run, and cases that ask nearly the same thing share one. "gain" and
"régression" need 6 different cases and less than 5 % chance of being luck;
below, they are only "probable", and so is a gain unless its cases are known to
have been kept for the end (prepare --final, or "holdout" in the tests of the
skill given with --skill). Without a difference over 6 cases, the success rate
without the skill decides: "déjà acquis" (the agent does not need it), "échec
des deux côtés" (nobody manages) or "aucun gain". Otherwise, or while a case is
graded on one side only, or when half of them oppose two models: "non
concluant". What is left out is always named. The mark of the tested version is
kept, so that an old measure is not taken for a current one.

grading.json: {"expectations": [{"text", "passed", "evidence"}]} ("assertion_results" is accepted).
  "passed": true, false, or null when it cannot be checked. {"invalid": "reason"} leaves out a run spoiled by an outage.
timing.json:  {"total_tokens": int, "duration_ms": int, "model": "…", "agent": "…"}

Exit codes: 0 written, 2 usage, 3 no grading found.

Examples:
  python3 benchmark.py my-skill-workspace/iteration-1 --skill my-skill --model sonnet
  python3 benchmark.py my-skill-workspace/iteration-2 --baseline old_skill --json
  python3 benchmark.py my-skill/evals/results/<date>/aggregate-result.json --skill my-skill
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _evidence as E  # noqa: E402
import _skilllib as L  # noqa: E402
import _stats  # noqa: E402
import _text as T  # noqa: E402

BASELINES = ("without_skill", "old_skill", "baseline")
TARGETS = ("with_skill", "new_skill")
MIN_GAIN = 0.05     # an average difference below 5 points is not worth a skill
FIRST_CASES = 3     # below this many cases, no opinion at all
SURE_CASES = 6      # the exact test cannot go under 5 % with fewer
KNOWN, HOPELESS = 0.8, 0.4   # success rates that tell "already known" from "nobody manages" (arXiv 2610.32322)
MAX_UNVERIFIED = 0.2         # above this share of statements nobody could check, no verdict
WORN_AFTER = 2      # earlier measures on the same cases before asking for new ones
MEASURES = ("pass_rate", "time_seconds", "tokens")
OPINIONS = {"true": True, "false": False}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _read(path: Path) -> dict:
    return _dict(L.read_json(path))


def _number(*values):
    return next((v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)), None)


def set_aside(folder: Path) -> str:
    """Why a run does not count: {"invalid": "reason"} in its grading.json."""
    return str(_read(folder / "grading.json").get("invalid") or "").strip()


def _statements(g: dict) -> tuple:
    """(statements of a grading.json with the opinion of the grader, how many are badly written)"""
    graded = g.get("expectations") or g.get("assertion_results")
    checks, unreadable = [], 0
    for a in graded if isinstance(graded, list) else []:
        a = _dict(a)
        text = " ".join(str(a.get("text") or "").split())
        opinion = OPINIONS.get(str(a.get("passed")).strip().lower()) if text else None
        unreadable += not text or opinion is None and a.get("passed") is not None
        checks.append({"text": text or "affirmation sans texte", "passed": opinion, "evidence": str(a.get("evidence") or "")})
    return checks, unreadable


def load_run(folder: Path) -> dict | None:
    """One graded run, or None when grading.json is missing, unusable or set aside."""
    g = _read(folder / "grading.json")
    checks, unreadable = _statements(g)
    summary = _dict(g.get("summary"))
    judged = [c["passed"] for c in checks if c["passed"] is not None]
    passed, total = (sum(judged), len(judged)) if checks else (_number(summary.get(k)) for k in ("passed", "total"))
    counted = bool(total) and passed is not None
    rate = passed / total if counted else None if checks else _number(summary.get("pass_rate"))
    if rate is None or not 0 <= rate <= 1 or set_aside(folder):
        return None
    t, m = _read(folder / "timing.json") or _dict(g.get("timing")), _dict(g.get("execution_metrics"))
    ms = _number(t.get("duration_ms"))
    notes = g.get("user_notes_summary")
    saved = [p.lstat().st_mtime_ns for p in folder.iterdir() if p.name.lower() in ("response.md", "timing.json", "grading.json")]
    return {"result": {"pass_rate": rate, "passed": passed, "failed": total - passed if counted else _number(summary.get("failed")), "total": total,
                       "unverifiable": len(checks) - len(judged), "unreadable": unreadable,
                       "time_seconds": round(ms / 1000, 1) if ms is not None else _number(t.get("total_duration_seconds")),
                       "tokens": _number(t.get("total_tokens")), "tool_calls": _number(m.get("total_tool_calls")), "errors": _number(m.get("errors_encountered"))},
            "model": str(t.get("model") or ""), "agent": str(t.get("agent") or ""), "made": min(saved),
            "expectations": checks, "notes": [str(n) for n in notes] if isinstance(notes, list) else [str(notes)] if notes else []}


def collect(iteration: Path) -> tuple:
    """(graded runs, {case: (its request, mark of the files given with it, what is expected)}, what was left out, why the whole proves nothing)"""
    runs, prompts, left_out, silent, known, unknown = [], {}, [], [], 0, 0
    absent = {str(r["folder"]) for r in _read(iteration / "runs.json").get("runs") or [] if isinstance(r, dict) and r.get("folder")}      # planned, not seen yet
    for index, case in enumerate(sorted(p for p in iteration.iterdir() if p.is_dir())):
        meta = _read(case / "eval_metadata.json")
        name, first = str(meta.get("eval_name") or case.name), len(runs)
        for config in sorted(p for p in case.iterdir() if p.is_dir()):
            folders = sorted((p for p in config.iterdir() if p.is_dir() and re.fullmatch(r"run-\d+", p.name)), key=lambda p: int(p.name[4:]))
            if not folders and any((config / made).exists() for made in ("outputs", "response.md", "grading.json")):
                folders = [config]
            for number, folder in enumerate(folders, start=1):
                run, why, where = load_run(folder), set_aside(folder), folder.relative_to(iteration).as_posix()
                absent.discard(where)
                if run:
                    runs.append({"eval_id": meta.get("eval_id", index), "eval_name": name, "configuration": config.name, "run_number": number, **run})
                    known, unknown = known + (run["result"]["total"] or 0), unknown + run["result"]["unverifiable"]
                    if run["result"]["unreadable"]:
                        left_out.append(f"{run['result']['unreadable']} affirmation(s) mal notée(s) dans {where} : il faut un « text », et « passed » à true, false ou null")
                elif why:
                    left_out.append(f"essai écarté, {where} : {why}")
                else:
                    silent.append(where)
                    unknown += len(_statements(_read(folder / "grading.json"))[0])         # all of them without an opinion
        if str(meta.get("prompt") or "").strip():
            prompts[name] = str(meta["prompt"]), str(meta.get("files_mark") or ""), str(meta.get("assertions") or sorted({c["text"] for r in runs[first:] for c in r["expectations"]}))
    silent += sorted(absent)
    if silent:
        left_out.append(f"{len(silent)} essai(s) sans note utilisable (grading.json absent, illisible ou sans avis) : {', '.join(silent)}")
    blocked = unknown > MAX_UNVERIFIED * (known + unknown)
    if unknown and not blocked:
        left_out.append(f"{unknown} affirmation(s) invérifiable(s), non comptée(s)")
    return runs, prompts, left_out, f"{unknown} affirmation(s) sur {known + unknown} n'ont pas pu être vérifiées : réécris-les, ou donne au correcteur ce qui lui manque" * blocked


def as_saved(runs: list) -> list:
    """The runs as benchmark.json keeps them. Nothing is rounded before: the exact test compares sums that rounding would tell apart."""
    return [{**{k: v for k, v in r.items() if k not in ("made", "tries")}, "result": {**r["result"], "pass_rate": round(r["result"]["pass_rate"], 4)}} for r in runs]


def _clean(value: float) -> float:
    """Without the noise of floats (1e-17, -0.0), which would turn a tie into a win."""
    return round(value, 12) + 0.0


def repeats(names: list, asked: list) -> tuple:
    """({case: the earlier one it repeats}, what to say of them). asked: [(request, mark of its files, what is expected)], one for each name."""
    twins: dict = {}
    for first, again in T.twins(*map(list, zip(*asked))) if asked else ():
        twins[names[again]] = twins.get(names[first], names[first])
    return twins, f"{len(twins)} cas presque identique(s) à un autre, compté(s) avec lui : {', '.join(f'{case} (comme {first})' for case, first in twins.items())}" if twins else ""


def _pair(rates: dict, runs: int, twins: dict | None = None) -> dict:
    """rates: {case: (success with, success without)}. One case is one vote; twins, {case: the one it repeats}, count as one."""
    votes: dict = {}
    for case, rate in rates.items():
        votes.setdefault((twins or {}).get(case, case), []).append(rate)
    each = [tuple(map(statistics.fmean, zip(*v))) for v in votes.values()]
    gains = [_clean(a - b) for a, b in each]
    mean = {k: _clean(statistics.fmean(v)) if v else None for k, v in (("gain", gains), ("target_rate", [a for a, _ in each]), ("baseline_rate", [b for _, b in each]))}
    return {"cases": len(gains), "runs_per_configuration": runs, **mean, "interval": _stats.mean_interval(gains), "chance": _stats.sign_flip(gains),
            "wins": sum(v > 0 for v in gains), "losses": sum(v < 0 for v in gains), "ties": sum(v == 0 for v in gains), "by_case": {case: _clean(a - b) for case, (a, b) in rates.items()}, "votes": gains}


def _side(runs: list, known: float | None) -> tuple:
    """(average of one side of an official case, how many runs made it). A run in error scores 0 there, most often without being graded: it does not count."""
    good = [r for r in runs if not r.get("error")]
    if known is None or len(good) < len(runs):
        scores = [_number(r.get("score")) for r in good]
        known = statistics.fmean(scores) if scores and None not in scores else None
    return known, len(good) or int(known is not None)


def load_official(path: Path) -> tuple:
    """The same as collect() from the result of "claude plugin eval": one entry per case and side, with the average of its runs.

    Documented fields: https://code.claude.com/docs/en/plugin-evals
    """
    data = _read(path)
    runs, left_out, names, broken, one_side, empty = [], [], set(), {}, [], []
    made = path.stat().st_mtime_ns - int(1e9 * (_number(data.get("durationSeconds")) or 0))      # when the first run began: the skill may have changed during the others
    for index, case in enumerate(data["cases"] if isinstance(data.get("cases"), list) else []):
        case = _dict(case)
        numbers, arms = _dict(case.get("aggregates")), _dict(case.get("arms"))
        score, delta = _number(numbers.get("score")), _number(numbers.get("delta"))
        given = str(case.get("name") or index)
        name = next(n for n in (given, *(f"{given} ({i})" for i in range(2, len(names) + 3))) if n not in names)     # "base" in two folders: two cases
        names.add(name)
        tries = [[r for r in arms[a] if isinstance(r, dict)] if isinstance(arms.get(a), list) else [] for a in ("with", "without")]
        if any(r.get("skippedPaidGraders") for side in tries for r in side):   # documented as not comparable
            left_out.append(f"cas « {name} » écarté : plafond de dépense atteint, des vérifications ont été sautées")
            continue
        for where, side in zip(("avec", "sans"), tries):
            for why in (str(r["error"]) for r in side if r.get("error")):
                broken.setdefault(why, []).append(f"{name} {where} le skill")
        sides = [_side(side, known) for side, known in zip(tries, (score, None if score is None or delta is None else score - delta))]
        for config, (rate, n) in zip(("with_skill", "without_skill"), sides):
            if rate is not None:
                runs.append({"eval_id": name, "eval_name": name, "configuration": config, "run_number": 1, "tries": n, "made": made, "expectations": [], "notes": [f"moyenne de {n} essai(s)"],
                             "result": {"pass_rate": rate, **dict.fromkeys(("passed", "failed", "total", "time_seconds", "tokens", "tool_calls", "errors"))}})
        if any(rate is None for rate, _ in sides):
            (one_side if any(n for _, n in sides) else empty).append(name)
    left_out += [f"{len(where)} essai(s) écarté(s), {why} : {', '.join(dict.fromkeys(where))}" for why, where in broken.items()]
    if empty:
        left_out.append(f"cas non comparé(s), sans aucune note : {', '.join(empty)}")
    blocked = (f"mesure interrompue ({data.get('partialReason') or 'raison inconnue'}) : relance-la en entier" if data.get("partial") else
               f"{len(one_side)} cas noté(s) d'un seul côté ({', '.join(one_side)}) : relance la mesure en entier, avec --ablation with-without" if one_side else "")
    return runs, {}, left_out, blocked


def _opposed(sides: list) -> str:
    """The two models, or the two agents, of a case whose sides did not use the same."""
    for key in ("model", "agent"):
        used = [", ".join(sorted({r[key] for r in side if r.get(key)})) for side in sides]
        if all(used) and used[0] != used[1]:
            return " et ".join(used)
    return ""


def paired(runs: list, target: str, baseline: str, prompts: dict) -> tuple:
    """(paired rates, why they prove nothing, what to know about them) over the cases graded in both configs.

    A statement that one run could not judge is compared in none: a null on one side and a failure on the other would look like a gain.
    """
    cases: dict = {}
    for r in runs:
        cases.setdefault(r["eval_name"], {}).setdefault(r["configuration"], []).append(r)
    rates, counts, one_side, mixed, apart, partly = {}, [0, 0], [], [], [], 0
    for case, per in cases.items():
        sides = [per.get(config, []) for config in (target, baseline)]
        if not all(sides):
            if any(sides):
                one_side.append(case)
            continue
        if who := _opposed(sides):
            mixed.append(f"{case} ({who})")
            continue
        marks = [[{c["text"]: c["passed"] for c in r["expectations"]} for r in side] for side in sides]
        every = [m for side in marks for m in side]
        judged = {text for m in every for text, passed in m.items() if passed is not None}
        common = [text for text in judged if all(m.get(text) is not None for m in every)]
        if judged and not common:
            apart.append(case)
            continue
        partly += len(judged) - len(common)
        counts = [n + sum(r.get("tries", 1) for r in side) for n, side in zip(counts, sides)]
        each = [[m[text] for m in side for text in common] for side in marks] if common else [[r["result"]["pass_rate"] for r in side] for side in sides]
        rates[case] = tuple(map(statistics.fmean, each))
    twins, repeated = repeats(list(rates), [prompts.get(name, ("", "", "")) for name in rates])
    said, blocked = [], ""
    if apart:
        said.append(f"cas non comparé(s), sans affirmation jugée des deux côtés : {', '.join(apart)}")
    if partly:
        said.append(f"{partly} affirmation(s) jugée(s) dans une partie des essais seulement : l'écart n'en tient pas compte")
    if repeated:
        said.append(repeated)
    if one_side:
        blocked = f"{len(one_side)} cas noté(s) d'un seul côté ({', '.join(one_side)}) : note l'autre côté, ou écarte-les des deux avec " + '{"invalid": "raison"} dans grading.json'
    if mixed:
        why = f"{len(mixed)} cas dont les deux côtés n'ont pas utilisé le même modèle ou le même agent, à relancer ensemble : {', '.join(mixed)}"
        if len(mixed) >= len(rates):
            blocked = why
        else:
            said.append(why)
    return _pair(rates, min(counts), twins), blocked, said


def _percent(rate: float) -> str:
    return f"{100 * rate:.0f} %"


def points(gap: float) -> str:
    """A gap, in points of success. No gap has no sign."""
    return f"{100 * gap:+.0f}" if round(100 * gap) else "0"


def to_win(p: dict) -> int:
    """How many more cases would settle the question, if the side that leads won each of them entirely."""
    votes = list(p["votes"])
    while _stats.sign_flip(votes) > 0.05:
        votes.append(1.0 if p["gain"] > 0 else -1.0)
    return len(votes) - len(p["votes"])


def verdict(p: dict, old: bool = False) -> tuple:
    """(verdict, what to do about it). `old`: compared with the previous version, not with the agent alone."""
    gain, n = p["gain"], p["cases"]
    if gain is None:
        return "non concluant", "aucun cas à comparer : il faut les mêmes affirmations, notées des deux côtés"
    if n < FIRST_CASES:
        return "non concluant", f"{n} cas comparé(s) : il en faut {FIRST_CASES} pour un premier avis, {SURE_CASES} différents pour conclure"
    low, high = p["interval"]
    if abs(gain) >= MIN_GAIN:
        better = gain > 0
        if p["chance"] <= 0.05:
            if old:
                return ("gain", "la nouvelle version fait mieux que l'ancienne") if better else ("régression", "la nouvelle version fait moins bien : corrige les cas en recul, ou reviens à l'ancienne")
            return ("gain", "le skill améliore les résultats") if better else ("régression", "le skill dégrade les résultats : corrige les cas en recul, ou retire-le")
        if low > 0 or high < 0 or not min(p["wins"], p["losses"]) and max(p["wins"], p["losses"]) >= FIRST_CASES:
            winner = ("la nouvelle version" if old else "le skill") if better else "l'ancienne version" if old else "l'agent seul"
            more = f"le hasard donnerait un tel écart {_percent(p['chance'])} du temps : il faut encore au moins {to_win(p)} cas où {winner} l'emporte, refaire les mêmes ne suffit pas"
            return ("gain probable", more) if better else ("régression probable", f"{'la nouvelle version semble moins bonne' if old else 'le skill semble gêner l’agent'} : regarde les cas en recul ; {more}")
    elif high - low <= 0.2:
        with_it, without = p["target_rate"], p["baseline_rate"]
        if n < SURE_CASES:
            what = "essaie des cas plus durs" if without >= KNOWN else "corrige le skill ou les cas" if max(with_it, without) <= HOPELESS else "ajoute des cas différents"
            return "non concluant", f"aucun écart sur {n} cas, {_percent(without)} de réussite {'avec l’ancienne version' if old else 'sans le skill'} : {what} ; il en faut {SURE_CASES} pour conclure"
        if old and max(with_it, without) > HOPELESS:
            return "aucun gain", f"les deux versions se valent ({_percent(with_it)} de réussite) : garde la plus courte"
        if without >= KNOWN:
            return "déjà acquis", f"l'agent réussit {_percent(without)} des vérifications sans le skill : essaie des cas plus durs, sinon retire-le pour ce modèle"
        if max(with_it, without) <= HOPELESS:
            rates = f"{_percent(with_it)} de réussite avec {'la nouvelle version' if old else 'le skill'}, {_percent(without)} {'avec l’ancienne' if old else 'sans'}"
            return "échec des deux côtés", f"{rates} : corrige le skill ou les cas, ne le retire pas sur cette mesure"
        return "aucun gain", f"même résultat avec et sans, alors qu'il reste de la marge ({_percent(without)} sans lui) : vérifie que le skill est lu et suivi"
    if p["losses"] and p["wins"]:
        return "non concluant", "les cas se contredisent : regarde ceux qui reculent, puis ajoute des cas différents"
    return "non concluant", "l'écart est trop faible ou trop inégal pour conclure : ajoute des cas différents"


def diagnose(runs: list, target: str | None, baseline: str | None) -> dict:
    table: dict = {}
    for r in runs:
        for c in r["expectations"]:
            if c["passed"] is not None:
                table.setdefault((r["eval_name"], c["text"]), {}).setdefault(r["configuration"], []).append(c["passed"])
    out: dict = {"non_discriminating": [], "always_failing": [], "skill_specific": [], "regressions": []}
    for (case, text), per in sorted(table.items()):
        rates = {c: round(sum(v) / len(v), 2) for c, v in per.items()}
        item = {"case": case, "text": text, "rates": rates}
        if len(rates) < 2:      # judged on one side only: true or false everywhere, nobody knows
            continue
        if all(r == 1 for r in rates.values()):
            out["non_discriminating"].append(item)
        elif all(r == 0 for r in rates.values()):
            out["always_failing"].append(item)
        elif target in rates and baseline in rates and rates[target] != rates[baseline]:
            out["skill_specific" if rates[target] > rates[baseline] else "regressions"].append(item)
    return out


def earlier_measures(iteration: Path) -> int:
    """How many earlier iterations of this workspace graded some of these cases."""
    def number(path: Path) -> int:
        m = re.fullmatch(r"iteration-(\d+)", path.name)
        return int(m[1]) if m else 0

    def graded(path: Path) -> set:
        return {p.relative_to(path).parts[0] for where in ("*/*/grading.json", "*/*/run-*/grading.json") for p in path.glob(where)}
    here = iteration.resolve()
    cases = graded(here)
    return sum(bool(cases & graded(p)) for p in here.parent.glob("iteration-*") if 0 < number(p) < number(here))


def known_tests(root: Path) -> dict:
    """{name: test of the skill}, under every name that a result may give it. A name that two tests share tells nothing."""
    found: dict = {}
    for case in E.load_cases(root):
        for name in {case.name, case.id, case.converted, case.folder.name if case.folder else ""}:
            found[name] = None if name in found else case
    return found


def saved_since(root: Path, made: int) -> str:
    """The last file that the agent loads, if it was saved after these runs were made. The changelog changes nothing to its work."""
    last, rel = max((path.lstat().st_mtime_ns, rel) for rel, path in L.loaded_files(root) if rel.lower() != "changelog.md")
    return rel if last > made else ""


def analyse(iteration: Path, runs: list, prompts: dict, warnings: list, blocked: str, baseline: str | None, target: str | None, skill: Path | None, model: str, agent: str) -> dict:
    """The content of benchmark.json, from what collect() or load_official() found."""
    configs = sorted({r["configuration"] for r in runs})
    baseline = baseline or next((b for b in BASELINES if b in configs), None)
    target = target or next((t for t in TARGETS if t in configs), None) or next((c for c in configs if c != baseline), None)
    stats = {c: {k: _stats.describe([r["result"][k] for r in runs if r["configuration"] == c]) for k in MEASURES} for c in configs}
    old, sk = baseline == "old_skill", L.load_skill(skill) if skill else None
    tests = known_tests(sk.root) if sk else {}
    for name in filter(tests.get, {r["eval_name"] for r in runs} - set(prompts)):
        import eval_kit     # not before: it needs this module
        prompts[name] = tests[name].prompt, eval_kit._files_mark(sk.root, tests[name]), str(tests[name].checks)
    pair, why, said = paired(runs, target or "", baseline or "", prompts)
    delta = {} if pair["gain"] is None else {"pass_rate": f"{round(pair['gain'], 2) + 0.0:+.2f}"}      # the gap of the verdict, on the same statements
    for key, fmt in (("time_seconds", "{:+.1f}"), ("tokens", "{:+.0f}")):
        a, b = (stats[c][key]["mean"] if c in stats else None for c in (target, baseline))
        if a is not None and b is not None:
            delta[key] = fmt.format(a - b)
    warnings += said
    unasked = set(pair["by_case"]) - set(prompts)
    if unasked and len(pair["by_case"]) > 1:
        warnings.append(f"demande inconnue pour {len(unasked)} cas{'' if sk else ', donne --skill pour la lire dans ses tests'} : des cas identiques ont pu compter plusieurs fois")
    blocked = blocked or why
    word, advice = ("non concluant", blocked) if blocked else verdict(pair, old)
    checks = diagnose(runs, target, baseline)
    shown = {k: round(v, 3 if k == "chance" else 4) if isinstance(v, float) else v for k, v in pair.items() if k != "votes"}
    shown["by_case"] = {case: round(gain, 4) for case, gain in pair["by_case"].items()}
    made, runs = min((r["made"] for r in runs if r["configuration"] == target), default=0), as_saved(runs)
    before, ran = _read(iteration / "benchmark.json"), _read(iteration / "runs.json")
    known = _dict(before.get("metadata")) if before.get("runs") == runs else {}      # the same results, already computed: it knows when, and which version they tested
    plan, kept = {**known, **ran}, bool(pair["by_case"]) and all(tests.get(name) and tests[name].holdout for name in pair["by_case"]) or None
    final = next((v for v in (ran.get("final"), kept if sk else known.get("final")) if isinstance(v, bool)), None)
    if word.startswith("gain") and not final:
        proof = ("ces cas ont servi à écrire le skill : " if final is False else
                 "rien ne dit que ces cas étaient gardés pour la fin : s'ils n'ont servi ni à écrire ni à corriger le skill, marque-les « holdout » dans evals/ et relance benchmark.py avec --skill ; sinon, "
                 ) + f"confirme sur {SURE_CASES} cas gardés pour la fin (eval_kit.py prepare --final)"
        if word == "gain" or final is False:
            word, advice = "gain probable", proof
        else:
            warnings.append(proof)
    now = {"fingerprint": L.fingerprint(sk.root), "tested_mark": L.tested_mark(sk.root)} if sk else {}
    tested = {k: str(plan[k]) for k in ("fingerprint", "tested_mark") if plan.get(k)}
    if sk and made and not tested:      # not made: no run used the skill
        newer = saved_since(sk.root, made)
        if newer:
            warnings.append(f"{newer} est plus récent que ces essais : rien ne prouve qu'ils portent sur le texte actuel du skill. Relance les cas")
        else:
            tested = now
    mark = "tested_mark" if "tested_mark" in tested else "fingerprint"
    changed = bool(sk and tested and tested[mark] != now[mark])
    if changed:
        warnings.append("le skill a été modifié depuis ces essais : la mesure vaut pour la version testée, pas pour celle d'aujourd'hui")
    times = earlier_measures(iteration)
    if times >= WORN_AFTER:
        warnings.append(f"ces cas ont déjà servi à {times} mesures : à force d'essayer, la chance finit par ressembler à un gain. Confirme sur des cas jamais utilisés")
    notes = [f"Verdict : {word} — {advice}.", *(w[:1].upper() + w[1:] + "." for w in warnings)]
    if checks["non_discriminating"] and not old:
        notes.append(f"{len(checks['non_discriminating'])} affirmation(s) vraie(s) partout : elles ne mesurent pas l'apport du skill.")
    if checks["always_failing"]:
        notes.append(f"{len(checks['always_failing'])} affirmation(s) toujours fausse(s) : cas trop dur ou affirmation erronée.")
    notes += [f"Recul sur « {i['case']} » : {i['text']}" for i in checks["regressions"]]
    name = sk.name if sk else re.sub(r"-workspace$", "", iteration.resolve().parent.name)
    noted = {k: {r[k] for r in runs if r.get(k)} for k in ("model", "agent")}
    model, agent = (given or ", ".join(sorted(noted[k])) for given, k in ((model, "model"), (agent, "agent")))
    metadata = {"skill_name": name, "skill_path": skill.resolve().name if skill else "", "executor_model": model, "executor_agent": agent, "analyzer_model": "",
                "timestamp": str(plan.get("created") or plan.get("timestamp") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
                "evals_run": sorted({r["eval_id"] for r in runs}, key=str), "runs_per_configuration": max(r["run_number"] for r in runs), "final": final}
    if sk and tested and not changed:
        meta = sk.frontmatter.get("metadata")
        metadata["skill_version"] = str(meta.get("version", "")) if isinstance(meta, dict) else ""
    metadata.update(tested)
    # readers of the standard format expect numbers: a single run has a spread of 0 there, and n = 1 to tell it apart
    summary: dict = {c: {k: {**s, **{x: s[x] or 0 for x in ("mean", "stddev", "min", "max")}} for k, s in per.items()} for c, per in stats.items()}
    return {"metadata": metadata, "runs": runs, "run_summary": {**summary, "delta": delta}, "notes": notes,
            "forgeron": {"verdict": word, "advice": advice, "target": target, "baseline": baseline, "paired": shown, "warnings": warnings, "assertions": checks}}


def _cell(s: dict, scale: float = 1, digits: int = 0, unit: str = "") -> str:
    if not s["n"]:
        return "—"
    spread = f" ± {s['stddev'] * scale:.{digits}f}" if s["n"] > 1 else ""
    return f"{s['mean'] * scale:.{digits}f}{spread}{unit}"


def success(f: dict, config: str) -> float | None:
    """Success rate of a compared configuration, one vote per case like the gap: the average of its runs could contradict the verdict."""
    return (f.get("paired") or {}).get({f.get("target"): "target_rate", f.get("baseline"): "baseline_rate"}.get(config))


def to_markdown(res: dict, iteration: Path) -> str:
    f, summary, meta = res["forgeron"], res["run_summary"], res["metadata"]
    who = E.Evidence(benchmark=res).measured_with
    out = [f"# Benchmark : {meta['skill_name']}, {iteration.name}", "", f"**Verdict : {f['verdict']}{f' avec {who}' if who else ''}.** {f['advice'][:1].upper() + f['advice'][1:]}.", "",
           "| Configuration | Réussite | Tokens | Durée | Essais |", "|---|---|---|---|---|"]
    for c in sorted(k for k in summary if k != "delta"):
        s, rate = summary[c], success(f, c)
        out.append(f"| {c}{' (référence)' if c == f['baseline'] else ''} | {_cell(s['pass_rate'], 100, 0, ' %') if rate is None else _percent(rate)} | {_cell(s['tokens'])} | "
                   f"{_cell(s['time_seconds'], 1, 1, ' s')} | {s['pass_rate']['n']} |")
    p = f["paired"]
    if p["gain"] is not None:
        interval = f", intervalle à 95 % : {points(p['interval'][0])} à {points(p['interval'][1])}" if p["interval"] else ""
        out += ["", f"**Écart moyen** sur {p['cases']} cas comparé(s) : {points(p['gain'])} points{interval}. Gagnés : {p['wins']}, perdus : {p['losses']}, égaux : {p['ties']}."]
    out += [line for w in f["warnings"] for line in ("", f"À savoir : {w}.")]
    old = f["baseline"] == "old_skill"
    for key, title in (("regressions", "Reculs, à corriger avant livraison"), ("skill_specific", "Progrès sur l'ancienne version" if old else "Apports du skill"),
                       ("non_discriminating", "Vraies partout" if old else "Vraies partout, à remplacer"), ("always_failing", "Toujours fausses, à revoir")):
        items = f["assertions"][key]
        if items:
            out += ["", f"## {title} ({len(items)})"]
            out += [f"- `{i['case']}` : {i['text']} ({', '.join(f'{c} {_percent(r)}' for c, r in i['rates'].items())})" for i in items]
    return "\n".join(map(L.plain, out)) + "\n"      # what a run says must not write its own line


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Compare les résultats d'evals avec et sans le skill, et dit s'il aide.",
        epilog="Codes : 0 écrit · 2 usage · 3 aucun résultat trouvé.")
    ap.add_argument("iteration", help="dossier de l'itération (ex. mon-skill-workspace/iteration-1), ou aggregate-result.json de « claude plugin eval »")
    ap.add_argument("--skill", help="dossier du skill mesuré : son empreinte est gardée avec le résultat, et ses tests disent si les cas étaient gardés pour la fin")
    ap.add_argument("--model", default="", help="modèle qui a exécuté les cas (défaut : celui noté dans timing.json)")
    ap.add_argument("--agent", default="", help="agent qui a exécuté les cas, ex. claude-code : le verdict ne vaut que pour ce couple")
    ap.add_argument("--baseline", help="configuration de référence (défaut : without_skill, sinon old_skill)")
    ap.add_argument("--target", help="configuration évaluée (défaut : with_skill)")
    ap.add_argument("--json", action="store_true", help="affiche le JSON au lieu du résumé")
    ap.add_argument("--dry-run", action="store_true", help="n'écrit pas benchmark.json ni benchmark.md")
    args = ap.parse_args()
    iteration = L.user_path(args.iteration)
    skill = L.user_path(args.skill) if args.skill else None
    if not iteration.exists():
        L.die(f"dossier ou fichier introuvable : {iteration}")
    if skill and not (skill / "SKILL.md").is_file():
        L.die(f"SKILL.md introuvable dans {skill}")
    runs, prompts, left_out, blocked = load_official(iteration) if iteration.is_file() else collect(iteration)
    if not runs:
        print(f"Aucun résultat trouvé dans {args.iteration} (attendu : <cas>/<configuration>/grading.json, ou aggregate-result.json de « claude plugin eval »).", *map(L.plain, left_out), sep="\n", file=sys.stderr)
        return 3
    iteration = iteration if iteration.is_dir() else iteration.parent
    res = analyse(iteration, runs, prompts, left_out, blocked, args.baseline, args.target, skill, args.model, args.agent)
    md = to_markdown(res, iteration)
    if not args.dry_run:
        L.replace_text(iteration / "benchmark.json", json.dumps(res, ensure_ascii=False, indent=2) + "\n")
        L.replace_text(iteration / "benchmark.md", md)
    if args.json:
        L.print_json(res)
    else:
        print(md)
        if not args.dry_run:
            print(f"Écrit : {iteration / 'benchmark.json'} et benchmark.md")
    return 0


if __name__ == "__main__":
    L.run(main)
