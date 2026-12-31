#!/usr/bin/env python3
"""Merge skills, or check a split, without losing anything silently.

Commands:
  compare   Should these skills be merged? Shared purpose, duplicates, some of
            the contradictions, statements on the same subject side by side,
            file collisions, licences, then a verdict.
  prepare   The mechanical part, in a new folder: files (collisions renamed,
            links updated), test cases, trigger requests, sources, licence, a
            SKILL.md left to write, merge.md, the list of what to decide, and
            merge.json, where the decisions and the labels of the pairs go.
            A link out of a skill is not followed, only named in merge.md.
  verify    Look for every rule, value, prohibition, file, test case and
            trigger word of the originals in the result. What it cannot find for
            sure is asked as a closed question. Anything left out on purpose
            needs a written reason in merge.json; a prohibition needs the
            agreement of the user. Give several results to check a split: the
            prohibitions that a single part holds are named (M019).

The first skill is the base: it keeps its file names. The originals are only
read. Comparison is lexical: it finds what to look at, a reader decides.

Exit codes: 0 done, or nothing lost without a reason; 1 losses (verify); 2 usage.

Examples:
  python3 merge_skills.py compare release-notes changelog-writer
  python3 merge_skills.py prepare release-notes changelog-writer --name release-writer --out drafts
  python3 merge_skills.py verify drafts/release-writer --from release-notes changelog-writer
  python3 merge_skills.py verify part-a part-b --from too-big-skill
"""
from __future__ import annotations

import argparse
import json
import math
import os
import posixpath
import re
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache
from itertools import combinations, count, groupby
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _evidence  # noqa: E402
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402
import bump_version  # noqa: E402
import find_conflicts  # noqa: E402
import init_skill  # noqa: E402
import sources as ledger  # noqa: E402

KEPT, MAYBE = 0.6, 0.4   # share of a statement's words, rare words counting more, found in one new statement
IN_SECTION = 0.8         # the same share when the words are spread over a whole new section
SAME = 0.6               # similarity of two statements that say the same thing
CONTAINED = 0.8          # share of a skill already found in another one: nothing left to merge
NEIGHBOUR = 0.1          # closeness from which two rules on one subject are worth reading together...
ALIKE = 0.2              # ... and the same when only their words are close
SHOWN, PER_SUBJECT = 12, 4   # pairs to label for two skills, and for one subject: a longer list is not read

GENERATED = re.compile(r"^(?:SKILL\.md|CHANGELOG\.md|README[\w.]*\.md|sources\.json|evals/(?:evals|trigger_queries)\.json|evals/results/.*)$", re.I)
NOTICE = re.compile(rf"^{L.NOTICE}$", re.I)
# Markdown that the skill or its tests are made of. Notices, input files and results are data: copied as they are, whatever their encoding.
OWN_TEXT = re.compile(rf"^(?!{L.NOTICE}$|(?:README[\w.]*|CHANGELOG)\.md$|evals/(?:results|(?:[^/]+/)?files)/).*\.md$", re.I)


def _is_supply(rel: str) -> bool:
    """A script, a template or data: neither the text, nor a test, a notice, or what prepare writes itself."""
    return not (GENERATED.match(rel) or OWN_TEXT.match(rel) or NOTICE.match(rel) or rel.lower().startswith("evals/"))


def _line(text) -> str:
    """One line of a report: what a skill says never starts another one."""
    return L.plain(re.sub(r"[\r\n]\s*", " ", str(text)))


def _text(path: Path) -> str:
    """The text of a file that must be read: taken for an empty one, it would lose its rules without a word."""
    text = L.decode_text(path.read_bytes())
    if text is None:
        raise ValueError(f"{path} n'est pas lisible en UTF-8 : convertis-le d'abord")
    return text.lstrip("\ufeff")


@dataclass
class Source:
    key: str
    skill: L.Skill
    files: dict = field(default_factory=dict)   # {relative path: Path}, without the links
    links: list = field(default_factory=list)   # relative paths: they lead out of the skill, nobody follows them
    units: list = field(default_factory=list)   # statements, with an id such as "release-notes:12"
    texts: dict = field(default_factory=dict)   # {relative path: text}, the instructions only
    examples: set = field(default_factory=set)  # ids of the statements that only show a case
    passing: set = field(default_factory=set)   # ids of those that tell nothing to do: table of contents, history

    @property
    def version(self) -> str:
        meta = self.skill.frontmatter.get("metadata")
        return _line(meta.get("version", "")) if isinstance(meta, dict) else ""

    @cached_property
    def digests(self) -> dict:
        """{relative path: hash of the content}"""
        return {rel: L.digest({"": p.read_bytes()}) for rel, p in self.files.items()}

    def file(self, name: str) -> Path | None:
        """One of its files, whatever the capitals."""
        return next((p for rel, p in self.files.items() if rel.lower() == name), None)

    def tests(self, name: str):
        """The content of a file of evals/, None when absent."""
        path = self.file(f"evals/{name}")
        data = L.read_json(path) if path else None
        if path and data is None:
            raise ValueError(f"{path} illisible : corrige le JSON, enregistre-le en UTF-8, ou ferme le programme qui l'utilise")
        return data


def _instructions(root: Path) -> list:
    """[(file, text, first line)] of the Markdown an agent follows, links left out."""
    sk = L.load_skill(root)
    return [("SKILL.md", sk.body, sk.body_start_line)] + [
        (rel, (L.read_text(p) or "").lstrip("\ufeff"), 1) for rel, p in L.iter_skill_files(root) if OWN_TEXT.match(rel) and not re.match(r"evals/|skill\.md$", rel, re.I) and not L.is_link(p)]


# "Never…", "Do not…", "Ne… pas", "No…", or an agreement to get first: losing one of these is not a matter of style.
_CLAUSE = r"(?:^|[.:;(!?—–•·,]|\b(?:and|but|then|so|please|et|mais|puis|donc)\s)\W{0,9}\b"
_NOT = r"(?:pas|plus|rien|ni|aucune?)"
_AGREEMENT = r"(?:confirm\w*|approv\w*|permission|consent|sign-?off|accord|validation|autorisation|feu vert|fai(?:s|tes|re) valider)"
_ASKED = rf"(?:ask|demande\w*|{_AGREEMENT})"
PROHIBITION = re.compile("|".join((
    r"\b(?:never|jamais|(?:must|shall|should)(?: not|n['’]t)|not (?:allowed|permitted)|forbidden|prohibited|(?:is|are) banned|under no circumstances|"
    r"interdi(?:t\w*|ction d(?:e|['’]))|proscri\w+|(?:sous|en) aucun (?:prétexte|cas))\b",
    r"\b(?:you|users?|agents?) may not (?!(?:be|have|need|want|see|know|find)\b)",   # elsewhere, "may not" nearly always means "perhaps not"
    rf"{_CLAUSE}(?:do not|don['’]t|refuse[rz]?|banned|défense d(?:e|['’]))\b", rf"{_CLAUSE}(?:on )?n(?:e\s|['’])[^.;:]{{0,60}}?\b{_NOT}\b",
    rf"\bne (?:doi(?:s|t|vent)|faut|devr\w+)\b[^.;:]{{0,40}}\b{_NOT}\b", r"(?:^|[.:;—–])\W{0,9}(?:no(?! one| longer| need)|aucune?|pas d(?:e|['’]))\b",
    rf"\b{_ASKED}\b[^.;]{{0,60}}\b(?:before|avant)\b", rf"\b(?:before|avant)\b[^.;]{{0,60}}\b{_ASKED}\b",
    rf"\b(?:wait|attend[sz]?|(?:only|seulement|uniquement) (?:after|once|if|when|with|après|si|quand|avec)|qu['’](?:après|avec))\b[^.;]{{0,60}}\b{_AGREEMENT}\b")), re.I)
# Inside a paragraph, an order is a verb followed by "the", "each", "them", "les"…: "Write the table", "relis-le", but not "After the merge".
_LINKING = "|".join(T.STOPWORDS - {"use", "ask", "do", "utilise", "utiliser"} | set(
    "so after before why unless would while whatever because once under inside whether like could within both even since until "
    "puis alors où après avant pendant depuis selon sous entre contre sauf dès aussi voici même pourquoi comment".split()))
_ORDER = re.compile("|".join((
    r"\b(?:never|always|must|don['’]t|do not|only|jamais|toujours|doi(?:t|s|vent)|obligatoire|interdit|seulement|ne\b.{1,40}\bpas)\b",
    rf"{_CLAUSE}(?!(?:{_LINKING})\b)(?:(?!\w*[^su]s\b|\w{{3,}}ing\b)[a-z]{{2,}} (?:the|an?|this|that|these|those|each|every|all|any|both|your|its|their|it|them|only|what|which|how|whether)\b"
    r"|[a-zà-ÿ]{2,}(?:-(?:les?|la|en|y)\b| (?:les?|la|une?|des|ce|cette|ces|ton|ta|tes|son|sa|ses|leurs?|votre|vos|chaque|tout|toute|tous|toutes|que|aux?|à)\b| (?:l|qu)['’]))")), re.I)
_ADJECTIVE = r"\W{0,9}(?:(?:good|bad|bon|mauvais|real|worked) )?"
_EXAMPLE_TITLE = re.compile(rf"{_ADJECTIVE}ex[ae]mples?\b", re.I)
_EXAMPLE = re.compile(rf"{_ADJECTIVE}ex[ae]mples?(?: [^:]{{0,60}})?\W{{0,3}}:", re.I)


def _forbids(text: str) -> bool:
    return bool(PROHIBITION.search(text))


# A heading made of these words alone forbids what stands under it: "What we never do", "À ne pas faire". "Never push to main" is a rule of its own.
_BAN_WORDS = {"Never": set("never not nots forbidden prohibited prohibition prohibitions banned ban bans".split()),
              "Ne jamais": set("jamais pas interdit interdits interdite interdites interdiction interdictions proscrit proscrits défendu".split()),
              "Avoid": {"avoid"}, "Éviter": {"éviter"}}
_LIGHT_WORDS = set("what things thing we you i to do does doing done this that these it ever must should may can ca allowed permitted the a list actions action operations "
                   "ce cela ça que qu on il tu nous vous à ne n fait faire fais faut doit dois doivent peut peux les des la le l liste choses chose est".split())
_NOUN = r"(?!(?:why|when|how|what|if|not|pourquoi|quand|comment|si|non|pas)\b)[^\W\d_]+(?:-[^\W\d_]+)?"
_BANNED_THINGS = [(re.compile(form), ban) for form, ban in ((r"(?:forbidden|prohibited|banned) [\w-]+", "Never"), (rf"{_NOUN} (?:strictement )?(?:interdit|proscrit)e?s?", "Ne jamais"),
                                                            (rf"{_NOUN} to avoid", "Avoid"), (rf"{_NOUN} à éviter", "Éviter"))]


def _ban_of(titles: tuple) -> tuple:
    """(ban that one of these headings puts on what stands under it, this heading), or two empty texts. "Do / don't" covers both."""
    for title in titles:
        for part in re.split(r"[:(—–]| - ", title.lower().replace("’", "'").replace("n't", " not")):
            words = set(re.findall(r"[^\W\d_]+|[/&+,]", part))
            for ban in [b for b, some in _BAN_WORDS.items() if words & some and words <= some | _LIGHT_WORDS] + [b for form, b in _BANNED_THINGS if form.fullmatch(re.sub(r"^[\W\d_]+|\W+$", "", part))]:
                return ban, title
    return "", ""


def _with_bans(units: list) -> list:
    """Under "Never", "Skip the review" says the opposite of what it says alone: each item takes the ban of its heading, or of the words that open its list."""
    out, intro = [], None
    for u in units:
        ban = _ban_of(u.above)[0] if u.kind in ("règle", "ligne") and not _refuses(u.text) else ""
        u = replace(u, text=f"{ban} {u.text}") if ban else u
        if intro and u.kind == "règle" and u.section == intro.section:
            if out[-1] is intro:
                out.pop()
            ban = re.sub(r" ?:(?=\W{0,9}$)", "", intro.text)   # no colon: the two make one clause
            out.append(replace(u, text=f"{ban} {u.text}"))
            continue
        found = PROHIBITION.search(u.text) if u.kind == "phrase" and len(u.text) <= 60 and re.search(r":\W{0,9}$", u.text) else None
        intro = u if found and len(u.text[: found.start()].split()) <= 3 else None   # a "do not" further on is only an aside
        out.append(u)
    return out


def _title(text: str) -> str:
    """A heading, or the line of a table of contents that leads to it, without number, link or punctuation."""
    return " ".join(re.findall(r"\w+", re.sub(r"^\W*(?:\d+|[a-z])[.)]\s", "", re.sub(r"\[([^\]]*)\]\(#[^)]*\)", r"\1", text)).lower()))


_HISTORY = re.compile(r"\W*(?:\d+\W+)?(?:change ?log|(?:versions?|release|revision) history|history|versions?|what(?:['’]?s| is| has)? (?:new|changed)|historique\b.*|"
                      r"ce qui (?:a changé|change)|journal des (?:modifications|changements|versions)|nouveautés)\W*$", re.I)
_PAST = re.compile(r"\W*(?:version |v)?\d+(?:\.\d+)+\b|\W*(?:\d{4}-\d\d|\d{1,2}[/.]\d{1,2}[/.]\d{2,4})", re.I)   # starts with a version or a date


def _passing(units: list) -> set:
    """Ids of the statements that tell nothing to do: a table of contents, the history of the versions. A ban stays a rule wherever it stands."""
    titles, out = {(u.file, _title(t)) for u in units for t in u.above}, set()
    for _, group in groupby(units, key=lambda u: (u.file, u.above, u.kind == "règle")):
        items = list(group)
        found = [u for u in items if (u.file, _title(u.text)) in titles]
        out |= {u.id for u in items if u in found or not _forbids(u.text)} if len(items) >= 3 and len(found) >= len(items) * 0.75 else set()
        for u in items:
            past = next((i for i, t in enumerate(u.above) if _HISTORY.match(t)), None)
            if past is not None and u.kind != "code" and any(map(_PAST.match, (u.text, *u.above[past + 1:]))) and not _forbids(u.text):
                out.add(u.id)
    return out


def _examples(units: list) -> set:
    """Ids of the statements that only show a case: under a heading "Example", or introduced by this word.
    A prohibition or a link to a file is a rule wherever it stands: when in doubt, a statement is not an example."""
    out, before = set(), None
    for u in units:
        introduced = u.kind == "code" and before is not None and before.id in out and before.section == u.section and before.text.rstrip("* ").endswith(":")
        if (introduced or _EXAMPLE_TITLE.match(u.section) or _EXAMPLE.match(u.text)) and "](" not in u.text and not _forbids(u.text):
            out.add(u.id)
        before = u
    return out


def load(paths: list) -> list:
    """Read the skills to compare. Raises ValueError on a wrong list, or on a file whose rules or tests cannot be read."""
    out: list = []
    for p in paths:
        if L.find_skill_md(L.user_path(p)) is None:
            raise ValueError(f"SKILL.md introuvable dans {p}")
        sk = L.load_skill(p)
        if any(s.skill.root == sk.root for s in out):
            raise ValueError(f"le même skill est donné deux fois : {p}")
        key, n = sk.name or sk.root.name, 2
        while any(s.key == key for s in out):
            key, n = f"{sk.name}-{n}", n + 1
        held = L.iter_skill_files(sk.root)
        links = [rel for rel, path in held if L.is_link(path) and rel.lower() != "skill.md"]
        src = Source(key, sk, {rel: path for rel, path in held if rel not in links}, links)
        src.tests("evals.json"), src.tests("trigger_queries.json")
        for rel, path in src.files.items():
            if OWN_TEXT.match(rel):
                _text(path)   # stops here when it cannot be read
        for rel, text, first in _instructions(sk.root):
            src.texts[rel] = text
            src.units += _with_bans(T.units(text, rel, first))
        for i, u in enumerate(src.units, 1):
            u.id = f"{key}:{i}"
        src.examples, src.passing = _examples(src.units), _passing(src.units)
        out.append(src)
    return out


# --------------------------------------------------------------------------
# what the new text keeps
# --------------------------------------------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _words(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def _short(text: str, size: int = 220) -> str:
    """On one line, and a cut that shows."""
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= size else text[: size - 1] + "…"


def _numbers(text: str) -> set:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,:/-]\d+)*", text)}


class Library:
    """Everything a set of skills says, searchable by statement, section, line and value."""

    def __init__(self, skills: list, extra: list, background: list):
        """skills: the Sources to search; extra: their other text files; background: statements that give words their weight."""
        self.units = [(s.key, u, T.content_set(u.text), _numbers(u.text)) for s in skills for u in s.units]
        self.sections: dict = {}
        self.holders: dict = {}   # {word: indexes of the statements that have it}
        for i, (owner, u, words, _) in enumerate(self.units):
            members, vocabulary = self.sections.setdefault((owner, u.file, u.section), ([], set()))
            members.append(i)
            vocabulary |= words
            for w in words:
                self.holders.setdefault(w, []).append(i)
        everything = "\n".join([t for s in skills for t in s.texts.values()] + extra)
        self.lines = {_norm(ln) for ln in everything.split("\n")}
        self.text = _norm(everything)
        self.tokens = set(re.findall(r"[\w./-]+", self.text))
        self.idf = T.TfIdf([*background, *(u.text for _, u, _, _ in self.units)]).idf

    def share(self, words: set, other: set) -> float:
        total = math.fsum(self.idf.get(w, 1.0) for w in words)          # sum() depends on the order of a set: chance would settle a tie
        return math.fsum(self.idf.get(w, 1.0) for w in words & other) / total if total else 1.0

    def shares(self, words: set) -> dict:
        """{index of a statement: share of these words found in it}. Those that have none are left out: a big skill has thousands."""
        found, total = {}, math.fsum(self.idf.get(w, 1.0) for w in words)
        for w in words:
            for i in self.holders.get(w, ()):
                found.setdefault(i, []).append(self.idf.get(w, 1.0))
        return {i: math.fsum(x) / total for i, x in found.items()} if words else dict.fromkeys(range(len(self.units)), 1.0)

    def find(self, unit: T.Unit) -> tuple:
        """(share found, indexes of the statements that may carry it)."""
        words = T.content_set(unit.text)
        shares = self.shares(words)
        best = max(shares.values(), default=0.0)
        near = {i for i, s in shares.items() if s >= MAYBE}
        for members, vocabulary in self.sections.values():
            s = self.share(words, vocabulary)
            if s >= IN_SECTION:
                best = max(best, KEPT)
                near.update(members)
            elif s >= KEPT:
                best = max(best, MAYBE)
                near.update(members)
            elif near & set(members):
                near.update(members)
        if unit.kind == "code":
            lines = [_norm(ln) for ln in unit.text.split("\n") if len(ln.strip()) > 2]
            best = max(best, sum(ln in self.lines for ln in lines) / len(lines) if lines else 1.0)
        return best, near

    def lost_values(self, unit: T.Unit, near: set, own_files: set = frozenset()) -> list:
        """Values, commands and addresses of a statement that the new text does not give any more.
        The skill's own files are left out: they may be renamed, and are checked one by one."""
        if unit.kind == "code":
            return []
        close = set().union(*(self.units[i][3] for i in near)) if near else set()
        lost = []
        for fact in sorted(T.hard_facts(unit.text)):
            if re.fullmatch(r"\d[\d.,:/-]*", fact):
                found = fact.replace(",", ".") in close
            else:
                n = _norm(fact)
                found = n in self.text or all(t in self.tokens or t in own_files for t in re.findall(r"[\w./-]+", n))
            if not found:
                lost.append(fact)
        return lost

    @lru_cache(maxsize=None)
    def near(self, text: str) -> list:
        """[(share of its words, does it contradict them, closeness, how, statement, place, sentence)] of the sentences that take a side on this one:
        those that disagree, and those with the same values that go the same way. Only a ban says a ban, and what denies ("no second pass") may become one."""
        words, numbers, ban, out = T.content_set(text), _numbers(text), _forbids(text), []
        for i, share in self.shares(words).items():
            for place, said, w in self.passages[i] if share >= MAYBE else ():
                told = self.share(words, w)
                how = told >= MAYBE and T.contradiction(text, said) or ""
                if how or told >= MAYBE and numbers <= _numbers(said) and (_forbids(said) == ban or not ban and _refuses(text)):
                    out.append((told, bool(how), self.share(w, words), how, i, place, said))
        return out

    def says(self, text: str) -> list:
        """The sentences that say the same thing, as `near` gives them."""
        return [x for x in self.near(text) if x[0] >= KEPT and not x[1]]

    def opposite(self, text: str) -> tuple:
        """(place, sentence, how) when the new text contradicts this one. () when it has it word for word, or when what agrees with it has more of its words."""
        near = self.near(text)
        best = max(near, default=(0, False))
        return (*best[-2:], best[3]) if best[1] and not any(_norm(x[-1]) == _norm(text) for x in near) else ()

    def quoted(self, answer: str) -> tuple:
        """(place, whole sentence) of the new text that an answer quotes, () when it quotes none. Only the words count: marks are lost in a copy.
        A quote that no single sentence holds is taken as it is."""
        for quote in (answer, re.sub(r"^[^«“\"]*[«“\"]|[»”\"][^»”\"]*$", "", answer)):
            words = f" {_words(quote)} "
            if " " in words.strip() and words in f" {_words(self.text)} ":
                return next(((place, said) for held in self.passages for place, said, _ in held if words in f" {_words(said)} "), ("", quote))
        return ()

    @cached_property
    def passages(self) -> list:
        """[[(place, sentence, words)]] of each statement: a sentence can be quoted, a whole block cannot."""
        several = len({owner for owner, *_ in self.units}) > 1
        return [[((f"{owner}/" if several else "") + u.location(), said, words) for said in (u.text.split("\n") if u.kind == "code" else [x for _, x in T.sentences(u.text)]) if (words := T.content_set(said))]
                for owner, u, *_ in self.units]

    def closest(self, text: str) -> tuple:
        """(closeness, place, sentence) of what comes nearest. Telling it all counts a little more than telling nothing else."""
        words = T.content_set(text)
        return max(((self.share(words, w) ** 0.6 * self.share(w, words) ** 0.4, place, said) for held in self.passages for place, said, w in held if words & w), default=(0.0, "", ""))


# --------------------------------------------------------------------------
# compare
# --------------------------------------------------------------------------

def _brief(u: T.Unit) -> dict:
    return {"id": u.id, "at": u.location(), "text": re.sub(r"\s+", " ", u.text)}


def pair_up(a: Source, b: Source) -> tuple:
    """(duplicates, contradictions, bans that share the words of an order) between two skills: [(unit a, unit b, similarity or reason)]."""
    words_a, words_b = ([(u, T.content_set(u.text), _forbids(u.text)) for u in s.units if u.kind != "code" and u.id not in s.examples | s.passing] for s in (a, b))
    same, against, apart = [], [], []
    for ub, wb, ban_b in words_b:
        best = None
        for ua, wa, ban_a in words_a:
            if not wa or not wb:
                continue
            s = len(wa & wb) / (len(wa) * len(wb)) ** 0.5
            if s < 0.35:
                continue
            reason = T.contradiction(ua.text, ub.text)
            if reason:
                against.append((ua, ub, reason))
            elif s >= SAME and ban_a != ban_b:
                apart.append((ua, ub, s))
            elif s >= SAME and (best is None or s > best[2]):
                best = (ua, ub, s)
        if best:
            same.append(best)
    return same, against, apart


# What two rules can disagree about without sharing a word: "Dates in ISO" and "Write 30/12/2026".
_COUNT = r"(?:\d[\d ]{0,9}|deux|trois|quatre|cinq|six|sept|huit|dix|two|three|four|five|seven|eight|ten)"
_SPAN = r"(?:caractères?|mots?|lignes?|pages?|phrases?|paragraphes?|characters?|chars|words?|lines?|rows?|sentences?|paragraphs?)"
SUBJECTS = {name: re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.I) for name, words in {
    "date ou durée": r"dates?|datée?s?|ISO 8601|UTC|fuseaux? horaires?|time ?zones?|délais?|deadlines?|échéances?|AAAA|YYYY|\d{4}-\d\d-\d\d|\d\d?[/-]\d\d?[/-]\d{4}|\d\d? ?h(?: ?\d\d)?|"
                     r"heures?|jours?|semaines?|mois|(?:un|par|chaque) an|ans|années?|hours?|days?|weeks?|months?|years?|daily|weekly|monthly|(?:lun|mar|mercre|jeu|vendre)di|(?:mon|tues|wednes|thurs|fri)day",
    "longueur ou nombre": rf"(?:{_COUNT}|une?|one)[ -](?:\w+[ -])?{_SPAN}|{_COUNT}[ -](?:\w+[ -])?\w{{4,}}s|longue(?:ur|ment)|length|concise?s?|brief|brevity|bref|brève|courte?s?|short(?:er)?|"
                          r"détails?|details?|au plus|au moins|maximum|minimum|limite?\w*|at (?:most|least)|no more than|(?:une?|the) seule?s?|single|only one",
    "nom ou emplacement": r"noms?|nomm\w+|names?|named|naming|s['’]appell\w+|numérot\w+|préfixes?|prefix\w*|suffix\w*|dossiers?|répertoires?|folders?|director(?:y|ies)|enregistre\w*|sauvegarde\w*|"
                          r"saved?|stored?|signe[rz]?|signed|objet|subject|`[^`\s]{0,200}(?:/[^`\s]{0,200}|\.[a-z]\w{0,20})`",
    "format": r"formats?|markdown|json|ya?ml|csv|html|pdf|docx?|(?:document|fichier) word|xlsx?|excel|tableaux?|tables?|listes?|lists?|puces?|bullets?(?: points?)?|prose|texte (?:brut|suivi)|plain text|"
              r"titres?|titles?|headings?|gabarits?|templates?|majuscules?|minuscules?|(?:upper|lower) ?case|gras|bold|indent\w*|espaces?|spaces?",
    "place dans le texte": r"commence\w*|(?:premi|derni)(?:er|ère)s? (?:mot|ligne|phrase|paragraphe)|fini[srt]?|termine\w*|en (?:tête|premier|dernier|haut|bas)|à la fin|au début|"
                           r"(?:first|last|opening|closing) (?:line|word|sentence|paragraph)|starts?|ends? with|at the (?:end|top|start|beginning|bottom)",
    "classement": r"ordre|(?<!in )order|trie\w*|class(?:e|er|ée?s?)|regroup\w+|sort\w*|group(?:e|er|ed)?|from the (?:most|least)|d[eu]s? (?:la )?plus|alphab[eé]ti\w*|chronologi\w*",
    "outil": r"npm|pnpm|yarn|bun|npx|pip|uv|poetry|conda|docker|pytest|unittest|jest|vitest|eslint|prettier|ruff|black|outils?|tools?|commandes?|commands?|scripts?|`[\w./-]+ [^`]*`",
    "version": r"versions? (?:minim\w+ )?(?:>=|≥)? ?\d[\d.]*|(?:node|python|java|php|ruby|go|react|django|postgres\w*|windows)(?:\.js)? ?(?:>=|≥)? ?\d[\d.]*|v\d+\.\d+[\d.]*|\d+\.\d+\+",
    "langue": r"langues?|languages?|français\w*|anglais\w*|french|english|traduis\w*|traduct\w*|translat\w*|spelling|orthographe",
    "ton": r"ton|tone|style|voix|voice|tutoi\w*|vouvoi\w*|neutre|neutral|formel\w*|formal\w*|superlati\w*|marketing|jargon|vocabulaire|vocabulary|[eé]mojis?|smileys?|poli\w*|polite\w*|courtois\w*|kindly|"
           r"friendly|relaxed|casual|professional\w*|professionnel\w*|chaleureu\w+|sobre\w*|(?:sois|be) direct|(?:première|deuxième|troisième|first|second|third) person(?:ne)?|« ?(?:je|tu|nous|vous) ?»|\"(?:I|we|you)\"",
    "destinataire": r"clients?|customers?|développeurs?|developers?|lecteurs?|readers?|grand public|audience|destinataires?|recipients?|équipes?|teams?|managers?|company|débutants?|beginners?|élèves?|étudiants?|"
                    r"students?|niveau|experts?|vise|s['’]adresse\w*|cible\w*|channel|receives?|préviens",
    "accord ou action sensible": r"accord|confirm\w*|autoris\w*|permissions?|approuv\w*|approv\w*|consent\w*|ask(?:ing)?|demande[rz]?|valide[rz]|relire|without waiting|sans attendre|directement|directly|"
                                 r"imm[eé]diate\w*|(?:right|straight) away|tout de suite|as soon as|dès qu['’e]?|supprim\w*|suppressions?|delet\w*|efface\w*|écrase\w*|overwrit\w*|push(?:es|ed)?(?! back)|"
                                 r"déploi\w*|deploy\w*|envoi\w*|envoy\w*|send\w*|transme\w*",
    "erreur": r"échecs?|échou\w*|erreurs?|fail\w*|errors?|retry|retries|réessa\w*|bloqu\w*|blocked",
}.items()}


def same_subject(a: Source, b: Source, same: list, against: list, room: int) -> tuple:
    """Statements of two skills about one subject, for a reader to compare: [(subject, unit a, unit b)] closest first,
    `room` pairs to show, then the others. A subject that comes up everywhere proves less than a rare one."""
    known = {(x.id, y.id) for x, y, _ in against}
    done = {u.id for x, y, _ in same for u in (x, y)} | a.examples | b.examples | a.passing | b.passing
    units = [[u for u in s.units if u.kind != "code" and u.id not in done and not re.search(r":\W{0,9}$|\{\w+\}", u.text)] for s in (a, b)]   # an introduction or a template line is no rule
    everything, first = units[0] + units[1], len(units[0])
    vectors = T.TfIdf([u.text for u in everything]).vectors
    about = [{name: len(found) / max(len(re.findall(r"`[^`]*`|\w{2,}", u.text)), 1) for name, rx in SUBJECTS.items() for found in [rx.findall(u.text)] if found} for u in everything]
    often = [Counter(name for x in part for name in x) for part in (about[:first], about[first:])]
    pairs = []
    for i, x in enumerate(units[0]):
        for j, y in enumerate(units[1], first):
            subjects = about[i].keys() & about[j].keys()
            if not subjects and vectors[i].keys().isdisjoint(vectors[j]):
                continue
            near = T.TfIdf.cosine(vectors[i], vectors[j])
            told, subject = max(((math.sqrt(about[i][n] * about[j][n] / (1 + math.log(often[0][n] * often[1][n]))), n) for n in subjects), default=(0, "mots communs"))
            if near + told >= (NEIGHBOUR if told else ALIKE) and (x.id, y.id) not in known:
                pairs.append((near + told, subject, x, y))
    pairs.sort(key=lambda p: -p[0])
    shown, used = [], Counter()
    for limit in (1, 2):   # every statement once before any of them comes back
        for p in pairs:
            _, subject, x, y = p
            if len(shown) < room and p not in shown and used[subject] < PER_SUBJECT and max(used[x.id], used[y.id]) < limit:
                shown.append(p)
                used.update((subject, x.id, y.id))
    return [p[1:] for p in pairs if p in shown], [p[1:] for p in pairs if p not in shown]


def _spotted(n: int) -> str:
    """The number of contradictions is never the whole story."""
    return f"{n} repérée(s), d'autres sont probables"


def _one_file(name: str) -> str:
    """The same for all the names that are one file on Windows or macOS, which ignore the case, or the way an accent is stored."""
    return L.one_accent(name).casefold()


def collisions(sources: list) -> list:
    """Paths used by several skills: [{path, status identical|different, owners}]"""
    owners: dict = {}
    for s in sources:
        for rel in s.files:
            if not GENERATED.match(rel):
                owners.setdefault(_one_file(rel), []).append((s.key, rel, s.digests[rel]))
    return [{"path": group[0][1], "status": "identical" if len({d for _, _, d in group}) == 1 else "different", "owners": [k for k, _, _ in group]}
            for group in owners.values() if len(group) > 1]


PERMISSIVE = {"mit", "mit-0", "bsd-2-clause", "bsd-3-clause", "apache-2.0", "isc", "0bsd", "unlicense", "cc0-1.0", "cc-by-4.0", "bsl-1.0", "zlib"}
RESTRICTED = re.compile(r"proprietary|propriétaire|all rights reserved|tous droits réservés|complete terms|\bCC-BY-N|\bBUSL|\bSSPL|commercial", re.I)
KNOWN_NOTICES = ((r"apache license", "Apache-2.0"), (r"mit license|permission is hereby granted, free of charge", "MIT"), (r"gnu affero", "AGPL-3.0-only"), (r"gnu lesser", "LGPL-3.0-only"),
                 (r"gnu general public license\s+version 2", "GPL-2.0-only"), (r"gnu general public license", "GPL-3.0-only"), (r"mozilla public license", "MPL-2.0"), (r"creative commons", "CC-BY-4.0"))


def license_of(s: Source) -> str:
    declared = _line(s.skill.frontmatter.get("license") or "").strip()
    notice = next((_norm(p.read_bytes()[:1500].decode("utf-8", "replace")) for rel, p in s.files.items() if NOTICE.match(rel) and not rel.lower().startswith("notice")), "")
    if declared and not re.search(r"licen[cs]e[\w.-]{0,40}\.(?:txt|md)|see licen[cs]e|voir licen[cs]e", declared, re.I) or not notice:
        return declared
    return next((spdx for rx, spdx in KNOWN_NOTICES if re.search(rx, notice)), declared)


def licences(sources: list) -> dict:
    """What the licences allow for a merged skill. A help to decide, not legal advice."""
    each = {s.key: license_of(s) for s in sources}
    distinct = list(dict.fromkeys(v for v in each.values() if v))
    res = {"each": each, "expression": " AND ".join(f"({v})" if " OR " in v and len(distinct) > 1 else v for v in distinct)}
    without = [k for k, v in each.items() if not v]
    closed = [k for k, v in each.items() if v and RESTRICTED.search(v)]
    if closed:
        return {**res, "verdict": "bloquante", "why": f"{', '.join(closed)} : licence qui réserve des droits. Fusion à usage privé seulement, sauf accord écrit de l'auteur."}
    if without:
        return {**res, "verdict": "inconnue", "why": f"{', '.join(without)} : aucune licence, l'auteur garde donc tous ses droits. Si c'est l'utilisateur, il choisit une licence ; sinon, demander l'accord avant de partager."}
    if all(v.lower() in PERMISSIVE for v in distinct):
        return {**res, "verdict": "compatible", "why": "licence identique." if len(distinct) == 1 else "licences permissives : garde les deux mentions et les fichiers de licence."}
    return {**res, "verdict": "à confirmer", "why": f"{', '.join(v for v in distinct if v.lower() not in PERMISSIVE)} : licence réciproque ou inconnue de l'outil. Elle peut s'imposer à tout le skill fusionné ; fais valider avant de partager."}


def compare(sources: list) -> dict:
    pairs = []
    entries = [{"name": s.key, "path": str(s.skill.root), "scope": "", "text": find_conflicts.profile_text(s.skill)} for s in sources]
    index = T.TfIdf([e["text"] for e in entries])
    libraries = {s.key: Library([s], [], [u.text for x in sources for u in x.units]) for s in sources}
    room = min(SHOWN, max(PER_SUBJECT, 2 * SHOWN // math.comb(len(sources), 2)))   # more skills, shorter lists: all of it must be read
    for (i, a), (j, b) in combinations(enumerate(sources), 2):
        same, against, apart = pair_up(a, b)
        close, others = same_subject(a, b, same, against, room)
        found, opposed = {}, {u.id for x, y, _ in against + apart for u in (x, y)}
        for x, y in ((a, b), (b, a)):
            lib = libraries[y.key]
            results = [lib.find(u) for u in x.units]
            found[x.key] = round(sum(share >= KEPT and u.id not in opposed and not lib.lost_values(u, near) for u, (share, near) in zip(x.units, results)) / max(len(x.units), 1), 2)
        words_a, words_b = set(index.docs[i]), set(index.docs[j])
        readable = T.words(entries[i]["text"])
        pairs.append({"a": a.key, "b": b.key, "purpose": round(T.TfIdf.cosine(index.vectors[i], index.vectors[j]), 2),
                      "overlap": round((len(same) + len(against) + len(apart)) / max(min(len(a.units), len(b.units)), 1), 2),   # two opposite rules still share a subject
                      "shared_terms": [readable.get(t, t) for t in sorted(words_a & words_b)][:12],
                      "duplicates": [{"a": _brief(x), "b": _brief(y), "similarity": round(s, 2)} for x, y, s in same],
                      "contradictions": [{"kind": r, "a": _brief(x), "b": _brief(y)} for x, y, r in against],
                      "same_subject": [{"key": f"{x.id} + {y.id}", "subject": name, "a": _brief(x), "b": _brief(y)} for name, x, y in close], "same_subject_left_out": len(others),
                      "neighbours": {u.id: name for name, x, y in reversed(others) for u in (x, y)}, "found_in_the_other": found})
    verdict, keep, reasons, groups = decide(sources, pairs)
    return {"skills": [{"key": s.key, "path": str(s.skill.root), "version": s.version, "license": license_of(s), "statements": len(s.units), "tokens": L.estimate_tokens(s.skill.body)} for s in sources],
            "pairs": pairs, "files": collisions(sources), "license": licences(sources), "verdict": verdict, "keep": keep, "groups": groups, "reasons": reasons}


def decide(sources: list, pairs: list) -> tuple:
    """(verdict, skill to keep, reasons, groups worth merging)"""
    size = {s.key: len(s.units) for s in sources}
    mixed = len({T.language(f"{s.skill.description}\n{s.skill.body}") for s in sources} - {""}) > 1
    for p in pairs:
        for x, y in ((p["a"], p["b"]), (p["b"], p["a"])):
            if len(sources) == 2 and not mixed and p["found_in_the_other"][x] >= CONTAINED and size[y] >= size[x]:
                return "REMPLACER", y, [f"{p['found_in_the_other'][x]:.0%} de « {x} » se trouve déjà dans « {y} » : garde « {y} », ajoute-lui le peu qui manque, puis retire « {x} »."], []
    reasons, near = [], 0
    group = {s.key: {s.key} for s in sources}
    for p in pairs:
        if p["purpose"] >= find_conflicts.STRONG or p["overlap"] >= 0.3:
            joined = group[p["a"]] | group[p["b"]]
            group.update(dict.fromkeys(joined, joined))
        near += p["purpose"] >= find_conflicts.WATCH or p["overlap"] >= 0.1
        reasons.append(f"« {p['a']} » et « {p['b']} » : objectif proche à {p['purpose']:.0%}, {len(p['duplicates'])} doublon(s), contradictions : {_spotted(len(p['contradictions']))}.")
    groups = [[k for k in size if k in g] for i, g in enumerate(group.values()) if len(g) > 1 and g not in list(group.values())[:i]]
    total = sum(L.estimate_tokens(s.skill.body) for s in sources)
    if total > L.BODY_MAX_TOKENS and (groups or near):
        reasons.append(f"Ensemble, les deux textes font environ {total} tokens : garde les règles communes dans SKILL.md et une référence par cas.")
    if mixed:
        return "À DÉCIDER", None, [*reasons, "Langues différentes : seuls les mots sont comparés, lis toi-même les deux descriptions."], groups
    if groups and len(groups[0]) == len(sources):
        return "FUSIONNER", None, [*reasons, "Même besoin : un seul skill évite que l'agent hésite entre eux."], groups
    if groups:
        return "À DÉCIDER", None, [*reasons, f"À réunir d'abord : {' ; '.join(' + '.join(g) for g in groups)}. Garde les autres séparés, sauf si l'utilisateur les demande avec les mêmes mots."], groups
    if near:
        return "À DÉCIDER", None, [*reasons, "Besoins voisins : fusionne si l'utilisateur les demande avec les mêmes mots ; sinon, précise la frontière dans chaque description, dans sa langue (« Pas pour … (voir <voisin>) » ou « Not for … (see <neighbour>) »)."], groups
    return "GARDER SÉPARÉS", None, [*reasons, "Besoins différents : réunis, chacun chargerait à chaque usage des consignes inutiles."], groups


# --------------------------------------------------------------------------
# prepare
# --------------------------------------------------------------------------

def _free(name: str, key: str, taken) -> str:
    """This name, or the first free one of "a-beta.py", "a-beta-2.py", "a-beta-3.py"…"""
    (stem, ext), free, n = posixpath.splitext(name), name, 1
    while taken(free):
        free, n = f"{stem}-{key}{ext}" if n == 1 else f"{stem}-{key}-{n}{ext}", n + 1
    return free


def plan_files(sources: list) -> list:
    """Where each file goes: [{from, path, to, status copied|identical|renamed}]. The base keeps its names."""
    taken: dict = {}
    out = []

    def differs(name, digest):
        return taken.get(_one_file(name), ("", digest))[1] != digest

    for s in sources:
        key, folders = L.folder_name(s.key), {}   # test case folders move as a whole
        for rel, digest in s.digests.items():
            m = re.match(r"evals/([^/]+)/", rel)
            if m and m.group(1) not in ("files", *folders) and differs(rel, digest):
                folders[m.group(1)] = _free(m.group(1), key, lambda name: any(t.startswith(_one_file(f"evals/{name}/")) for t in taken))
        for rel, digest in s.digests.items():
            if GENERATED.match(rel):
                continue
            m = re.match(r"evals/([^/]+)/", rel)
            to = f"evals/{folders[m.group(1)]}/{rel[m.end():]}" if m and m.group(1) in folders else rel
            to = _free(to, key, lambda name: differs(name, digest))
            status = "identical" if _one_file(to) in taken else "copied" if to == rel else "renamed"
            taken.setdefault(_one_file(to), (to, digest))
            out.append({"from": s.key, "path": rel, "to": taken[_one_file(to)][0], "status": status})
    return out


def _follow_renames(text: str, rel: str, renamed: dict) -> str:
    """Update the paths of renamed files in a Markdown text located at `rel`."""
    for old, new in renamed.items():
        text = re.sub(rf"(?<![\w/.-])((?:\.\.?/)*){re.escape(old)}(?![\w-])", lambda m, new=new: m.group(1) + new, text)
        if posixpath.dirname(old) == posixpath.dirname(rel):
            text = re.sub(rf"(?<=\]\(){re.escape(posixpath.basename(old))}(?=[)#])", lambda m, new=new: posixpath.basename(new), text)
    return text


def _scalar(text: str) -> str:
    """A value of the front matter, in quotes when YAML would read something else."""
    return text if re.fullmatch(r"[\w(](?:[\w .,()*/+-]|:(?=\S))*", text) else json.dumps(text, ensure_ascii=False)


def _cites(line: str, old: str, rel: str) -> bool:
    """Does this line of the file `rel` name the renamed file `old`, by its path, by its name, or in an import?"""
    path = Path(old)
    return old in line or rel != old and path.name in line or bool(re.search(rf"\b(?:import|from)\s+{re.escape(path.stem)}\b", line))


def _tools(value) -> list:
    return [_line(v) for v in value] if isinstance(value, list) else re.findall(r"[\w:*-]+(?:\([^()\n]*\))?", str(value or ""))


def draft(name: str, sources: list, license_expression: str, lang: str) -> str:
    """SKILL.md with everything mechanical filled in. The text is left to write."""
    todo = "TO COMPLETE" if lang == "en" else "À COMPLÉTER"
    say = {"en": ("what the merged skill does, then “Use when…” with the words of every original description", "Title",
                  f"write the instructions from ../{name}-workspace/merge.md: shared rules first, then one section per case", "Example",
                  "one new example only, request then result, that follows every rule above"),
           "fr": ("ce que fait le skill fusionné, puis « À utiliser quand… » avec les mots de toutes les descriptions d'origine", "Titre",
                  f"écris les consignes à partir de ../{name}-workspace/merge.md : règles communes d'abord, puis une section par cas", "Exemple",
                  "un seul exemple neuf, demande puis résultat, qui respecte toutes les règles ci-dessus")}[lang]
    base = next((s for s in sources if s.skill.name == name), None)
    version = f"{int((re.match(r'[0-9]{1,9}', base.version) or ['0'])[0]) + 1}.0.0" if base else "1.0.0"
    head = [f"name: {name}", "description: >-", f"  [{todo}: {say[0]}]" if lang == "en" else f"  [{todo} : {say[0]}]"]
    if license_expression:
        head.append(f"license: {_scalar(license_expression)}")
    needs = list(dict.fromkeys(str(s.skill.frontmatter["compatibility"]) for s in sources if s.skill.frontmatter.get("compatibility")))
    if needs:
        head.append(f"compatibility: {json.dumps(' ; '.join(needs)[:L.COMPATIBILITY_MAX], ensure_ascii=False)}")
    tools = list(dict.fromkeys(t for s in sources for t in _tools(s.skill.frontmatter.get("allowed-tools"))))
    if tools:
        head.append(f"allowed-tools: {_scalar(' '.join(tools))}")
    origin = ", ".join(f"{s.skill.name} {s.version}".strip() for s in sources)
    head += ["metadata:", f'  version: "{version}"', f"  merged-from: {json.dumps(origin, ensure_ascii=False)}"]
    colon = ":" if lang == "en" else " :"
    example = f"\n## {say[3]}\n\n[{todo}{colon} {say[4]}]\n" if any(s.examples for s in sources) else ""
    return "---\n" + "\n".join(head) + f"\n---\n\n# [{todo}{colon} {say[1]}]\n\n[{todo}{colon} {say[2]}]\n{example}"


def _input(written, key: str, moves: dict) -> str:
    """The new path of an input file of a test, which is looked for in the skill, in evals/, then in evals/files/. As written when it is none of its files."""
    places = [posixpath.normpath(p.as_posix()) for p in (L.named_file(Path(base), written) for base in (".", "evals", "evals/files")) if p]
    return next((moves[key, p] for p in places if (key, p) in moves), written)


def merge_cases(sources: list, moves: dict, name: str) -> dict:
    """evals.json of the merged skill: ids prefixed, file paths updated, a request on the same input files kept once with all that both expect."""
    cases: dict = {}   # {request and input files: test}

    def items(case, *names):
        value = next((case[n] for n in names if case.get(n)), [])
        return value if isinstance(value, list) else [value]

    for s in sources:
        data = s.tests("evals.json")
        for i, c in enumerate(items(data, "evals") if isinstance(data, dict) else [], 1):
            if not isinstance(c, dict):
                continue
            files = [_input(f, s.key, moves) for f in items(c, "files")]
            c = {**c, "id": f"{s.key}-{c.get('id', i)}", **({"files": files} if "files" in c else {})}
            known = cases.setdefault((_norm(str(c.get("prompt"))), *sorted(map(str, files))), c)
            if known is c:
                continue
            checks, results = items(known, "expectations", "assertions"), dict.fromkeys(str(x["expected_output"]) for x in (known, c) if x.get("expected_output"))
            known["expectations" if "expectations" in known else "assertions"] = checks + [a for a in items(c, "expectations", "assertions") if a not in checks]
            if results:
                known["expected_output"] = "\n".join(results)
    return {"skill_name": name, "evals": list(cases.values())}


def _queries(s: Source) -> list:
    data = s.tests("trigger_queries.json")
    return [q for q in data if isinstance(q, dict) and isinstance(q.get("query"), str)] if isinstance(data, list) else []


def merge_queries(sources: list) -> tuple:
    """(requests, those to read again: refused by some of the skills only). A request that one of them takes is now a positive."""
    merged, refused = {}, {}
    for s in sources:
        for q in _queries(s):
            key = _norm(q["query"])
            old = merged.setdefault(key, {**q})
            old["should_trigger"] = bool(old.get("should_trigger")) or bool(q.get("should_trigger"))
            if not q.get("should_trigger"):
                refused.setdefault(key, {})[s.key] = True
    return list(merged.values()), [{"query": merged[k]["query"], "refused_by": ", ".join(by), "should_trigger": merged[k]["should_trigger"]} for k, by in refused.items() if len(by) < len(sources)]


def prepare(sources: list, name: str, out: Path) -> dict:
    """Write the draft and its worksheet. Never overwrites anything, and leaves nothing behind when it stops on the way."""
    root, work = out / name, out / f"{name}-workspace"
    notes = work / "merge.json", work / "merge.md"
    found = next((p for p in (root, *notes) if p.exists()), None)
    if found:
        raise ValueError(f"{found} existe déjà : choisis un autre dossier avec --out")
    file = next((p for p in (out, *out.parents) if p.is_file()), None)
    if file:
        raise ValueError(f"{file} est un fichier : donne un dossier à --out")
    res, files = compare(sources), plan_files(sources)
    moves, mentions = {(f["from"], f["path"]): f["to"] for f in files}, []
    lang = T.language("\n".join(sources[0].texts.values())) or "fr"
    text = draft(name, sources, res["license"]["expression"], lang)
    cases, (queries, review) = merge_cases(sources, moves, name), merge_queries(sources)
    base = next((s for s in sources if s.skill.name == name), None)
    version = re.search(r'^  version: "([^"]+)"', text, re.M).group(1)
    origin, old_log = " + ".join(f"{s.skill.name} {s.version}".strip() for s in sources), base and base.file("changelog.md")
    log, _ = bump_version.changelog(_text(old_log) if old_log else None, version, "major", None, f"Merge of {origin}." if lang == "en" else f"Fusion de {origin}.", "\n".join(sources[0].texts.values()))
    joined = init_skill.empty_ledger(name)
    for s in sources:
        try:
            book = ledger.load_ledger(s.skill.root) if s.file("sources.json") else None
        except ValueError as exc:
            raise ValueError(f"{s.skill.root} : {exc}") from None
        if not book:
            continue
        for x in book["sources"]:
            locator = x.setdefault("locator", "")
            x["used_in"] = [moves.get((s.key, file), file) for file in x.get("used_in", [])]
            if (s.key, locator) in moves:
                x["locator"] = str(root / moves[s.key, locator])           # merge_into writes it from the new skill, like the others
        for f in book["facts"]:
            file, _, anchor = str(f.get("where", "")).partition("#")
            if (s.key, file) in moves:
                f["where"] = moves[s.key, file] + (f"#{anchor}" if anchor else "")
        ledger.merge_into(joined, book, root, s.skill.root)
    plan = {"schema": 1, "name": name, "sources": [{"key": s.key, "path": str(s.skill.root), "version": s.version, "license": license_of(s), "fingerprint": L.fingerprint(s.skill.root)} for s in sources],
            "decisions": {}, "labels": {p["key"]: "" for pair in res["pairs"] for p in pair["same_subject"]}, "files": files, "units": [{"id": u.id, "at": u.location(), "kind": u.kind, "section": u.section, "text": u.text} for s in sources for u in s.units]}
    try:
        with L.whole_folder(root) as new:
            for s in sources:
                renamed = {f["path"]: f["to"] for f in files if f["from"] == s.key and f["to"] != f["path"]}
                for f in files:
                    if f["from"] != s.key or f["status"] == "identical":
                        continue
                    path, to = s.files[f["path"]], new / f["to"]
                    if OWN_TEXT.match(f["path"]):
                        L.write_text(to, _follow_renames(_text(path), f["path"], renamed))
                        continue
                    data = path.read_bytes()
                    to.parent.mkdir(parents=True, exist_ok=True)
                    to.write_bytes(data)
                    to.chmod(path.stat().st_mode | 0o200)   # a script can still be run, and nothing is read-only
                    lines = [] if b"\x00" in data else data.decode("utf-8", "replace").split("\n")
                    mentions += [{"file": f["to"], "line": n, "old": old, "new": now} for n, line in enumerate(lines, 1) for old, now in renamed.items() if _cites(line, old, f["path"])]
            for rel, content in (("SKILL.md", text), ("CHANGELOG.md", log), ("evals/evals.json", cases["evals"] and cases), ("evals/trigger_queries.json", queries),
                                 ("sources.json", any(s.file("sources.json") for s in sources) and joined)):
                if content:
                    L.write_text(new / rel, content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2) + "\n")
            L.write_text(notes[0], json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
            L.write_text(notes[1], worksheet(name, sources, res, files, mentions, review))
    except BaseException:
        for note in notes:
            note.unlink(missing_ok=True)
        if work.is_dir() and not any(work.iterdir()):
            work.rmdir()
        raise
    return {"skill": str(root), "worksheet": str(notes[1]), "plan": str(notes[0]), "verdict": res["verdict"], "files": files, "links": [{"from": s.key, "path": rel} for s in sources for rel in s.links],
            "mentions": mentions, "queries_to_review": review}


def worksheet(name: str, sources: list, res: dict, files: list, mentions: list, review: list) -> str:
    out = [f"# Fusion vers « {name} »", "", f"Avis : **{res['verdict']}**. " + " ".join(res["reasons"]), "",
           "Écris `SKILL.md` à partir de cette fiche, puis lance `merge_skills.py verify`. Ce que tu laisses de côté volontairement s'écrit dans `merge.json`, champ `decisions` : "
           "`{\"identifiant\": \"raison en une phrase\"}`. Une interdiction ne se retire qu'avec l'accord de l'utilisateur."]
    number = count(1)

    def section(title, *lines):
        out.extend(["", f"## {next(number)}. {title}", "", *lines])

    def side(x):
        return f"`{x['id']}` {'' if x['at'].startswith('SKILL.md:') else '(' + x['at'] + ') '}{x['text']}"

    def once(a, b):
        return [f"- `{a['id']}` = `{b['id']}` {a['text']}"] if a["text"] == b["text"] else [f"- `{a['id']}` {a['text']}", f"  = `{b['id']}` {b['text']}"]

    against, close, same = ([x for p in res["pairs"] for x in p[kind]] for kind in ("contradictions", "same_subject", "duplicates"))
    section(f"Contradictions à trancher : {_spotted(len(against))}",
            *(ln for c in against for ln in (f"- **{c['kind']}**", *(f"  - `{x['id']}` {x['at']} : {x['text']}" for x in (c["a"], c["b"])))),
            *(["", "Pour chacune : une règle l'emporte (note la raison pour l'autre), ou les deux restent avec leur condition. Demande à l'utilisateur quand le choix lui appartient."] if against else []))
    if close:
        left_out = sum(p["same_subject_left_out"] for p in res["pairs"])
        section(f"Même sujet, à étiqueter ({len(close)})",
                "Compare chaque paire, puis complète le champ `labels` de `merge.json` : `contradiction` (à trancher aussi), `à combiner`, `identique` ou `sans rapport`. Ajoute de même les paires que tu trouves toi-même."
                + (f" {left_out} autre(s) paire(s), moins proche(s), ne sont pas montrées : leurs consignes portent un ≈ plus bas." if left_out else ""), "",
                *(ln for c in close for ln in (f"- **{c['subject']}** : {side(c['a'])}", f"  ↔ {side(c['b'])}")))
    section(f"Doublons ({len(same)}) : garde la meilleure formulation",
            *([ln for d in same for ln in once(d["a"], d["b"])] or ["Aucun."]))
    listed = {x["id"] for c in [*against, *close, *same] for x in (c["a"], c["b"])}
    neighbours = {k: v for p in res["pairs"] for k, v in p["neighbours"].items()}

    def line(u, mark=""):
        text = u.text.replace("\n", " ⏎ ")
        return f"- `{u.id}` " + (f"{text[:260]} … (suite : {u.location()})" if u.kind == "code" and len(text) > 260 else text + mark)

    shown = [u for s in sources for u in s.units if u.id in s.examples and u.id not in listed]
    blocks = [u for s in sources for u in s.units if u.kind == "code" and u.id not in s.examples]
    if shown:
        section(f"Exemples ({len(shown)}) : à remplacer par un seul",
                "Un agent imite l'exemple plus qu'il ne suit les règles. Écris donc **un seul exemple neuf**, contrôle-le règle par règle, et ne recopie pas les anciens. Si l'un d'eux est seul à montrer une règle, écris cette règle.",
                "", *map(line, shown))
    if blocks:
        section(f"Blocs de code ({len(blocks)}) : à reprendre", "Étapes, commandes et gabarits comptent comme des règles. Celui qui n'est qu'un exemple se traite comme les exemples.", "", *map(line, blocks))
    passing = [u for s in sources for u in s.units if u.id in s.passing - listed]
    if passing:
        section(f"Sommaires et historiques ({len(passing)}) : à ne pas recopier", "Refais le sommaire d'après le nouveau texte. L'historique va dans `CHANGELOG.md`.", "", *map(line, passing))
    listed.update(u.id for u in shown + blocks + passing)
    word_for_word = "À recopier **mot pour mot**, ici et dans la suite : aucune règle d'un autre skill n'y touche." + (
        " Sauf ce qui finit par ≈ et un sujet : un autre skill en parle, relis-les ensemble." if neighbours.keys() - listed else "")
    for s in sources:
        own = [u for u in s.units if u.id not in listed]
        section(f"Propre à {s.key} ({len(own)})", *([word_for_word] if s is sources[0] else []))
        place = None
        for u in own:
            if (u.file, u.section) != place:
                place = (u.file, u.section)
                out += ["", f"**{u.file} · {u.section or 'début'}**", ""]
            out.append(line(u, f" ≈ {neighbours[u.id]}" if u.id in neighbours else ""))
    section("Descriptions d'origine", *(f"- **{s.key}** : {s.skill.description}" for s in sources))
    if files:
        section("Fichiers", "| Origine | Fichier | Devient |", "|---|---|---|",
                *(f"| {f['from']} | `{f['path']}` | {'identique, gardé une fois' if f['status'] == 'identical' else '`' + f['to'] + '`' + (' (renommé)' if f['status'] == 'renamed' else '')} |" for f in files))
    links = [f"- {s.key} : `{rel}`" for s in sources for rel in s.links]
    if links:
        out += ["", "Liens laissés de côté, car ils mènent hors du skill. Recopie toi-même ce qu'ils désignent, si le skill fusionné en a besoin :", *links]
    if mentions:
        out += ["", "Chemins à corriger dans le code :"] + [f"- `{m['file']}:{m['line']}` cite `{m['old']}`, devenu `{m['new']}`" for m in mentions]
    fields = [(s.key, k, v) for s in sources for k, v in s.skill.frontmatter.items() if k not in L.STANDARD_FIELDS]
    if fields:
        out += ["", "Champs propres à un agent, à reprendre si le skill fusionné en a besoin :"] + [f"- {k} : `{f}: {v}`" for k, f, v in fields]
    lic = res["license"]
    section(f"Licence : {lic['verdict']}", f"{lic['why'][:1].upper() + lic['why'][1:]} Proposée : `{lic['expression'] or 'à choisir'}`.")
    if any(_tools(s.skill.frontmatter.get("allowed-tools")) for s in sources):
        out += ["", "Les autorisations (`allowed-tools`) ont été réunies : retire celles que le skill fusionné n'utilise pas."]
    if review:
        section("Demandes à relire dans trigger_queries.json", "Refusées par un seul skill : était-ce le travail de l'autre ? Si oui, passe-les à true. Sinon, garde false.", "",
                *(f"- « {r['query']} » (refusée par {r['refused_by']}{', déjà à true : un autre skill la prend' if r['should_trigger'] else ''})" for r in review))
    return "\n".join(map(_line, out)) + "\n"


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------

# Answers in merge.json: "présent : « sentence »" is checked, "accord de l'utilisateur : why" gives up a prohibition, anything else is a reason.
_PRESENT = re.compile(r"\W{0,9}pr[ée]sente?s?\b[\s:,–—-]*(.*)", re.I | re.S)
_AGREED = re.compile(r"\W{0,9}(?:(?:affaiblie?|absente?|weakened)s?\W{1,9})?(?:accord (?:de l['’])?utilisat\w+|user agreed)\s*:\s*\S+\s+\S", re.I)
_LABEL = re.compile(r"\W{0,9}(contradiction|a combiner|identique|sans rapport)\b")
_SHOWS = re.compile(r"\b(?:ex[ae]mple|entrée|sortie|input|output|avant|après|before|after)s?\b\W{0,4}:", re.I)
LOSSES = {"M001": ("error", "consigne introuvable dans le résultat", "Reprends-la, ou note pourquoi elle disparaît."),
          "M002": ("warning", "présent, affaibli ou absent ? Cite la phrase", ""),
          "M003": ("error", "valeur perdue : {}", "Rétablis la valeur, ou note le choix fait."),
          "M017": ("error", "interdiction introuvable dans le résultat", "Remets-la, ou cite la phrase qui la dit.")}
OPPOSED, GIVEN_UP = "consigne opposée", "côté abandonné"   # the first one comes from T.contradiction
AGAINST = {OPPOSED: "semble dire le contraire", "valeur différente": "donne une autre valeur", GIVEN_UP: "garde l'autre côté de la contradiction"}


def read_plan(path: Path) -> dict:
    """merge.json, {} when there is none. Raises ValueError when what the agent wrote in it would be ignored."""
    plan, rows = L.read_json(path) if path.is_file() else {}, {"files": ("from", "path", "to"), "sources": ("key",)}
    if (isinstance(plan, dict) and all(isinstance(plan.get(k, {}), dict) for k in ("decisions", "labels")) and all(isinstance(plan.get(k, []), list) for k in rows)
            and all(isinstance(x, dict) and all(isinstance(x.get(n), str) for n in names) for k, names in rows.items() for x in plan.get(k, []))):
        return plan
    raise ValueError(f"{path} illisible : corrige le JSON. « decisions » et « labels » s'écrivent {{\"clé\": \"texte\"}} ; le reste vient de prepare, laisse-le tel quel")


def _reason(decisions: dict, key: str, agreed: bool = False) -> str:
    """A reason is a sentence, not "ok". With `agreed`, it must say that the user gave up the rule.
    About a statement, "présent" is no reason but a claim, checked elsewhere."""
    text = str(decisions.get(key) or "").strip()
    if _PRESENT.match(text) and re.search(r":\d+$", key) or agreed and not _AGREED.match(text):
        return ""
    return text if len(text) >= 12 and len(text.split()) >= 3 else ""


def _matters(u: T.Unit) -> bool:
    """A rule, a row or a block matters by itself; a plain sentence only when it gives a value or an order."""
    return u.kind != "phrase" or bool(T.hard_facts(u.text) or _ORDER.search(u.text))


def _sentences(u: T.Unit) -> list:
    return [said for _, said in T.sentences(u.text)] if u.kind != "code" else []


def _prohibitions(u: T.Unit) -> list:
    return list(filter(_forbids, _sentences(u)))


def _refuses(text: str) -> bool:
    """A prohibition, or any other negation: "The report does not name anybody" may be a plain fact, but not once the result says the contrary."""
    return _forbids(text) or bool(T._NEGATION_RE.search(text))


def _owner(unit_id: str) -> str:
    return unit_id.rsplit(":", 1)[0]


def _rewritten(s: Source, other_side: set) -> list:
    """The statements of a skill, minus the files that the other side holds unchanged."""
    same = {rel for rel, digest in s.digests.items() if rel != "SKILL.md" and digest in other_side}
    return [u for u in s.units if u.file not in same]


def _labels(plan: dict, units: dict) -> tuple:
    """What the reader made of the pairs: (contradictions, {id: units that say the same}, pairs without a valid label)."""
    against, twins, missing = [], {}, []
    for key, label in plan.get("labels", {}).items():
        pair = [units[i] for i in key.split(" + ") if i in units]
        said = _LABEL.match(T.strip_accents(str(label).lower()))
        if len(pair) != 2 or not said:
            missing.append(key)
        elif said.group(1) == "contradiction":
            against.append((*pair, "relevée à la lecture"))
        elif said.group(1) == "identique":
            for x, y in (pair, pair[::-1]):
                twins.setdefault(x.id, []).append(y)
    return against, twins, missing


def _both_sides(lib: Library, a: T.Unit, b: T.Unit) -> list:
    """The sentence at stake on each side of a contradiction, and where the result says it: [(sentence, (place, sentence))] twice.
    () for a side that is not said, or less well than the other one by the same sentence."""
    _, _, *sides = max((bool(T.contradiction(x, y)), T.similarity(x, y), x, y) for x, _ in T._parts(a.text)[0] for y, _ in T._parts(b.text)[0])   # what T.contradiction compared
    best = [max(lib.says(x), default=()) for x in sides]
    return [(x, found[-2:] if found and found[0] >= lib.share(T.content_set(other), T.content_set(found[-1])) else ()) for x, other, found in zip(sides, sides[::-1], best)]


def _look_for(lib: Library, now: T.Unit, twins: list, own: set, translated: bool) -> tuple:
    """(share found, values lost, {sentence: what the result says against it}, prohibitions not found with their values) of a statement.
    A twin is another statement said to be identical: its wording may be the one that was kept."""
    bans, against = _prohibitions(now), {x: found for x in _sentences(now) for found in [lib.opposite(x)] if found}
    against = {x: found for x, found in against.items() if found[2] == OPPOSED or T.hard_facts(x) - T.hard_facts(found[1]) - own}   # a renamed file is no other value
    (share, near), unsaid = lib.find(now), [x for x in bans if x in against or not lib.says(x)]
    for twin in twins if share < KEPT or unsaid or against else []:
        found, others = lib.find(twin), _prohibitions(twin)
        if found[0] >= KEPT and all(map(lib.says, others)) and (others or not bans):
            (share, near), unsaid, against = found, [], {}
    values = lib.lost_values(now, set(range(len(lib.units))) if translated else near, own)
    unsaid += [x for x in bans if T.hard_facts(x) & set(values)] + [x for x, (_, _, how) in against.items() if how == OPPOSED and _refuses(x)]
    return share, values, against, [x for x in _sentences(now) if x in unsaid]


def _settle(lib: Library, now: T.Unit, against: dict, unsaid: list, answer: str) -> tuple:
    """((place, sentence) quoted by an answer "présent : « sentence »", why it does not settle the statement or "")."""
    quote = lib.quoted(answer)
    if not quote:
        return quote, "Ta réponse ne cite aucune phrase du résultat : recopie-la telle quelle."
    place, said = quote
    how = next((how for _, x, how in against.values() if x == said), None) or T.contradiction(" ".join(unsaid) or now.text, said)
    wrong = AGAINST[how] if how else "ne semble ni interdire ni demander un accord" if unsaid and not _refuses(said) else ""
    return quote, wrong and f"La phrase que tu cites {wrong}{place and ', '}{place} : « {_short(said)} »."


def _tell(lib: Library, now: T.Unit, code: str, values: list, against: dict, unsaid: list, refused: str) -> tuple:
    """(message, hint, evidence) for a statement that was not found: what is missing, and the sentence to judge from."""
    asked, also = [x for x in _sentences(now) if code != "M003" and (x in unsaid or x in against)], []
    shown = " ".join(asked) or now.text
    if shown != now.text:   # one answer settles the whole statement: say what else is in it
        rest = " ".join(x for x in _sentences(now) if x not in asked)
        also = [f"valeur perdue aussi : {', '.join(values[:4])}"] if values else []
        also += ["le reste de la consigne est à relire aussi"] if lib.find(replace(now, text=rest))[0] < KEPT else []
    close, place, said = lib.closest(" ".join(x for x in asked if x not in against) or ("" if against else now.text))
    ban, title = _ban_of(now.above)
    hint = [refused, f"L'interdiction vient du titre « {title} » : écris-la dans la règle elle-même." if ban and now.text.startswith(ban) else "",
            *(f"Le résultat {AGAINST[how]}, {where} : « {_short(x)} »." for where, x, how in dict.fromkeys(against.values()) if _short(x) not in refused),
            f"Le plus proche dans le résultat, {place} : « {_short(said)} »." if close >= ALIKE and _short(said) not in refused else "",
            "Rétablis la valeur." if unsaid and code == "M003" else LOSSES[code][2] or against and "Corrige-le, ou note pourquoi la consigne change.", "Y renoncer : « accord de l'utilisateur : sa raison »." if unsaid else ""]
    return " ; ".join([LOSSES[code][1].format(", ".join(values[:4])), *also]), " ".join(filter(None, hint)), shown if asked else _short(shown)


def verify(targets: list, sources: list, plan: dict) -> dict:
    """Everything the originals said that the new skill or skills do not say any more."""
    decisions, findings, explained = plan.get("decisions", {}), [], []

    def report(key, code, sev, message, file="SKILL.md", line=None, hint="", evidence="", agreed=False) -> bool:
        """Keep the finding, or the reason written for it. True when there is one."""
        reason, said = _reason(decisions, key, agreed), str(decisions.get(key) or "").strip()
        if said and not reason and not (code in LOSSES and _PRESENT.match(said)):
            lacking = "ne suffit pas pour une interdiction." if agreed else "n'est pas une raison : dis pourquoi en une phrase."
            hint = f"Ta réponse « {_short(said, 60)} » {lacking} {hint}"
        if reason:
            explained.append({"key": key, "code": code, "reason": reason, "text": evidence or message})
        else:
            findings.append({**L.Finding(code, sev, message, file, line, hint, evidence).to_dict(), "key": key})
        return bool(reason)

    digests = {d for t in targets for d in t.digests.values()}
    extra = [L.read_text(p) or "" for t in targets for rel, p in t.files.items() if _is_supply(rel)]
    lib = Library(targets, extra, [u.text for s in sources for u in s.units])
    lang_new = T.language("\n".join(text for t in targets for text in t.texts.values()))
    where = {(f["from"], f["path"]): f["to"] for f in plan.get("files", [])}
    counts = {"statements": 0, "kept": 0, "to_read": 0, "lost": 0, "with_reason": 0}
    quiet: dict = {"answered": {}, "quoted": {}, "dropped_examples": {}, "dropped_context": {}}   # {id: text}, no finding for these: name them
    against, twins, unlabelled = _labels(plan, {u.id: u for s in sources for u in s.units})
    if unlabelled:
        report("labels", "M018", "warning", f"{len(unlabelled)} paire(s) du même sujet sans étiquette", "merge.json", None,
               "Compare-les dans merge.md, puis écris dans le champ labels : contradiction, à combiner, identique ou sans rapport.", " · ".join(unlabelled))
    opposed = {frozenset((x.id, y.id)): (x, y, why) for x, y, why in [*against, *(c for a, b in combinations(sources, 2) for c in pair_up(a, b)[1])]}
    given_up: dict = {}   # {id: (its sentence, what the result says instead)}: the side of a contradiction that it does not keep
    for ua, ub, reason in opposed.values():
        (xa, here), (xb, there) = _both_sides(lib, ua, ub)
        if here and there and here != there:
            report(max((ub.id, ua.id), key=lambda side: (bool(_reason(decisions, side)), side in decisions)), "M004", "error", f"les deux côtés d'une contradiction sont restés ({reason})", f"{_owner(ub.id)}/{ub.file}", ub.line,
                   "Garde une règle, ou écris la condition de chacune, puis note le choix.", f"{_short(ua.text, 110)} ≠ {_short(ub.text, 110)}")
        given_up.update({u.id: (x, (*other, GIVEN_UP)) for u, x, mine, other in ((ua, xa, here, there), (ub, xb, there, here)) if other and not mine})

    for s in sources:
        lang = T.language("\n".join(s.texts.values()))
        translated = bool(lang and lang_new and lang != lang_new)
        if translated:
            report(f"language:{s.key}", "M013", "warning", f"« {s.key} » et le résultat ne sont pas dans la même langue : seules les valeurs sont comparées, relis les règles une par une")
        renamed = {old: new for (key, old), new in where.items() if key == s.key and old != new}
        own = {name.lower() for rel in s.files for name in (rel, posixpath.basename(rel), f"./{rel}")} | {n.lower() for n in renamed.values()}
        lost_by_file: dict = {}
        rewritten = _rewritten(s, digests)
        counts["statements"] += len(s.units)
        counts["kept"] += len(s.units) - len(rewritten)
        for u in rewritten:
            now = replace(u, text=_follow_renames(u.text, u.file, renamed))
            share, values, against, unsaid = _look_for(lib, now, twins.get(u.id, []), own, translated)
            if u.id in given_up:
                x, instead = given_up[u.id]
                against[x] = instead
                unsaid += [x] if _forbids(x) and x not in unsaid else []
            if u.id in s.passing:
                code = "" if share >= KEPT else "dropped_context"
            elif u.id in s.examples and len(sources) > 1:   # one new example replaces them all
                code = "" if share >= KEPT else "dropped_examples"
            elif translated:
                code = "M003" if values else "M002" if unsaid else "to_read"
            elif unsaid:   # another ban that goes the same way is a doubt, not a loss, unless a value is missing
                differs = {against[x][2] if x in against else "" if close >= KEPT and _forbids(said) else "far" for x in unsaid for close, _, said in [lib.closest(x)]}
                code = "M003" if values and differs <= {"", "valeur différente"} else "M017" if any(differs) or u.id in given_up else "M002"
            elif share < KEPT and not against and not _matters(u):
                code = "dropped_context"
            else:
                turned = u.id in given_up or any(how == OPPOSED and _forbids(said) for _, said, how in against.values())
                code = "M001" if share < MAYBE else "M003" if values else "M001" if turned else "M002" if share < KEPT or against else ""
            answer = _PRESENT.match(str(decisions.get(u.id) or ""))
            quote, refused = _settle(lib, now, against, unsaid, answer.group(1)) if code in LOSSES and answer else ((), "")
            if quote and not refused:
                quiet["answered"][u.id], quiet["quoted"][u.id] = _short(u.text), {"at": quote[0], "text": _short(quote[1])}
                code = ""
            if code in LOSSES:
                lost_by_file.setdefault(u.file, []).append((u, code, *_tell(lib, now, code, values, against, unsaid, refused), bool(unsaid)))
            elif code in quiet:
                quiet[code][u.id] = _short(u.text)
            else:
                counts[code or "kept"] += 1
        for file, items in lost_by_file.items():
            total = sum(u.file == file for u in s.units)
            if file != "SKILL.md" and sum(code in ("M001", "M017") for _, code, *_ in items) >= total / 2:
                heap = [i for i in items if not i[-1]]   # a prohibition is named, never counted in a heap
                counts["lost"] += len(heap)
                counts["with_reason"] += len(heap) * report(f"file:{s.key}/{file}", "M005", "error", f"fichier de « {s.key} » dont le contenu a disparu", file, None,
                                                            "Reprends ses règles, ou note pourquoi il ne sert plus.", f"{len(items)} consigne(s) sur {total}")
                items = [i for i in items if i[-1]]
            for u, code, message, hint, evidence, forbids in items:
                counts["to_read" if code == "M002" else "lost"] += 1
                counts["with_reason"] += report(u.id, code, LOSSES[code][0], message, f"{s.key}/{u.file}", u.line, hint, evidence, agreed=forbids)
        _verify_files(s, targets, lib, digests, report)
        _verify_evals(s, targets, report)
        _verify_identity(s, targets, report)
        known = next((x for x in plan.get("sources", []) if x["key"] == s.key), None)
        if known and known.get("fingerprint") != L.fingerprint(s.skill.root):
            report(f"changed:{s.key}", "M011", "warning", f"« {s.key} » a changé depuis la préparation : relance prepare ailleurs, ou relis ses modifications")

    _verify_examples(targets, sources, digests, lib, report)
    if len(targets) > 1:
        def parts(text):
            return {lib.units[x[-3]][0] for x in lib.says(text)}

        rules, alone = [u for s in sources for u in s.units if u.kind != "code"], {}
        for ban in dict.fromkeys(x for u in rules for x in _prohibitions(u)):
            if len(holders := parts(ban)) == 1:
                alone.setdefault(*holders, []).append(_short(ban))
        for part, bans in alone.items():
            report(f"bans:{part}", "M019", "warning", "interdictions présentes dans cette seule partie : recopie-les dans toutes celles qui peuvent les enfreindre", f"{part}/SKILL.md", None,
                   "Si aucune autre partie ne peut les enfreindre, écris-le sous cette clé.", " · ".join(bans))
        twice = [u for u in rules if not _prohibitions(u) and len(parts(u.text)) > 1]
        if len(twice) > 0.2 * max(counts["statements"], 1):
            report("shared", "M014", "warning", f"{len(twice)} consigne(s) répétée(s) dans plusieurs parties : elles divergeront à la première modification", evidence=" · ".join(_short(u.text, 60) for u in twice[:3]))
    findings.sort(key=lambda f: ({"error": 0, "warning": 1}.get(f["severity"], 2), f["code"] != "M017", f["code"]))   # lost prohibitions first
    return {**counts, **quiet, "findings": findings, "explained": explained}


def _verify_examples(targets: list, sources: list, digests: set, lib: Library, report) -> None:
    """An agent follows the example more than the rules: the result needs one, which is not a copy of each old one."""
    old = [(u.id, T.content_set(u.text)) for s in sources for u in _rewritten(s, digests) if u.id in s.examples]
    before = {d for s in sources for d in s.digests.values()}
    new = [(T.content_set(u.text), u.id in t.examples or _SHOWS.search(u.text)) for t in targets for u in _rewritten(t, before)]
    copied = [{i for i, words in old if len(words) > 3 and lib.share(words, x) >= 0.9} for x, _ in new]
    if old and not any(copied) and not any(shows for _, shows in new):
        report("examples", "M015", "warning", "les originaux avaient des exemples, le résultat n'en a aucun", hint="Écris-en un neuf, qui respecte toutes les règles : un agent imite l'exemple plus qu'il ne suit les règles.")
    mixed = set().union(*(ids for ids in copied if len(set(map(_owner, ids))) == 1))   # an example that the originals share is no mix
    if len(set(map(_owner, mixed))) > 1:
        report("examples", "M016", "warning", f"exemples de plusieurs originaux recopiés tels quels : {', '.join(i for i, _ in old if i in mixed)}",
               hint="Remplace-les par un seul exemple neuf : chacun ne montre que les règles de son skill. Deux livrables séparés peuvent garder chacun le leur, si tu le notes.")


def _verify_files(s: Source, targets: list, lib: Library, digests: set, report) -> None:
    for rel in s.links:
        if not any(os.path.lexists(t.skill.root / rel) for t in targets):
            report(f"file:{s.key}/{rel}", "M005", "error", f"lien de « {s.key} » absent du résultat : personne n'a lu ce qu'il désigne", rel, None, "Recopie ce dont le skill a besoin, ou note pourquoi il ne sert plus.")
    for rel, p in s.files.items():
        if not _is_supply(rel) or s.digests[rel] in digests:
            continue
        lines = [_norm(ln) for ln in (L.read_text(p) or "").split("\n") if len(ln.strip()) > 3]
        kept = sum(ln in lib.lines for ln in lines) / len(lines) if lines else 0
        if kept < 0.6:
            report(f"file:{s.key}/{rel}", "M005", "error", f"fichier de « {s.key} » absent du résultat" if kept < 0.2 else f"fichier de « {s.key} » repris à {kept:.0%} seulement", rel, None,
                   "Reprends-le ou réunis-le avec l'autre, ou note pourquoi il ne sert plus.")


def _cases(s: Source) -> list:
    """[(id, request with the content of its input files)] of its tests."""
    held = {(s.key, rel): digest for rel, digest in s.digests.items()}
    return [(c.id, (_norm(c.prompt), *sorted(_input(f, s.key, held) for f in c.files))) for c in _evidence.load_cases(s.skill.root) if c.ready]


def _verify_evals(s: Source, targets: list, report) -> None:
    kept = {case for t in targets for _, case in _cases(t)}
    lost = [name for name, case in _cases(s) if case not in kept]
    if lost:
        report(f"evals:{s.key}", "M006", "error", f"{len(lost)} cas de test de « {s.key} » perdu(s) : {', '.join(lost[:5])}", "evals/evals.json", None, "Un comportement sans test finit par disparaître : reprends-les.")
    now: dict = {}
    for t in targets:
        for q in _queries(t):
            now[_norm(q["query"])] = now.get(_norm(q["query"]), False) or bool(q.get("should_trigger"))
    wrong = [q["query"] for q in _queries(s) if q.get("should_trigger") and not now.get(_norm(q["query"]))]
    if wrong:
        report(f"queries:{s.key}", "M007", "warning", f"{len(wrong)} demande(s) qui déclenchai(en)t « {s.key} » n'est (ne sont) plus testée(s)", "evals/trigger_queries.json", None, "Reprends-les comme positives.", " · ".join(wrong[:3]))


def _verify_identity(s: Source, targets: list, report) -> None:
    """Licence of every part, trigger words and old name."""
    spdx = license_of(s)
    for t in targets:
        inside = f" dans « {t.key} »" if len(targets) > 1 else ""
        if spdx.lower() not in str(t.skill.frontmatter.get("license") or "").lower():
            report(f"license:{s.key}", "M008", "error", f"la licence de « {s.key} » ({spdx}) n'est plus déclarée{inside}", hint="Ajoute-la au champ license, ou note l'accord obtenu.")
        for rel in filter(NOTICE.match, s.files):
            if s.digests[rel] not in t.digests.values():
                report(f"file:{s.key}/{rel}", "M008", "error", f"le fichier {rel} de « {s.key} » manque{inside} : sa licence impose en général de le garder", rel)
    had = T.words(T.promised(s.skill.description))
    has = {w for t in targets for w in T.tokenize(t.skill.description)}
    gone = [w for stem, w in had.items() if stem not in has]
    if len(had) >= 4 and len(gone) > len(had) / 2:
        report(f"description:{s.key}", "M009", "warning", f"la description ne contient plus : {', '.join(gone[:10])}", "SKILL.md", None, f"Sans ces mots, les demandes adressées à « {s.key} » risquent de ne plus déclencher.")
    names = {t.skill.name for t in targets}
    if s.skill.name not in names:
        for t in targets:
            for rel, text in t.texts.items():
                if re.search(rf"(?<![\w/.-]){re.escape(s.skill.name)}(?![\w/.-])", text):
                    report(f"name:{s.key}", "M012", "info", f"l'ancien nom « {s.skill.name} » est encore cité", rel, None, "Remplace-le si la phrase renvoie à l'ancien skill.")
                    return


# --------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------

def _say(text: str) -> None:
    print(_line(text))


def print_compare(res: dict) -> None:
    for s in res["skills"]:
        print(f"{s['key']} {s['version']} · {s['statements']} consignes · {s['tokens']} tokens · licence {s['license'] or 'absente'}")
    for p in res["pairs"]:
        print(f"\n{p['a']} / {p['b']} : objectif proche à {p['purpose']:.0%}" + (f" (mots communs : {', '.join(p['shared_terms'][:8])})" if p["shared_terms"] else ""))
        print("  Déjà présent dans l'autre : " + ", ".join(f"{v:.0%} de {k}" for k, v in p["found_in_the_other"].items()))
        left_out = f", et {p['same_subject_left_out']} autre(s) moins proche(s)" if p["same_subject_left_out"] else ""
        for title, sign, items, show in ((f"Contradictions : {_spotted(len(p['contradictions']))}", "≠", p["contradictions"], lambda x: x["kind"]),
                                         (f"Même sujet, à comparer : {len(p['same_subject'])}{left_out}", "↔", p["same_subject"], lambda x: x["subject"]),
                                         (f"Doublons : {len(p['duplicates'])}", "=", p["duplicates"], lambda x: f"{x['similarity']:.0%}")):
            print(f"  {title}")
            for x in items[:12]:
                _say(f"    [{show(x)}] {x['a']['at']} : {_short(x['a']['text'], 110)}")
                _say(f"      {sign} {x['b']['at']} : {_short(x['b']['text'], 110)}")
            if len(items) > 12:
                print(f"    … et {len(items) - 12} autres (--json)")
    print()
    _say(f"Fichiers de même nom et de contenu différent : {', '.join(f['path'] for f in res['files'] if f['status'] == 'different') or 'aucun'}")
    print(f"Licence : {res['license']['verdict']}. {res['license']['why']}")
    print(f"\nAvis : {res['verdict']}" + (f" (garder {res['keep']})" if res["keep"] else ""))
    for r in res["reasons"]:
        print(f"  · {r}")


def print_verify(res: dict, plan: Path) -> None:
    order = {"error": "À CORRIGER", "warning": "À RELIRE", "info": "INFO"}
    for f in res["findings"]:
        _say(f"[{order[f['severity']]}] {f['code']} {f['file']}{':' + str(f['line']) if f.get('line') else ''} — {f['message']}   (clé : {f['key']})")
        if f.get("evidence"):
            _say(f"      « {f['evidence']} »")
        if f.get("hint"):
            _say(f"      → {f['hint']}")
    if res["explained"]:
        print(f"\nChoix notés ({len(res['explained'])}), à annoncer à l'utilisateur :")
        for e in res["explained"]:
            _say(f"  · {_short(e['text'], 140)} → {e['reason']}")
    print(f"\n{res['statements']} consignes d'origine : {res['kept']} retrouvées, {res['to_read']} à relire, {res['lost']} absentes ou modifiées." + (f" Déjà expliquées : {res['with_reason']}." if res["with_reason"] else ""))
    if res["answered"]:
        print(f"Retrouvées d'après ta réponse ({len(res['answered'])}). Relis chaque paire : les deux phrases doivent demander la même chose.")
        for key, text in res["answered"].items():
            _say(f"  · {key} : « {text} »")
            _say(f"    {res['quoted'][key]['at'] or 'résultat'} : « {res['quoted'][key]['text']} »")
    if res["dropped_examples"]:
        print(f"Anciens exemples non repris ({len(res['dropped_examples'])}) : {', '.join(res['dropped_examples'])}")
    if res["dropped_context"]:
        print(f"Phrases sans consigne apparente, non reprises ({len(res['dropped_context'])}). Relis-les : une règle peut s'y cacher.")
        for key, text in res["dropped_context"].items():
            print(f"  · {key} {_short(text, 140)}")
    open_points = sum(f["severity"] == "warning" for f in res["findings"])
    errors = any(f["severity"] == "error" for f in res["findings"])
    if errors or open_points:
        print(f"\nPour répondre, écris dans {plan}{'' if plan.is_file() else ' (à créer)'}, champ decisions, sous la clé affichée :\n"
              "  présent : « la phrase du résultat »      la consigne y est, sous d'autres mots\n"
              "  affaibli : raison, ou absent : raison    c'est voulu (une raison seule suffit aussi)\n"
              "  accord de l'utilisateur : sa raison      seule façon de retirer une interdiction")
    if errors:
        print("\nCorrige, ou réponds, puis relance.")
    elif open_points:
        print(f"\nAucune perte certaine, mais {open_points} point(s) attendent ta réponse. Réponds, puis relance.")
    else:
        print("\nAucune perte trouvée sans raison écrite. Seuls les mots sont comparés : fais passer les tests des originaux avant de les remplacer.")


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Fusionne des skills, ou vérifie un découpage, sans rien perdre en silence.",
                                 epilog="Codes : 0 fait, ou rien de perdu sans raison · 1 pertes (verify) · 2 usage. Méthode : references/merging.md.")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("compare", help="faut-il fusionner ? doublons, contradictions, règles à comparer, fichiers, licences")
    p.add_argument("skills", nargs="+", help="dossiers des skills, le principal en premier")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("prepare", help="réunit fichiers, tests, sources et licences dans un nouveau dossier")
    p.add_argument("skills", nargs="+", help="dossiers des skills, le principal en premier")
    p.add_argument("--name", required=True, help="nom du skill fusionné")
    p.add_argument("--out", default=".", help="dossier parent du résultat (défaut : dossier courant)")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("verify", help="cherche chaque consigne d'origine dans le résultat, liste les pertes et les doutes")
    p.add_argument("skills", nargs="+", help="skill fusionné, ou les parties d'un découpage")
    p.add_argument("--from", dest="sources", nargs="+", required=True, help="skills d'origine")
    p.add_argument("--plan", help="merge.json (défaut : <nom>-workspace/merge.json à côté du résultat)")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        if args.command == "verify":
            targets, sources = load(args.skills), load(args.sources)
            path = L.user_path(args.plan) if args.plan else targets[0].skill.root.parent / f"{targets[0].skill.root.name}-workspace" / "merge.json"
            res = verify(targets, sources, read_plan(path))
            L.print_json(res) if args.json else print_verify(res, path)
            return 1 if any(f["severity"] == "error" for f in res["findings"]) else 0
        sources = load(args.skills)
        if len(sources) < 2:
            L.die("donne au moins deux skills")
        if args.command == "compare":
            res = compare(sources)
            L.print_json(res) if args.json else print_compare(res)
            return 0
        problems = init_skill.check_name(args.name)
        if problems:
            L.die(f"nom « {args.name} » refusé : {' ; '.join(problems)}")
        root = L.user_path(args.out).resolve() / args.name
        res = prepare(sources, args.name, root.parent)
    except ValueError as exc:
        L.die(str(exc))
    if args.json:
        L.print_json(res)
    else:
        print(f"Brouillon : {res['skill']}\nFiche de travail : {res['worksheet']}\nAvis : {res['verdict']}\n")
        print("Ensuite :\n  1. Lis toute la fiche, étiquette les paires du même sujet (merge.json, champ labels) et tranche les contradictions, avec l'utilisateur si le choix lui appartient.\n"
              "  2. Écris SKILL.md : règles communes, puis une section ou une référence par cas, et un seul exemple neuf.\n"
              f'  3. merge_skills.py verify "{root.as_posix()}" --from ' + " ".join(f'"{s.skill.root.as_posix()}"' for s in sources))
    return 0


if __name__ == "__main__":
    L.run(main)
