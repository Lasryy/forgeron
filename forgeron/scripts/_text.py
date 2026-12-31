"""Text comparison helpers for forgeron scripts (standard library only).

Splits Markdown into comparable units (rules, table rows, sentences, code
blocks), measures lexical similarity in English and French, extracts the
"hard facts" a rewrite must keep, and spots likely contradictions.
Everything here is lexical: it finds candidates, a reader decides.
Not meant to be run directly.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

STOPWORDS = set(
    """a an and are as at be but by for from has have how if in into is it its of on or that the their them then
    there these this to was were what when where which who will with without can do does done not no use used using
    user users want wants asks ask also only any all more most other some such than too very via
    le la les un une des du de d l et ou en au aux pour par sur dans avec sans ce cet cette ces qui que quoi dont
    est sont être a ont son sa ses leur leurs plus moins ne pas ni se s il elle ils elles on y quand lorsque si
    utilise utiliser utilisateur tout tous toute toutes comme mais donc car vers chez
    """.split()
)

# Words that carry the direction of a rule, not its subject, as stems. "always" and "jamais" are not among them:
# without them, more rules of real skills looked opposed that were not.
_DIRECTION_WORDS = set("never must doit doivent should aucun interdit".split())


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _stem(w: str) -> str:
    for suf in ("ations", "ation", "ements", "ement", "ings", "ing", "ers", "ies", "ied", "eurs", "euse", "ees",
                "ee", "es", "ed", "er", "ly", "s", "e"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokenize(text: str) -> list:
    """Lower-case, accent-free, stemmed content words."""
    text = strip_accents(text.lower())
    words = re.findall(r"[a-z0-9]+(?:[.\-_][a-z0-9]+)*", text)
    return [_stem(w) for w in words if w not in STOPWORDS and len(w) >= 2]


def words(text: str) -> dict:
    """{stem: first word of the text with this stem}, to show readable words instead of stems."""
    out: dict = {}
    for w in re.findall(r"[^\W_]+(?:[.\-_][^\W_]+)*", text.lower()):
        for stem in tokenize(w):
            out.setdefault(stem, w)
    return out


# One word is enough to tell a language, so none that two of them share: "la", "de", "un", "on", "an".
_FRENCH = set("le les une des du et est ou où qui dans pour avec sur pas ne au aux ce cette ces sans par ses leur leurs selon chaque quand lorsque vers depuis elle nous vous sont être à utiliser utilisateur".split())
_ENGLISH = set("the and or for to of in is are from with when by that which this its not be into your you we our use uses any all each every before after if how what does has have at".split())
# Spanish, Italian, Portuguese, German and Dutch, which also say "le", "des" or "in".
_NEITHER = set("in el los las del al y con para por una cuando il lo gli di che da dal della delle quando um uma em ao das não der die dem den und ein eine für von auf wenn nicht het een van voor niet".split())


def language(text: str) -> str:
    """"fr", "en", or "" when the text is mixed, in another language, or without a single telling word."""
    found = re.findall(r"(?<![\w-])[a-zà-ÿœ]+(?![\w-])", text.lower())   # "end-to-end" is said in French too
    fr, en, neither = (sum(w in words for w in found) for words in (_FRENCH, _ENGLISH, _NEITHER))
    if not max(fr, en) or max(fr, en) < 2 * max(min(fr, en), neither):
        return ""
    return "fr" if fr > en else "en"


# Words that a short request often holds. "on", "a" and "me" belong to both languages and prove nothing.
_ASKING_FR = _FRENCH | set("la un que je j tu il mon ma mes ton ta tes notre nos votre vos de d l s c n y qu quoi quel quelle pourquoi comment jamais fais fait moi deux plus ai as avons avez".split())
_ASKING_EN = _ENGLISH | set("i my it do did can why never make me these there".split())


def request_language(text: str) -> str:
    """Best guess for a request of a few words: "fr" or "en", never ""."""
    found = re.findall(r"[a-zà-ÿœ]+", text.lower())
    fr, en = sum(w in _ASKING_FR for w in found), sum(w in _ASKING_EN for w in found)
    return "fr" if fr > en or fr == en and re.search(r"[à-ÿœ«]", text.lower()) else "en"


class TfIdf:
    """Small TF-IDF index over a list of documents."""

    def __init__(self, documents: list):
        self.docs = [tokenize(d) for d in documents]
        n = len(self.docs)
        df: dict = {}
        for d in self.docs:
            for t in set(d):
                df[t] = df.get(t, 0) + 1
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}
        self.vectors = [self.vector_tokens(d) for d in self.docs]

    def vector_tokens(self, tokens: list) -> dict:
        tf: dict = {}
        for t in tokens:
            tf[t] = tf.get(t, 0) + 1
        vec = {t: (1 + math.log(c)) * self.idf.get(t, math.log(len(self.docs) + 1) + 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    def vector(self, text: str) -> dict:
        return self.vector_tokens(tokenize(text))

    @staticmethod
    def cosine(a: dict, b: dict) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(v * b.get(t, 0.0) for t, v in a.items())


# --------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------

@dataclass
class Unit:
    """One statement of a skill: a rule, a table row, a sentence or a code block."""
    file: str
    line: int
    kind: str      # règle | ligne | phrase | code
    section: str   # nearest heading
    text: str
    id: str = ""
    above: tuple = ()   # every heading it stands under, the widest first

    def location(self) -> str:
        return f"{self.file}:{self.line}"


_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s*)?(.*)$")
_CHECK_RE = re.compile(r"^\s*[-*+]\s+\[[ xX]\]")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-Ý0-9«\"“(\[`*_])")
_ABBREVIATION = re.compile(r"\b(?:e\.g|i\.e|etc|ex|cf|p|M|Mme|vs|env|approx|no|art)\.$", re.I)


def sentences(paragraph: str):
    """Yield (offset, sentence)."""
    start = seen = ticks = 0
    for m in _SENTENCE_END.finditer(paragraph):
        ticks, seen = ticks + paragraph.count("`", seen, m.start()), m.start()
        if ticks % 2 or _ABBREVIATION.search(paragraph, max(start, m.start() - 9), m.start()):
            continue
        yield start, paragraph[start: m.start()]
        start = m.end()
    if paragraph[start:].strip():
        yield start, paragraph[start:]


# How a description leaves requests to others. An order starts a clause: "even if the user does not use the word" leaves nothing.
EXCLUSION = (r"(?:\b(?:(?:not|never) for|never use (?:it |this (?:skill )?)?for|not (?:be |to be )?(?:used|meant|intended|designed) (?:for|to|when|if)|(?:pas|jamais|sauf) pour"
             r"|pas (?:fait|prévu|conçu|destiné)e? (?:pour|à|aux?)|ne sert pas (?:à|aux?)|ne pas (?:utiliser|déclencher)|does not apply|ne s['’]applique pas|skip (?:when|if|for))\b"
             r"|(?:^|(?<=[.,;:(—–-])|(?<=[.,;:(—–-]\s))(?:(?:(?:do not|don['’]t) (?:use|trigger|apply)|(?:not|never|pas|jamais) (?:when|if|quand|si)|n(?:e l)?['’]utilisez? pas"
             r"|avoid for|(?:it |this skill )?does(?: not|n['’]t) handle)\b|(?:out of scope|hors périmètre)\s?:))")
_LEFT_TO_OTHERS = re.compile(EXCLUSION + r"(?:[^()]|\([^()]*\))*", re.I)   # to the end of the sentence, or of the parenthesis it stands in


def promised(description: str) -> str:
    """The description without what it leaves to others: the words of a refusal must not attract the requests it refuses."""
    return " ".join(_LEFT_TO_OTHERS.sub(" ", sentence) for _, sentence in sentences(description))


def heading(line: str) -> tuple | None:
    """(level, title) of a Markdown heading, without its closing hashes."""
    m = re.match(r"(#{1,6})\s", line)
    return (len(m.group(1)), line[m.end():].strip().rstrip("#").rstrip()) if m else None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def units(md: str, file: str, first_line: int = 1) -> list:
    """Split Markdown into Units. `first_line` is the line number of the first line of `md`."""
    out: list = []
    section, fence, code_start = "", "", 0
    open_titles: list = []   # [(level, title)]
    code: list = []
    para: list = []
    para_line = 0
    item: list | None = None
    table_row = 0

    def add(kind, line, text):
        text = _clean(text) if kind != "code" else text.strip("\n")
        if tokenize(text) or (kind == "code" and text.strip()):
            out.append(Unit(file, line + first_line - 1, kind, section, text, above=tuple(t for _, t in open_titles)))

    def flush():
        nonlocal item, para
        if item is not None:
            add("règle", item[0], " ".join(item[1]))
            item = None
        if para:
            joined = "\n".join(para)
            line, last = para_line, 0
            for off, sentence in sentences(joined):
                line, last = line + joined.count("\n", last, off), off
                add("phrase", line, sentence)
            para = []

    for no, line in enumerate(md.split("\n"), start=1):
        m = _FENCE_RE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                checks = [(i, ln) for i, ln in enumerate(code) if _CHECK_RE.match(ln)]
                if checks and len(checks) * 2 >= len([ln for ln in code if ln.strip()]):
                    for i, ln in checks:
                        add("règle", code_start + 1 + i, re.sub(r"^\d+[.)]\s+", "", _ITEM_RE.match(ln).group(1)))
                else:
                    add("code", code_start, "\n".join(code))
                fence, code = "", []
            else:
                code.append(line)
            continue
        if m:
            flush()
            fence, code_start, code = m.group(1), no, []
            continue
        stripped = line.strip()
        if not stripped:
            flush()
            table_row = 0
            continue
        title = heading(line)
        if title:
            flush()
            section, table_row = _clean(title[1]), 0
            open_titles = [t for t in open_titles if t[0] < title[0]] + [(title[0], section)]
            continue
        if stripped.startswith("|"):
            flush()
            table_row += 1
            if table_row == 1 or re.fullmatch(r"\|?[\s:|-]+\|?", stripped):
                continue
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", stripped.strip("|"))]
            add("ligne", no, " · ".join(c for c in cells if c))
            continue
        table_row = 0
        it = _ITEM_RE.match(line)
        if it:
            flush()
            item = [no, [it.group(1)]]
            continue
        if item is not None and line[:1] in " \t":
            item[1].append(stripped)
            continue
        if item is not None:
            flush()
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue
        if not para:
            para_line = no
        para.append(stripped.lstrip("> "))
    if fence and code:
        add("code", code_start, "\n".join(code))
    flush()
    return out


# --------------------------------------------------------------------------
# Similarity
# --------------------------------------------------------------------------

def content_set(text: str) -> set:
    """Stems that say what a statement is about (direction words and bare numbers removed)."""
    return {t for t in tokenize(text) if t not in _DIRECTION_WORDS and not re.fullmatch(r"[\d.\-_]+", t)}


def similarity(a: str, b: str) -> float:
    """Shared vocabulary of two statements, 0 to 1 (Ochiai coefficient)."""
    return _shared(content_set(a), content_set(b))


def _shared(sa: set, sb: set) -> float:
    return len(sa & sb) / math.sqrt(len(sa) * len(sb)) if sa and sb else 0.0


def twins(texts: list, given: list | None = None, expected: list | None = None) -> list:
    """[(i, j)] when request j asks the same thing as an earlier request i: two such test cases count as one.
    A copy always does. Nearly the same words do unless different results are `expected`: "3 days late" and "60 days late" are then two cases.
    `given`: a mark of the files that come with each request. The same request on another file is another case."""
    given, expected = given or [""] * len(texts), expected or [""] * len(texts)
    copies = [" ".join(re.findall(r"\w+", strip_accents(t.casefold()))) for t in texts]
    words = [content_set(t) for t in texts]

    def same(i: int, j: int) -> bool:
        return given[i] == given[j] and bool(copies[i]) and (copies[i] == copies[j] or expected[i] == expected[j] and _shared(words[i], words[j]) >= 0.8)
    found = ((next((i for i in range(j) if same(i, j)), None), j) for j in range(len(texts)))
    return [(i, j) for i, j in found if i is not None]


def coverage(a: str, b: str) -> float:
    """Share of the vocabulary of `a` that is present in `b`, 0 to 1."""
    sa = content_set(a)
    if not sa:
        return 1.0
    return len(sa & content_set(b)) / len(sa)


# --------------------------------------------------------------------------
# Hard facts and contradictions
# --------------------------------------------------------------------------

_URL_RE = re.compile(r"https?://[^\s)\"'`>\]]+")
_CODE_RE = re.compile(r"`([^`\n]+)`")
_PATH_RE = re.compile(r"(?<![\w/.-])[\w.-]+(?:/[\w.-]+)+\.\w+")
_NUMBER_RE = re.compile(r"(?<![\w.,/-])v?(\d+(?:[.,:/-]\d+)*)(?![\w]*\w-)")
_DATE_FORMAT_RE = re.compile(r"\b(?:AAAA|YYYY|AA|YY|MM|JJ|DD|HH|mm|ss)(?:[-/.:](?:AAAA|YYYY|AA|YY|MM|JJ|DD|HH|mm|ss)){1,2}\b")


def hard_facts(text: str) -> set:
    """Code spans, URLs, file paths, date formats and numbers: what a rewrite must keep word for word."""
    facts = set()
    for rx in (_URL_RE, _CODE_RE, _PATH_RE, _DATE_FORMAT_RE):
        for m in rx.finditer(text):
            facts.add(_clean(m.group(m.lastindex or 0)).rstrip(".,;:"))
        text = rx.sub(" ", text)
    for m in _NUMBER_RE.finditer(text):
        facts.add(m.group(1).replace(",", "."))
    return facts


_NEGATION_RE = re.compile(   # ends before what is denied: "ne" is enough once its "pas" is in sight
    r"\bn(?:e\b|['’])(?=[^.;]{0,60}?\b(?:pas|jamais|aucune?|plus(?! de\W{1,3}\d| qu)|rien|ni|nulle part)\b)|\bpersonne n(?:e\b|['’])|\b(?:jamais|aucune?|interdi(?!ctions?\b(?! d))\w*|banni\w*|pas (?:de|pour))\b|\bpas d['’]|"
    r"\b(?:never|do not|must not|cannot|not|no|forbid\w*|banned|[a-z]{2,8}n['’]t|doesnt|cant)\b", re.I)
_WITHOUT_RE = re.compile(r"\b(?:sans|without)\b(?!-)", re.I)
_NOT_YET_RE = re.compile(r"\b(?:before|until|avant|tant qu[e'’]|jusqu['’]à)", re.I)   # "never merge before the review": never without it
_REFUSING_VERB_RE = re.compile(
    r"(?<![\w-])(?:exclu\w*|exclud\w*|écarte\w*|ignore\w*|omet\w*|omit\w*|évite\w*|avoid\w*|skip\w*|retire\w*|remove\w*|supprime\w*|delet\w*|efface\w*|refuse\w*|reject\w*|rejett?e\w*|disabl\w*|désactiv\w*)\b", re.I)
_REFUSING = (_NEGATION_RE, _WITHOUT_RE, _REFUSING_VERB_RE)
_NOT_THIS_RE = re.compile(r"\s*(?:not|never|pas|jamais|et non)\b", re.I)
_LIMIT_RE = re.compile(r"\b(?:plus|moins) de\W{1,3}\d|\b(?:more|longer|less|fewer) than\b|\bdépass\w*|\bexceed\w*", re.I)
_ANTONYMS = [tuple(re.compile(rf"\b(?:{words})\b", re.I) for words in pair) for pair in (
    (r"stop\w*|arrête\w*", r"continue\w*|poursui\w*"), (r"out of|hors d(?:e|u|es)", r"in|into|dans"), (r"before|avant", r"after|après"), (r"at least|au moins", r"at most|au plus"))]


# What a clause mentions in passing: "(if not obvious)", ", not emotions", "instead of a list", what somebody says.
_ASIDE_RE = re.compile(r"\((?:[^()`]|`[^`]*`)*\)|«[^«»]*»|“[^“”]*”|\"[^\"]*\"|,\s*(?:not|pas|et non)\b[^,.;]*|\b(?:rather than|instead of|plutôt que|au lieu de?)\b[^,.;]*", re.I)
# "Only if asked" and "never unless asked" say the same thing: no direction to compare.
_CONDITION_RE = re.compile(r"\b(?:unless|except|only|sauf|à moins|seulement|uniquement|excepté)\b", re.I)
_ALLOWED = content_set("allowed permitted accepted autorisé permis accepté")


def _swapped(p: str, q: str, one: re.Pattern, two: re.Pattern) -> bool:
    """A word in one clause, its contrary in the other, both about the same thing: "before writing" and "after reading" may tell the same order."""
    m, n = one.search(p), two.search(q)
    return bool(m and n and not one.search(q) and not two.search(p) and content_set(p[m.end():].partition(",")[0]) & content_set(q[n.end():].partition(",")[0]))


def _opposed(x: tuple, y: tuple) -> bool:
    """Does one (clause, words) order what the other refuses? A negation, "without" and a refusing verb each turn an order round:
    "never ship without asking" wants the question, "ship without asking" skips it. One that both clauses have, or that bears
    on words the other does not have, turns nothing round: "as files, never pasted" still says "as files"."""
    turns = sum(_swapped(p, q, one, two) for one, two in _ANTONYMS for (p, _), (q, _) in ((x, y), (y, x)))
    for (clause, _), (other, words) in ((x, y), (y, x)):
        for rx in _REFUSING:
            m = rx.search(clause)
            if not m or rx.search(other) or rx is _WITHOUT_RE and _NEGATION_RE.search(other) and _NOT_YET_RE.search(other) or rx is _NEGATION_RE and _LIMIT_RE.search(clause, m.start()) and not _LIMIT_RE.search(other):
                continue   # "never more than 3" is only "at most 3"
            before, after = clause[:m.start()], clause[m.end():]
            refused = content_set(after) - _ALLOWED
            about = content_set(f"{before.rpartition(', ')[2]} {after.partition(', ')[0]}")   # between two commas, a remark on something else
            turns += bool(about & words) and (not refused or bool(refused & words) or rx is _WITHOUT_RE and bool(_NEGATION_RE.search(clause)))
    return turns % 2 == 1


def _measures(text: str) -> dict:
    """{unit stem: values} for numbers followed by a word ("80 caractères")."""
    out: dict = {}
    for m in re.finditer(r"(?<![\w.,/-])(\d+(?:[.,]\d+)?)\s*(%|[a-zà-ÿ]+)", strip_accents(text.lower())):
        out.setdefault(_stem(m.group(2)), set()).add(m.group(1).replace(",", "."))
    return out


@lru_cache(maxsize=4096)   # a merge compares each statement with many others
def _parts(text: str) -> tuple:
    """([(sentence, words)], [(clause, words)], [(words, words refused in their place)]) of a statement, without the clauses that give no
    direction to compare: a question, a long one ("not" may bear on anything in it), and one word, which does not tell the subject.
    The first hundred of each: three times the longest real statement, and a line made to be long takes no time."""
    said, instead = [s for _, s in sentences(text)][:100], []
    for main, *asides in (c.split(",") for s in said for c in re.split("[;:] ", s)):
        words = content_set(main)
        instead += [(words, out) for x in asides if (m := _NOT_THIS_RE.match(x)) and (out := content_set(x[m.end():]) - words)]
    clauses = [c for s in said for c in re.split(r"[;:] |(?<= )[—–] (?!(?:not?|never|pas|jamais|aucune?)\b)", " ".join(_ASIDE_RE.sub(" ", s).split()), flags=re.I)]
    clauses = [(c, words) for c in clauses if len(c.split()) <= 20 and not c.rstrip().endswith("?") and len(words := content_set(c)) > 1]
    return [(s, content_set(s)) for s in said], clauses[:100], instead[:100]


def contradiction(a: str, b: str, min_similarity: float = 0.5) -> str | None:
    """Say how two statements on the same subject disagree, or None. Only their closest clauses are compared, and those that share nearly all their words."""
    (said_a, clauses_a, instead_a), (said_b, clauses_b, instead_b) = _parts(a), _parts(b)
    near = [(_shared(x[1], y[1]), x, y) for x in clauses_a for y in clauses_b]
    closest = max((close for close, _, _ in near), default=0.0)
    if any(close >= (min_similarity + 0.1 if close == closest else 0.8) and _opposed(x, y) and not _CONDITION_RE.search(f"{x[0]} {y[0]}") for close, x, y in near):
        return "consigne opposée"
    for clauses, instead in ((clauses_a, instead_b), (clauses_b, instead_a)):   # "indent with tabs" and "indent with spaces, not tabs"
        if any(out < words and words - out <= main and not any(rx.search(c) for rx in _REFUSING) for c, words in clauses for main, out in instead):
            return "consigne opposée"
    for wanted, refused in instead_a:   # "tabs, never spaces" and "spaces, never tabs", about the same thing
        for other, out in instead_b:
            mine, its = wanted - out, other - refused
            if out <= wanted and refused <= other and (mine == its or mine and its and (mine <= its or its <= mine)):
                return "consigne opposée"
    close, x, y = max(((_shared(u, v), x, y) for x, u in said_a for y, v in said_b), key=lambda t: t[0], default=(0.0, "", ""))
    if close < min_similarity:
        return None
    ma, mb = _measures(x), _measures(y)
    if any(not ma[u] & mb[u] for u in set(ma) & set(mb)):
        return "valeur différente"
    fa, fb = hard_facts(x), hard_facts(y)
    short = max(len(x.split()), len(y.split())) <= 14 and not any(" " in f for f in fa | fb)   # a value, not a command line
    if fa and fb and short and not fa & fb and close >= min_similarity + 0.1:
        return "valeur différente"
    return None
