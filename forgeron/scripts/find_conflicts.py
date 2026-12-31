#!/usr/bin/env python3
"""Find skills that compete for the same requests.

Scans what is really installed on this machine: project folders up to the
repository root, user folders of each agent, installed Claude Code plugins.
Reports:
  - duplicate names: diverging versions, and identical copies unless each one
    is the only one some agent reads;
  - rivals, from shared vocabulary in name, description and headings
    (fort >= 0.35, à vérifier >= 0.17);
  - with --skill: its nearest neighbours, the requests of its
    evals/trigger_queries.json that another skill would win, and, for up to
    three close ones, the words of each and two lines to complete so that the
    description tells them apart;
  - the skills it cannot judge: a header no agent can read, another language, or
    one it does not know.
A hint, not a proof: confirm with trigger_eval.py --mode live.

Exit codes: 0 no strong conflict, 1 strong rival or duplicate name, 2 usage.

Examples:
  python3 find_conflicts.py
  python3 find_conflicts.py --skill path/to/my-skill
  python3 find_conflicts.py --roots ~/.claude/skills .agents/skills --json
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _agents as A  # noqa: E402
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402
import trigger_eval  # noqa: E402

# Calibrated on 62 public skills with known rivals: 12 known pairs, all ranked in the first four.
STRONG, WATCH = 0.35, 0.17
HELP_NEIGHBOURS, HELP_WORDS = 3, 6


def profile_text(sk: L.Skill) -> str:
    """What says what a skill is for: name, description without the needs it leaves to others, headings."""
    return " ".join([sk.name.replace("-", " "), T.promised(sk.description), *(s.title for s in L.sections(sk.body))])


def load(path: Path | str) -> L.Skill:
    """A skill whose header an agent can read. OSError otherwise: it never starts, so there is nothing to compare or to judge."""
    sk = L.load_skill(path)
    if sk.headless:
        raise OSError(f'en-tête de SKILL.md illisible : validate_skill.py "{sk.root}" dit quoi corriger')
    return sk


def load_entries(installed: list) -> tuple:
    """(what is needed to compare them, one line for each skill that cannot be read)"""
    out, unreadable = [], []
    for e in installed:
        try:
            text = profile_text(load(e.path))
        except OSError as exc:
            unreadable.append(f"{e.name} ({L.trouble(exc)})")
            continue
        out.append({"name": e.name, "description": e.description, "path": str(e.path), "scope": e.scope, "plugin": e.plugin,
                    "agents": list(e.agents), "seen_by": list(e.seen_by), "text": text, "language": T.language(text)})
    return out, unreadable


def chosen(sk: L.Skill, plugin: str = "") -> dict:
    """The same for the skill under study, installed or not."""
    text = profile_text(sk)
    return {"name": sk.name, "description": sk.description, "path": str(sk.root), "scope": "choisi", "plugin": plugin, "agents": [], "seen_by": [], "text": text, "language": T.language(text)}


SPOKEN = {"fr": "en français", "en": "en anglais", "": "dont la langue n'est pas reconnue"}


def apart(one: str, other: str) -> bool:
    """Not known to be the same language: the two texts may have few words in common whatever they say."""
    return not one or one != other


def left_out(skills: list, to: dict) -> list:
    """One sentence for each language of the skills that words cannot compare. `to`: {language: to what}."""
    out = []
    for language, spoken in SPOKEN.items():
        names = list(dict.fromkeys(e["name"] for e in skills if e["language"] == language))
        if names:
            shown = names if len(names) < 10 else [*names[:8], f"{len(names) - 8} autres"]
            verb = "n'ont pas été comparés" if len(names) > 1 else "n'a pas été comparé"
            out.append(" et ".join(filter(None, (", ".join(shown[:-1]), shown[-1]))) + f", {spoken}, {verb} {to[language]}.")
    return out


_ELSEWHERE = re.compile(rf"(?P<away>{T.EXCLUSION})|\b(?:never|elsewhere|jamais|sauf|instead of|rather than|plutôt que)\b", re.I)


def declared_boundary(a: dict, b: dict) -> bool:
    """True when one description sends the other skill's requests away: after "Not for…", what its name adds to this one, or most
    of its words (the only proof after "never…", which may start any rule), or its whole name, there or in the next sentence."""
    for mine, other in ((a, b), (b, a)):
        own, words = (set(T.tokenize(trigger_eval.plain(e["name"]))) for e in (mine, other))
        sentences = [s for _, s in T.sentences(mine["description"])]
        for i, sentence in enumerate(sentences):
            found = _ELSEWHERE.search(sentence)
            if found:
                after = sentence[found.end():]
                said = words & set(T.tokenize(trigger_eval.plain(after)))
                if said - own and (len(said) > max(1, len(words) / 2) or found["away"] and words - own <= said) or re.search(rf"(?<![\w-]){re.escape(other['name'])}s?(?![\w-])", " ".join([after, *sentences[i + 1: i + 2]]), re.I):
                    return True
    return False


def compare(entries: list, focus: str | None = None) -> dict:
    """Similarities between entries; only the pairs that involve the path `focus` when given.

    Below the threshold, a pair in two languages is not called different: `other_language` names its skill, the closest
    first (without focus, the skills of the rarer language or of an unknown one), and `not_compared` says it in full."""
    tfidf = T.TfIdf([e["text"] for e in entries])
    pairs, unknown = [], {}
    for i, a in enumerate(entries):
        for j in range(i + 1, len(entries)):
            b = entries[j]
            if a["name"] == b["name"] or (focus and focus not in (a["path"], b["path"])):
                continue
            similarity = round(T.TfIdf.cosine(tfidf.vectors[i], tfidf.vectors[j]), 3)
            if similarity < WATCH and apart(a["language"], b["language"]):
                unknown.update({k: max(similarity, unknown.get(k, 0)) for k, other in ((i, b), (j, a)) if focus or other["language"] or not entries[k]["language"]})
                continue
            first, second = (b, a) if focus == b["path"] else (a, b)
            shared = sorted(set(tfidf.docs[i]) & set(tfidf.docs[j]), key=lambda t: (-tfidf.idf[t], t))[:8]
            surface = T.words(a["text"]) if shared else {}
            pairs.append({"a": first["name"], "b": second["name"], "a_path": first["path"], "b_path": second["path"], "b_scope": second["scope"],
                          "similarity": similarity, "shared_terms": [surface.get(t, t) for t in shared], "boundary": similarity >= WATCH and declared_boundary(a, b)})
    pairs.sort(key=lambda p: (-p["similarity"], p["a"], p["b"]))
    for p in pairs:
        p["level"] = "fort" if p["similarity"] >= STRONG and not p["boundary"] else "à vérifier" if p["similarity"] >= WATCH else ""
    rare = min(("fr", "en"), key=[entries[k]["language"] for k in unknown].count)
    left = [e for e in (entries[k] for k in sorted(unknown, key=lambda k: -unknown[k])) if (e["path"] != focus if focus else e["language"] in (rare, ""))]
    spoken = {e["path"]: e["language"] for e in entries}
    more = "autres " * any({spoken[p["a_path"]], spoken[p["b_path"]]} == {"fr", "en"} for p in pairs if p["level"])   # some were close enough to be shown
    to = (dict.fromkeys(SPOKEN, next(f"à {e['name']}, {SPOKEN[e['language']]}" for e in entries if e["path"] == focus)) if focus else
          {"fr": f"aux {more}skills en anglais", "en": f"aux {more}skills en français", "": "aux autres skills"})
    return {"overlaps": [p for p in pairs if p["level"]], "other_language": [e["name"] for e in left], "not_compared": left_out(left, to),
            "neighbours": [{"name": p["b"], "path": p["b_path"], "scope": p["b_scope"], "similarity": p["similarity"]} for p in pairs[:5]] if focus else []}


# In the language of the description: these lines are copied as they stand.
_TO_COMPLETE = {"fr": ("ce que {0} fait et que {1} ne fait pas : …", "Pas pour <besoin de {1}> (voir {1})"),
                "en": ("what {0} does and {1} does not: …", "Not for <what {1} does> (see {1})")}


def boundary_help(entries: list, overlaps: list) -> list:
    """For the closest neighbours not told apart yet: the words that make an agent hesitate, those of each skill, two lines to complete.

    Names and descriptions only: an agent sees nothing else when it chooses.
    """
    texts = {e["path"]: f"{e['name'].replace('-', ' ')} {T.promised(e['description'])}" for e in entries}
    weights = dict(zip(texts, T.TfIdf(list(texts.values())).vectors))

    def words(path: str, wanted: set) -> list:
        """Readable words of a skill, the most telling first."""
        found = T.words(texts[path])
        return [found[t] for t in sorted(found, key=lambda t: -weights[path].get(t, 0)) if t in wanted][:HELP_WORDS]
    out = []
    for p in overlaps:
        me, other = p["a"], p["b"]
        mine, theirs = T.content_set(texts[p["a_path"]]), T.content_set(texts[p["b_path"]])
        if p["boundary"] or not mine & theirs:   # told apart already, or alike in their headings only
            continue
        out.append({"neighbour": other, "path": p["b_path"], "similarity": p["similarity"], "common": words(p["a_path"], mine & theirs),
                    "own": words(p["a_path"], mine - theirs - T.content_set(me.replace("-", " "))),
                    "theirs": words(p["b_path"], theirs - mine - T.content_set(other.replace("-", " "))),
                    "template": [line.format(me, other) for line in _TO_COMPLETE[T.request_language(texts[p["a_path"]])]]})
    return out[:HELP_NEIGHBOURS]


def _mark(path: str) -> str:
    """Fingerprint of a copy. One that cannot be read in full counts as different."""
    try:
        return L.fingerprint(Path(path))
    except OSError:
        return path


def find_duplicates(entries: list, focus: str | None = None) -> list:
    """Names found twice, unless the copies are identical and each one has its own reader: Claude Code the first, Codex the second."""
    by_name: dict = {}
    for e in entries:
        by_name.setdefault(e["name"], []).append(e)
    out = []
    for name, group in sorted(by_name.items()):
        if len(group) < 2 or focus and focus not in (e["path"] for e in group):
            continue
        identical, kept = len({_mark(e["path"]) for e in group}) == 1, list(group)

        def replaced(e: dict, copies: list) -> bool:
            """Do all its agents read another of these copies? Nobody knows for a folder given by its path."""
            return bool(e["agents"]) and set(e["seen_by"]) <= {a for x in copies if x is not e for a in x["seen_by"]}
        if identical and sum(not e["agents"] for e in group) < 2 and not any(replaced(e, group) for e in group):
            continue
        for e in reversed(group):       # a copy of the project is for its team, one of the user for the other projects
            if identical and replaced(e, [x for x in kept if x["scope"] == e["scope"]]):
                kept.remove(e)
        out.append({"name": name, "identical": identical, "spare": [e["path"] for e in group if e not in kept],
                    "paths": [{"path": e["path"], "scope": e["scope"], "plugin": e["plugin"]} for e in group]})
    return out


def lost_requests(sk: L.Skill, entries: list, queries: list) -> list:
    """Positive requests closer to another skill's description than to this one's."""
    others = [e for e in entries if e["name"] != sk.name and e["description"]]
    res = trigger_eval.static_eval(sk.description, [q for q in queries if q["should_trigger"]], others)
    return [{"query": r["query"], "winner": r["best_competitor"], "similarity": r["similarity"], "winner_similarity": r["best_competitor_similarity"]}
            for r in res if r["rank"] > 1 and r["best_competitor_similarity"] >= trigger_eval.STATIC_MIN_SIM]


def analyse(installed: list, skill: Path | None = None, queries: Path | None = None) -> dict:
    """Full report. `skill` limits it to one skill, added to the list if it is not installed."""
    entries, unreadable = load_entries(installed)
    focus, lost = None, []
    if skill:
        sk = load(skill)
        mine = next((e for e in entries if os.path.realpath(e["path"]) == os.path.realpath(sk.root)), None) or chosen(sk)
        focus, entries = mine["path"], [mine, *(e for e in entries if e is not mine)]
        qpath = queries or sk.root / "evals" / "trigger_queries.json"
        if qpath.is_file():
            try:
                lost = lost_requests(sk, entries, trigger_eval.read_queries(qpath))
            except ValueError:
                lost = []  # unfilled template: nothing to compare yet
    close = compare(entries, focus)
    return {"skills_scanned": len(entries), "duplicates": find_duplicates(entries, focus), **close, "lost_requests": lost,
            "boundary_help": boundary_help(entries, close["overlaps"]) if focus else [], "unreadable": unreadable,
            "skills": [{k: e[k] for k in ("name", "path", "scope", "plugin")} for e in entries]}


def print_left_out(res: dict, advice: str = "Compare toi-même leurs descriptions.") -> None:
    """The skills nothing was said about, so that silence is not taken for "no neighbour"."""
    if res["not_compared"]:
        print("\n" + " ".join([*res["not_compared"], advice]))
    for line in res["unreadable"]:
        print(f"\nIllisible : {L.plain(line)}")


def print_duplicates(duplicates: list, title: str) -> None:
    if duplicates:
        print(f"\n{title} :")
    for d in duplicates:
        print(f"  • {d['name']} : " + ("copies identiques, sans danger" if d["identical"] else "VERSIONS DIFFÉRENTES, l'agent peut charger la mauvaise : garde la bonne, remplace ou retire l'autre"))
        for p in d["paths"]:
            print(L.plain(f"      {p['path']} ({p['scope']}{' ' + p['plugin'] if p['plugin'] else ''})") + " : de trop, ses agents lisent déjà une autre copie" * (p["path"] in d["spare"]))


def print_report(res: dict, focus_name: str, show_list: bool) -> None:
    print(f"{res['skills_scanned']} skill(s) lu(s).")
    if show_list:
        for e in res["skills"]:
            print(f"  - {e['name']:<36} {e['scope']:<13} {L.plain(e['path'])}")
    print_duplicates(res["duplicates"], "Noms en double")
    helped = {h["path"]: h for h in res["boundary_help"]}
    for level, title in (("fort", f"Rivaux probables (similarité ≥ {STRONG})"), ("à vérifier", f"À vérifier (≥ {WATCH})")):
        pairs = [p for p in res["overlaps"] if p["level"] == level]
        if pairs:
            print(f"\n{title} :")
            for p in pairs[:15]:
                h = helped.get(p["b_path"])
                print(f"  • {p['a']} ↔ {p['b']} : {p['similarity']:.2f} — mots communs : {', '.join(h['common'] if h else p['shared_terms'])}")
                if h:
                    print(f"      propres à {p['a']} : {', '.join(h['own']) or '—'} · à {p['b']} : {', '.join(h['theirs']) or '—'}")
                    print("\n".join(f"      {line}" for line in h["template"]))
            if len(pairs) > 15:
                print(f"  … et {len(pairs) - 15} autres (--json pour tout voir)")
    if res["neighbours"]:
        print(f"\nVoisins les plus proches de « {focus_name} » : " + ", ".join(f"{n['name']} {n['similarity']:.2f}" for n in res["neighbours"]))
    if res["lost_requests"]:
        print("\nDemandes qui iraient à un autre skill :")
        for q in res["lost_requests"]:
            print(f"  • « {L.plain(q['query'])[:80]} » → {q['winner']} ({q['winner_similarity']:.2f} contre {q['similarity']:.2f})")
    print_left_out(res)
    if res["overlaps"] or res["lost_requests"]:
        boundary = ("écrire la frontière dans la description à partir des deux lignes sous le voisin" if helped
                    else "marquer la frontière dans chaque description (« Pas pour … » ou « Not for … », selon sa langue)")
        print(f"\nTrois issues : {boundary}, fusionner (merge_skills.py compare <dossier A> <dossier B>), "
              "ou retirer le moins utile (relevance.py --installed). Confirme avec trigger_eval.py --mode live.")
    elif not res["duplicates"]:
        print("\nAucun conflit détecté.")


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Repère les skills en concurrence : noms en double, rivaux, demandes captées par un autre.",
        epilog="Codes : 0 aucun conflit fort · 1 rival fort ou nom en double · 2 usage. Indice seulement : confirme avec trigger_eval.py --mode live.")
    ap.add_argument("--skill", help="ne compare que ce skill (dossier ou archive) aux autres")
    ap.add_argument("--queries", help="demandes de test à utiliser (défaut : evals/trigger_queries.json du skill)")
    ap.add_argument("--roots", nargs="+", help="dossiers de skills à analyser, au lieu des skills installés")
    ap.add_argument("--add-roots", nargs="+", default=[], help="dossiers ajoutés aux skills installés")
    ap.add_argument("--list", action="store_true", help="liste aussi tous les skills trouvés")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    for folder in (args.roots or []) + args.add_roots:
        if not L.user_path(folder).is_dir():
            L.die(f"dossier introuvable : {folder}")
    skill = None
    if args.skill:
        try:
            skill = L.open_skill(args.skill)
        except ValueError as exc:
            L.die(str(exc))
        if L.find_skill_md(skill) is None:
            L.die(f"SKILL.md introuvable dans {args.skill}")
    roots = A.custom_roots(args.roots) if args.roots else A.skill_roots()
    res = analyse(A.discover(roots + A.custom_roots(args.add_roots)), skill, L.user_path(args.queries) if args.queries else None)
    if args.json:
        L.print_json(res)
    else:
        print_report(res, L.load_skill(skill).name if skill else "", args.list)
    return 1 if res["duplicates"] or any(p["level"] == "fort" for p in res["overlaps"]) else 0


if __name__ == "__main__":
    L.run(main)
