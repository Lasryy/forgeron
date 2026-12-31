#!/usr/bin/env python3
"""Measure whether a skill's description triggers on the right requests.

Input: a JSON list of {"query": str, "should_trigger": bool}.

Modes:
  static  Free, offline, lexical approximation: ranks the description among
          competing ones by shared vocabulary and lists the words it lacks.
          Leaves out what follows "Not for…" or "Do not use…" in each of them.
          Does it again with names alone, all that Codex shows by default.
          Finds missing words and neighbours, never a proof: on 34 fresh
          requests it agreed with real runs one time out of two, missing most
          of the indirect ones.
  live    Real test with Claude Code: installs the skill in a throwaway project,
          with the files of --fixture, and sends each request --runs times.
          Uses your account; stops each run as soon as the answer is known and
          caps its cost (--budget). Isolated from your own skills unless
          --with-installed; your hooks stay off either way. When the skill is
          not called, says which tool or other skill was.
  report  Metrics from results recorded by hand with another agent: each item
          adds "triggered": bool or [bool, ...].

live and report save their results in <skill>/evals/results/trigger.json, where
relevance.py reads them, unless --out names another file.

A positive request passes when it triggers in at least half of its runs, a
negative one when it does not. Failed runs are reported apart, never counted
as "not triggered". Positive requests are rated in two groups: the direct ones
use the words of the skill, the indirect ones hardly any.

--variants compares other descriptions with the current one, leaving out those
that validate_skill.py would refuse. The best of them is called better only if
luck would give such a gap at most 5 % of the time. --split keeps a validation
part to choose and compare; a training part that does much better means that the
scope overlaps a neighbour's.

Exit codes: 0 all pass, 1 some fail (current description), 2 usage, missing CLI
or nothing usable to test, 3 too many failed runs.

Examples:
  python3 trigger_eval.py my-skill my-skill/evals/trigger_queries.json
  python3 trigger_eval.py my-skill queries.json --variants variants.json --split 0.6
  python3 trigger_eval.py my-skill queries.json --mode live --runs 3 --model haiku --out results.json
  python3 trigger_eval.py my-skill queries.json --mode live --with-installed --fixture small-project
  python3 trigger_eval.py my-skill recorded.json --mode report
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _agents as A  # noqa: E402
import _evidence  # noqa: E402
import _skilllib as L  # noqa: E402
import _stats  # noqa: E402
import _text as T  # noqa: E402

STATIC_MIN_SIM = 0.08   # below this cosine the description shares too little with the request (calibrated on 79 public skills)
CURRENT = "description actuelle"
NAME_RECALL = 0.5       # below, most requests share no word with the name
DIRECT, INDIRECT = "directe", "indirecte"
# A request is direct from this share of its content words in the name and description. Of the 14 positive requests of
# forgeron/evals (version 2.0.0), ten share 36 % or more and the four others 23 % or less: the limit sits in that gap.
DIRECT_SHARE = 0.3
MIN_INDIRECT = 4        # below, their rate says nothing
LOAD_FIRST = re.compile(r"\bbefore (?:looking|searching|opening|reading|exploring)\b|\bavant (?:de|d['’])\s?(?:chercher|fouiller|ouvrir|lire|explorer)\b", re.I)
MAX_CHANCE = 0.05       # a difference is proven when luck alone would give as much no more often than this...
MIN_CHANGED = 6         # ... which takes at least this many requests changing the same way
UNPROVEN = "différence non prouvée"
# With 12 training and 8 validation requests, luck alone makes such a gap about once in 20 times; more often with fewer.
OVERFIT_GAP, OVERFIT_MIN = 0.3, 8


# ----------------------------------------------------------------------------- data

def read_queries(path: Path, recorded: bool = False) -> list:
    """Load the requests, skipping unfilled template entries. Raises ValueError."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"fichier de requêtes illisible ({path}) : {exc}") from None
    if isinstance(data, dict):
        data = data.get("queries") or data.get("evals") or []
    out = []
    for i, q in enumerate(data if isinstance(data, list) else [], 1):
        if not isinstance(q, dict) or not isinstance(q.get("query"), str) or not isinstance(q.get("should_trigger"), bool):
            raise ValueError(f"demande {i} invalide : attendu {{\"query\": texte, \"should_trigger\": true ou false}}")
        if L.PLACEHOLDER_RE.search(q["query"]):
            continue
        if recorded:
            noted = q.get("triggered")
            runs = [{"true": True, "false": False}.get(str(r).strip().lower()) for r in (noted if isinstance(noted, list) else [noted])]   # bool("false") is True
            if not runs or None in runs:
                raise ValueError(f"demande {i} (« {L.plain(q['query'])[:60]} ») : « triggered » doit valoir true ou false, ou une liste de true et de false")
            q = {**q, "runs": runs}
        out.append(q)
    if not out:
        raise ValueError("aucune requête exploitable (les gabarits à compléter sont ignorés)")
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
    """Confusion counts and rates over the requests that have at least one valid run."""
    rs = [r for r in (results if indices is None else [results[i] for i in indices]) if r["rate"] is not None]
    tp = sum(r["should_trigger"] and r["rate"] >= 0.5 for r in rs)
    fn = sum(r["should_trigger"] and r["rate"] < 0.5 for r in rs)
    tn = sum(not r["should_trigger"] and r["rate"] < 0.5 for r in rs)
    fp = sum(not r["should_trigger"] and r["rate"] >= 0.5 for r in rs)

    def ratio(a, b):
        return round(a / b, 3) if b else None
    return {"n": len(rs), "tp": tp, "fn": fn, "tn": tn, "fp": fp,
            "accuracy": ratio(tp + tn, len(rs)), "accuracy_interval": _stats.wilson(tp + tn, len(rs)),
            "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn), "recall_interval": _stats.wilson(tp, tp + fn)}


def success(r: dict) -> float | None:
    """Share of the runs that did what was expected of this request, None when they all failed."""
    runs = [x for x in r.get("runs", [r["rate"]]) if x is not None]
    if not runs:
        return None
    share = sum(runs) / len(runs)
    return share if r["should_trigger"] else 1 - share


def compare_variant(current: dict, variant: dict, indices) -> dict:
    """Request by request, does the variant do better than the current description, beyond what luck would give?"""
    pairs = [(success(current["results"][i]), success(variant["results"][i])) for i in indices]
    gains = [after - before for before, after in pairs if None not in (before, after)]
    chance = _stats.sign_flip(gains)
    verdict = UNPROVEN if chance > MAX_CHANCE else "meilleure" if sum(gains) > 0 else "moins bonne"
    return {"variant": variant["label"], "requests": len(gains), "better": sum(g > 0 for g in gains), "worse": sum(g < 0 for g in gains),
            "chance": round(chance, 3), "verdict": verdict}


def overfits(train: dict, validation: dict) -> bool:
    """The training part is clearly better: the text was fitted to its requests, the scope itself is not distinct."""
    return min(train["n"], validation["n"]) >= OVERFIT_MIN and round(train["accuracy"] - validation["accuracy"], 3) >= OVERFIT_GAP


# ----------------------------------------------------------------------------- static

def static_eval(description: str, queries: list, competitors: list, top_k: int = 1, min_sim: float = STATIC_MIN_SIM) -> list:
    """Rank the description among `competitors` ({"name", "description"}) for each request."""
    tfidf = T.TfIdf([T.promised(d) for d in (description, *(c["description"] for c in competitors))])
    results = []
    for q in queries:
        qv = tfidf.vector(q["query"])
        own, *others = [T.TfIdf.cosine(qv, v) for v in tfidf.vectors]
        rank = 1 + sum(s > own for s in others)
        best = max(range(len(others)), key=others.__getitem__) if others else None
        results.append({
            "query": q["query"], "should_trigger": q["should_trigger"], "rate": float(own >= min_sim and rank <= top_k),
            "similarity": round(own, 3), "rank": rank,
            "best_competitor": None if best is None else competitors[best]["name"],
            "best_competitor_similarity": None if best is None else round(others[best], 3),
        })
    return results


def plain(text: str) -> str:
    """Cut names and file names into words, so that "release-notes" matches "release notes"."""
    return re.sub(r"[-_.]", " ", text)


def name_eval(name: str, queries: list, competitors: list, top_k: int, min_sim: float) -> dict:
    """Metrics of the same ranking when the agent sees nothing but the names."""
    return metrics(static_eval(plain(name), [{**q, "query": plain(q["query"])} for q in queries],
                               [{"name": c["name"], "description": plain(c["name"])} for c in competitors], top_k, min_sim))


def set_kinds(results: list, name: str, description: str) -> None:
    """Say whether each positive request uses the words of the skill ("directe") or hardly any ("indirecte")."""
    known = T.content_set(plain(f"{name} {description}"))
    for r in results:
        if r["should_trigger"]:
            words = T.content_set(plain(r["query"]))
            r["kind"] = DIRECT if words and len(words & known) / len(words) >= DIRECT_SHARE else INDIRECT


def missing_words(description: str, results: list, limit: int = 12) -> list:
    """Words of the missed positive requests that the description does not contain, most frequent first."""
    known = set(T.tokenize(description))
    count: Counter = Counter()
    for r in results:
        if r["should_trigger"] and not r["rate"]:
            count.update({word for stem, word in T.words(r["query"]).items() if len(word) > 3 and stem not in known})
    return [w for w, _ in sorted(count.items(), key=lambda t: (-t[1], t[0]))[:limit]]


def causes(description: str, results: list) -> list:
    """Why the requests that should start the skill leave it silent, as far as the texts tell. All of them: with one corrected, it often stays silent."""
    missed = [r["query"] for r in results if r["should_trigger"] and r["rate"] is not None and r["rate"] < 0.5]
    if not missed:
        return []
    out, names = [], {"fr": "français", "en": "anglais"}
    own, (asked, count) = T.language(description), Counter(map(T.request_language, missed)).most_common(1)[0]
    if own and asked != own:
        out.append(f"elle est en {names[own]}, et {count} demande{'s oubliées sont' if count > 1 else ' oubliée est'} en {names[asked]}")
    known = T.content_set(plain(description))
    if not any(T.content_set(plain(q)) & known for q in missed):
        out.append("aucun mot de ces demandes n'y figure")
    if not L.has_when_clause(description):
        out.append("elle ne dit pas quand utiliser le skill (« À utiliser quand… »)")
    return out


def competitors_from(entries: list, name: str, path: Path) -> list:
    seen, out = set(), []
    for e in entries:
        if e.name != name and e.description and (e.name, e.description) not in seen and os.path.realpath(e.path) != os.path.realpath(path):
            seen.add((e.name, e.description))
            out.append({"name": e.name, "description": e.description, "path": str(e.path)})
    return out


# ----------------------------------------------------------------------------- live

# A test must not set off the commands of the user, of a plugin or of a skill. Those of an administrator still run.
HOOKS_OFF = '{"disableAllHooks":true}'


class RunFailed(Exception):
    """The agent did not answer: no conclusion can be drawn from this run."""


def with_description(skill_md_text: str, new_desc: str) -> str:
    """SKILL.md text with its description replaced (written as a JSON string, valid YAML)."""
    fm, body, _ = L.split_frontmatter(skill_md_text)
    if fm is None:
        raise ValueError("en-tête introuvable : impossible de remplacer la description")
    out, skipping = [], False
    for ln in fm.split("\n"):
        if skipping and (ln.startswith((" ", "\t")) or not ln.strip()):
            continue
        skipping = ln.startswith("description:")
        out.append("description: " + json.dumps(new_desc, ensure_ascii=False) if skipping else ln)
    return "---\n" + "\n".join(out) + "\n---\n" + body


_LOADED_FILE = re.compile(r"(?:^|/)\.claude/(?:.*/)?([^/]+)/SKILL\.md$")


def chosen_skill(tool: str, args: dict) -> str:
    """Name of the skill that this tool call loads, "" for any other call.

    Opening a SKILL.md outside .claude is not a choice: the request may be about that file.
    """
    if tool == "Skill":
        return str(args.get("skill") or args.get("command") or "").strip().lstrip("/").split(" ")[0]
    opened = _LOADED_FILE.search(str(args.get("file_path", "")).replace("\\", "/")) if tool == "Read" else None
    return opened.group(1) if opened else ""


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stop the CLI and what it started (on Windows, `claude` may be a wrapper around node)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        proc.kill()
        proc.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run_once(cmd: list, query: str, name: str, project: Path, timeout: float, max_calls: int) -> dict | None:
    """None when the skill is among the first `max_calls` tool calls, else what the agent did instead:
    {"first_tool", "other_skill"}, each None when there is none. Raises RunFailed."""
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID")}
    group = {} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, cwd=project, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, **group)
        lines: queue.Queue = queue.Queue()

        def reader():
            for raw in proc.stdout:
                lines.put(raw)
            lines.put(None)
        thread = threading.Thread(target=reader, daemon=True)
        thread.start()

        def failure(default: str) -> RunFailed:
            err.seek(0)
            told = err.read().decode("utf-8", errors="replace").strip().split("\n")[-1]
            return RunFailed((told or default)[:200])
        try:
            try:
                proc.stdin.write(query.encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass  # the process died early: its error message is read below
            deadline, calls, instead = time.monotonic() + timeout, 0, {"first_tool": None, "other_skill": None}
            while True:
                try:
                    raw = lines.get(timeout=max(0.01, deadline - time.monotonic()))
                except queue.Empty:
                    raise RunFailed(f"pas de réponse en {timeout:g} s") from None
                if raw is None:
                    proc.wait(timeout=10)
                    raise failure(f"arrêt sans réponse (code {proc.returncode})")
                try:
                    ev = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "assistant":
                    for item in (ev.get("message") or {}).get("content") or []:
                        if isinstance(item, dict) and item.get("type") == "tool_use":
                            skill = chosen_skill(item.get("name", ""), item.get("input") or {})
                            if skill.split(":")[-1] in (name, L.folder_name(name)):
                                return None
                            calls += 1
                            instead["first_tool"] = instead["first_tool"] or item.get("name")
                            instead["other_skill"] = instead["other_skill"] or skill or None
                            if calls >= max_calls:
                                return instead
                elif ev.get("type") == "result":
                    if ev.get("is_error"):
                        raise RunFailed(str(ev.get("result") or ev.get("subtype") or "erreur de l'agent")[:200])
                    return instead
        finally:
            _kill_tree(proc)
            thread.join(timeout=5)
            proc.stdout.close()


def live_command(exe: str, args) -> list:
    cmd = [exe, "-p", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
           "--tools", "Skill,Read,Glob,Grep", "--strict-mcp-config", "--settings", HOOKS_OFF, "--max-budget-usd", f"{args.budget:g}"]
    if not args.with_installed:
        cmd += ["--setting-sources", "project"]
    if args.model:
        cmd += ["--model", args.model]
    return cmd


def refuse_installed_copy(name: str, root: Path, variants: list) -> None:
    """Claude Code prefers the user's own copy of a skill to the project's: stop if it differs from what is tested."""
    for e in A.installed_skills():
        if e.name == name and e.scope != "projet" and "claude-code" in e.agents and (variants or L.fingerprint(e.path) != L.fingerprint(root)):
            L.die(f"« {name} » est déjà installé ({e.path}) : Claude Code pourrait charger cette copie au lieu du texte à tester. "
                  "Remplace --with-installed par --competitors ~/.claude/skills, qui la laisse de côté.")


def _remove_folder(folder: Path) -> None:
    """On Windows a process that was just stopped can hold its working folder for a moment."""
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.25)


def live_eval(cmd: list, root: Path, name: str, description: str | None, queries: list, competitors: list, args) -> list:
    project, counted = Path(tempfile.mkdtemp(prefix="forgeron-trigger-")), A.skill_usage()
    try:
        try:
            if args.fixture:   # without its .claude folder: other skills, permissions or hooks would change the measure
                shutil.copytree(L.user_path(args.fixture), project, ignore=shutil.ignore_patterns(".claude", *L.IGNORED_DIRS), dirs_exist_ok=True)
            for c in ({"name": name, "path": root}, *competitors):
                folder = project / ".claude" / "skills" / L.folder_name(c["name"])
                if not folder.exists():
                    folder.mkdir(parents=True)   # the other files of a skill play no part in the choice
                    shutil.copyfile(L.find_skill_md(Path(c["path"])), folder / "SKILL.md")      # some are written "skill.md"
            if description is not None:
                md = project / ".claude" / "skills" / L.folder_name(name) / "SKILL.md"
                L.write_text(md, with_description(L.load_skill(md).raw, description))
        except (OSError, ValueError) as exc:
            L.die(f"copie dans le projet jetable impossible : {str(exc)[:300]}")
        outcomes: list = [[] for _ in queries]
        instead: list = [[] for _ in queries]

        def job(i: int):
            try:
                return i, run_once(cmd, queries[i]["query"], name, project, args.timeout, args.max_calls)
            except RunFailed as exc:
                return i, exc
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for i, got in pool.map(job, [i for i in range(len(queries)) for _ in range(args.runs)]):
                if isinstance(got, RunFailed):
                    print(f"essai sans réponse pour « {L.plain(queries[i]['query'])[:60]} » : {L.plain(got)}", file=sys.stderr)
                    outcomes[i].append(None)
                    continue
                outcomes[i].append(got is None)
                if got:
                    instead[i].append(got)
    finally:
        _remove_folder(project)
        try:
            A.set_tests_apart(counted)
        except OSError as exc:
            print(f"Attention : Claude Code a compté ces essais comme des usages, et ils n'ont pas pu être notés à part ({L.trouble(exc)}) : relevance.py les prendra pour un besoin.", file=sys.stderr)
    return [{**score_runs(q, runs), "instead": other} for q, runs, other in zip(queries, outcomes, instead)]


def missed_runs(results: list) -> dict:
    """In the runs of positive requests that did not call the skill, did another one take its place?"""
    others = [x["other_skill"] for r in results if r["should_trigger"] for x in r["instead"]]
    return {"other_skill": sum(o is not None for o in others), "no_skill": others.count(None)}


def searches_first(o: dict) -> bool:
    """In at least two missed runs the agent went to the files instead, and the description does not say to load the skill first."""
    missed = [x for r in o["results"] if r["should_trigger"] for x in r.get("instead", []) if not x["other_skill"]]
    return sum(x["first_tool"] in ("Glob", "Grep", "Read") for x in missed) >= 2 and not LOAD_FIRST.search(o["description"])


def score_runs(q: dict, runs: list) -> dict:
    valid = [r for r in runs if r is not None]
    return {"query": q["query"], "should_trigger": q["should_trigger"], "runs": runs, "errors": len(runs) - len(valid),
            "rate": round(sum(valid) / len(valid), 3) if valid else None}


def keep(root: Path, report: dict) -> str:
    """Save the measure where relevance.py reads it. One that proves nothing never replaces one that does, for the same description."""
    path, first, known = root / "evals" / "results" / "trigger.json", report["candidates"][0], _evidence.trigger_of(root)
    failed = _evidence.unproven(first["results"])
    if failed and known and str(known["candidates"][0].get("description")).split() == first["description"].split():
        return f"Non enregistré : {path} garde la mesure concluante de cette description."
    L.replace_text(path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return f"Enregistré : {path} ({'non concluant : il ne compte pas' if failed else 'lu par relevance.py'})"


# ----------------------------------------------------------------------------- output

def pct(x) -> str:
    return "—" if x is None else f"{x:.0%}"


def print_results(o: dict, test: list, verbose: bool) -> None:
    print(f"\n== {o['label']}")
    if verbose:
        for i, r in enumerate(o["results"]):
            if r["rate"] is None:
                tag = "??"
            else:
                tag = "OK" if (r["rate"] >= 0.5) == r["should_trigger"] else "FN" if r["should_trigger"] else "FP"
            extra = ""
            if "similarity" in r:
                extra = f" sim={r['similarity']:.2f} rang={r['rank']}"
                if tag in ("FN", "FP") and r["best_competitor_similarity"]:
                    extra += f" (meilleur concurrent : {r['best_competitor']} {r['best_competitor_similarity']:.2f})"
            elif r["rate"] is not None:
                valid = [x for x in r["runs"] if x is not None]
                extra = f" {sum(valid)}/{len(valid)}"
            marks = (" [validation]" if i in test else "") + (" [indirecte]" if r.get("kind") == INDIRECT else "")
            print(f"  {tag}  {'+' if r['should_trigger'] else '-'} {L.plain(r['query'])[:90]}{extra}{marks}")
    m = o["metrics"]
    low, high = m["recall_interval"]
    print(f"  Exactitude {pct(m['accuracy'])} · précision {pct(m['precision'])} · rappel {pct(m['recall'])} (entre {low:.0%} et {high:.0%})")
    print(f"  Déclenché à raison {m['tp']} · oublié {m['fn']} · muet à raison {m['tn']} · déclenché à tort {m['fp']}")
    direct, indirect = [metrics([r for r in o["results"] if r.get("kind") == k]) for k in (DIRECT, INDIRECT)]
    if direct["n"] or indirect["n"]:
        print(f"  Demandes reconnues : directes {pct(direct['recall'])} ({direct['n']}) · indirectes, presque sans les mots du skill, {pct(indirect['recall'])} ({indirect['n']})")
    missed = [x for r in o["results"] if r["should_trigger"] for x in r.get("instead", [])]
    if missed:
        others = dict.fromkeys(x["other_skill"] for x in missed if x["other_skill"])
        tools = dict.fromkeys(x["first_tool"] or "aucun" for x in missed if not x["other_skill"])
        print(f"  Essais manqués : un autre skill choisi {o['missed_runs']['other_skill']}{' (' + L.plain(', '.join(others)) + ')' if others else ''}"
              f" · aucun skill choisi {o['missed_runs']['no_skill']}{' (premier outil : ' + ', '.join(tools) + ')' if tools else ''}")
        if searches_first(o):
            print("  L'agent cherche d'abord dans les fichiers, et oublie le skill. Commence la description par "
                  "« Load this skill first whenever the user talks about …, before searching files or answering. » "
                  "(« À charger en premier dès que l'utilisateur parle de …, avant de chercher dans les fichiers ou de répondre. »), "
                  "avec les mots qu'il tape, pas le terme technique. Puis remesure, demandes voisines comprises.")
    if o["validation"]:
        print(f"  Entraînement {pct(o['train']['accuracy'])} ({o['train']['n']}) · validation {pct(o['validation']['accuracy'])} ({o['validation']['n']})")
        if o["overfit"]:
            print("  Périmètres qui se recouvrent : revois la frontière avec le skill voisin plutôt que le texte.")
    if o["causes"]:
        print(f"  Causes visibles dans la description, à corriger ensemble : {' · '.join(o['causes'])}")
    if o.get("missing_words"):
        print(f"  Mots des demandes oubliées absents de la description : {', '.join(o['missing_words'])}")
    if o["label"] == CURRENT and any("kind" in r for r in o["results"]) and sum(r.get("kind") == INDIRECT for r in o["results"]) < MIN_INDIRECT:
        print(f"  Moins de {MIN_INDIRECT} demandes indirectes : ajoutes-en, c'est là que les skills échouent.")
    if "name_only" in o:
        named = o["name_only"]
        vague = named["recall"] is not None and named["recall"] < NAME_RECALL
        advice = " ; s'il ne dit pas l'action et l'objet, change-le (write-release-notes, pas release)" if vague else ""
        print(f"  Nom seul (réglage par défaut de Codex) : rappel {pct(named['recall'])} · déclenché à tort {named['fp']}{advice}")


def print_comparison(c: dict, mode: str, validation: bool) -> None:
    advice = " À confirmer avec --mode live." if mode == "static" else ""
    if c["verdict"] == UNPROVEN:
        few = max(c["better"], c["worse"]) < MIN_CHANGED
        advice = " Ajoute des demandes de test" + (f" : il en faut au moins {MIN_CHANGED} qui changent dans le même sens." if few else ".")
    print(f"\nVariante la mieux placée : {c['variant']}. Face à la description actuelle : {c['verdict']}, "
          f"{c['better'] + c['worse']} demande(s){' de validation' if validation else ''} sur {c['requests']} changent de résultat "
          f"({c['better']} en mieux, {c['worse']} en moins bien).{advice}")


def parse_args():
    ap = argparse.ArgumentParser(
        description="Teste le déclenchement d'un skill sur des demandes positives et négatives.",
        epilog="Codes : 0 tout passe · 1 échecs · 2 usage, CLI absente ou rien d'utilisable à tester · 3 trop d'essais sans réponse. "
               "Le mode static n'est qu'une approximation lexicale.")
    ap.add_argument("skill", help="dossier du skill ou archive")
    ap.add_argument("queries", help="JSON : liste de {query, should_trigger} (+ triggered en mode report)")
    ap.add_argument("--mode", choices=("static", "live", "report"), default="static")
    ap.add_argument("--variants", help="JSON : liste de descriptions à comparer à l'actuelle")
    ap.add_argument("--split", type=float, default=1.0, help="part d'entraînement, ex. 0.6 (défaut 1 : pas de validation)")
    ap.add_argument("--seed", type=int, default=42, help="graine du découpage (défaut 42)")
    ap.add_argument("--competitors", nargs="*", default=None,
                    help="dossiers de skills concurrents (static : skills installés par défaut ; live : aucun par défaut)")
    ap.add_argument("--top-k", type=int, default=1, help="static : rang maximal pour compter un déclenchement (défaut 1)")
    ap.add_argument("--min-sim", type=float, default=STATIC_MIN_SIM, help=f"static : similarité minimale (défaut {STATIC_MIN_SIM})")
    ap.add_argument("--runs", type=int, default=3, help="live : essais par demande (défaut 3)")
    ap.add_argument("--workers", type=int, default=4, help="live : essais en parallèle (défaut 4)")
    ap.add_argument("--timeout", type=float, default=90, help="live : secondes par essai (défaut 90)")
    ap.add_argument("--budget", type=float, default=0.3, help="live : dépense maximale par essai, en dollars (défaut 0.3)")
    ap.add_argument("--max-calls", type=int, default=4, help="live : le skill doit être appelé dans les N premiers appels d'outils (défaut 4)")
    ap.add_argument("--model", help="live : modèle (haiku, sonnet, opus ou identifiant complet)")
    ap.add_argument("--fixture", help="live : dossier copié dans le projet jetable, sans son .claude, pour les demandes qui parlent de fichiers")
    ap.add_argument("--with-installed", action="store_true",
                    help="live : garde tes réglages et tes skills installés, au lieu d'un environnement isolé ; tes commandes automatiques (hooks) restent coupées")
    ap.add_argument("--dry-run", action="store_true", help="live : annonce les essais et le budget sans rien lancer")
    ap.add_argument("--out", help="enregistre le résultat JSON dans ce fichier (live et report : evals/results/trigger.json du skill par défaut)")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--quiet", action="store_true", help="n'affiche que les métriques")
    args = ap.parse_args()
    if not 0 < args.split <= 1:
        L.die("--split doit être supérieur à 0 et au plus égal à 1")
    if min(args.runs, args.workers, args.max_calls) < 1 or args.timeout <= 0 or args.budget <= 0:
        L.die("--runs, --workers, --max-calls, --timeout et --budget doivent être positifs")
    if args.fixture and not L.user_path(args.fixture).is_dir():
        L.die(f"dossier introuvable : {args.fixture}")
    return args


def refusal(description: str) -> str:
    """Why validate_skill.py would refuse this description (E022 to E024), "" if it would not."""
    if not description.strip():
        return "vide"
    if len(description) > L.DESCRIPTION_MAX:
        return f"{len(description)} caractères, {L.DESCRIPTION_MAX} au plus"
    return "elle contient « < » ou « > »" if re.search("[<>]", description) else ""


def load_variants(path: str | None) -> list:
    """[(label, description)] of the usable variants. The others are named on stderr, before anything is run."""
    if not path:
        return []
    try:
        vs = json.loads(L.user_path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"variantes illisibles : {exc}") from None
    if not isinstance(vs, list) or not vs or not all(isinstance(v, str) for v in vs):
        raise ValueError("--variants attend une liste JSON de textes")
    kept = []
    for i, v in enumerate(vs, 1):
        why = refusal(v)
        if why:
            print(f"variante {i} écartée : {why}", file=sys.stderr)
        else:
            kept.append((f"variante {i}", v))
    if not kept:
        raise ValueError("aucune variante utilisable : corrige-les, puis relance")
    return kept


def main() -> int:
    L.ensure_utf8_stdio()
    args = parse_args()
    try:
        root = L.open_skill(args.skill).resolve()
        sk = L.load_skill(root)
        if not sk.skill_md.exists():
            raise ValueError(f"SKILL.md introuvable dans {args.skill}")
        queries = read_queries(L.user_path(args.queries), recorded=args.mode == "report")
        variants = load_variants(args.variants) if args.mode != "report" else []
    except ValueError as exc:
        L.die(str(exc))
    train, test = split_queries(queries, args.split, args.seed)
    if args.competitors is not None:
        entries = A.discover(A.custom_roots(args.competitors))
    else:
        entries = A.installed_skills() if args.mode == "static" else []
    competitors = competitors_from(entries, sk.name, root)

    cmd: list = []
    if args.mode == "live":
        if args.with_installed:
            refuse_installed_copy(sk.name, root, variants)
        exe = shutil.which("claude")
        if exe is None and not args.dry_run:
            L.die("programme « claude » introuvable. Utilise --mode static, ou teste à la main avec ton agent puis --mode report.")
        cmd = live_command(exe or "claude", args)
        n = len(queries) * args.runs * (1 + len(variants))
        plural = "s" if len(queries) > 1 else ""
        notice = (f"{len(queries)} requête{plural} × {args.runs} essai(s) × {1 + len(variants)} description(s) = {n} exécution(s), "
                  f"au plus {n * args.budget:.2f} $ (chaque essai s'arrête dès que la réponse est connue)")
        if args.dry_run:
            print(notice)
            print(f"Commande : {shlex.join(cmd)}   (la demande passe par l'entrée standard)")
            return 0
        print(notice, file=sys.stderr)

    outputs = []
    for label, desc in [(CURRENT, sk.description), *variants]:
        if args.mode == "static":
            res = static_eval(desc, queries, competitors, args.top_k, args.min_sim)
        elif args.mode == "live":
            res = live_eval(cmd, root, sk.name, None if label == CURRENT else desc, queries, competitors, args)
        else:
            res = [score_runs(q, q["runs"]) for q in queries]
        set_kinds(res, sk.name, sk.description)
        fitted, kept = (metrics(res, train), metrics(res, test)) if test else (None, None)
        outputs.append({"label": label, "description": desc, "results": res, "metrics": metrics(res),
                        "train": fitted, "validation": kept, "overfit": bool(test) and overfits(fitted, kept),
                        "missing_words": missing_words(desc, res) if args.mode == "static" else [], "causes": causes(desc, res)})
        if args.mode == "live":
            outputs[-1]["missed_runs"] = missed_runs(res)
    if args.mode == "static":
        outputs[0]["name_only"] = name_eval(sk.name, queries, competitors, args.top_k, args.min_sim)

    def rank(o: dict) -> tuple:
        return (o["validation"] or o["metrics"])["accuracy"] or 0, o["metrics"]["accuracy"] or 0
    comparison = compare_variant(outputs[0], max(outputs[1:], key=rank), test or range(len(queries))) if variants else None
    report = {"skill": sk.name, "mode": args.mode, "model": args.model, "isolated": args.mode == "live" and not args.with_installed,
              "competitors": len(competitors), "split": args.split, "best": max(outputs, key=rank)["label"],
              "comparison": comparison, "candidates": outputs}
    if args.json:
        L.print_json(report)
    else:
        if args.mode == "static":
            print(f"Mode static (approximation lexicale, pas une preuve) : {len(competitors)} skill(s) concurrent(s).")
        elif args.mode == "live" and not competitors and not args.with_installed:
            print("Mode live, meilleur cas : skill seul ; relance avec --with-installed pour ta vraie installation.")
        for o in outputs:
            print_results(o, test, not args.quiet)
        if comparison:
            print_comparison(comparison, args.mode, bool(test))
        if args.mode == "static":
            skill, asked = (f'"{x}"' if " " in str(x) else x for x in (args.skill, args.queries))
            print(f"\nVrai essai, à lancer avec l'accord de l'utilisateur (il coûte des tokens, --dry-run dit combien) : trigger_eval.py {skill} {asked} --mode live --runs 3 --with-installed")
    # after the results, which may have been paid for: a file that cannot be written must not hide them
    if args.out:
        L.write_text(L.user_path(args.out), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    elif args.mode != "static" and L.user_path(args.skill).suffix.lower() not in (".skill", ".zip"):
        print(keep(root, report), file=sys.stderr if args.json else sys.stdout)
    if _evidence.unproven([r for o in outputs for r in o["results"]]):
        print("Trop d'essais sans réponse : résultat non concluant.", file=sys.stderr)
        return 3
    m = outputs[0]["metrics"]
    return 0 if m["fn"] == 0 and m["fp"] == 0 else 1


if __name__ == "__main__":
    L.run(main)
