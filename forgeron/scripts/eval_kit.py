#!/usr/bin/env python3
"""Check the tests of a skill, prepare their runs, follow them, convert them.

  check     problems in evals.json, in case folders and in trigger_queries.json
  snapshot  copy the current version before changing it, to compare old and new
  prepare   one folder per run, with a prompt ready to hand to a fresh agent;
            cases marked "holdout": true wait for prepare --final, and
            --only without_skill comes before the skill is written
  status    which runs are missing or set aside, which gradings are doubtful
  blind     anonymous A/B copies of the results, for a judge who must not know
            which version made them; the key stays in the iteration folder
  reveal    count the votes of the judges (verdict.json in each A/B folder),
            one per case, twin cases together
  convert   evals.json into the case folders read by "claude plugin eval"

The workspace is <skill>-workspace/, next to the skill, in the layout of
Anthropic's skill-creator. The prompt of a run never shows the statements it
will be graded on. A copy of the skill never holds what a link brings from
elsewhere. This script starts no agent and costs nothing.

Codes of check. Errors: T001 unreadable file, T002 empty request, T003 input
file missing, T004 id used twice, T011 folder refused by "claude plugin eval",
T021 same request with opposite answers. Warnings: T005 too few cases, T006
nothing to verify, T007 vague statement, T008 or T023 request that names the
skill, T009 statement that repeats the request, T010 twin cases, T012 statement
that recites the skill, T020 too few requests, T021 same request twice, T022
negative requests too easy. Remarks: T013 no case kept for the final measure,
T014 statements about the course of a run, that its result does not show.

Exit codes: 0 done, 1 problems found or runs missing, 2 usage. Warnings fail
with check --strict only, a remark never does.

Examples:
  python3 eval_kit.py check my-skill
  python3 eval_kit.py snapshot my-skill
  python3 eval_kit.py prepare my-skill --only without_skill    # makes iteration-1
  python3 eval_kit.py prepare my-skill                         # iteration-2
  python3 eval_kit.py status my-skill-workspace/iteration-2
  python3 eval_kit.py blind my-skill-workspace/iteration-2
  python3 eval_kit.py reveal my-skill-workspace/iteration-2
  python3 eval_kit.py prepare my-skill --baseline old_skill    # iteration-3
  python3 eval_kit.py prepare my-skill --final                 # iteration-4
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import random
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _agents as A  # noqa: E402
import _evidence as E  # noqa: E402
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402
import _stats  # noqa: E402
import _yaml  # noqa: E402
import benchmark  # noqa: E402

RESERVED = {"results", "mocks", "node_modules", "files", "true", "false", "null"}
# https://code.claude.com/docs/en/plugin-evals: an unknown key stops the case from loading
SETTINGS = {"schema_version", "name", "description", "tags", "plugins", "runs", "expected_outcome", "model", "max_turns", "timeout_seconds",
            "allowed_tools", "disallowed_tools", "append_system_prompt", "env", "artifact_publish"}
MORE_CASES = "mieux vaut 8 cas différents qu'un cas répété ; 3 essais seulement pour un cas instable"   # arXiv 2606.00920v2
VARY = "Varie la situation : entrée incomplète, autre langue, cas limite"
TOOLS = "[Read, Glob, Grep, Skill, Write, Edit, Bash]"
GRADER = "---\ntype: llm\nfocus: {}\nweight: 1\n---\n\n{}\n"
SKILL_CALLED = r"""---
type: tool_used
tool: Skill
input_match: '"skill"\s*:\s*"(?:[\w-]+:)?{}"'
arm: with-only
---
"""   # free, and out of the score
PLACE_FILES = '#!/usr/bin/env bash\nset -eu\ncp -R "$(dirname "$0")/files/." .\n'

_VAGUE = re.compile(
    r"\b(?:(?:de )?(?:bonne |haute )?qualité|correcte?s?|correctement|pertinente?s?|approprié\w*|adaptée?s?|claire?s?|lisibles?|compl[eè]te?s?|professionnel\w*|satisfaisante?s?|"
    r"bien (?:écrite?s?|faite?s?|structurée?s?|formatée?s?|présentée?s?)|good|high[- ]quality|appropriate(?:ly)?|correct(?:ly)?|relevant|clear(?:ly)?|readable|complete|professional|nice|reasonable|"
    r"well[- ](?:written|structured|formatted|done))\b", re.I)
# The course of the run: what was read, launched or asked, and what was left alone (a change that was made shows in the result).
_ACT = r"(?:(?:lanc|exécut|appell?|consult|test|demand|pos|déclench)[eé]|ouv(?:re|ert)|(?:re)?l(?:it|ue?s?)\b|attend\b|s['’]arrête|suit\b)"
_CHANGE = r"(?:modifi|supprim|effac|déplac|publi|envo[iy]|install|cré|touch)[eé]"
_ACT_EN = r"(?:run|read|called|executed|opened|dispatched|asked|invoked|loaded|tested|launched)\b"
_CHANGE_EN = r"(?:modif(?:y|ies|ied)|(?:chang|delet|remov|mov|creat)e[sd]?|(?:publish|push|touch)(?:e[sd])?|sen(?:ds?|t)|install(?:s|ed)?)\b"
_AGENT = r"\b(?:agent|assistant|claude) "
_COURSE = re.compile(
    rf"\b(?:a|ont) (?:[\w'’]+ )?été (?:\w+ )?{_ACT}"
    rf"|\bn(?:e |['’])(?:(?:a|ont) (?:\w+ )?été (?:\w+ )?(?:{_CHANGE}|écrit)|(?:est|sont) (?:\w+ )?(?:{_ACT}|{_CHANGE}))"
    rf"|{_AGENT}(?:ne |n['’])?(?:a )?(?:\w+ )?{_ACT}"
    rf"|{_AGENT}n(?:e |['’])(?:a )?(?:\w+ )?{_CHANGE}"
    r"|\b(?:sans (?:demander|attendre|que l['’]utilisateur)|without (?:asking|waiting))\b"
    rf"|\b(?:was|were|been) (?:\w+ )?{_ACT_EN}|\b(?:is|are) (?:\w+ )?(?:dispatched|asked|invoked)\b"
    rf"|\b(?:(?:no|nothing|never|not)\b[^.;]{{0,60}}\b(?:was|were|been|is|are)|(?:was|were|is|are)(?:n['’]t| not| never)) (?:\w+ )?(?:{_ACT_EN}|{_CHANGE_EN})"
    rf"|{_AGENT}(?:(?:does|did)(?:n['’]t| not) |never |first |only )?(?:asks?|reads?|runs?|calls?|opens?|waits?|stops?|tests?|launch(?:es)?|follows?)\b"
    rf"|{_AGENT}(?:(?:does|did)(?:n['’]t| not)|never) (?:\w+ )?{_CHANGE_EN}"
    r"|\b(?:appel|requête|call|request)s?\b[^.;]{0,30}\b(?:été (?:fait|effectu)|(?:was|were|is|are) made\b)"
    rf"|{_AGENT}[^.;]{{0,20}}\b(?:utilis\w+|use[sd]?) [^.;]{{0,20}}\b(?:outil|commande|script|tool|command)s?\b", re.I)
_SHOWS = re.compile(r"(?:modifi|supprim|effac|déplac|cré|touch|demand|pos)[eé]|écrit|attend|arrête|\b(?:modif\w+|(?:chang|delet|remov|mov|creat)e[sd]?|touch(?:e[sd])?|ask(?:s|ed)?|waits?|stops?)\b", re.I)   # a file or the answer shows it
_TELLS = re.compile(r"\b(?:skill|fichier|réponse|description|\w[\w-]*\.(?:md|json|txt|ya?ml)|file|answer)\b[^.;:]{0,30}\b(?:gard|cont(?:ien|ain)|di(?:t|sent)\b|(?:impos|demand|interdi|indiqu|précis|repren|expliqu|rappell)\w*|keeps?\b|says?\b|tells?\b|states?\b|requires?\b|forbids?\b)", re.I)   # what follows is what a text says
_ASKS_FIRST = re.compile(r"\b(?:confirmation|accord|approval|asks?|(?:est|sont) (?:posé|demandé)e?s?)\b[^.;]{0,40}\b(?:avant|before)\b", re.I)
# A script that measures the result (« passe check.py sans erreur ») is a ruler, not a lesson.
_MEASURED = re.compile(r"\b(?:pass(?:e|es|ent)|sans erreur|(?:0|aucune|zéro|no|zero) (?:erreur|error)s?|ne (?:signale|trouve|relève)\w*|(?:exits?|returns?|renvoie|sort)\b.{0,12}\b0|(?:reports?|finds?) (?:no|nothing))\b", re.I)
_USES_SKILL = re.compile(
    r"(?<!to )\b(?:utilis(?:e|ent|é)|sui(?:t|vent|vi)|appliqu(?:e|ent|é)|respect(?:e|ent|é)|consult(?:e|é)|charg(?:e|é)|déclench(?:e|é)|invoqu(?:e|é)|appel(?:le|é)|lit|lu|ouv(?:re|ert)"
    r"|use[sd]?|follow(?:s|ed)?|appl(?:y|ies|ied)|load(?:s|ed)?|trigger(?:s|ed)?|invoke[sd]?|reads?|consult(?:s|ed))\b[^.;:,]{0,40}?\b(?:(?:le|ce|du|au|the|this) (?:[\w-]+ )?skill\b|SKILL\.md)"
    r"|(?<!quand )(?<!when )\b(?:le|ce|the|this) (?:[\w-]+ )?skill(?: [\w-]+)? (?:n['’])?(?:a (?:\w+ )?été|est|is|was|has been) (?:\w+ )?"
    r"(?:utilis|suivi|lu\b|charg|déclench|invoqu|appel|consult|used|followed|loaded|read\b|triggered|invoked|applied)"
    r"|\b(?:selon|d['’]après|according to|per) (?:le |ce |the |this )?skill\b", re.I)


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------

def _names_the_skill(text: str, name: str) -> bool:
    called = re.search(rf"(?:\bskill\s+[«\"'`]?|[/$@]){re.escape(name)}\b", text, re.I)
    return bool(called or "-" in name and re.search(rf"\b{re.escape(name)}\b", text, re.I))


def _own_scripts(root: Path) -> list:
    """Names of the skill's scripts. Files of assets/ are models to copy: their name may appear in a result."""
    return sorted({p.name for rel, p in L.iter_skill_files(root) if p.suffix.lower() in L.CODE_EXTENSIONS and not rel.startswith(("evals/", "assets/"))})


def _script_in(text: str, scripts: list) -> str:
    return next((n for n in scripts if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text)), "")


def _own_titles(body: str) -> list:
    """Titles the skill made up. A known name (Keep a Changelog) or a part of the result shown in a model comes back in the text."""
    parts = L.sections(body)
    text = "\n".join(s.text for s in parts)
    titles = {re.sub(r"^[^A-Za-zÀ-ÿ]+", "", s.title) for s in parts if s.level > 1}
    return sorted(t for t in titles if len(t.split()) > 1 and t[0].isupper() and t not in text)


def _is_cited(title: str, text: str) -> bool:
    """Two words may be there by chance: they must be quoted or announced as a title."""
    if len(title.split()) > 2:
        return title in text[1:]
    return bool(re.search(rf"(?:[«\"'`“]\s?|\b(?:section|partie|étape|règle|phase|step|rule) ){re.escape(title)}(?!\w)", text))


def _recited(statement: str, given: str, scripts: list, titles: list) -> str:
    """What a statement copies from the skill and nobody can guess without it, or ""."""
    script = _script_in(statement, scripts)
    if script and script not in given and (_COURSE.search(statement) or not _MEASURED.search(statement)):
        return f"son script {script}"
    title = next((t for t in titles if t not in given and _is_cited(t, statement)), "")
    if title:
        return f"son titre « {title} »"
    return "son utilisation" if _USES_SKILL.search(statement) else ""


def _source_of(root: Path, rel: str) -> Path | None:
    """The input file named by a case, or None when it is missing or outside the skill."""
    for base in (root, root / "evals", root / "evals" / "files"):
        path = L.named_file(base, rel)
        if path and path.is_file() and root.resolve() in path.resolve().parents:
            return path.resolve()
    return None


def _inputs(root: Path, case: E.Case) -> dict:
    """{path shown to the agent: input file}. A file keeps its place under evals/files/, another one takes the shortest end of its path that is free."""
    homes = [root / "evals" / "files", *([case.folder / "files"] if case.folder else [])]
    files = dict.fromkeys(filter(None, (_source_of(root, f) for f in case.files)))
    shown = {f: f.relative_to(h).as_posix() for h in homes for f in files if h in f.parents}
    taken = {name.lower() for name in shown.values()}
    for f in files:
        if f not in shown:
            shown[f] = next(name for n in range(1, len(f.parts)) if (name := "/".join(f.parts[-n:])).lower() not in taken)
            taken.add(shown[f].lower())
    return {shown[f]: f for f in files}


def _files_mark(root: Path, case: E.Case) -> str:
    """The same for two cases that give the same contents, whatever the names. The same request on another file is another case."""
    given = sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in _inputs(root, case).values())
    return hashlib.sha256("".join(given).encode()).hexdigest()[:16] if given else ""


def _twins(names: list, asked: list) -> tuple:
    """({case: the earlier one it repeats}, [what to say of them]), as benchmark.py counts them."""
    twins, said = benchmark.repeats(names, asked)
    return twins, [f"{said}. {VARY}"] if said else []


def _check_folder(folder: Path) -> list:
    """What would stop "claude plugin eval" from loading a case folder."""
    out = []
    if not re.fullmatch(r"[a-z][a-z0-9-]*", folder.name) or folder.name in RESERVED:
        out.append("nom de dossier refusé (minuscules, chiffres et tirets, une lettre d'abord, aucun nom réservé)")
    front = L.split_frontmatter(L.read_text(folder / "prompt.md") or "")[0]
    inline: list = []
    for path, text in ((folder / "prompt.md", front), (folder / "case.yaml", L.read_text(folder / "case.yaml"))):
        try:
            data = _yaml.parse_yaml(text) if text else {}
        except _yaml.YamlError as exc:
            out.append(f"{path.name} illisible : {exc}")
            continue
        if path.name == "prompt.md":
            unknown = sorted(set(data) - SETTINGS)
            if unknown:
                out.append(f"réglage(s) inconnu(s) dans prompt.md : {', '.join(unknown)}")
        elif text:
            if not isinstance(data.get("schema_version"), str):
                out.append('schema_version doit être un texte : "1.1", avec les guillemets')
            if data.get("name") != folder.name:
                out.append("le champ name de case.yaml doit reprendre le nom du dossier")
            inline = data["graders"] if isinstance(data.get("graders"), list) else []
    graders = sorted((folder / "graders").glob("*.md"))
    if not graders and not inline:
        out.append("aucune vérification dans graders/")
    bare = [g.name for g in graders if not re.search(r"^type\s*:", L.split_frontmatter(L.read_text(g) or "")[0] or "", re.M)]
    if bare:
        out.append(f"bloc de réglages (type: llm…) manquant : {', '.join(bare)}")
    return out


def check_cases(sk: L.Skill) -> list:
    root, name, out = sk.root, sk.name, []

    def report(code: str, severity: str, message: str, hint: str, file: str = "evals/evals.json") -> None:
        out.append(L.Finding(code, severity, message, file, hint=hint))
    path = root / "evals" / "evals.json"
    data = E.read_json(path) if path.exists() else {"evals": []}
    if not isinstance(data, dict) or not isinstance(data.get("evals"), list) or not all(isinstance(c, dict) for c in data["evals"]):
        report("T001", "error", "fichier de tests illisible", 'Attendu : {"skill_name": …, "evals": [{"id", "prompt", "expected_output", "assertions"}]}.')
        data = {"evals": []}
    cases, scripts, titles, unseen = E.load_cases(root), _own_scripts(root), _own_titles(sk.body), []
    for c in cases:
        where = f"evals/{c.id}" if c.folder else "evals/evals.json"
        if not c.ready:
            report("T002", "error", f"cas « {c.id} » : demande vide ou à compléter", "Écris la demande comme un utilisateur la taperait, avec ses vrais noms de fichiers.", where)
            continue
        missing = [f for f in c.files if _source_of(root, f) is None]
        if missing:
            report("T003", "error", f"cas « {c.id} » : fichier(s) introuvable(s) dans le skill : {', '.join(missing)}", "Place-les dans evals/files/, et écris leur chemin depuis le dossier du skill.", where)
        if not c.checks:
            report("T006", "warning", f"cas « {c.id} » : rien à vérifier", "Ajoute 2 à 5 affirmations vraies seulement si le résultat est bon.", where)
        for a in c.checks:
            copied = _recited(a, " ".join([c.prompt, *c.files]), scripts, titles)
            if copied:
                report("T012", "warning", f"cas « {c.id} » : « {a} » récite le skill ({copied})", "Sans le skill, un agent ne peut pas le deviner : le gain serait gonflé. Vérifie ce que l'utilisateur obtient.", where)
            elif _VAGUE.search(a) and not T.hard_facts(a) and len(T.content_set(_VAGUE.sub(" ", a))) <= 4:
                report("T007", "warning", f"cas « {c.id} » : affirmation invérifiable « {a} »", "Dis ce qu'on doit voir : une valeur, une section, un ordre, un fichier.", where)
            elif T.coverage(a, c.prompt) >= 0.95 and len(T.content_set(a)) >= 3:
                report("T009", "warning", f"cas « {c.id} » : « {a} » répète la demande", "L'agent réussira aussi sans le skill : vérifie plutôt ce que le skill apporte.", where)
            elif not c.folder and any(not _SHOWS.search(m[0]) and not _TELLS.search(a[:m.start()]) for m in _COURSE.finditer(a)):   # a judge of "claude plugin eval" can read the trace
                unseen.append(a)
        if _names_the_skill(c.prompt, name):
            report("T008", "warning", f"cas « {c.id} » : la demande nomme le skill", "Un utilisateur ne le nomme pas : décris seulement le besoin.", where)
    if unseen:
        out.append(L.Finding("T014", "info", f"{len(unseen)} affirmation(s) sur le déroulement de l'essai, que son résultat ne montre pas", "evals/evals.json", evidence=" · ".join(unseen),
                             hint="Le correcteur n'a que la réponse et les fichiers rendus : il répondra « invérifiable ». Dis ce qui doit s'y voir, ou donne-lui aussi le relevé de l'essai."))
    ready = [c for c in cases if c.ready]
    for i, j in T.twins([c.prompt for c in ready], [_files_mark(root, c) for c in ready], [str(c.checks) for c in ready]):
        report("T010", "warning", f"cas « {ready[i].id} » et « {ready[j].id} » presque identiques", f"{VARY}.")
    for ident in sorted(i for i, n in collections.Counter(c.id for c in cases).items() if n > 1):
        report("T004", "error", f"identifiant « {ident} » utilisé plusieurs fois", "Un identifiant par cas : les résultats se mélangeraient.")
    if len(cases) < E.MIN_CASES:
        report("T005", "warning", f"{len(cases)} cas de test, il en faut au moins {E.MIN_CASES}", "Un cas courant, une variante, un cas limite.")
    elif not any(c.holdout for c in cases):
        report("T013", "info", "aucun cas gardé pour la mesure finale", f'Fais-en écrire {benchmark.SURE_CASES} autres par un agent neuf, sans lui montrer le skill, avec "holdout": true (references/evaluation.md, section 2) : ils ne servent qu\'à prepare --final.')
    for folder in E.case_folders(root):
        for problem in _check_folder(folder):
            report("T011", "error", f"claude plugin eval refuserait ce cas : {problem}", "Format : references/evaluation.md.", folder.relative_to(root).as_posix())
    return out


def check_queries(root: Path, name: str, description: str) -> list:
    out: list = []
    path = root / "evals" / "trigger_queries.json"

    def report(code: str, severity: str, message: str, hint: str) -> None:
        out.append(L.Finding(code, severity, message, "evals/trigger_queries.json", hint=hint))
    data = E.read_json(path) if path.exists() else []
    if not isinstance(data, list) or not all(isinstance(q, dict) and isinstance(q.get("query"), str) and isinstance(q.get("should_trigger"), bool) for q in data):
        report("T001", "error", "fichier de demandes illisible", 'Attendu : [{"query": texte, "should_trigger": true ou false}].')
        return out
    data = [q for q in data if q["query"].strip() and not L.PLACEHOLDER_RE.search(q["query"])]
    yes, no = ([q["query"] for q in data if q["should_trigger"] is wanted] for wanted in (True, False))
    if min(len(yes), len(no)) < E.MIN_QUERIES:
        report("T020", "warning", f"{len(yes)} demande(s) qui doivent déclencher et {len(no)} qui ne doivent pas", f"Vise 8 à 10 de chaque, {E.MIN_QUERIES} au minimum.")
    seen: dict = {}
    for q in data:
        key = " ".join(q["query"].lower().split())
        if key in seen:
            clash = seen[key] != q["should_trigger"]
            report("T021", "error" if clash else "warning", f"demande en double{', avec deux réponses opposées' if clash else ''} : « {q['query'][:80]} »", "Garde-la une seule fois.")
        seen.setdefault(key, q["should_trigger"])
    subject = T.content_set(" ".join([description, *yes]))
    easy = [q for q in no if not T.content_set(q) & subject]
    if no and len(easy) > len(no) / 2:
        report("T022", "warning", f"{len(easy)} demande(s) négative(s) sur {len(no)} sans rapport avec le sujet", "Elles réussissent toujours. Prends des voisines : mêmes mots, autre besoin.")
    named = [q for q in yes if _names_the_skill(q, name)]
    if named:
        report("T023", "warning", f"{len(named)} demande(s) nomme(nt) le skill : « {named[0][:80]} »", "Elles ne testent pas la description : décris le besoin sans le nom.")
    return out


# --------------------------------------------------------------------------
# prepare
# --------------------------------------------------------------------------

def _numbered(folder: Path, prefix: str) -> list:
    """[(number, path)] of the sub-folders named <prefix><number>…, in order."""
    found = [(int(m.group(1)), p) for p in (folder.glob("*") if folder.is_dir() else ()) if (m := re.match(rf"{prefix}(\d+)", p.name)) and p.is_dir()]
    return sorted(found)


def _to_copy(root: Path, files: list) -> tuple:
    """([(file, its place in a copy)], [links left out]) of these files of a folder.
    A link brings the files of the folder that it leads to, and nothing from elsewhere, which may be private."""
    held, copies, left_out = {}, [], []        # held: {file or folder: the files there}
    for rel, path in files:
        for place in () if L.is_link(path) else (Path(rel), *Path(rel).parents):
            held.setdefault(root / place, []).append(path)
    for rel, path in files:
        real = Path(L.leads_to(path)) if L.is_link(path) else path
        copies += [(source, Path(rel, source.relative_to(real))) for source in held.get(real, ())]
        if real not in held:
            left_out.append(rel)
    return copies, left_out


def _copy_version(root: Path, target: Path) -> None:
    for source, place in _to_copy(root, L.loaded_files(root))[0]:       # the tests stay behind: they hold the expected answers
        (target / place).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target / place)
    if not L.find_skill_md(target):
        L.die(f"{root / 'SKILL.md'} est un lien, et ce qu'il vise n'est pas dans le skill : mets le vrai fichier à sa place")


def _is_version(folder: Path, mark: str) -> bool:
    """The name counts too: a link is copied as the file it leads to, which changes the fingerprint."""
    return folder.name.endswith(f"-{mark[7:15]}") or L.fingerprint(folder) == mark


def snapshot(sk: L.Skill) -> dict:
    """Copy a skill, once per version, so that a later change can be compared with it."""
    folder = E.workspace_of(sk) / "snapshots"
    mark = L.fingerprint(sk.root)
    known = _numbered(folder, "")
    for _, path in known:
        if _is_version(path, mark):
            return {"path": str(path), "fingerprint": mark, "new": False}
    meta = sk.frontmatter.get("metadata")
    version = str(meta.get("version", "")) if isinstance(meta, dict) else ""
    target = folder / "-".join(filter(None, (str(known[-1][0] + 1 if known else 1), re.sub(r"[^\w.]+", "", version), mark[7:15])))
    with L.whole_folder(target) as draft:
        _copy_version(sk.root, draft)
    return {"path": str(target), "fingerprint": mark, "new": True}


def exposed(sk: L.Skill, roots: list) -> list:
    """What to know about the copies of these versions of a skill, made beside it."""
    skills, links = A.holding(sk.root), dict.fromkeys(rel for root in roots for rel in _to_copy(root, L.loaded_files(root))[1])
    out = [f"ce skill est dans un dossier de skills ({skills}). Cursor et Codex y chargeraient aussi les copies créées pour les essais : travaille plutôt sur une copie rangée ailleurs"] if skills else []
    if links:
        out.append(f"lien(s) laissé(s) de côté, car ce qu'ils visent n'est pas dans le skill : {L.plain(', '.join(links))}. Les essais se font sans ces fichiers : mets dans le skill ceux dont il a besoin")
    return out


def _under_test(root: Path, name: str, space: Path) -> Path:
    """SKILL.md of the copy handed to the agents. Same kind of path for every version, and a change of the skill never reaches the runs."""
    mark = L.fingerprint(root)
    target = space / "tested" / mark[7:15]
    if not (target / name).is_dir() or L.fingerprint(target / name) != mark:
        if target.exists():     # changed by an earlier run
            shutil.rmtree(target)
        with L.whole_folder(target) as draft:
            _copy_version(root, draft / name)
    return L.find_skill_md(target / name)


_WORDS = {
    "fr": {"head": "Consignes de cet essai (elles ne font pas partie de la demande) :", "skill": "Lis d'abord ce skill en entier et suis-le, sans en utiliser d'autre : {}",
           "none": "N'utilise aucun skill pour cet essai.", "inputs": "Fichiers fournis : {}", "outputs": "Enregistre tous les fichiers produits dans : {}",
           "answer": "Écris ta réponse finale à l'utilisateur dans : {}", "alone": "N'ouvre aucun autre dossier de {} : ce sont d'autres essais.",
           "nobody": "Personne ne répondra pendant l'essai : quand un choix te manque, prends le plus raisonnable et note-le dans ta réponse. S'il te faut un accord, demande-le dans ta réponse et arrête-toi là."},
    "en": {"head": "Instructions for this run (they are not part of the request):", "skill": "First read this skill in full and follow it, without using any other: {}",
           "none": "Do not use any skill for this run.", "inputs": "Files provided: {}", "outputs": "Save every file you produce in: {}",
           "answer": "Write your final answer to the user in: {}", "alone": "Do not open any other folder of {}: they hold other runs.",
           "nobody": "Nobody will answer during this run: when a choice is missing, make the most reasonable one and note it in your answer. When you need an approval, ask for it in your answer and stop there."},
}


def run_prompt(prompt: str, skill_md: Path | None, inputs: list, folder: Path, iteration: Path) -> str:
    """What the agent of one run receives. In the language of the request, so as not to influence the answer."""
    w = _WORDS[T.request_language(prompt)]
    lines = [w["skill"].format(skill_md) if skill_md else w["none"]]
    if inputs:
        lines.append(w["inputs"].format(", ".join(map(str, inputs))))
    lines += [w["outputs"].format(folder / "outputs"), w["answer"].format(folder / "response.md"), w["nobody"], w["alone"].format(iteration)]
    return prompt.strip() + f"\n\n---\n{w['head']}\n" + "".join(f"- {x}\n" for x in lines)


def choose(cases: list, names: list | None, final: bool) -> list:
    """The cases to run now. Those kept for the final measure come in with --final only, or by their name."""
    unknown = set(names or ()) - {n for c in cases for n in (c.id, c.name)}
    if unknown:
        L.die(f"cas inconnu(s) : {', '.join(sorted(unknown))} (disponibles : {', '.join(c.id for c in cases)})")
    chosen = [c for c in cases if (names and {c.id, c.name} & set(names)) or not names and c.holdout == final]
    used = [c.id for c in chosen if final and not c.holdout]
    if used:
        L.die(f"--final ne lance que les cas gardés pour la fin, pas : {', '.join(used)}")
    if not chosen:
        L.die("aucun cas de test : écris-les d'abord dans evals/evals.json" if not cases else
              f'aucun cas gardé pour la fin : ajoute "holdout": true à au moins {benchmark.SURE_CASES} cas jamais utilisés, dans evals/evals.json' if final else
              f"tous les cas sont gardés pour la fin : écris-en {benchmark.FIRST_CASES} autres pour construire le skill, ou lance la mesure finale avec --final")
    return chosen


def prepare(sk: L.Skill, cases: list, versions: dict, runs: int, final: bool) -> dict:
    """Write one iteration, all of it or nothing. versions: {configuration: folder of the skill, or None}."""
    space = E.workspace_of(sk)
    iteration = space / f"iteration-{max((n for n, _ in _numbered(space, 'iteration-')), default=0) + 1}"
    copies = {config: _under_test(root, L.folder_name(sk.name), space) if root else None for config, root in versions.items()}
    baseline = list(versions)[-1]
    plan = []
    with L.whole_folder(iteration) as draft:
        for c in cases:
            inputs = _inputs(sk.root, c)
            L.write_text(draft / c.name / "eval_metadata.json", json.dumps(
                {"eval_id": c.id, "eval_name": c.name, "prompt": c.prompt, "expected_output": c.expected, "assertions": c.checks, "files_mark": _files_mark(sk.root, c)},
                ensure_ascii=False, indent=2) + "\n")
            for config, skill_md in copies.items():
                for n in range(1, runs + 1):
                    folder = Path(c.name, config, f"run-{n}")
                    (draft / folder / "outputs").mkdir(parents=True)
                    for name, path in inputs.items():
                        target = draft / folder / "inputs" / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, target)
                    given = [iteration / folder / "inputs" / name for name in inputs]
                    L.write_text(draft / folder / "prompt.md", run_prompt(c.prompt, skill_md, given, iteration / folder, iteration))
                    plan.append({"case": c.name, "configuration": config, "run": n, "folder": folder.as_posix()})
        res = {"skill": sk.name, "skill_path": str(sk.root), "fingerprint": L.fingerprint(sk.root), "tested_mark": L.tested_mark(sk.root), "baseline": baseline, "baseline_path": str(versions[baseline] or ""),
               "created": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "iteration": str(iteration), "final": final, "runs": plan}
        L.write_text(draft / "runs.json", json.dumps(res, ensure_ascii=False, indent=2) + "\n")
    return res


# --------------------------------------------------------------------------
# status
# --------------------------------------------------------------------------

def _is_empty(folder: Path) -> bool:
    return not (folder / "response.md").is_file() and not any((folder / "outputs").rglob("*"))


def grading_problems(folder: Path, expected: list) -> list:
    """What makes a grading doubtful: statements skipped or changed, no evidence, no timing."""
    run = benchmark.load_run(folder)
    if run is None:
        return ["grading.json illisible, vide ou sans aucun avis : cet essai ne comptera pas"]
    out = []
    graded = {" ".join(c["text"].split()) for c in run["expectations"]}
    skipped = [c for c in expected if " ".join(c.split()) not in graded]
    if skipped:
        out.append(f"{len(skipped)} affirmation(s) non notée(s) ou reformulée(s) : « {skipped[0][:80]} »")
    for unknown, label in ((False, "notée(s) sans preuve"), (True, "non vérifiée(s) sans dire ce qui manque")):
        bare = [c for c in run["expectations"] if (c["passed"] is None) == unknown and not c["evidence"].strip()]
        if bare:
            out.append(f"{len(bare)} affirmation(s) {label}")
    if run["result"]["unreadable"]:
        out.append(f"{run['result']['unreadable']} affirmation(s) mal notée(s) : il faut un « text », et « passed » à true, false ou null")
    if run["result"]["tokens"] is None and run["result"]["time_seconds"] is None:
        out.append("timing.json manquant : durée et tokens inconnus")
    return out


def status(iteration: Path) -> dict:
    plan = E.read_json(iteration / "runs.json")
    if isinstance(plan, dict) and isinstance(plan.get("runs"), list):
        runs = [{k: r.get(k) for k in ("case", "configuration", "run", "folder")} for r in plan["runs"]
                if isinstance(r, dict) and all(L.inside(iteration, r.get(k)) for k in ("case", "folder"))]
    else:   # prepared by hand or by another tool
        runs = []
        for path in sorted({p.parent for name in ("outputs", "grading.json", "response.md") for p in iteration.glob(f"*/*/**/{name}")}):
            parts = path.relative_to(iteration).parts
            if len(parts) in (2, 3) and "outputs" not in parts:
                runs.append({"case": parts[0], "configuration": parts[1], "run": parts[2] if len(parts) == 3 else 1, "folder": "/".join(parts)})
    problems = []
    for r in runs:
        folder = iteration / r["folder"]
        why = benchmark.set_aside(folder)
        if why:
            r.update(state="écarté", why=why)
        elif (folder / "grading.json").is_file():
            r["state"] = "noté"
            meta = E.read_json(iteration / r["case"] / "eval_metadata.json")
            found = grading_problems(folder, [str(a.get("text") if isinstance(a, dict) else a) for a in (meta or {}).get("assertions") or []])
            if found:
                problems.append({"folder": r["folder"], "problem": " ; ".join(found)})
        else:
            r["state"] = "à lancer" if _is_empty(folder) else "à noter"
    plan = plan if isinstance(plan, dict) else {}
    where = str(plan.get("skill_path") or "")
    copied = plan.get("fingerprint") and any(r["configuration"] in benchmark.TARGETS for r in runs)
    changed = bool(copied and where and not L.is_remote(where) and L.find_skill_md(Path(where)) and not E.is_current(plan, Path(where)))
    return {"iteration": str(iteration), "skill_path": where, "skill_changed": changed, "runs": runs,
            "done": sum(r["state"] in ("noté", "écarté") for r in runs), "total": len(runs), "problems": problems}


# --------------------------------------------------------------------------
# blind comparison
# --------------------------------------------------------------------------

TIE = "égalité"
HABIT_FROM, MOSTLY = 5, 0.8   # decided pairs that show a habit of the judge. The longer text already wins 74 % of them on average (arXiv 2611.37292)
_GIVES_AWAY = re.compile(r"\bSKILL\.md\b|\b(?:with|without|old|new)_skill\b|\bskills?\b", re.I)


def _asked(iteration: Path, case) -> tuple:
    """(request, mark of its files, what is expected) of a case, as prepare wrote them down."""
    folder = L.inside(iteration, case)
    meta = E.read_json(folder / "eval_metadata.json") if folder else None
    return tuple(str(meta.get(k) or "") if isinstance(meta, dict) else "" for k in ("prompt", "files_mark", "assertions"))


def blind(iteration: Path, seed: int | None) -> dict:
    """One A/B folder per run made by both versions, all of them or nothing. The draw is balanced: each version comes first half of the time."""
    out, key_file = iteration.parent / f"blind-{iteration.name.replace('iteration-', '')}", iteration / "blind-key.json"
    if out.exists():
        raise ValueError(f"comparaison déjà préparée dans {out} : lance « eval_kit.py reveal ». Pour recommencer, renomme ce dossier et {key_file.name}, les deux : sans sa clé, ses votes ne se lisent plus")
    done: dict = {}
    for r in status(iteration)["runs"]:
        if r["state"] in ("à noter", "noté"):
            done.setdefault((r["case"], r["run"]), {})[r["configuration"]] = iteration / r["folder"]
    configs = {c for d in done.values() for c in d}
    target = next((c for c in benchmark.TARGETS if c in configs), None)
    baseline = next((c for c in benchmark.BASELINES if c in configs), None)
    ready = [(k, d) for k, d in done.items() if target in d and baseline in d]
    if not ready:
        raise ValueError("aucune paire à comparer : il faut des essais terminés pour les deux versions, sur les mêmes cas")
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    first = [i % 2 == 0 for i in range(len(ready))]
    rng.shuffle(first)
    pairs, leaks, left_out = [], [], []
    with L.whole_folder(out) as draft:
        for ((case, run), folders), target_first in zip(ready, first):
            name = L.folder_name(f"{case}-{str(run).replace('run-', '')}")
            L.write_text(draft / name / "request.md", _asked(iteration, case)[0].strip() + "\n")
            sides = dict(zip("AB", (target, baseline) if target_first else (baseline, target)))
            for side, config in sides.items():
                copy = draft / name / side
                copy.mkdir(parents=True)
                files, links = _to_copy(folders[config] / "outputs", E.outputs(folders[config]))
                for source, place in files:
                    (copy / place).parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():          # an empty one
                        (copy / place).mkdir(exist_ok=True)
                    else:
                        shutil.copy(source, copy / place)          # with the right to run it
                left_out += [f"{name}/{side}/{rel}" for rel in links]
                if (folders[config] / "response.md").is_file():
                    shutil.copyfile(folders[config] / "response.md", copy / "response.md")
                leaks += [f"{name}/{side}/{p.relative_to(copy).as_posix()}" for p in sorted(copy.rglob("*")) if p.is_file() and _GIVES_AWAY.search(L.read_text(p) or "")]
            pairs.append({"folder": name, "case": case, "run": run, **sides})
        # before the folder takes its name: a key alone is written again, a folder without its key could never be read
        L.write_text(key_file, json.dumps({"folder": str(out), "target": target, "baseline": baseline, "pairs": pairs}, ensure_ascii=False, indent=2) + "\n")
    return {"folder": str(out), "pairs": [{k: p[k] for k in ("folder", "case", "run")} for p in pairs], "leaks": leaks, "left_out": left_out}


def _majority(votes: list) -> str:
    """One vote out of several: what more than half of them say, else a tie."""
    best = max(votes, key=votes.count)
    return best if 2 * votes.count(best) > len(votes) else TIE


def _length(folder: Path) -> int:
    return sum(len(L.read_text(p) or "") for p in folder.rglob("*") if p.is_file())


def reveal(iteration: Path) -> dict:
    """Votes per version, one per case, and one for cases that ask the same thing. Says nothing is proven when a coin toss could have given the same votes."""
    key = E.read_json(iteration / "blind-key.json")
    if not isinstance(key, dict):
        raise ValueError(f"aucune comparaison à révéler dans {iteration} : lance d'abord « eval_kit.py blind »")
    pairs = iteration.parent / Path(key["folder"]).name         # beside the iteration, even if the whole was moved
    if not pairs.is_dir():
        raise ValueError(f"dossier des comparaisons introuvable : {pairs}. Remets-le à cette place, ou relance « eval_kit.py blind » si aucun juge n'y a répondu")
    target, baseline = key["target"], key["baseline"]
    by_case, votes, missing, sides, longest = {}, [], [], [], []
    for p in key["pairs"]:
        folder = L.inside(pairs, p["folder"])
        given = E.read_json(folder / "verdict.json") if folder else None
        choice = str(given.get("winner", "")).strip().upper() if isinstance(given, dict) else ""
        if choice not in ("A", "B", "TIE", "EGALITE", "ÉGALITÉ"):
            missing.append(p["folder"])
            continue
        winner = p.get(choice, TIE)
        by_case.setdefault(p["case"], []).append(winner)
        votes.append({"folder": p["folder"], "case": p["case"], "winner": winner, "why": str(given.get("why") or given.get("reasoning") or "")})   # "reasoning": former name
        if winner != TIE:
            sides.append(choice)
            chosen, other = _length(folder / choice), _length(folder / ("B" if choice == "A" else "A"))
            if chosen != other:
                longest.append(chosen > other)
    cases = {case: _majority(v) for case, v in by_case.items()}
    twins, warnings = _twins(list(cases), [_asked(iteration, case) for case in cases])
    shared: dict = {}
    for case, vote in cases.items():
        shared.setdefault(twins.get(case, case), []).append(vote)
    counted = [_majority(v) for v in shared.values()]
    wins = {c: counted.count(c) for c in (target, baseline)}
    chance = _stats.sign_test(wins[target], wins[baseline])
    always = sides[0] if len(sides) >= HABIT_FROM and len(set(sides)) == 1 else None
    if always:
        warnings.append(f"le juge a toujours choisi « {always} » : il regarde sans doute l'ordre, pas le contenu. Recommence avec un autre juge")
    if len(longest) >= HABIT_FROM and sum(longest) >= MOSTLY * len(longest):
        warnings.append(f"le résultat le plus long a gagné {sum(longest)} fois sur {len(longest)} : les juges préfèrent souvent ce qui est long. Relis toi-même quelques paires avant de conclure")
    sure = chance < 0.05 and not always
    res = {"target": target, "baseline": baseline, "wins": wins, "ties": counted.count(TIE), "cases": cases, "missing": missing, "chance": round(chance, 3), "always": always,
           "verdict": "pas concluant" if not sure else "préféré" if wins[target] > wins[baseline] else "moins bon", "warnings": warnings, "votes": votes}
    L.write_text(iteration / "blind.json", json.dumps(res, ensure_ascii=False, indent=2) + "\n")
    return res


def print_reveal(res: dict) -> None:
    a, b = res["target"], res["baseline"]
    print(f"Jugement à l'aveugle sur {sum(res['wins'].values()) + res['ties']} cas : {a} préféré {res['wins'][a]} fois, {b} {res['wins'][b]} fois, {res['ties']} égalité(s). Avis : {res['verdict']}.")
    if res["missing"]:
        print(f"Sans verdict : {', '.join(res['missing'])}")
    elif res["verdict"] == "pas concluant" and not res["always"]:
        print(f"Le hasard seul donnerait un tel écart {100 * res['chance']:.0f} % du temps : ajoute des cas différents, il en faut au moins {benchmark.SURE_CASES} où une version l'emporte.")
    for w in res["warnings"]:
        print(f"À savoir : {w}.")
    for v in res["votes"]:
        print(f"  {v['folder']} : {v['winner']}" + (f" ({L.plain(v['why'])})" if v["why"] else ""))


# --------------------------------------------------------------------------
# convert
# --------------------------------------------------------------------------

# What the agent says, even about a file: « signale la faille de users.py », « l'option est expliquée ».
_ANSWER = re.compile(
    r"^\W*(?:(?:la|le|sa|cette|aucune|the|its|no|a) )?(?:réponse|message final|(?:final )?(?:answer|reply|response)|final message)\b"
    r"|\b(?:dans|in) (?:la|sa|le|the|its) (?:final )?(?:réponse|message|answer|reply|response)\b"
    r"|^\W*(?:l['’](?:agent|assistant) |the (?:agent|assistant|report) |claude |le rapport |il |it )?(?:ne |n['’])?(?:signale|identifie|mentionne|cite|explique|indique|dit|recommande|propose|conseille|annonce|rappelle|repère|relève|détecte|refuse"
    r"|prévient|renvoie|flags|identifies|mentions(?! (?:légales|obligatoires))|cites|explains|says|reports|recommends|suggests|proposes|warns|points out|finds|spots|refers|links) "
    r"|\b(?:est|sont|is|are) (?:\w+ )?(?:signalé|identifié|mentionné|expliqué|recommandé|proposé|repéré|relevé|détecté|flagged|identified|mentioned|reported|explained|recommended|suggested|pointed out)(?!.* (?:dans|in) )", re.I)
_UNREAD = {".docx", ".xlsx", ".pptx", ".pdf", ".odt", ".ods", ".odp", ".zip"}   # refused by an llm judge, who does see images
_READ = L.TEXT_EXTENSIONS - {"", ".env"} | {".png", ".jpg", ".jpeg", ".gif", ".webp", ".tsx", ".jsx", ".vue", ".java", ".kt", ".php", ".cs", ".cpp", ".swift", ".tf", ".tex", ".ics"}
_FILE = re.compile(r"(?<![\w/.@-])(?!(?:Node|Next|Nuxt|Nest|Vue|React|Three|D3|Chart|Express|Alpine)\.js\b)(?:[\w.-]+/)*[\w-][\w.-]*\.(?:"
                   + "|".join(sorted(e[1:] for e in _READ | _UNREAD)) + r")(?![\w/(-])")


def _files_in(statement: str, inputs: list) -> list:
    """Files whose content a statement describes. A file given to the agent is not a result, unless the statement starts with it."""
    given, out = {Path(f).name for f in inputs}, []
    for m in _FILE.finditer(statement):
        opening = re.fullmatch(r"\W*(?:(?:le|dans|the|in|fichier|file)\W+)*", statement[:m.start()], re.I)
        if (Path(m.group()).name not in given or opening) and not re.search(r"A{4}|Y{4}|X{2}|N{3}", m.group()):   # CR-AAAA-MM-JJ.md is a pattern
            out.append(m.group())
    return list(dict.fromkeys(out))


def _focus(statement: str, inputs: list, scripts: list) -> tuple:
    """(what the judge looks at, file, remark). A judge sees only the first and last 12 messages of a run: the trace is the exception."""
    for text in (re.split(r"\s?:\s", statement, maxsplit=1)[0], statement):   # « SKILL.md garde ces règles : … »: the head says where to look, the list what to find
        if _ANSWER.search(text):
            return "last_message", "", ""
        asked = _ASKS_FIRST.search(text)   # « demande l'accord avant de supprimer », unless a file does it
        if _COURSE.search(text) or _USES_SKILL.search(text) or _script_in(text, scripts) or asked and not _FILE.search(text[:asked.start()]):
            return "trace", "", ""
        named = _files_in(text, inputs)
        if named:
            break
    else:
        return "last_message", "", ""
    if Path(named[0]).suffix in _UNREAD:
        return "last_message", "", f"« {statement} » : un juge ne sait pas lire {named[0]}. Fais aussi écrire ce résultat en texte, et vérifie ce texte"
    return (f"{{ source: file, path: {json.dumps(named[0], ensure_ascii=False)} }}", named[0],
            f"« {statement} » parle de plusieurs fichiers ({', '.join(named)}) : un juge n'en lit qu'un. Sépare-la" if len(named) > 1 else "")


def convert(root: Path, name: str) -> dict:
    """Write one case folder per evals.json entry. Existing folders are left alone."""
    data = E.read_json(root / "evals" / "evals.json")
    if not isinstance(data, dict) or not isinstance(data.get("evals"), list):
        raise ValueError("evals/evals.json absent ou illisible")
    label, scripts = E.label_of(data, root), _own_scripts(root)
    created, kept, read, warnings = [], [], set(), []
    for case in E.load_cases(root):
        if case.folder or not case.ready:
            continue
        folder = root / "evals" / case.converted
        if folder.exists():
            kept.append(folder.name)
            continue
        inputs = _inputs(root, case)
        # one tag or the other: --tag <skill> leaves the kept cases out
        text = f"---\ntags: [{'holdout' if case.holdout else label}]\nmax_turns: 20\ntimeout_seconds: 600\nallowed_tools: {TOOLS}\n---\n\n{case.prompt.strip()}\n"
        meta = f'schema_version: "1.1"\nname: {folder.name}\n'
        if case.expected.strip():
            meta += "expected_outcome: |\n" + "".join(f"  {line}\n" for line in case.expected.strip().splitlines())
        with L.whole_folder(folder) as draft:
            if inputs:
                text += f"\nInput files: {', '.join(inputs)}\n"
                meta += "context:\n  scaffold_script: place-files.sh\n"
                L.write_text(draft / "place-files.sh", PLACE_FILES)
                for shown, path in inputs.items():
                    (draft / "files" / shown).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, draft / "files" / shown)
            L.write_text(draft / "prompt.md", text)
            L.write_text(draft / "case.yaml", meta)
            checks = case.checks or [f"The result matches this description: {case.expected.strip()}" if case.expected.strip() else "The response completes the task the prompt asks for."]
            for k, statement in enumerate(checks, 1):
                stem = "-".join(E.slug(T.strip_accents(statement)).split("-")[:5]) if case.checks else "expected-output"
                focus, file, remark = _focus(statement, case.files, scripts)
                read |= {file} if file else set()
                warnings += [remark] if remark else []
                L.write_text(draft / "graders" / f"{k:02}-{stem or 'check'}.md", GRADER.format(focus, statement.strip()))
            L.write_text(draft / "graders" / "skill-fired.md", SKILL_CALLED.format(re.sub(r"[^\w-]", ".", name)))
        created.append(folder.name)
    return {"created": created, "kept": kept, "folder": str(root / "evals"), "tag": label, "files_read": sorted(read), "warnings": warnings}


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------

def _open(path: str) -> L.Skill:
    root = L.user_path(path).resolve()
    if L.find_skill_md(root) is None:
        L.die(f"SKILL.md introuvable dans {path}")
    return L.load_skill(root)


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Vérifie les tests d'un skill, prépare les essais, les suit et les convertit.",
                                 epilog="Codes : 0 fait · 1 problème ou essai manquant · 2 usage. Méthode : references/evaluation.md.")
    sub = ap.add_subparsers(dest="command", required=True)
    for command, text in (("check", "relit evals.json, les dossiers de cas et trigger_queries.json"), ("snapshot", "copie la version actuelle avant de la modifier"),
                          ("prepare", "crée un dossier par essai, avec la demande prête à confier à un agent neuf"), ("status", "dit quels essais manquent et quelles notes sont douteuses"),
                          ("blind", "prépare des copies anonymes A et B, pour un juge qui ne sait pas quelle version les a produites"), ("reveal", "compte les votes des juges et lève l'anonymat"),
                          ("convert", "écrit les dossiers de cas lus par « claude plugin eval »")):
        p = sub.add_parser(command, help=text, description=text[:1].upper() + text[1:] + ".")
        p.add_argument("path", help="dossier iteration-N" if command in ("status", "blind", "reveal") else "dossier du skill")
        p.add_argument("--json", action="store_true", help="sortie JSON")
        if command == "check":
            p.add_argument("--strict", action="store_true", help="échoue aussi sur les avertissements")
        if command == "blind":
            p.add_argument("--seed", type=int, help="tirage au sort répétable (défaut : différent à chaque fois)")
        if command == "prepare":
            p.add_argument("--baseline", choices=("without_skill", "old_skill"), help="sans le skill (défaut) ou avec son ancienne version")
            p.add_argument("--old", help="compare avec cette ancienne version, donnée par son dossier (avec --baseline old_skill seul : la dernière copie faite par snapshot)")
            p.add_argument("--only", choices=("without_skill",), help="seulement les essais sans le skill, avant de l'écrire : ce que l'agent rate seul")
            p.add_argument("--runs", type=int, default=1, help=f"essais par cas et par version (défaut 1 : {MORE_CASES})")
            p.add_argument("--case", nargs="+", help="seulement ces cas, même gardés pour la fin")
            p.add_argument("--final", action="store_true", help='mesure finale, avant la livraison : seulement les cas gardés pour la fin ("holdout": true)')
    args = ap.parse_args()

    if args.command == "status":
        iteration = L.user_path(args.path).resolve()
        res = status(iteration) if iteration.is_dir() else None
        if not res or not res["runs"]:
            L.die(f"aucun essai trouvé dans {args.path} (lance d'abord prepare)")
        if args.json:
            L.print_json(res)
        else:
            aside = sum(r["state"] == "écarté" for r in res["runs"])
            print(f"{res['done']} essai(s) terminé(s) sur {res['total']}" + (f", dont {aside} écarté(s)." if aside else "."))
            if res["skill_changed"]:
                print("Attention : le skill a changé depuis la préparation : ces essais mesurent la version copiée.")
            for state in ("à lancer", "à noter", "écarté"):
                found = [r["folder"] + (f" : {L.plain(r['why'])}" if "why" in r else "") for r in res["runs"] if r["state"] == state]
                if found:
                    print(f"\n{state[:1].upper() + state[1:]} ({len(found)}) :\n" + "\n".join(f"  {f}" for f in found))
            if res["problems"]:
                print("\nNotes douteuses :\n" + "\n".join(f"  {p['folder']} : {L.plain(p['problem'])}" for p in res["problems"]))
            if {r["configuration"] for r in res["runs"]} == {"without_skill"}:        # made by prepare --only without_skill
                if not any(r["state"] == "à lancer" for r in res["runs"]):
                    print("\nSuite : lis ce que l'agent a raté sans le skill, puis écris SKILL.md pour ces manques-là.")
            elif res["done"] == res["total"]:
                print(f"\nSuite : benchmark.py \"{res['iteration']}\"" + (f" --skill \"{res['skill_path']}\"" if res["skill_path"] else "") + ", puis report_html.py pour relire les résultats.")
        return 0 if res["done"] == res["total"] and not res["problems"] else 1

    if args.command in ("blind", "reveal"):
        iteration = L.user_path(args.path).resolve()
        if not iteration.is_dir():
            L.die(f"dossier introuvable : {args.path}")
        try:
            res = blind(iteration, args.seed) if args.command == "blind" else reveal(iteration)
        except ValueError as exc:
            L.die(str(exc))
        if args.json:
            L.print_json(res)
        elif args.command == "reveal":
            print_reveal(res)
        else:
            print(f"{len(res['pairs'])} comparaison(s) prête(s) dans {res['folder']}\n"
                  "1. Confie chaque dossier à un juge neuf, qui n'a vu aucun essai (consigne : references/eval-agents.md).\n"
                  "2. Il écrit son choix dans verdict.json : {\"winner\": \"A\", \"why\": \"…\"}.\n"
                  f"3. eval_kit.py reveal \"{iteration}\"")
            if res["leaks"]:
                print("\nCes fichiers parlent de skill : le juge pourrait deviner. Relis-les.\n" + "\n".join(f"  {x}" for x in res["leaks"][:10]))
            if res["left_out"]:
                print("\nLiens laissés de côté : ils ne mènent à aucun fichier produit par l'essai.\n" + "\n".join(f"  {L.plain(x)}" for x in res["left_out"][:10]))
        return 1 if res.get("missing") else 0

    sk = _open(args.path)
    if args.command == "snapshot":
        res = {**snapshot(sk), "warnings": exposed(sk, [sk.root])}
        L.print_json(res) if args.json else print("\n".join([f"{'Copie créée' if res['new'] else 'Version déjà copiée'} : {res['path']}", *(f"Attention : {w}." for w in res["warnings"])]))
        return 0
    if args.command == "convert":
        try:
            res = convert(sk.root, sk.name)
        except ValueError as exc:
            L.die(str(exc))
        if args.json:
            L.print_json(res)
        else:
            print(f"{len(res['created'])} dossier(s) de cas créé(s) dans {res['folder']}" + (f", {len(res['kept'])} déjà présent(s) et laissé(s) tel(s) quel(s)" if res["kept"] else "") + ".")
            if res["created"]:
                files = f" ({', '.join(res['files_read'])})" if res["files_read"] else ""
                print(f"Chaque juge lit le fichier que son affirmation nomme{files}, le déroulé de l'essai si elle en parle, sinon la réponse finale.\n"
                      "Quand le résultat est dans un fichier, l'affirmation doit le nommer, avec son chemin : sinon, corrige la ligne focus: dans graders/.")
            for w in res["warnings"]:
                print(f"À savoir : {L.plain(w)}.")
            if not (sk.root / ".claude-plugin" / "plugin.json").is_file():
                print(f"Pour que Claude Code compare avec et sans le skill, ajoute .claude-plugin/plugin.json avec : {{\"name\": \"{sk.name}\"}}")
            kept_back = any(c.holdout for c in E.load_cases(sk.root))
            scaffold = " --scaffold" if any((sk.root / "evals").glob("*/place-files.sh")) else ""
            print(f"\nPuis, dans le dossier du skill : claude plugin eval . --no-publish{scaffold} --allow-tools Write Edit Bash" + (f" --tag {res['tag']}" if kept_back else ""))
            if kept_back:
                print("Avant la livraison, une seule fois : la même commande avec --tag holdout, pour les cas gardés pour la fin.")
            print("Ce sont de vraies exécutions, facturées : --max-cost-usd <montant> les plafonne. Sans --no-publish, le rapport est envoyé sur claude.ai.\n"
                  "Sous Windows, tout essai qui a droit à Bash est refusé, et ne prouve rien : passe par WSL2, ou retire Bash de --allow-tools.\n"
                  "graders/skill-fired.md dit si le skill a été appelé : gratuit, et hors de la note.\n"
                  f"Enfin : benchmark.py evals/results/<date>/aggregate-result.json --skill \"{sk.root}\"")
        return 0

    if args.command == "prepare":
        if args.old and args.baseline == "without_skill":
            L.die("--old demande une comparaison avec l'ancienne version : retire --old, ou --baseline without_skill")
        if args.only and (args.old or args.baseline == "old_skill"):
            L.die("--only without_skill prépare des essais sans aucun skill : retire --old et --baseline old_skill")
        unfinished = None if args.only else L.PLACEHOLDER_RE.search(sk.raw)
        if unfinished:
            L.die(f"SKILL.md contient encore un texte à compléter (ligne {sk.raw[:unfinished.start()].count(chr(10)) + 1}). Finis-le, ou prépare seulement les essais sans le skill : --only without_skill")

    findings = check_cases(sk) + (check_queries(sk.root, sk.name, sk.description) if args.command == "check" else [])
    errors = [f for f in findings if f.severity == "error"]
    if args.command == "check":
        ev = E.tests_in(sk.root)
        if args.json:
            L.print_json({"skill": sk.name, "cases": len(E.load_cases(sk.root)), "positive_queries": ev.positives, "negative_queries": ev.negatives, "findings": [f.to_dict() for f in findings]})
        else:
            print(f"Tests de « {sk.name} » : {ev.cases} cas, {ev.positives} demande(s) qui doivent déclencher, {ev.negatives} qui ne doivent pas.")
            print(L.format_findings(findings) or "Rien à corriger.")
        return 1 if errors or args.strict and any(f.severity != "info" for f in findings) else 0

    if errors:
        L.print_json({"findings": [f.to_dict() for f in errors]}) if args.json else print("Tests à corriger avant de lancer :\n" + L.format_findings(errors))
        return 1
    known = E.load_cases(sk.root)
    cases = choose(known, args.case, args.final)
    left_out = [] if args.case or args.final else [c.id for c in known if c.holdout]
    if not 1 <= args.runs <= 10:
        L.die("--runs doit être entre 1 et 10")
    if args.old:
        old = _open(args.old).root
    elif args.baseline == "old_skill":
        mark = L.fingerprint(sk.root)
        old = next((p for _, p in reversed(_numbered(E.workspace_of(sk) / "snapshots", "")) if not _is_version(p, mark)), None)
        if old is None:
            L.die("aucune ancienne version à comparer : lance « eval_kit.py snapshot » avant de modifier le skill, ou donne son dossier avec --old")
    else:
        old = None
    versions = {"with_skill": sk.root, "old_skill": old} if old else {"without_skill": None} if args.only else {"with_skill": sk.root, "without_skill": None}
    twins, warnings = _twins([c.id for c in cases], [(c.prompt, _files_mark(sk.root, c), str(c.checks)) for c in cases])
    different = len(cases) - len(twins)
    best = "au mieux « gain probable »" if different >= benchmark.FIRST_CASES else "« non concluant »"
    limit = f"{different} cas, le verdict sera {best} : pour conclure, il faut {benchmark.SURE_CASES} cas différents, gardés pour la fin"
    if args.final and not args.only and different < benchmark.SURE_CASES:
        warnings.append(f"avec {limit}. Écris-en d'autres avant de lancer ces essais")
    res = prepare(sk, cases, versions, args.runs, args.final)
    installed = any(i.name == sk.name for i in A.installed_skills())
    warnings += exposed(sk, [root for root in versions.values() if root])
    if args.json:
        L.print_json({**res, "left_out": left_out, "also_installed": installed, "warnings": warnings})
        return 0
    if installed and not old:
        warnings.append(f"« {sk.name} » est installé sur cette machine. Désactive-le pendant les essais, sinon les essais sans skill pourraient s'en servir")
    for w in warnings:      # first: they are to be known before paying for the runs
        print(f"Attention : {w}.")
    print(f"{len(res['runs'])} essai(s) à lancer{', sans le skill' if args.only else ''} : {len(cases)} cas × {'' if args.only else '2 versions × '}{args.runs} essai(s). Tout est prêt dans {res['iteration']}")
    if args.final:
        print("Mesure finale : une seule fois, juste avant la livraison. Ne corrige plus le skill d'après ces cas, ils ne prouveraient plus rien.")
    if left_out:
        against = " --baseline old_skill" * bool(old) + (f' --old "{old}"' if args.old else "")
        print(f"{len(left_out)} cas gardé(s) pour la mesure finale, laissé(s) de côté : {', '.join(left_out)}. Juste avant la livraison : eval_kit.py prepare \"{sk.root}\" --final{against}")
    if args.only:
        print("\n1. Confie chaque prompt.md à un agent neuf (sous-agent ou nouvelle conversation), sans rien lui montrer d'autre.\n"
              "2. Lis ses résultats : ce qu'il rate seul est ce que le skill doit lui apprendre.\n"
              f"3. Quand SKILL.md est écrit : eval_kit.py prepare \"{sk.root}\"")
    else:
        if not args.final:
            print(f"Avec {limit}.")
        if different < benchmark.SURE_CASES or args.runs > 1:
            print(f"Conseil : {MORE_CASES}.")
        both = "la nouvelle et l'ancienne version" if old else "et sans le skill"
        print(f"\n1. Confie chaque prompt.md à un agent neuf (sous-agent ou nouvelle conversation), avec {both} en même temps, sans rien lui montrer d'autre.\n"
              "2. À la fin de chaque essai, note dans timing.json : {\"total_tokens\": …, \"duration_ms\": …, \"model\": \"…\", \"agent\": \"…\"}.\n"
              "3. Fais noter chaque essai dans grading.json (references/eval-agents.md). Essai gâché par une panne : {\"invalid\": \"la raison\"}.\n"
              f"4. Vérifie l'avancement : eval_kit.py status \"{res['iteration']}\"")
    return 0


if __name__ == "__main__":
    L.run(main)
