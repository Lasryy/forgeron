#!/usr/bin/env python3
"""Make one web page to review an iteration: results side by side, grades, remarks.

The page works alone, offline, by double-click. It opens on the verdict of
benchmark.py, the cases won and lost, and what weakens the measure, after a
warning when the skill or the grades have changed since. For each case it shows
the request, the answer and the files of every configuration, the graded
statements with their evidence, and a field for remarks. A run set aside keeps
its reason, a statement nobody could check is neither right nor wrong. Remarks
stay in the browser until they are copied or saved as feedback.json, the format
of Anthropic's skill-creator. Outputs are shown as text: nothing in them runs.

Exit codes: 0 written, 2 usage, 3 no run found.

Examples:
  python3 report_html.py my-skill-workspace/iteration-1
  python3 report_html.py my-skill-workspace/iteration-2 --lang en --out review.html
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _evidence as E  # noqa: E402
import _skilllib as L  # noqa: E402
import benchmark  # noqa: E402
import eval_kit  # noqa: E402

MAX_CHARS = 20_000                 # of one file shown in the page
MAX_IMAGE = 3 * 1024 * 1024        # larger images are only listed
IMAGES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp", ".svg": "svg+xml"}
COLOUR = {"gain": "good", "gain probable": "good", "régression": "bad", "régression probable": "bad"}   # every other verdict leaves the question open
MARK = {True: "yes", False: "no", None: "unknown"}
ORDER = ("with_skill", "new_skill", "old_skill", "without_skill", "baseline")
POLICY = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; frame-src 'self'"
FRAME_POLICY = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:\">"

TEXT = {
    "fr": {
        "title": "Relecture", "request": "Demande", "answer": "Réponse", "run": "Essai", "source": "Voir le code source", "more": "suite non affichée : {} caractères de plus", "listed": "fichier non affiché", "closed": "dossier impossible à lire : {}",
        "à lancer": "Pas encore lancé", "à noter": "Pas encore noté", "écarté": "Écarté : {}", "noté": "Note inutilisable", "unchecked": "{} non vérifiée(s)",
        "no_verdict": "Pas encore de verdict : note les essais, puis lance benchmark.py.", "remarks": "Remarques",
        "hint": "Ce qui manque, ce qui est faux, ce que tu aurais fait autrement. Laisse vide si tout va bien.", "before": "Remarque précédente", "copy": "Copier mes remarques", "copied": "Copié",
        "save": "Enregistrer feedback.json", "how": "Colle tes remarques dans la conversation, ou enregistre le fichier dans le dossier de l'itération.", "configuration": "Configuration", "rate": "Réussite",
        "tokens": "Tokens", "time": "Durée", "runs": "Essais", "gap": "Écart moyen : {} points", "cases": "Cas", "expected": "Résultat attendu",
        "with_skill": "Avec le skill", "without_skill": "Sans le skill", "old_skill": "Ancienne version", "new_skill": "Nouvelle version", "baseline": "Référence",
        "won": "gagné", "lost": "perdu", "tied": "égal", "tally": "Cas gagnés : {}, perdus : {}, égaux : {}", "warnings": "À savoir",
        "with": "avec {}.", "size": "Ko", "no_text": "affirmation sans texte",
        "changed": "Le skill a été modifié depuis ces essais : leur résultat ne vaut plus pour lui. Relance les cas (eval_kit.py prepare).",
        "unproven": "Rien ne prouve que ces essais portent sur le skill d'aujourd'hui. Relance les cas (eval_kit.py prepare).",
        "regraded": "Les notes ont changé depuis ce verdict : relance benchmark.py, puis report_html.py.",
        "gain": "Gain", "gain probable": "Gain probable", "aucun gain": "Aucun gain", "déjà acquis": "Déjà acquis", "échec des deux côtés": "Échec des deux côtés",
        "régression": "Régression", "régression probable": "Régression probable", "non concluant": "Non concluant"},
    "en": {
        "title": "Review", "request": "Request", "answer": "Answer", "run": "Run", "source": "Show the source", "more": "rest not shown: {} more characters", "listed": "file not shown", "closed": "folder that cannot be read: {}",
        "à lancer": "Not run yet", "à noter": "Not graded yet", "écarté": "Set aside: {}", "noté": "Unusable grading", "unchecked": "{} not checked",
        "no_verdict": "No verdict yet: grade the runs, then run benchmark.py.", "remarks": "Remarks",
        "hint": "What is missing, what is wrong, what you would have done differently. Leave empty if all is well.", "before": "Previous remark", "copy": "Copy my remarks", "copied": "Copied",
        "save": "Save feedback.json", "how": "Paste your remarks in the conversation, or save the file in the iteration folder.", "configuration": "Configuration", "rate": "Pass rate",
        "tokens": "Tokens", "time": "Time", "runs": "Runs", "gap": "Average gap: {} points", "cases": "Cases", "expected": "Expected result",
        "with_skill": "With the skill", "without_skill": "Without the skill", "old_skill": "Previous version", "new_skill": "New version", "baseline": "Baseline",
        "won": "won", "lost": "lost", "tied": "tied", "tally": "Cases won: {}, lost: {}, tied: {}", "warnings": "Good to know: {} remark(s) on this measure, written in French in benchmark.md.",
        "with": "with {}.", "size": "KB", "no_text": "statement without text",
        "changed": "The skill has changed since these runs: their result no longer holds for it. Run the cases again (eval_kit.py prepare).",
        "unproven": "Nothing proves that these runs used the skill as it is now. Run the cases again (eval_kit.py prepare).",
        "regraded": "The grades have changed since this verdict: run benchmark.py again, then report_html.py.",
        "gain": "Improvement", "gain probable": "Likely improvement", "aucun gain": "No improvement", "déjà acquis": "Already known without it", "échec des deux côtés": "Failure on both sides",
        "régression": "Regression", "régression probable": "Likely regression", "non concluant": "Inconclusive"},
}
# benchmark.py writes its reasons in French: a page in English gives one of these.
REASON = {
    "gain": "The results are better, and luck alone rarely gives such a gap.",
    "gain probable": "The results look better, but this is not proven: it takes at least 6 cases won, all kept for the end (eval_kit.py prepare --final).",
    "aucun gain": "Both sides give the same results on these cases: check that the skill is read and followed.",
    "déjà acquis": "The agent already succeeds without the skill: try harder cases, otherwise retire it for this model.",
    "échec des deux côtés": "Both sides fail most of the time: rework the skill or the cases, but do not retire the skill because of this measure.",
    "régression": "The results are worse with it: fix the cases that were lost, or drop this version.",
    "régression probable": "The results look worse, but this is not proven: look at the cases that were lost, then add different ones.",
    "non concluant": "Nothing can be concluded yet: the reason is in French in benchmark.md."}

CSS = """
:root{color-scheme:light dark;--bg:#faf7f2;--card:#fff;--ink:#1d1b18;--soft:#625c54;--line:#e2dbd0;--accent:#b8420b;--ok:#1a6b3c;--ko:#a8261c;--okbg:#e6f3ea;--kobg:#fbe9e7;--code:#f4efe7}
@media(prefers-color-scheme:dark){:root{--bg:#171513;--card:#211e1b;--ink:#f3eee7;--soft:#b3aaa0;--line:#3a352f;--accent:#ff9a5c;--ok:#7fd3a0;--ko:#ff9d93;--okbg:#1c3325;--kobg:#3d211e;--code:#1b1816}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
header,main,footer{max-width:1240px;margin:0 auto;padding:0 24px}
header{padding-top:32px}
h1{font-size:1.7rem;line-height:1.25;margin:0}
h1 small{display:block;font-size:.95rem;font-weight:400;color:var(--soft)}
h2{font-size:1.25rem;margin:0 0 12px;overflow-wrap:anywhere}
h3{font-size:1rem;margin:0 0 8px}
h4{font-size:.85rem;margin:16px 0 4px;color:var(--soft);font-weight:600;overflow-wrap:anywhere}
.verdict{font-size:1.1rem;margin:16px 0}
.alert{padding:10px 12px;border-radius:6px;font-weight:600}
.warnings{margin:0 0 16px;padding-left:20px;overflow-wrap:anywhere}
.scroll{overflow-x:auto}
table{border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 20px 6px 0;border-bottom:1px solid var(--line);white-space:nowrap}
th{font-size:.85rem;color:var(--soft);font-weight:600}
nav{position:sticky;top:0;z-index:1;background:var(--bg);border-bottom:1px solid var(--line);margin-top:20px}
nav div{max-width:1240px;margin:0 auto;padding:10px 24px;display:flex;gap:8px 18px;flex-wrap:wrap}
a{color:var(--accent)}
.case{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:20px;margin:24px 0;scroll-margin-top:64px}
.columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:24px;margin-top:16px}
.columns>*{min-width:0}
pre{margin:0;padding:12px;background:var(--code);border-radius:6px;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 ui-monospace,Consolas,Menlo,monospace;max-height:420px;overflow:auto}
pre.request{font:inherit;max-height:none}
details{margin:0 0 12px}
summary{cursor:pointer;padding:4px 0}
.score{display:inline-block;padding:0 8px;border-radius:4px;font-weight:600;font-variant-numeric:tabular-nums}
.good{background:var(--okbg);color:var(--ok)}
.bad{background:var(--kobg);color:var(--ko)}
.undecided{background:var(--line);color:var(--ink)}
.soft{color:var(--soft);font-size:.9rem}
.checks{list-style:none;margin:12px 0 0;padding:0}
.checks li{padding:8px 0 8px 26px;border-top:1px solid var(--line);position:relative;overflow-wrap:anywhere}
.checks li::before{position:absolute;left:2px;font-weight:700}
.checks .yes::before{content:"✓";color:var(--ok)}
.checks .no::before{content:"✗";color:var(--ko)}
.checks .unknown::before{content:"?";color:var(--soft)}
.checks span{display:block;color:var(--soft);font-size:.9rem}
img{max-width:100%;height:auto;border:1px solid var(--line);border-radius:6px;background:#fff}
iframe{width:100%;height:360px;border:1px solid var(--line);border-radius:6px;background:#fff}
label{font-weight:600}
textarea{display:block;width:100%;min-height:84px;margin-top:6px;padding:10px;font:inherit;color:inherit;background:var(--bg);border:1px solid var(--soft);border-radius:6px;resize:vertical}
.before{padding:10px 12px;background:var(--code);border-radius:6px;margin:0 0 12px;overflow-wrap:anywhere;white-space:pre-wrap}
button{font:inherit;font-weight:600;padding:10px 16px;border-radius:6px;border:1px solid var(--accent);background:var(--card);color:var(--accent);cursor:pointer}
:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
footer{padding-bottom:48px}
footer p{display:flex;gap:12px;flex-wrap:wrap}
"""

SCRIPT = """
const key = document.body.dataset.key, fields = [...document.querySelectorAll('textarea[data-run]')];
let saved = {};
try { saved = JSON.parse(localStorage.getItem(key)) || {}; } catch (error) {}
for (const field of fields) {
  if (saved[field.dataset.run]) field.value = saved[field.dataset.run].feedback;
  field.addEventListener('input', () => {
    saved[field.dataset.run] = {feedback: field.value, timestamp: new Date().toISOString()};
    try { localStorage.setItem(key, JSON.stringify(saved)); } catch (error) {}
  });
}
const remarks = () => JSON.stringify({reviews: fields.filter(f => f.value.trim()).map(f => ({run_id: f.dataset.run, feedback: f.value.trim(),
  timestamp: (saved[f.dataset.run] || {}).timestamp || new Date().toISOString()})), status: 'complete'}, null, 2);
document.getElementById('save').addEventListener('click', () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([remarks()], {type: 'application/json'}));
  link.download = 'feedback.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
document.getElementById('copy').addEventListener('click', async event => {
  const button = event.currentTarget, label = button.textContent;
  try { await navigator.clipboard.writeText(remarks()); }
  catch (error) {
    const area = document.createElement('textarea');
    area.value = remarks();
    document.body.append(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  }
  button.textContent = button.dataset.done;
  setTimeout(() => { button.textContent = label; }, 1500);
});
"""


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def number(value: float, lang: str, digits: int = 0) -> str:
    out = f"{value:,.{digits}f}"
    return out.replace(",", "\u00a0").replace(".", ",") if lang == "fr" else out


def _clip(text: str, t: dict) -> str:
    if len(text) <= MAX_CHARS:
        return esc(text)
    return esc(text[:MAX_CHARS]) + f"\n… ({esc(t['more'].format(len(text) - MAX_CHARS))})"


def show_file(path: Path, rel: str, t: dict, lang: str) -> str:
    """One output file, as an image, a locked preview or text. Nothing in it can run or load anything."""
    head, suffix = f"<h4>{esc(rel)}</h4>", path.suffix.lower()
    size = path.stat().st_size
    if suffix in IMAGES and size <= MAX_IMAGE:
        return f'{head}<img alt="{esc(rel)}" src="data:image/{IMAGES[suffix]};base64,{base64.b64encode(path.read_bytes()).decode()}">'
    text = L.read_text(path) if size <= 20 * MAX_IMAGE else None
    if text is None or "\x00" in text[:4096]:
        return f'{head}<p class="soft">{esc(t["listed"])} ({number(max(1, size / 1024), lang)}\u00a0{t["size"]})</p>'
    if suffix in (".html", ".htm") and len(text) <= 20 * MAX_CHARS:
        return (f'{head}<iframe sandbox title="{esc(rel)}" srcdoc="{esc(FRAME_POLICY + text)}"></iframe>'
                f'<details><summary class="soft">{esc(t["source"])}</summary><pre>{_clip(text, t)}</pre></details>')
    return f"{head}<pre>{_clip(text, t)}</pre>"


def show_run(iteration: Path, run: dict, rank: int, t: dict, lang: str) -> str:
    folder = iteration / run["folder"]
    graded = benchmark.load_run(folder)
    answer = L.read_text(folder / "response.md") if (folder / "response.md").is_file() else None
    closed: list = []
    files = [p for _, p in E.outputs(folder, closed.append) if (not L.is_link(p) or folder in Path(L.leads_to(p)).parents) and p.is_file()]      # this page may be sent: nothing private in it
    notes = []
    if graded:
        checks, r = graded["expectations"], graded["result"]
        score = f"{r['passed']}/{r['total']}" if checks else number(100 * r["pass_rate"], lang) + "\u00a0%"
        badge = f'<span class="score {"good" if r["pass_rate"] == 1 else "bad"}">{score}</span>'
        if r["unverifiable"]:
            notes.append(esc(t["unchecked"].format(r["unverifiable"])))
        if r["tokens"] is not None:
            notes.append(f"{number(r['tokens'], lang)} tokens")
        if r["time_seconds"] is not None:
            notes.append(f"{number(r['time_seconds'], lang, 1)}\u00a0s")
    else:
        badge = f'<span class="soft">{esc(t[run["state"]].format(run.get("why")))}</span>'
    out = [f'<details{" open" if rank == 1 else ""}><summary>{esc(t["run"])} {rank} {badge} <span class="soft">{" · ".join(notes)}</span></summary>']
    if answer:
        out.append(f"<h4>{esc(t['answer'])}</h4><pre>{_clip(answer, t)}</pre>")
    out += [show_file(p, p.relative_to(folder / "outputs").as_posix(), t, lang) for p in files]
    out += [f'<p class="soft">{esc(t["closed"].format(Path(exc.filename).relative_to(folder).as_posix()))}</p>' for exc in closed]
    if graded and graded["expectations"]:
        out.append('<ul class="checks">' + "".join(
            f'<li class="{MARK[c["passed"]]}">{esc(t["no_text"] if c["text"] == TEXT["fr"]["no_text"] else c["text"])}<span>{esc(c["evidence"])}</span></li>' for c in graded["expectations"]) + "</ul>")
    return "".join(out) + "</details>"


def previous_remarks(iteration: Path) -> dict:
    """{case or run id: remark} from the feedback.json of the iteration before."""
    m = re.fullmatch(r"iteration-(\d+)", iteration.name)
    data = E.read_json(iteration.parent / f"iteration-{int(m.group(1)) - 1}" / "feedback.json") if m else None
    reviews = data.get("reviews") if isinstance(data, dict) else None
    return {str(r["run_id"]): str(r["feedback"]) for r in reviews or [] if isinstance(r, dict) and r.get("run_id") and str(r.get("feedback") or "").strip()}


def _sentence(text) -> str:
    """benchmark.py keeps its advice without capital and final dot, to place it anywhere."""
    text = str(text).rstrip(". ")
    return text[:1].upper() + text[1:] + "."


def outcome(gain: float | None, t: dict) -> str:
    """Badge of a case that benchmark.py compared."""
    if gain is None:
        return ""
    colour, key = ("good", "won") if gain > 0 else ("bad", "lost") if gain < 0 else ("undecided", "tied")
    return f' <span class="score {colour}">{esc(t[key])}</span>'


def outdated(iteration: Path, data: dict, changed: bool) -> list:
    """Why the verdict no longer holds: these runs used another text of the skill, or their grades are not the ones it counted."""
    meta, extra = (data.get(k) if isinstance(data.get(k), dict) else {} for k in ("metadata", "forgeron"))
    out, skill = [], L.inside(iteration.parent.parent, meta.get("skill_path"))      # benchmark.json only keeps its name: the workspace is beside it
    if changed or skill and L.find_skill_md(skill) and not E.is_current(meta, skill):
        out.append("changed" if changed or meta.get("fingerprint") else "unproven")
    if extra and isinstance(data.get("runs"), list) and data["runs"] != benchmark.as_saved(benchmark.collect(iteration)[0]):
        out.append("regraded")
    return out


def show_summary(iteration: Path, t: dict, lang: str, changed: bool) -> tuple:
    """(skill name, verdict, warnings and table, {case: gain}) from benchmark.json."""
    data = E.read_json(iteration / "benchmark.json")
    data = data if isinstance(data, dict) and isinstance(data.get("run_summary"), dict) else {}
    alerts = "".join(f'<p class="alert bad">{esc(t[key])}</p>' for key in outdated(iteration, data, changed))
    if not data:
        return "", f'{alerts}<p class="verdict">{esc(t["no_verdict"])}</p>', {}
    extra = data.get("forgeron") if isinstance(data.get("forgeron"), dict) else {}
    word, pair, said, who = str(extra.get("verdict", "")), extra.get("paired") or {}, extra.get("warnings") or [], E.Evidence(benchmark=data).measured_with
    line = f'<b class="score {COLOUR.get(word, "undecided")}">{esc(t.get(word, word))}</b>' if word else esc(t["no_verdict"])
    if word and who:
        line += f" {esc(t['with'].format(who))}"
    advice = extra.get("advice") if lang == "fr" else REASON.get(word)
    if advice:
        line += f" {esc(_sentence(advice))}"
    if pair.get("gain") is not None:
        line += f" {esc(t['gap'].format(benchmark.points(pair['gain'])))}. {esc(t['tally'].format(pair['wins'], pair['losses'], pair['ties']))}."
    warnings = f'<h4>{esc(t["warnings"].format(len(said)))}</h4>' if said else ""
    if said and lang == "fr":
        warnings += f'<ul class="warnings">{"".join(f"<li>{esc(_sentence(w))}</li>" for w in said)}</ul>'
    rows = []
    for config in sorted((c for c in data["run_summary"] if c != "delta"), key=lambda c: (ORDER.index(c) if c in ORDER else 9, c)):
        s, rate = data["run_summary"][config], benchmark.success(extra, config)

        def cell(key, scale=1.0, digits=0, unit=""):
            v = s.get(key) or {}
            return number(v["mean"] * scale, lang, digits) + unit if v.get("n", 1) and v.get("mean") is not None else "—"
        rows.append(f"<tr><td>{esc(t.get(config, config))}</td><td>{cell('pass_rate', 100, 0, chr(160) + '%') if rate is None else number(100 * rate, lang) + chr(160) + '%'}</td><td>{cell('tokens')}</td>"
                    f"<td>{cell('time_seconds', 1, 1, chr(160) + 's')}</td><td>{esc((s.get('pass_rate') or {}).get('n', ''))}</td></tr>")
    head = "".join(f"<th>{esc(t[k])}</th>" for k in ("configuration", "rate", "tokens", "time", "runs"))
    return (str((data.get("metadata") or {}).get("skill_name", "")), f'{alerts}<p class="verdict">{line}</p>{warnings}<div class="scroll"><table><tr>{head}</tr>{"".join(rows)}</table></div>',
            pair.get("by_case") or {})


def build(iteration: Path, lang: str) -> str:
    t = TEXT[lang]
    state = eval_kit.status(iteration)
    runs = state["runs"]
    if not runs:
        raise LookupError
    name, summary, gains = show_summary(iteration, t, lang, state["skill_changed"])
    name = name or re.sub(r"-workspace$", "", iteration.parent.name)
    before = previous_remarks(iteration)
    links, sections = [], []
    for case in sorted({r["case"] for r in runs}):
        meta = E.read_json(iteration / case / "eval_metadata.json")
        meta = meta if isinstance(meta, dict) else {}
        columns, scores = [], []
        mine = [r for r in runs if r["case"] == case]
        for config in sorted({r["configuration"] for r in mine}, key=lambda c: (ORDER.index(c) if c in ORDER else 9, c)):
            tries = [r for r in mine if r["configuration"] == config]
            rates = [g["result"]["pass_rate"] for g in (benchmark.load_run(iteration / r["folder"]) for r in tries) if g]
            if rates and not columns:
                scores.append(number(100 * sum(rates) / len(rates), lang) + "\u00a0%")
            columns.append(f"<article><h3>{esc(t.get(config, config))}</h3>" + "".join(show_run(iteration, r, i, t, lang) for i, r in enumerate(tries, 1)) + "</article>")
        anchor, title = f"case-{len(sections) + 1}", str(meta.get("eval_name") or case)
        badge = outcome(gains.get(title), t)
        links.append(f'<a href="#{anchor}">{esc(title)}</a>{badge}' + (f' <span class="soft">{scores[0]}</span>' if scores else ""))
        old = [v for k, v in before.items() if k == case or k.startswith(f"{case}-")]
        sections.append(
            f'<section class="case" id="{anchor}"><h2>{esc(title)}{badge}</h2>'
            + (f'<h4>{esc(t["request"])}</h4><pre class="request">{esc(meta["prompt"])}</pre>' if meta.get("prompt") else "")
            + (f'<h4>{esc(t["expected"])}</h4><p>{esc(meta["expected_output"])}</p>' if meta.get("expected_output") else "")
            + f'<div class="columns">{"".join(columns)}</div>'
            + "".join(f'<h4>{esc(t["before"])}</h4><p class="before">{esc(v)}</p>' for v in old)
            + f'<label for="{anchor}-note">{esc(t["remarks"])}</label><textarea id="{anchor}-note" data-run="{esc(case)}" placeholder="{esc(t["hint"])}"></textarea></section>')
    key = f"{name}/{iteration.name}/" + hashlib.sha256(str(iteration.resolve()).encode()).hexdigest()[:8]   # the path itself stays private
    return (f'<!DOCTYPE html>\n<html lang="{lang}">\n<head>\n<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{POLICY}">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{esc(name)}, {esc(iteration.name)} ({esc(t["title"])})</title>\n<style>{CSS}</style>\n</head>\n'
            f'<body data-key="{esc(key)}">\n<header><h1>{esc(name)}<small>{esc(t["title"])}, {esc(iteration.name)}</small></h1>{summary}</header>\n'
            f'<nav aria-label="{esc(t["cases"])}"><div>{"".join(f"<span>{x}</span>" for x in links)}</div></nav>\n<main>{"".join(sections)}</main>\n'
            f'<footer><p><button type="button" id="copy" data-done="{esc(t["copied"])}">{esc(t["copy"])}</button><button type="button" id="save">{esc(t["save"])}</button></p>'
            f'<p class="soft">{esc(t["how"])}</p></footer>\n<script>{SCRIPT}</script>\n</body>\n</html>\n')


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Crée une page web pour relire une itération : résultats côte à côte, notes et remarques.",
                                 epilog="Codes : 0 écrit · 2 usage · 3 aucun essai trouvé.")
    ap.add_argument("iteration", help="dossier de l'itération (ex. mon-skill-workspace/iteration-1)")
    ap.add_argument("--out", help="fichier à écrire (défaut : report.html dans le dossier de l'itération)")
    ap.add_argument("--lang", choices=tuple(TEXT), default="fr", help="langue de la page")
    args = ap.parse_args()
    iteration = L.user_path(args.iteration).resolve()
    if not iteration.is_dir():
        L.die(f"dossier introuvable : {args.iteration}")
    try:
        page = build(iteration, args.lang)
    except LookupError:
        print(f"Aucun essai trouvé dans {iteration} (attendu : <cas>/<configuration>/outputs/).", file=sys.stderr)
        return 3
    target = L.user_path(args.out) if args.out else iteration / "report.html"
    L.replace_text(target, page)
    print(f"Écrit : {target} ({len(page.encode('utf-8')) / 1024:.0f} Ko)\nOuvre la page dans un navigateur, écris tes remarques, puis copie-les dans la conversation ou enregistre feedback.json dans {iteration}.")
    return 0


if __name__ == "__main__":
    L.run(main)
