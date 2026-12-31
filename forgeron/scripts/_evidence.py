"""What proves that a skill works: tests, measures, sources (standard library only).

Grades: A gain proven on the current version, B tests ready but no proven gain,
C partial tests, D nothing, ? an installed copy whose tests are out of reach.
Shared by lint_quality.py and relevance.py. Not meant to be run directly.
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

import _skilllib as L
import _yaml

GRADES = {"A": "gain mesuré sur la version actuelle", "B": "tests prêts, gain pas encore mesuré", "C": "tests partiels", "D": "aucun test", "?": "preuves inconnues dans une copie installée"}
# How well a verdict settles the question. Any other one ("non concluant") does not.
SETTLES = {"gain": 2, "régression": 2, "déjà acquis": 2, "aucun gain": 2, "échec des deux côtés": 2, "gain probable": 1, "régression probable": 1}
MIN_CASES, MIN_QUERIES = 3, 5
MAX_FAILED = 0.2     # above this share of failed runs, a trigger measure proves nothing
NO_CASES = {"results", "mocks", "files", "node_modules"}   # folders of evals/ that hold something else


read_json = L.read_json


def _table(data, key: str) -> dict:
    """data[key] when it is an object. These files are also written by hand, by other tools and by strangers."""
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    """A list, or the only item, written without its brackets."""
    return value if isinstance(value, list) else [value] if value and isinstance(value, str) else []


@dataclass
class Evidence:
    cases: int = 0               # test cases with a real prompt
    with_checks: int = 0         # ... that say what a good result is
    positives: int = 0           # requests that must trigger
    negatives: int = 0           # requests that must not
    benchmark: dict | None = None    # with and without the skill
    stale: bool = False          # measured on another version of the skill, or nobody knows on which one
    versus_old: bool = False     # compared with its previous version, which does not tell whether it helps
    trigger: dict | None = None  # live or recorded trigger results
    sources: int = 0
    facts: int = 0
    unsourced: int = 0
    origin: str = ""             # of an installed copy, when it no longer tells where the tests are
    folder: Path | None = None   # the one that holds these tests: not an installed copy, but its source

    @property
    def verdict(self) -> str:
        return L.plain(_table(self.benchmark, "forgeron").get("verdict") or "")

    @property
    def gain(self):
        return _table(_table(self.benchmark, "forgeron"), "paired").get("gain")

    @property
    def grade(self) -> str:
        if self.verdict == "gain" and not self.stale:
            return "A"
        if self._probable or self.with_checks >= MIN_CASES and min(self.positives, self.negatives) >= MIN_QUERIES:
            return "B"
        return "C" if self.cases or self.positives or self.negatives else "?" if self.origin else "D"

    @property
    def _probable(self) -> bool:
        return self.verdict == "gain probable" and not self.stale

    @property
    def meaning(self) -> str:
        if self._probable:
            return "gain probable, à confirmer sur des cas gardés pour la fin"
        return f"mesuré sur la version actuelle : {self.verdict}" if self.verdict and not self.stale and self.grade != "A" else GRADES[self.grade]

    @property
    def measured_with(self) -> str:
        """Agent and model of the benchmark: its verdict holds for them only."""
        meta = _table(self.benchmark, "metadata")
        return " + ".join(L.plain(meta[k]) for k in ("executor_agent", "executor_model") if meta.get(k))

    def missing(self) -> list:
        """What to do next to get better evidence, most useful first."""
        if self.grade == "?":
            return [f"une copie n'emporte pas ses tests, et son origine ({self.origin}) ne permet pas de les retrouver : juge plutôt le dossier où tu travailles sur ce skill"]
        out = []
        if self.with_checks < MIN_CASES:
            out.append(f"{self.with_checks} cas de test avec affirmations vérifiables (vise au moins {MIN_CASES}, evals/evals.json)")
        if min(self.positives, self.negatives) < MIN_QUERIES:
            out.append(f"{self.positives} demande(s) positive(s) et {self.negatives} négative(s) pour le déclenchement (vise au moins {MIN_QUERIES} de chaque)")
        if self.stale:
            out.append("mesure périmée : le skill a été modifié depuis, ou rien ne dit quelle version elle a mesurée. Relance les cas (eval_kit.py prepare), pas seulement benchmark.py")
        elif not self.benchmark:
            out.append(f"{'comparé seulement à son ancienne version' if self.versus_old else 'gain jamais mesuré'} : exécute les cas avec et sans le skill, puis benchmark.py --skill")
        if self.unsourced:
            out.append(f"{self.unsourced} fait(s) sans source dans sources.json")
        elif not self.sources:
            out.append("aucune source consignée (sources.py add)")
        return out

    def to_dict(self) -> dict:
        return {"grade": self.grade, "meaning": self.meaning, "cases": self.cases, "cases_with_checks": self.with_checks,
                "positive_queries": self.positives, "negative_queries": self.negatives, "benchmark_verdict": self.verdict or None, "gain": self.gain, "measured_with": self.measured_with or None,
                "stale": self.stale, "sources": self.sources, "facts": self.facts, "facts_without_source": self.unsourced, "missing": self.missing()}


def _filled(text) -> bool:
    return isinstance(text, str) and bool(text.strip()) and not L.PLACEHOLDER_RE.search(text)


@dataclass
class Case:
    """One test, from evals.json or from a case folder of "claude plugin eval"."""
    name: str                                    # folder name in the workspace
    id: str
    prompt: str
    expected: str = ""
    files: list = field(default_factory=list)    # as written, relative to the skill
    checks: list = field(default_factory=list)   # statements to verify
    folder: Path | None = None
    holdout: bool = False                        # kept for the final measure, never used to correct the skill
    converted: str = ""                          # case folder that "eval_kit.py convert" makes from an evals.json entry

    @property
    def ready(self) -> bool:
        return _filled(self.prompt)


def slug(text) -> str:
    """The published naming rule: 8 words, a-z and 0-9 only, 48 characters."""
    words = " ".join(str(text if text is not None else "").lower().split()[:8])
    return re.sub(r"[^a-z0-9]+", "-", words)[:48].strip("-")


def case_name(skill_name: str, entry: dict, index: int) -> str:
    """Folder name of an evals.json entry, the same in every tool that converts it."""
    label = slug(entry.get("eval_name", entry.get("name"))) or slug(entry.get("id")) or f"{index + 1:03}"
    return f"{slug(skill_name) or 'eval'}-{label}"


def label_of(data: dict, root: Path) -> str:
    """Tag of the converted cases, and first part of their folder names."""
    return slug(data.get("skill_name")) or slug(L.load_skill(root).name) or "eval"


def _free(name: str, taken: dict) -> str:
    """This name, or the same with -2, -3… when another case has it, whatever the capitals. `taken`: {name: last number tried}."""
    free, key = name, name.lower()
    while free.lower() in taken:
        taken[key] += 1
        free = f"{name}-{taken[key]}"
    taken[free.lower()] = 1
    return free


# Written by skill-creator when a case has no assertion yet: it only lets the CLI load the case.
_PLACEHOLDER_GRADER = re.compile(r"^(?:The result matches this description:|The response completes the task the prompt asks for\.)")
INPUTS_LINE = re.compile(r"\nInput files: .+$")


def is_case_folder(folder: Path) -> bool:
    return any((folder / x).exists() for x in ("prompt.md", "case.yaml", "graders"))


def case_folders(root: Path) -> list:
    """Every case folder of evals/. A folder that is not a case may group some; a folder inside a case belongs to it."""
    found, top = [], root / "evals"
    for here, folders, _ in L.walk(top):
        case = here != top and is_case_folder(here)
        if case:
            found.append(here)
        folders[:] = [] if case or here.name in NO_CASES else [d for d in folders if not d.startswith(".") and not L.is_link(here / d)]
    return sorted(found)


def _folder_case(root: Path, folder: Path) -> Case:
    try:
        meta = _yaml.parse_yaml(L.read_text(folder / "case.yaml") or "")
    except _yaml.YamlError:
        meta = {}
    front, body, _ = L.split_frontmatter(L.read_text(folder / "prompt.md") or "")
    body = body.strip() or str(_table(meta, "execution").get("prompt") or "").strip()
    try:
        tags = _yaml.parse_yaml(front or "").get("tags")
    except _yaml.YamlError:
        tags = None
    graders = [L.split_frontmatter(L.read_text(g) or "")[1].strip() for g in sorted((folder / "graders").glob("*.md"))]
    for g in _list(meta.get("graders")):
        if isinstance(g, dict):
            graders.append(str(g.get("criteria") or ", ".join(f"{k}: {v}" for k, v in g.items() if k not in ("weight", "arm"))))
    data = folder / "files"
    ident = L.plain(folder.relative_to(root / "evals").as_posix())
    return Case(ident.replace("/", "-"), ident, INPUTS_LINE.sub("", "\n" + body).strip(),
                expected=str(meta.get("expected_outcome") or "").strip(), files=[p.relative_to(root).as_posix() for p in sorted(data.rglob("*")) if p.is_file()] if data.is_dir() else [],
                checks=[g for g in graders if _filled(g) and not _PLACEHOLDER_GRADER.match(g)], folder=folder, holdout="holdout" in (tags if isinstance(tags, list) else [tags]))


def load_cases(root: Path) -> list:
    """Every test of a skill, each with a folder name of its own. A case folder made from an evals.json entry is not counted twice."""
    out, names, converted = [], {}, {}
    data = read_json(root / "evals" / "evals.json")
    entries = [c for c in _list(data.get("evals")) if isinstance(c, dict)] if isinstance(data, dict) else []
    label = label_of(data, root) if entries else ""
    for i, c in enumerate(entries):
        checks = [a.get("text") if isinstance(a, dict) else a for a in _list(c.get("assertions")) or _list(c.get("expectations"))]
        ident = L.plain(c.get("id", i + 1))
        out.append(Case(_free(slug(c.get("eval_name") or ident) or f"{i + 1:03}", names), ident, str(c.get("prompt") or ""), str(c.get("expected_output") or ""),
                        [str(f) for f in _list(c.get("files"))], [a for a in checks if _filled(a)], holdout=c.get("holdout") is True, converted=_free(case_name(label, c, i), converted)))
    asked = {" ".join(c.prompt.split()) for c in out if c.ready}
    for case in (_folder_case(root, f) for f in case_folders(root)):
        if case.id not in converted and " ".join(case.prompt.split()) not in asked:     # the second test sees a case renamed since
            case.name = _free(case.name, names)
            out.append(case)
    return out


def tests_in(root: Path) -> Evidence:
    """The tests that this folder holds, counted."""
    cases = [c for c in load_cases(root) if c.ready]
    wanted = [q.get("should_trigger") for q in _list(read_json(root / "evals" / "trigger_queries.json")) if isinstance(q, dict) and _filled(q.get("query"))]
    return Evidence(len(cases), sum(bool(c.checks) for c in cases), sum(w is True for w in wanted), sum(w is False for w in wanted), folder=root)


def outputs(run: Path, onerror=L.unreadable) -> list:
    """[(relative path, path)] of what a run left in outputs/: files, empty folders, and links wherever they lead. A folder that cannot be read stops all, or goes to `onerror`."""
    folder, found = run / "outputs", []
    if L.is_link(folder):
        return [(folder.name, folder)]
    for here, folders, names in L.walk(folder, onerror) if os.path.lexists(folder) else ():
        links = [d for d in folders if L.is_link(here / d)]
        folders[:] = [d for d in folders if d not in links]
        found += [here / n for n in links + names if L.is_link(here / n) or stat.S_ISREG((here / n).stat().st_mode)]          # a named pipe would wait for ever
        found += [here] if here != folder and not links + folders + names else []
    return sorted((p.relative_to(folder).as_posix(), p) for p in found)


def workspace_of(sk: L.Skill) -> Path:
    """Where the copies and the runs of a skill are kept, beside it."""
    return sk.root.parent / f"{L.folder_name(sk.name or sk.root.name)}-workspace"


def _mark(made: dict) -> str:
    """Which mark ties these runs to a version of the skill. An older measure only has the fingerprint."""
    return "tested_mark" if made.get("tested_mark") else "fingerprint"


def is_current(made: dict, root: Path) -> bool:
    """Were these runs made with the skill as it is now? A new version number or a line in the changelog does not count as a change."""
    return made.get(_mark(made)) == getattr(L, _mark(made))(root)


def _latest(paths: list, root: Path) -> tuple:
    """(the measure with and without the skill that counts, is there one against its previous version?)
    The last one that settles the question for the text as it is; else the last one of this text; else the last one."""
    found = [(d, _table(d, "metadata"), p.stat().st_mtime_ns) for p in paths if isinstance(d := read_json(p), dict)]
    alone = [t for t in found if _table(t[0], "forgeron").get("baseline") != "old_skill"]
    now = {mark: getattr(L, mark)(root) for mark in {_mark(made) for _, made, _ in alone}}      # each reads the whole skill: once is enough

    def rank(t):
        data, made, saved = t
        current = made.get(_mark(made)) == now[_mark(made)]
        return current, current and SETTLES.get(str(_table(data, "forgeron").get("verdict")), 0), str(made.get("timestamp", "")), saved
    return max(alone, key=rank, default=(None,))[0], len(alone) < len(found)


def unproven(results: list) -> bool:
    """A request without any answer, or too many failed runs: this trigger measure proves nothing."""
    runs = [x for r in results for x in r.get("runs", [])]
    return any(r["rate"] is None for r in results) or runs.count(None) > MAX_FAILED * len(runs)


def trigger_of(root: Path) -> dict | None:
    """The trigger measure that this folder holds, if it proves something. trigger_eval.py saves it either way."""
    data = read_json(root / "evals" / "results" / "trigger.json")
    try:
        results = data["candidates"][0]["results"]
        return data if data["mode"] in ("live", "report") and results and not unproven(results) else None
    except (TypeError, KeyError, IndexError, AttributeError):       # written by something else
        return None


def _places(root: Path) -> tuple:
    """(folders that may hold the evidence of a skill, the origin that tells nothing or "").
    An installed copy comes without its tests: they are in the folder that its receipt names, as long as both hold the same text."""
    receipts, places = read_json(Path.home() / ".forgeron" / "installed.json"), [root]
    while receipt := _table(receipts, os.path.realpath(places[-1])):
        source = Path(str(receipt.get("source")))
        try:
            same = not L.is_remote(source) and source not in places and L.find_skill_md(source) and L.tested_mark(source) == L.tested_mark(root)
        except (OSError, ValueError):
            same = False
        if not same:
            return places, L.plain(source)
        places.append(source)
    return places, ""


def collect(root: Path) -> Evidence:
    root = Path(root)
    places, origin = _places(root)
    e = next((t for t in map(tests_in, places) if t.cases or t.positives or t.negatives), Evidence(origin=origin))
    e.benchmark, e.versus_old = _latest([p for place in places for p in (*(place / "evals" / "results").glob("**/benchmark*.json"), *workspace_of(L.load_skill(place)).glob("iteration-*/benchmark.json"))], root)
    e.stale = bool(e.benchmark) and not is_current(_table(e.benchmark, "metadata"), root)
    e.trigger = next(filter(None, map(trigger_of, places)), None)
    ledger = read_json(root / "sources.json")
    if isinstance(ledger, dict):
        e.sources = len(_list(ledger.get("sources")))
        known = {str(s["id"]) for s in _list(ledger.get("sources")) if isinstance(s, dict) and s.get("id")}
        cited = [f.get("sources") for f in _list(ledger.get("facts")) if isinstance(f, dict)]
        e.facts, e.unsourced = len(cited), sum(known.isdisjoint(map(str, x if isinstance(x, list) else [x])) for x in cited)     # as "sources.py check" does (R004)
    return e
