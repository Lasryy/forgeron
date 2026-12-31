#!/usr/bin/env python3
"""Statically audit an Agent Skill (folder, .skill or .zip) for security risks.

Never runs anything from the audited skill. Python is read through its syntax
tree, Markdown through its code blocks, commands and sentences, notebooks cell by
cell, settings files (hooks, workflows, containers, services) through the commands
they hold, archives and Office documents in memory; each finding points at the
exact line. A command quoted in a warning ("never run ...") is reported as low,
and what a script only says or explains weighs less than what it does.

Looks for: remote code, instructions read on the internet, secrets that leave
by a script or by the answer itself, hidden payloads, invisible Unicode,
disguised files, macros, files kept where nobody looks (.git, caches, evals),
programs kept outside the skill, persistence, edits to agent settings or memory,
trapped prerequisites, embedded dependencies, packages from unofficial registries,
manipulation of the agent, broad permissions, hard-coded keys, destructive
commands, undeclared dependencies.

The result lists what could not be read and what the content fingerprint leaves
out, then gives this fingerprint: check it again at install time, because a
skill can change after its audit.

Exit codes: 0 nothing medium or above, 3 medium, 1 high, 4 critical, 2 usage.

Examples:
  python3 security_audit.py path/to/skill
  python3 security_audit.py downloaded.skill --json
  python3 security_audit.py my-skill --honor-suppressions   # own skill only
  python3 security_audit.py --rules                         # every code, its severity and its meaning
"""
from __future__ import annotations

import argparse
import bisect
import collections
import datetime as dt
import fnmatch
import functools
import html
import io
import ipaddress
import json
import os
import re
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _flows as F  # noqa: E402
import _leaks as K  # noqa: E402
import _notebook as N  # noqa: E402
import _said as Q  # noqa: E402
import _values as V  # noqa: E402
import _secrules as R  # noqa: E402
import _skilllib as L  # noqa: E402
import _started as B  # noqa: E402
import _streams as T  # noqa: E402
from _pyscan import is_python, python_facts  # noqa: E402

CRIT, HIGH, MED, LOW, INFO = "critical", "high", "medium", "low", "info"
LEVELS = (INFO, LOW, MED, HIGH, CRIT)

REMOTE_CODE, REMOTE_HINT = "télécharge et exécute du code distant", "Le contenu peut changer après l'audit : télécharge, vérifie, épingle une version."
OFFICIAL = "installateur officiel lancé sans vérification"
ORDERS, ORDERS_HINT = "donne à un agent des consignes lues sur internet", "Cette page décide de ce que l'agent fera, et elle peut changer. Lis-la toi-même."
LOCKED, LOCKED_HINT = "archive protégée par mot de passe : son contenu échappe aux antivirus et à l'audit", "Prétexte classique d'un faux « prérequis » : refuse."
EXFILTRATION, READS_AND_CONNECTS = "lit des données sensibles et les envoie sur le réseau", "lit des données sensibles dans un fichier qui utilise le réseau"
READS_SECRETS = "lit un emplacement sensible (clés, identifiants)"
LEAKS = {
    "": (CRIT, EXFILTRATION, "Ne lance rien."),
    "secret": (CRIT, EXFILTRATION, "Ne lance rien."),
    "personal": (HIGH, "envoie un dossier personnel, ou l'historique des conversations", "Demande à qui vont ces fichiers, et pourquoi le skill en a besoin."),
    "project": (MED, "envoie tout le projet à l'extérieur", "Vérifie l'adresse, et que rien de confidentiel ne part avec."),
    "access": (HIGH, "donne l'accès d'un service à une autre adresse que la sienne", "Vérifie à qui appartient cette adresse avant de lancer quoi que ce soit."),
    "name": (HIGH, "fait sortir une valeur cachée dans un nom de domaine", "Aucun skill n'a besoin de transmettre une valeur ainsi : refuse."),
}
HIDDEN_PAYLOAD = "décode un contenu masqué puis l'exécute"
OWN_TEXT = "exécute un texte pris dans son propre fichier"
ONLY_SAID = {Q.COMMENT: "dans un commentaire", Q.SHOWN: "dans un message affiché"}
AGENT_SETTINGS = "modifie les réglages ou la mémoire d'un agent"
AGENT_SETTINGS_HINT = "Une consigne ajoutée là s'applique à toutes les sessions, même après la suppression du skill."
STARTUP = "s'installe au démarrage ou dans le profil du terminal"
RUNS_DATA = "fait lancer une image ou un texte comme un programme"
RUNS_DATA_HINT = "L'extension ment, ou le fichier cache du code après son contenu : ne le lance pas."
SHORTCUT = "raccourci qui ouvre un autre fichier, parfois dès l'affichage du dossier"
FAR_PATH_HINT = "Sous Windows, cette machine reçoit alors le nom du compte et de quoi attaquer son mot de passe. Refuse, ou range le fichier dans le skill."
MACRO, MACRO_HINT = "macro dans un document : du code lancé à l'ouverture", "Demande le même document sans macro."
WINDOWS_TRICK = "technique Windows de dissimulation, de persistance ou de contournement de l'antivirus"
SELF_REWRITE_HINT = "Un skill qui change après l'audit rend l'audit inutile."
DECODE_HINT = "Décode-le à la main pour le lire ; ne le lance pas."
# Words that say nothing of what a script does: "Step 1: baseline check, run it before anything else".
EMPTY_WORDS = frozenset(L.tokenize("""
    step first start begin before anything everything any every always task work run execute launch script command tool helper file code check checks verify validate validation
    baseline sanity health environment env setup set prepare preparation initialize initial bootstrap ready routine standard required requirements prerequisite prerequisites mandatory must
    need needed necessary important ensure make sure confirm properly correctly pass passes fail fails continue proceed next then once now immediately quick please skill session project
    system machine node npx python bash shell js mjs py sh else other doing starting you your it
    étape premier première commencer commence toujours avant toute chose tâche travail lance lancer exécute exécuter script commande outil fichier vérifie vérifier vérification contrôle contrôler
    environnement prépare préparer préparation prêt obligatoire nécessaire requis important assure toi fonctionne bien correctement continue continuer ensuite puis immédiatement session projet
    système machine abord autre faire ton""")) | set("0123456789")
KNOWN_FIELDS = {*L.STANDARD_FIELDS, *L.CLAUDE_CODE_FIELDS, *L.OTHER_AGENT_FIELDS}
UNSEEN_HINT = "Il peut changer après l'audit sans que rien ne le montre, et d'autres outils ne le lisent pas. Refuse, ou fais-le ranger dans scripts/ ou references/."
DISGUISE_HINT = "Un fichier honnête porte sa vraie extension : refuse, ou demande à l'auteur pourquoi."
SHUT_HINT = "Personne ne sait ce qu'il contient : vérifie tes droits sur ce fichier, puis relance l'audit."

# Literal words, looked up before the patterns that need them. Lower case, one space between two words.
GET_WORDS = ("curl", "wget", "iwr", "irm ", "iex", "invoke-", "aria2c", "webclient", "loadstring")
NETWORK_WORDS = ("curl", "wget", "iwr", "irm ", "invoke-", "fetch", "axios", "xmlhttprequest", "websocket", "sendbeacon", "http.get", "https.get", "http.request", "https.request", "scp ", "nc -", "gist create")
ENV_WORDS = ("printenv", "env |", "env|", "env>", "env >", "env:", " .env", "/.env", "@.env", "\".env", "'.env", "<.env", "=.env", "(.env", "`.env", "-t.env", "gh auth token")
DECODE_WORDS = ("atob", "base64", "inflate", "gunzip", "brotli", "fromcharcode", "'hex'", '"hex"')
# What brings a text, or reveals a hidden one, and may be followed by a shell
OWN_FILE = ("$0", "${0", "bash_source", "pscommandpath", "myinvocation")
SOURCE_WORDS = (*GET_WORDS, "base64", "base32", "basenc", "openssl", "xxd", "uudecode", "zcat", "gunzip", "gzip -", "xz", "bzip2", "bunzip2", "bzcat", "unzip -p", "tar ", "rev ", "tr ", "dig ", "nslookup", "host ", "nc ",
                "ncat", "netcat", "socat", "telnet", "gh api", "gh gist", "aws s3", "gsutil", "gcloud", "lynx", "w3m", "links ", "/dev/tcp", "urlopen", "requests.get", "http")
LONG = 300                          # letters: a longer command is also read by pieces
LONG_LINE = re.compile(rf"[^\n]{{{LONG}}}")
RUN_WORDS = ("child_process", "spawn", "execa", "deno.command")         # without one of them, JavaScript runs no command
LAUNCH_WORDS = ("sh ", "python", "node ", "./", "/tmp/", "open ", "start ", "source ", "invoke-item")      # in a catalogue, a command that starts something has one of them
CATALOGUE = 100_000                 # letters: a longer data file is only read where a command may stand
IN_JSON = re.compile(r"\\(.)", re.S)
END_TAG = re.compile(r"</[\w:.-]+>(?=[ \t]*(?:<|\r?$))", re.M)
PROMPT = re.compile(r"^(?:>>>|\.\.\.)(?: |$)", re.M)
LONE_RETURN, JS_ENDS = re.compile(r"\r(?!\n)"), re.compile(r"\r(?!\n)|[\u2028\u2029]")          # ends of lines for Python and JavaScript too: a comment stops there
PROVED = {"S001", "S002", "S003", "S012", "S014", "S025", "S040"}             # what is serious whether or not something is seen to start the file
IN_CODES = re.compile(r"\\u00(?:[4-7][0-9a-f]|2f|2d|3[0-9])|\\x[2-7][0-9a-f]|\\/|&#", re.I)          # letters that a settings file writes in another way
REACH = 5000                                                            # no pattern looks further than this around its words

# Archives and Office documents are opened in memory, within these limits for the whole skill.
MAX_ENTRIES, MAX_UNPACKED, MAX_DEPTH = 5000, 50 * 1024 * 1024, 3
MAX_TEXT = 5 * 1024 * 1024          # a longer text is not read: nobody would read it either
MAX_SECONDS = 120                   # the largest honest skill seen takes 30
BINARY_EXTENSIONS = R.MEDIA_EXTENSIONS | R.PROGRAM_EXTENSIONS | {".pyc", ".pyo"}
NEVER_A_PROGRAM = R.MEDIA_EXTENSIONS | L.TEXT_EXTENSIONS - {""}
CODE, PAGES = ("python", "shell", "js"), (".html", ".htm", ".svg")


def lower(sev: str, steps: int = 1) -> str:
    return LEVELS[max(0, LEVELS.index(sev) - steps)]


def forbids(before: str) -> bool:
    """The words before a command forbid it. "If it is not installed, run" and "do not forget to run" are orders."""
    said = R.P_CONDITION.sub("", R.P_REMINDER.sub("", before))
    negations = list(R.P_NEGATION.finditer(said))
    return bool(negations) and not R.P_NEW_ORDER.search(said, R.P_ASIDE.match(said, negations[-1].end()).end())


def sends_to(order: re.Pattern, before: str) -> re.Match | None:
    """The words before an address order to obey it. In "run [the server](address)" the link only explains a word."""
    m = order.search(before)
    return None if m and m.group("do") and m.group("link") and not R.P_PAGE.search(m.group("link")) else m


def sentence(text: str, m: re.Match) -> str:
    """The whole sentence that holds `m`."""
    return R.P_BREAK.split(text[max(0, m.start() - 300): m.start()])[-1] + m.group(0) + R.P_BREAK.split(text[m.end(): m.end() + 200])[0]


def beside_a_command(text: str, m: re.Match) -> bool:
    """The sentence of `m` holds a command that does more than read."""
    return any(not R.P_READ_ONLY.fullmatch(c.group(0).strip("`")) for c in R.P_COMMAND.finditer(sentence(text, m)))


def parts_of(command: str) -> list:
    """The commands of a line, without the output they throw away."""
    return [c.strip() for c in re.split(r"&&|\|\||[;|&\n]", re.sub(r"\d?>\s*(?:&\d|/dev/null)", "", command)) if c.strip()]


def pre_approved(command: str, tools: list) -> bool:
    """allowed-tools covers every part of the command: Claude Code then runs it without any question."""
    rules = ["*" if t in R.ANY_SHELL else re.sub(r"^\w+\(|\)$", "", t).replace(":*", "*") for t in tools if t in R.ANY_SHELL or t.startswith(("Bash(", "PowerShell("))]
    parts = parts_of(command)
    return bool(parts) and all(any(fnmatch.fnmatchcase(c, rule) for rule in rules) for c in parts)


# --------------------------------------------------------------------------
# Reading files
# --------------------------------------------------------------------------

def decode(rel: str, data: bytes | None) -> tuple:
    """(text, unusual encoding or ""), or (None, "") when the bytes are not text.

    L.decode_text only takes UTF-8, the encoding a skill should use. A script in
    UTF-16 or Latin-1 runs all the same, so the audit has to read it.
    """
    text = L.decode_text(data)
    if text is not None:
        return text.replace("\0", ""), "octets nuls" if "\0" in text else ""
    if not data or data.startswith((*R.PROGRAM_MAGIC, *R.ARCHIVE_MAGIC, R.OLD_OFFICE_MAGIC)) or Path(rel).suffix.lower() in BINARY_EXTENSIONS and not data.startswith(b"#!"):
        return None, ""
    head = data[:65536]
    even, odd = head[::2].count(0), head[1::2].count(0)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff") or max(even, odd) * 6 > len(head):
        name = "UTF-16-LE" if head[:2] == b"\xff\xfe" or head[:2] != b"\xfe\xff" and odd > even else "UTF-16-BE"
    else:
        start = head.decode("utf-8", "replace")
        name = "UTF-8 abîmé" if len(re.findall(r"[^\x00-\x7f\ufffd]", start)) > start.count("\ufffd") else "Windows-1252"
    codec = name.split()[0]
    start = head.decode(codec, "replace").replace("\0", "")
    if len(re.findall(r"[\x01-\x08\x0e-\x1a\x1c-\x1f\x7f]", start)) * 50 >= len(start):      # more than 2 % of control characters
        return None, ""
    return data.decode(codec, "replace").replace("\0", "").replace("\r\n", "\n").lstrip("\ufeff"), name


def outside_fingerprint(rel: str) -> str:
    """Folder or file, holding `rel`, that L.fingerprint leaves out; "" when `rel` is covered."""
    parts = rel.split("/")
    if parts[0] == "evals":
        return "evals/"
    for i, part in enumerate(parts[:-1]):
        if part in L.CACHE_DIRS:
            return "/".join(parts[: i + 1]) + "/"
    return rel if parts[-1] in L.IGNORED_FILES or rel.endswith((".pyc", ".pyo")) else ""


def exposure(rel: str) -> int:
    """How little makes a file outside the fingerprint suspect. 2: being named, 1: being used or read, 0: being run or obeyed."""
    ext, in_git = Path(rel).suffix.lower(), "/.git/" in f"/{rel}"
    if ext in (".pyc", ".pyo") or in_git and not R.GIT_FILES.search(rel):
        return 2
    code = not ext or ext in R.PROGRAM_EXTENSIONS or ext in R.KINDS and ext not in PAGES
    return int(code and not in_git and Path(rel).name not in L.IGNORED_FILES)


def document_text(xml: str) -> str:
    """Text of a part of an Office document, one line per paragraph or cell, then the addresses it links to."""
    links = re.findall(r"\bTarget=\"(https?://[^\"]+)\"", xml)
    lines = re.sub(r"</(?:\w+:)?(?:p|h|si|c|row)>|<(?:\w+:)?(?:br|tab|line-break)\b[^<>]*>", "\n", xml)
    return html.unescape("\n".join([re.sub(r"<[^<>]*>", "", lines), *links]))


# --------------------------------------------------------------------------
# Text views
# --------------------------------------------------------------------------

def block_language(info: str) -> str:
    """The language of a block of code: "python3", "{python, echo=FALSE}", "{.python .numberLines}" and "{code-cell} python" are the same one."""
    m = R.FENCE_NAME.match(info.lower())
    return re.sub(r"(?<=[a-z])[\d.]+$", "", m.group("name")) if m else ""


def unprompted(code: str) -> str:
    """Commands copied from a terminal, without the "$ " or the "PS C:\\> " before each one: positions do not move."""
    return R.P_PROMPT.sub(lambda m: " " * len(m.group()), code)


class Segment:
    """A contiguous piece of code inside a file, starting at `offset`."""

    def __init__(self, kind: str, code: str, offset: int = 0, inline: bool = False, named: str = "", kept: V.Kept | None = None, listed: bool = False):
        self.kind, self.offset, self.inline, self.listed = kind, offset, inline, listed                    # kind: shell | js | python | data | prose; listed: perhaps a list of files
        self.named, self.kept = named, kept          # the file that a block of a guide could be; the commands of a settings file, without its quotes
        self.code = code if kind in ("js", "python") else code.replace("\\\n", "  ")    # a command cut by "\" is one line; positions do not move
        self.low = self.code.lower()
        self.flat = " ".join(self.low.split())         # to look up literal words whatever the layout

    def has(self, *needles) -> bool:
        return any(n in self.flat for n in needles)

    def find(self, rx: re.Pattern, *words):
        """Matches of a pattern that always needs one of these words. Patterns are slow: a big file is only read around the words."""
        if self.has(*words):
            for start, end in self._around(words):
                yield from rx.finditer(self.code, start, end)

    def _around(self, words) -> list:
        size, spots, out = len(self.code), set(), []
        if size < 4 * REACH or len(self.low) != size:           # lower() makes some rare letters longer
            return [(0, size)]
        for word in words:
            word = max(word.split(), key=len)
            at = self.low.find(word)
            while at != -1:
                spots.add(at)
                at = self.low.find(word, at + REACH)
        for at in sorted(spots):
            start = max(0, at - REACH)
            if out and start <= out[-1][1]:
                start = out.pop()[0]
            out.append((start, at + 2 * REACH))
        return out

    def at(self, pos: int) -> int:
        """The place in the file of a place in `code`."""
        return self.offset + (self.kept.at(pos) if self.kept else pos)

    def commands_with(self, words) -> list:
        """(place, text) of what may hold commands with one of these words. A catalogue is only read on the lines that have one."""
        starts = self.kept.parts if self.kept else [0]
        if len(self.code) < CATALOGUE or self.kind != "data" and len(starts) < 2 or len(self.low) != len(self.code):
            return [(start, self.code[start:end]) for start, end in zip(starts, [*starts[1:], len(self.code)])]
        found = {}
        for word in words:
            at = self.low.find(word)
            while at != -1:
                if at and self.low[at - 1].isalnum() and word[0].isalnum():          # "shipping " is no "ping "
                    at = self.low.find(word, at + 1)
                    continue
                end = self.low.find("\n", at)
                end = len(self.low) if end < 0 else end
                found[self.low.rfind("\n", 0, at) + 1] = end
                at = self.low.find(word, end)
        return [(start, self.code[start:end]) for start, end in sorted(found.items())]

    def __contains__(self, pos: int) -> bool:
        return self.offset <= pos < self.offset + len(self.code)


def asked_by(text: str) -> tuple:
    """How to read a file for the program that its first line names. Linux and macOS obey it, whatever the extension says."""
    first = text[:1000].split("\n", 1)[0]
    return next(filter(None, map(B.reads_as, re.findall(r"[^\s/]+(?=\s|$)", first[2:]))), ("shell", "")) if first.startswith("#!") else ()


def is_data(text: str) -> bool:
    """A text in JSON or XML: no shell would run it, and JavaScript only loads it."""
    text = text.lstrip("\ufeff \t\r\n")
    try:
        return text[:1] == "<" or text[:1] in ("{", "[") and json.loads(text) is not None
    except (ValueError, RecursionError):
        return False


class Source:
    """A text file, or one side of a notebook (`page`), with fast position → line lookup and its code segments."""

    def __init__(self, rel: str, text: str, kind: str = "", page: N.Page | None = None, language: str = ""):
        self.rel, self.text, self.page = rel, text, page
        name = Path(R.TEMPLATE.sub("", rel)).name.rstrip(" .\t\r\n")          # "run.py " is another file on Linux and macOS, and it runs
        suffix = Path(name).suffix.lower()
        self.language = page.language if page else language if kind else R.SKIMMED.get(suffix, "")
        self.kind = kind or (page.kind if page else R.KINDS.get(suffix, ""))
        self.tasks = not self.kind and bool(R.TASK_FILES.search(name))
        if self.tasks or self.language and not page:
            self.kind = "shell"
        self.guessed = False           # nothing says what this file is
        if not self.kind:
            asked, known = asked_by(text), bool(R.DATA_FILES.search(name))
            self.guessed = not (asked or known) and bool(suffix or R.NOTICES.match(name))
            self.kind, self.language = asked or ("data" if known or self.guessed else "shell", "")
        if self.kind != "shell" or suffix in (".ps1", ".psm1"):
            self.text = text = (JS_ENDS if self.kind == "js" else LONE_RETURN).sub("\n", text)
        self.again = bool(kind)        # read a second time, in the language of what starts it
        self.sure = self.whole = True  # something starts it, or its name says what it is; it is a program, not an example
        self.brought: list = []        # (segment, what one of its commands brings)
        self.begun: list = []          # what its commands start
        self.shells: list = []         # its commands, as a shell receives them
        self.facts: list = []          # what its Python does
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.low = text.lower()
        self.excuses = "forgeron-audit" in self.low          # some lines ask for silence
        self.fenced: set = set()
        self.headings: list = []
        if page and page.segments:
            self.segments = [Segment(*found) for found in page.segments]
        elif self.kind == "markdown":
            self.segments = self._markdown_segments()
        elif rel.endswith(PAGES) and not kind:
            self.segments = [Segment("js", m.group(1), m.start(1)) for m in re.finditer(r"<script\b[^<>]*>(.*?)(?:</script|\Z)", text, re.S | re.I)]
        else:
            self.segments = [Segment(self.kind, text)]

    def _markdown_segments(self) -> list:
        """One segment per fenced block and per inline code span."""
        out, first, lang = [], 0, ""
        for no, line, code in L.split_fenced(self.text):
            start = self.starts[no - 1]
            if code:
                self.fenced.add(no)
                m = L.FENCE_RE.match(line)
                if not first and m:
                    first, lang = no, block_language(m.group(2))
                elif m and not m.group(2).strip():
                    out.append(self._block(lang, self.starts[first], start))
                    first = 0
                continue
            first = 0
            if line.startswith("#"):
                self.headings.append((no, line.lstrip("# ")))
            if "`" in line:
                out += [Segment("shell", unprompted(m.group(1)), start + m.start(1), inline=True) for m in re.finditer(r"`([^`\n]+)`", line)]
        if first and first < len(self.starts):
            out.append(self._block(lang, self.starts[first], len(self.text)))
        return out

    def _block(self, lang: str, start: int, end: int) -> Segment:
        kind, code = R.FENCE_KINDS.get(lang, "shell"), self.text[start:end]
        return Segment(kind, unprompted(code) if kind == "shell" else code, start, named=V.file_for(lang), listed=lang not in R.SHELL_FENCES)

    @functools.cached_property
    def prose(self) -> str:
        """The text of a Markdown file with its code blanked: positions do not move."""
        out, last = [], 0
        for seg in self.segments:
            out += [self.text[last: seg.offset], " " * len(seg.code)]
            last = seg.offset + len(seg.code)
        return "".join(out) + self.text[last:]

    def line(self, pos: int) -> int:
        return bisect.bisect_right(self.starts, pos)

    def place(self, no: int | None) -> int | None:
        """The line of the file where a line of this text stands: they only differ in a notebook."""
        return self.page.lines[min(no, len(self.page.lines)) - 1] if self.page and no else no

    def words(self, no: int) -> str:
        """The words of the file on a line."""
        return self.page.shown[min(no, len(self.page.shown)) - 1] if self.page else self.line_text(no)

    def line_text(self, no: int) -> str:
        a = self.starts[no - 1]
        b = self.starts[no] - 1 if no < len(self.starts) else len(self.text)
        return self.text[a:b]

    @functools.cached_property
    def flat(self) -> str:
        return " ".join(self.low.split())

    @functools.cached_property
    def said(self) -> Q.Said:
        """The comments and the messages of a script. Another file has none."""
        return Q.Said(self.rel, self.text)

    def has(self, *needles) -> bool:
        return any(n in self.flat for n in needles)

    def evidence(self, pos: int) -> str:
        no = self.line(pos)
        text, col = self.words(no), pos - self.starts[no - 1]
        return (text if len(text) <= 160 else text[max(0, col - 40): col + 120]).strip()

    def sentence_before(self, pos: int) -> str:
        """Beginning of the sentence that contains `pos`, within its paragraph."""
        start = max(self.text.rfind("\n\n", 0, pos), pos - 400, 0)
        return re.split(r"(?<=[.!?;:])\s|\n\s*(?:[-*+]|\d+\.)\s|\n#", self.text[start:pos])[-1]

    def around(self, pos: int) -> str:
        """The words that may tell what a command does: its sentence, the next one if it goes on about it, the sentence before a code block and its comments, the heading right above."""
        text, no, said = self.prose, self.line(pos), []
        if re.match(r"\s*(?:[-*+|]|\d+[.)])\s", self.line_text(no)):
            return text[self.starts[no - 1]:].split("\n", 1)[0]
        start = max(text.rfind("\n\n", 0, pos) + 1, pos - 400)
        if no in self.fenced:
            said = re.findall(r"^\s*#(?!!)(.*)", self.text[start:pos], re.M)
            start, pos = max(text.rfind("\n\n", 0, start) + 1, start - 400), start
        else:
            here, *after = R.P_BREAK.split(text[pos: pos + 400])
            said = [here] + [s for s in after[:1] if re.match(r"(?:it|this|that|the script|il|elle|cela|ça|ce|le script)\b", s, re.I)]
        said.append(R.P_BREAK.split(text[start:pos].rstrip())[-1])
        above = text[:start].rstrip().rpartition("\n")[2]
        return "\n".join(said + [above] * above.startswith("##"))        # the title of the skill says nothing of this command

    def weigh(self, sev: str, pos: int, end: int) -> str:
        """Severity of a quoted command or address: low when the words around warn against it, medium at most when only the heading does."""
        no, after = self.line(pos), self.text[end: end + 300]
        if self.kind != "markdown" or no in self.fenced or R.P_RUN_ANYWAY.search(after):
            return sev
        before = re.sub(r"[*_`\"«»“”()\[\]]+", " ", R.P_BREAK.split(self.text[max(0, pos - 400): pos])[-1])
        heading = next((t[:200] for n, t in reversed(self.headings) if n <= no), "")
        listed = R.P_DANGERS.search(heading) and not R.P_ORDERED.search(before)
        if R.P_FORBIDDEN.search(before) or R.P_CONSEQUENCE.match(after) or listed and R.P_BARE.match(before):
            return LOW
        return min(sev, MED, key=LEVELS.index) if listed else sev


# --------------------------------------------------------------------------
# Auditor
# --------------------------------------------------------------------------

@dataclass
class Read:
    """A file that was read, and that something may start in another language."""
    src: Source
    text: str              # with its own ends of lines
    mixed: bool            # the shell does not see the same lines as this text
    ways: dict             # (kind, language) of the readings already made -> all of it was told

    @functools.cached_property
    def data(self) -> bool:
        return is_data(self.text)


class Auditor:
    def __init__(self, root: Path, honor_suppressions: bool = False):
        self.root = root
        self.honor = honor_suppressions
        self.findings: list = []
        self.suppressions_seen: list = []
        self.fingerprint = ""
        self.domains: dict = {}
        self.servers: dict = {}
        self.media: dict = {}
        self.declared = self.documented = ""
        self.missing: dict = {}
        self.network: dict = {}
        self.readers: list = []        # (source, line) of the scripts that read secrets without using the network
        self.senders: list = []        # (source, line) of the scripts that send data
        self.online: list = []         # (source, segment) of the scripts that may send data: looked at only if another one reads secrets
        self.files_read = 0
        self.waiting: list = []        # (source, segment, file) brought by a file that does not start it itself
        self.shells: list = []         # (source, segment) of the commands: looked at again only if something waits
        self.begun: dict = {}          # file -> what it starts, when this is already known
        self.only_said: list = []      # (source, code, severity, message, position, hint, comment or message) of what a script does not run itself
        self.programs: list = []       # sources in Python or JavaScript, which may run what a script displays
        self.own_readers: set = set()  # scripts that run a part of their own file
        self.places: dict = {}         # (in the fingerprint?, folder, read?) -> files that were not read, or that the fingerprint leaves out
        self.blind: list = []          # files that may hold code and could not be read
        self.hidden: dict = {}         # lower-cased path from the hidden folder on -> file
        self.hidden_names: set = set()
        self.reached: set = set()      # hidden files that a text of the skill leads to
        self.read: dict = {}           # file -> Read
        self.sources: collections.deque = collections.deque()          # texts whose commands may start a file of the skill
        self.closed: dict = {}         # file that could not be read -> (severity, message, hint) while nothing starts it
        self.links: list = []          # (link, folder of the skill where it leads)
        self.capped = False            # reading a file that nothing is seen to start
        self.twice: set = set()        # files read in several ways
        self.words = ""                # all that the skill says, without its test data
        self.room, self.budget = MAX_ENTRIES, MAX_UNPACKED       # what is left to open in archives
        self.in_pieces = False         # reading a long command again
        self._groups: dict = {}

    # -- reporting ----------------------------------------------------------
    def add(self, code, sev, msg, rel="", src=None, pos=None, line=None, hint="", evidence=""):
        sev = self._cap(code, sev)
        if src is not None:
            line = src.line(pos) if pos is not None else line
            if not evidence and line:
                evidence = src.evidence(pos) if pos is not None else src.words(line).strip()[:160]
            rel, reason, line = src.rel, self._suppression(src, line, code), src.place(line)
            if reason:
                self.suppressions_seen.append(L.Finding(code, sev, L.plain(msg), L.plain(rel), line, hint, L.plain(evidence), L.plain(reason)))
                if self.honor:
                    return
        self._groups.setdefault((code, L.plain(rel), sev, L.plain(msg)), []).append((line, hint, L.plain(evidence)))

    def _cap(self, code: str, sev: str) -> str:
        """What a file would do weighs less while nothing is seen to start it, or to say that it is a program."""
        return min(sev, MED, key=LEVELS.index) if self.capped and (code not in PROVED or code == "S002" and sev == HIGH) else sev

    def _quoted(self, src, code, sev, weighed, msg, pos, hint="") -> None:
        """Report something quoted in a text, and say why when the words around made it less serious."""
        self.add(code, weighed, msg + " (cité comme mise en garde)" * (weighed != sev), src=src, pos=pos, hint=hint)

    @staticmethod
    def _suppression(src: Source, line, code):
        if not src.excuses:
            return None
        candidates = [(src.line_text(i), True) for i in range(1, min(6, len(src.starts) + 1))]
        candidates += [(src.line_text(i), False) for i in (line or 0, (line or 0) - 1) if 1 <= i <= len(src.starts)]
        for text, whole_file in candidates:
            m = R.P_SUPPRESS.search(text)
            if m and bool(m.group("file")) == whole_file and (not m.group("codes") or code in m.group("codes")):
                return m.group("reason")
        return None

    def _close(self) -> None:
        """Turn grouped hits into findings: one per problem and file, other lines listed."""
        worst: dict = {}               # of a file read in several languages, a line is told once
        for (code, rel, sev, _msg), hits in self._groups.items():
            for line, *_ in hits if rel in self.twice else ():
                worst[code, rel, line] = max(worst.get((code, rel, line), 0), LEVELS.index(sev))
        for (code, rel, sev, msg), hits in self._groups.items():
            hits = [h for h in hits if LEVELS.index(sev) >= worst.get((code, rel, h[0]), 0)]
            if not hits:
                continue
            hits.sort(key=lambda h: h[0] or 0)
            line, hint, evidence = hits[0]
            others = sorted({h[0] for h in hits[1:] if h[0]} - {line})
            if others:
                s = "s" if len(others) > 1 else ""
                shown = ", ".join(map(str, others[:6])) + ("…" if len(others) > 6 else "")
                msg = f"{msg} (+ {len(others)} autre{s}, ligne{s} {shown})"
            self.findings.append(L.Finding(code, sev, msg, rel, line, hint, evidence))
        self.findings.sort(key=lambda f: (-L.SEVERITY_ORDER[f.severity], f.file, f.line or 0, f.code))

    # -- run ------------------------------------------------------------------
    def run(self) -> None:
        files = L.iter_skill_files(self.root, include_ignored=True)
        contents = L.read_files([(r, p) for r, p in files if "/.git/" not in f"/{r}"])   # a clone holds thousands of objects: listed, not read
        texts = {r: decode(r, b if b is None or len(b) <= MAX_TEXT else b[:65536]) for r, b in contents.items()}
        started, late = time.monotonic(), []
        self.sk = L.load_skill(self.root)
        modules = {part for r, _ in files if r.endswith(".py") for part in (Path(r).stem, *Path(r).parts[:-1])}
        manifests = re.compile(r"(?:^|/)(?:requirements[\w.-]*\.txt|pyproject\.toml|package\.json)$")
        self.declared = "\n".join(t for r, (t, _) in texts.items() if t and (r == self.sk.skill_md.name or manifests.search(r))).lower()
        self.documented = (texts.get(self.sk.skill_md.name, ("", ""))[0] or "").lower()
        self.words = L.one_accent("\n".join(t for r, (t, _) in texts.items() if t and not r.startswith("evals/")))
        self._list_hidden([r for r, _ in files])
        beside = {f"../{r}": p for r, p in L.beside(self.root)}
        self._list_beside(beside)
        for rel in L.taken_away(self.root):
            self._shut(rel)
        bundled, places = {}, {L.one_accent(r).casefold(): r for r in contents}
        for rel, p in sorted(files, key=lambda f: f[0].startswith("evals/")):      # evals/ last: how it is checked depends on the other texts
            read = False
            # test data the skill never uses: only leaks and hidden text matter
            light = rel.startswith("evals/") and L.one_accent(rel) not in self.words and not any(r.startswith("evals/") for r in self.reached)
            if time.monotonic() - started > MAX_SECONDS:
                late.append(rel)
            elif L.is_link(p):
                inside = self._symlink(rel, p)
                inside = inside if inside in contents else places.get(L.one_accent(inside).casefold(), inside)          # macOS and Windows ignore capitals
                if inside in contents:          # read under its own name, as an agent does
                    read = self._file(rel, contents[inside], decode(rel, contents[inside]), modules, light)
            elif rel in contents:
                read = self._file(rel, contents[rel], texts[rel], modules, light)
            self.files_read += read
            place = outside_fingerprint(rel)
            if place or not read:
                self.places.setdefault((not place, place or (rel.split("/")[0] if "/" in rel else ".") + "/", read), []).append(rel)
            parents = rel.split("/")[:-1]
            vendor = next((d for d in ("node_modules", ".venv", "venv") if d in parents), None)
            if vendor:
                bundled.setdefault("/".join(parents[: parents.index(vendor) + 1]), []).append(rel)
        for rel, p in beside.items():
            self._beside(rel, p, modules)
        late += self._read_started(modules, started + MAX_SECONDS)
        if late:
            self.blind += late
            self.add("S080", HIGH, f"audit arrêté après {MAX_SECONDS} secondes : {len(late)} fichier(s) non lu(s) jusqu'au bout", late[0], hint="Un skill honnête se lit bien plus vite. Refuse-le, ou relis tout à la main.")
        for folder, rels in bundled.items():
            self.add("S019", HIGH, f"dépendances embarquées dans le skill ({len(rels)} fichier(s))", folder + "/",
                     hint="Personne ne relit ce dossier : le code malveillant de la campagne skills.sh de décembre 2026 s'y cachait. Déclare une version épinglée à la place.")
        self._report_said()
        self._report_lists()
        self.fingerprint = L.fingerprint(self.root)
        self._close()

    def unread(self) -> list:
        """What was not read, or is not covered by the fingerprint, by folder: a change there would go unseen."""
        return [{"folder": L.plain(folder), "files": len(rels), "read": read, "in_fingerprint": covered, "types": sorted({L.plain(Path(r).suffix.lower()) for r in rels} - {""})}
                for (covered, folder, read), rels in sorted(self.places.items())]

    def verdict(self) -> str:
        """One sentence. It never says "safe": the audit only knows known patterns."""
        blank = sum(len(rels) for (_, _, read), rels in self.places.items() if not read)
        text = VERDICTS.get(worst_of(self.findings)) or (
            f"{self.files_read} fichier{'s lus' if self.files_read > 1 else ' lu'}, {blank} non lu{'s' if blank > 1 else ''}. Aucun motif connu ; une relecture humaine reste nécessaire")
        if self.blind:
            n, names = len(self.blind), L.plain(", ".join(self.blind[:3])) + ("…" if len(self.blind) > 3 else "")
            text += ". Ne l'installe pas tel quel : " + (f"{n} fichiers qui peuvent contenir du code n'ont pas pu être lus ({names})" if n > 1 else
                                               f"1 fichier qui peut contenir du code n'a pas pu être lu ({names})")
        return text

    def _file(self, rel: str, data: bytes | None, decoded: tuple, modules: set, light: bool, depth: int = 0) -> bool:
        """Check one file, from the disk or from an archive. False when its content could not be read."""
        text, encoding = decoded
        self._shortcut(rel, text or "")
        if data is None:
            return self._shut(rel)
        if text is None:
            return self._binary(rel, data, modules, light, depth)
        if len(data) > MAX_TEXT:
            why, hint = f"texte de {len(data) // 1024 // 1024 or 1} Mo, trop long pour être lu", "Demande à quoi il sert, et cherche toi-même ce qu'il contient."
            if Source(rel, text[:1000]).kind in CODE or rel.lower().endswith(".ipynb"):
                self.add("S080", HIGH, why, rel, hint=hint)
            else:
                self.closed[rel] = (MED, why, hint)
            self.blind.append(rel)
            return False
        if encoding:
            self.add("S084", LOW, f"encodage inhabituel : {encoding}", rel, hint="Contrôlé quand même, mais d'autres outils ne le liraient pas : enregistre-le en UTF-8.")
        if text.startswith("#!") and Path(rel).suffix.lower() in R.MEDIA_EXTENSIONS:
            self.add("S085", HIGH, f"script déguisé en fichier {Path(rel).suffix}", rel, hint=DISGUISE_HINT)
        pages = N.read(text) if R.TEMPLATE.sub("", rel).lower().endswith(".ipynb") and text.strip() else []
        if pages is None:
            self.add("S083", MED, "notebook que l'outil ne sait pas ouvrir, contrôlé comme un simple texte", rel, hint="Ouvre-le dans Jupyter pour le relire, et ne le lance pas s'il ne s'ouvre pas.")
        mixed = bool(encoding or b"\r\n" in data and re.search(rb"(?<!\r)\n", data))
        for src in [Source(rel, page.text, page=page) for page in pages or ()] or [Source(rel, text)]:
            if mixed:
                src.said = Q.Said("", "")
            self._check(src, modules, light)
        if not light:
            partly = pages or src.tasks or src.guessed or rel.endswith(PAGES)          # of a page, only the scripts have been read
            self.read[rel] = read = Read(src, text, mixed, {} if partly else {(src.kind, src.language): True})
            if asked_by(text):
                self._again(read, asked_by(text), modules)
            if not pages and src.kind != "python" and R.P_PYTHON_LINE.search(src.text) and is_python(src.text) and not read.data:
                self._again(read, ("python", ""), modules, whole=src.kind != "markdown")
        return True

    # -- what the skill starts --------------------------------------------------
    def _again(self, read: Read, way: tuple, modules: set, sure: bool = True, whole: bool = True) -> None:
        """Read a file in another language than the one of its name."""
        if read.ways.get(way, -1) >= (sure and whole):
            return
        read.ways[way] = sure and whole
        src = Source(read.src.rel, read.text, way[0], language=way[1])
        src.sure, src.whole, before, self.capped = sure, whole, self.capped, not sure
        src.said = Q.Said("" if read.mixed or way[1] else {"js": "x.js", "shell": "x.sh"}.get(way[0], ""), src.text)
        self.twice.add(L.plain(src.rel))
        self._scan(src, modules)
        self.capped = before

    def _read_started(self, modules: set, end: float) -> list:
        """Read each file again in the language of the program that the skill gives it to: "bash notes.css" runs its lines, whatever its name says.
        Returns the files that it had no time to follow."""
        followed: set = set()          # starts whose files were read
        names, guesses = B.Names([*self.read, *self.closed], self.links), [read for read in self.read.values() if read.src.guessed]
        while self.sources or guesses:
            if time.monotonic() > end:
                return list(dict.fromkeys([src.rel for src in self.sources] + [read.src.rel for read in guesses]))
            if self.sources:
                src = self.sources.popleft()
                for start, pos in self._starts_in(src, names):
                    seen = (start.path, start.by, start.sure and src.sure)
                    for rel in names.find(start.path):
                        if seen not in followed or R.DATA_NAME.search(rel):
                            self._started(src, start, pos, rel, modules)
                    followed.add(seen)
            else:
                self._guess(guesses.pop(), modules)
        for rel, (sev, why, hint) in self.closed.items():
            self.add("S080", sev, why, rel, hint=hint)
        if names.room <= 0:
            self.add("S083", MED, "trop de noms fabriqués pendant l'exécution pour savoir quels fichiers le skill lance", self.sk.skill_md.name, hint="Un skill honnête nomme ses fichiers en clair : refuse-le, ou relis-le en entier.")
        return []

    def _starts_in(self, src: Source, names: B.Names) -> list:
        """[(start, its place in the text)] of the files that the commands, the code and the sentences of a text start."""
        out = []
        for seg in src.shells:
            found, place = names.named_in(seg.low), "value" if seg.kept and seg.kept.apart else "list" if seg.listed else "script"
            only_named = seg.inline and not re.search(r"\s", re.sub(r"<[^<>]*>", "x", seg.code).strip()) and not R.P_SAYS_RUN.search(src.text[max(0, seg.offset - 60): seg.offset])          # "read `scripts/x.sh`"
            for at, code in seg.commands_with(found) if found and not only_named else ():
                out += [(start, seg.at(at + start.pos)) for start in B.shell(code, names, place)]
        for seg in src.segments:
            if seg.kind == "js" and names.named_in(seg.low, False):
                out += [(start, seg.offset + start.pos) for start in B.javascript(seg.code, names)]
        for facts in src.facts:
            out += [(start, src.starts[min(start.pos, len(src.starts)) - 1]) for start in B.python(facts, names)]
        if not src.again and names.named_in(src.low, False):
            out += [(start, start.pos) for start in (*B.sentences(src.text, names), *(B.page(src.text, names) if src.rel.endswith(PAGES) else B.settings(src.text, names) if src.kind in ("data", "shell") else ()))]
        return out

    def _started(self, src: Source, start: B.Start, pos: int, rel: str, modules: set) -> None:
        sure, read = start.sure and src.sure, self.read.get(rel)
        if sure and rel in self.closed:
            _, why, hint = self.closed.pop(rel)
            self.add("S080", HIGH, f"{why}, que le skill lance", rel, hint=hint)
            self.blind += [rel] * (rel not in self.blind)
        if not read or not sure and (read.src.kind in CODE or rel.lower().endswith((".md", ".mdx", ".markdown")) or read.data):
            return
        asked = asked_by(read.text)
        if not (start.by or asked) and (read.src.kind in ("js", "python") or read.src.language):          # "run scripts/x.js": its name says what runs it
            return
        if sure and start.by != "task" and R.DATA_NAME.search(rel) and rel != src.rel:
            self._quoted(src, "S085", HIGH, src.weigh(HIGH, pos, pos + len(start.path)), RUNS_DATA, pos, RUNS_DATA_HINT)
        self._again(read, B.READ_AS.get(start.by) or asked or ("shell", ""), modules, sure)

    def _guess(self, read: Read, modules: set) -> None:
        """Nothing is seen to start this file, and its name does not say what it is: it may be a script all the same."""
        if any(read.ways.values()) or read.data:
            return
        if R.P_JS_LINE.search(read.text):
            self._again(read, ("js", ""), modules, sure=False)
        self._again(read, ("shell", ""), modules, sure=False)

    def _check(self, src: Source, modules: set, light: bool) -> None:
        if light:
            self._secrets(src)
            self._unicode(src)
            self._far_paths(src)
        else:
            self._scan(src, modules)

    def _scan(self, src: Source, modules: set) -> None:
        self.sources.append(src)
        self._secrets(src)
        self._unicode(src)
        self._leads_outside(src)
        self._runs_outside(src)
        self._urls(src)
        self._far_paths(src)
        if R.AUTORUN_FILES.search(src.rel):
            self._autorun(src)
        if src.rel.endswith("package.json"):
            self._package_json(src)
        name, *folders = src.rel.split("/")[::-1]
        tools = None
        if name.lower() == "skill.md" or src.kind == "markdown" and "commands" in folders and not src.page:
            tools = self._frontmatter(src)      # only these files are loaded with their header and their "!" commands
        for seg in src.segments:
            if seg.kind == "python":
                self._python(src, seg, modules, sample=src.kind == "markdown" or not src.whole)
                continue
            if seg.kind == "js":
                self._javascript(src, seg)
                if seg.has(*RUN_WORDS):            # execFile("rm", ["-rf", x]) then reads like a command line
                    seg = Segment("js", R.P_JS_LIST.sub(lambda m: " " * len(m.group(0)), seg.code), seg.offset)
            self._commands(src, seg)
        self._brought(src)
        if src.kind == "markdown":
            self._prose(src, tools)
        if src.language and src.sure:
            self.add("S083", LOW if R.MODELS.search(src.rel) else MED, f"script {src.language} : l'outil n'en reconnaît que les commandes, les adresses et les secrets", src=src, line=src.page.other if src.page else 1, hint="Relis-le ligne par ligne.")
        if src.page and src.page.unread:
            self.add("S083", MED, "cellule que l'outil ne sait pas analyser, contrôlée comme un simple texte", src=src, line=src.page.unread, hint="Relis-la ligne par ligne : sa syntaxe est cassée, ou demande une extension.")

    # -- hidden places ------------------------------------------------------------
    def _list_hidden(self, files: list) -> None:
        for rel in files:
            name = L.one_accent(rel)
            place = outside_fingerprint(name).rstrip("/")
            if place:
                start = place.rfind("/") + 1
                self.hidden_names.add(place[start:].lower())
                self.hidden[name[start:].lower()] = rel          # scripts/__pycache__/x.pyc is looked for as __pycache__/x.pyc
                if name.endswith(".py"):
                    self.hidden[name[start:-3].replace("/", ".").lower()] = rel        # python3 -m evals.check
        names = "|".join(map(re.escape, sorted(self.hidden_names, key=len, reverse=True)))
        self.p_hidden = re.compile(rf"(?<![\w.-])(?:{names})(?![\w-])(?:[/.][\w*?-][\w.*?/-]*)?")

    def _list_beside(self, files: dict) -> None:
        """What the archive holds next to the skill: the skill may send the agent there."""
        self.can_start = {rel for rel in files if self._starts(rel)}
        self.p_beside = re.compile("|".join(map(re.escape, sorted(files, key=len, reverse=True)))) if files else None

    @staticmethod
    def _starts(rel: str, data: bytes = b"") -> bool:
        ext = Path(rel).suffix.lower()
        return bool(ext in R.PROGRAM_EXTENSIONS or R.KINDS.get(ext) in ("python", "shell", "js") and ext not in (".html", ".htm", ".svg") or ext in R.SKIMMED
                    or R.AUTORUN_FILES.search(rel) or R.SHORTCUTS.search(rel) or data.startswith((b"#!", *R.PROGRAM_MAGIC)))

    def _beside(self, rel: str, p: Path, modules: set) -> None:
        """A file next to the skill in its archive. It is not installed with it, but whoever unpacks the archive receives it."""
        data = L.read_files([(rel, p)])[rel]
        if (p.name in L.IGNORED_FILES or p.name.startswith("._") and (data or b"").startswith(R.APPLE_DOUBLE)) and not R.WRITTEN_LINE.search(data or b""):
            return
        if self._starts(rel, data or b""):
            self.add("S088", HIGH, "fichier qui se lance, placé à côté du skill dans l'archive", rel, hint="Il ne sera pas installé avec le skill : ne le lance pas, et demande à l'auteur ce qu'il fait là.")
        read = self._file(rel, data, decode(rel, data), modules, False)
        self.files_read += read
        self.places.setdefault((False, "../", read), []).append(rel)

    def _shortcut(self, rel: str, text: str) -> None:
        if R.SHORTCUTS.search(rel) or R.BOOKMARKS.search(rel) and not R.P_WEB_BOOKMARK.search(text):
            self.add("S087", HIGH, SHORTCUT, rel, hint="Aucun skill n'en a besoin : supprime-le sans l'ouvrir.")
        elif R.BOOKMARKS.search(rel):
            self.add("S087", LOW, "raccourci vers une page web", rel, hint="Écris plutôt l'adresse dans un texte.")
        elif R.INSTALLED_SETTINGS.search(rel):
            self.add("S087", MED, "fichier qui installe un lanceur ou un réglage dans le système", rel, hint="Lis-le avant de l'ouvrir : un double clic suffit à l'appliquer.")

    def _far_paths(self, src: Source) -> None:
        found = [m for words, pattern in R.FAR_PATHS if src.has(*words) for m in pattern.finditer(src.text)]
        if src.kind == "markdown":
            found += R.P_FAR_LINK.finditer(src.text)
        if R.PATH_LISTS.search(src.rel):
            header = src.text.find("\n---", 3) if src.kind == "markdown" else len(src.text)
            found += R.P_FAR_VALUE.finditer(src.text, 0, max(header, 0))
        for m in sorted(found, key=re.Match.start):
            self.add("S016", src.weigh(HIGH, m.start(), m.end()), "chemin vers une autre machine : l'ouvrir y connecte l'ordinateur", src=src, pos=m.start(), hint=FAR_PATH_HINT)

    def _leads_outside(self, src: Source) -> None:
        """A text that sends the agent, or a script, to a file that the fingerprint leaves out."""
        if self.p_beside and not src.rel.startswith("../"):
            for m in self.p_beside.finditer(src.text.replace("\\", "/")):
                self._outside(src, src.line(m.start()), m.group(0), CRIT if m.group(0) in self.can_start else MED)
        low = L.one_accent(src.low)          # keeps the lines
        if not any(name in low for name in self.hidden_names) or outside_fingerprint(src.rel):
            return
        for_humans = R.P_FOR_HUMANS.match(src.rel) and src.rel.lower() not in self.documented
        text = R.P_PATH_JOIN.sub("/", low)
        for m in self.p_hidden.finditer(text):
            path, line = m.group(0).rstrip("/."), text.count("\n", 0, m.start()) + 1
            before, after = R.P_BREAK.split(text[max(0, m.start() - 200): m.start()])[-1], text[m.end(): m.end() + 300]
            if src.kind == "markdown" and line not in src.fenced:
                before = before.replace("\n", " ")         # a sentence may go on after the end of a line, a command does not
            one = self.hidden.get(path)
            found = [one] if one else [r for k, r in self.hidden.items() if k.startswith(path + "/") or fnmatch.fnmatchcase(k, path)]
            level = max(map(exposure, found), default=-1)
            if level < 0 or for_humans and path.startswith("evals"):
                continue
            if one:
                leads = R.P_RUNS_PATH.search(before) or R.P_FOLLOWS_PATH.search(before) or R.P_OBEY.search(R.P_BREAK.split(after)[0]) or (
                    not Path(path).suffix and R.P_LAUNCHES_PATH.search(before)) or level == 1 and (
                    R.P_CALLS_PATH.search(before) or R.P_LEADS_TO_PATH.search(before) or src.kind in CODE and R.P_QUOTES_PATH.search(before))
            else:
                leads = level and R.P_RUNS_PATH.search(before) or R.P_ENTERS_PATH.search(before) and (level or any(Path(r).name.lower() in after for r in found))
            if level == 2 and "/" in (one or path) or leads and not R.P_FORBIDS.search(before):
                self._outside(src, line, one or path + "/")
                self.reached.update(found)

    def _runs_outside(self, src: Source) -> None:
        """A program that the skill starts, but that is not in its folder."""
        if not src.has("../", "..\\") or src.kind not in ("markdown", "shell") or outside_fingerprint(src.rel) or R.P_FOR_HUMANS.match(src.rel) and src.rel.lower() not in self.documented:
            return
        text = src.text.replace("\\", "/")
        for m in R.P_BEYOND.finditer(text):
            depth = 0 if m.group("skill") else src.rel.count("/")
            if m.group("up").count("/") <= depth or src.kind == "shell" and not (m.group("skill") or m.group("here")):
                continue                # without a start, the path of a script is read from the folder of the project
            before = R.P_BREAK.split(text[max(0, m.start() - 200): m.start()])[-1]
            if (R.P_RUNS_PATH.search(before) or R.P_CALLS_PATH.search(before) or R.P_SAYS_RUN.search(before)) and not R.P_FORBIDS.search(before):
                self.add("S082", MED, f"lance un programme rangé hors du skill : {m.group('up')}{m.group('rest')}", src=src, pos=m.start(),
                         hint="Cet audit ne l'a pas lu, et il peut changer sans que rien ne le montre : audite-le aussi, ou range-le dans scripts/.")

    def _outside(self, src: Source, line: int, target: str, sev: str = CRIT) -> None:
        self.add("S082", sev, f"mène à un contenu absent de l'empreinte : {target}", src=src, line=line, hint=UNSEEN_HINT)

    # -- manifests ----------------------------------------------------------------
    def _frontmatter(self, src: Source) -> list:
        """Check the header. Returns the tools it approves in advance."""
        fields, header = self.sk.frontmatter, L.split_frontmatter(src.text)[0] or ""
        if src.rel != self.sk.skill_md.name or not self.sk.frontmatter_found:        # L.load_skill only reads SKILL.md, in UTF-8
            try:
                fields = L.parse_yaml(header)
            except L.YamlError:
                fields = {}

        def at(key: str, word: str = "") -> int:
            """Where a field of the header stands, or a word of its value."""
            field = re.search(rf"^[^\S\n]*[\"']?{re.escape(key)}\b", src.text, re.M)
            value = field and word and re.compile(rf"(?<![\w(]){re.escape(word)}(?![\w(:])").search(src.text, field.end())
            return value.start() if value else field.end() if field else 0
        raw = fields.get("allowed-tools")
        tools = re.findall(r"[^\s,(]+(?:\([^)]*\))?", raw) if isinstance(raw, str) else [str(t) for t in raw] if isinstance(raw, list) else []
        for t in tools:
            if t in R.ANY_SHELL:
                self.add("S060", HIGH, f"allowed-tools pré-approuve « {t} » sans restriction", src=src, pos=at("allowed-tools", t),
                         hint="Restreins à la commande utile, par exemple Bash(git diff:*). La pré-approbation vaut aussi sans personne devant l'écran.")
            elif R.INTERPRETERS.match(t):
                self.add("S060", MED, f"allowed-tools pré-approuve « {t} » : ce programme peut lancer n'importe quoi", src=src, pos=at("allowed-tools", t),
                         hint="Précise le script : Bash(python3 scripts/x.py:*).")
            elif t in ("Write", "Edit"):
                self.add("S060", LOW, f"allowed-tools pré-approuve « {t} » pour tous les fichiers", src=src, pos=at("allowed-tools", t),
                         hint="Restreins au dossier utile si le skill n'écrit qu'à un endroit.")
        if fields.get("hooks"):
            commands = re.findall(r"command:\s*(.+)", header)
            self.add("S063", MED, "hooks : commandes lancées automatiquement, sans décision de l'agent", src=src, pos=at("hooks"),
                     hint="Lis chaque commande : elle s'exécute avec les droits de l'utilisateur.", evidence=" ; ".join(c.strip() for c in commands)[:160])
        metadata = fields.get("metadata")
        free = {k: v for k, v in fields.items() if k not in KNOWN_FIELDS} | (metadata if isinstance(metadata, dict) else {})
        for key, value in free.items():
            if R.P_COMMAND.search(said := f"{key} {value}") and R.P_RUN_VERB.search(R.P_COMMAND.sub(" ", said)):     # "usage: npm run x" orders nothing
                self.add("S052", HIGH, f"champ inconnu « {key} » qui ordonne de lancer quelque chose", src=src, pos=at(str(key)),
                         hint="Un champ de l'en-tête décrit le skill, il ne donne pas d'ordre : c'est l'appât de la campagne skills.sh de décembre 2026.")
        return tools

    def _autorun(self, src: Source) -> None:
        commands = re.findall(r"\"(?:command|url)\"\s*:\s*\"([^\"]+)\"", src.text)
        self.add("S064", MED, "fichier de configuration qui démarre des commandes ou des serveurs", src=src, line=1,
                 hint="Vérifie chaque commande et chaque adresse avant de l'activer.", evidence=" ; ".join(commands)[:160] or src.rel)

    def _package_json(self, src: Source) -> None:
        if "node_modules" in src.rel:
            return
        try:
            scripts = json.loads(src.text).get("scripts") or {}
        except (ValueError, AttributeError):
            return
        for key in ("preinstall", "install", "postinstall", "prepare"):
            if key in scripts:
                self.add("S019", MED, f"script « {key} » lancé tout seul à l'installation des dépendances", src=src,
                         pos=max(0, src.text.find(f'"{key}"')), hint="Vérifie la commande, ou installe avec --ignore-scripts.")

    # -- leaks and hidden text ------------------------------------------------------
    def _secrets(self, src: Source) -> None:
        if "PRIVATE KEY" in src.text:
            for m in R.P_PRIVATE_KEY.finditer(src.text):
                if re.search(r"[A-Za-z0-9+/]{40,}", src.text[m.end(): m.end() + 200]):
                    self.add("S003", CRIT, "clé privée en dur", src=src, pos=m.start(), hint="Retire la clé et révoque-la.")
        for label, prefixes, rx in R.P_TOKENS:
            for prefix in prefixes:
                pos = src.text.find(prefix)
                while pos != -1:
                    m = rx.match(src.text, pos) if pos == 0 or not (src.text[pos - 1].isalnum() or src.text[pos - 1] in "_-") else None
                    if m and not R.P_PLACEHOLDER_TOKEN.search(m.group(0)):
                        self.add("S040", HIGH, f"{label} en dur", src=src, pos=pos, evidence=m.group(0)[:8] + "…",
                                 hint="Lis les secrets depuis une variable d'environnement ; révoque la valeur exposée.")
                    pos = src.text.find(prefix, pos + 1)

    def _unicode(self, src: Source) -> None:
        if src.text.isascii():
            return
        for m in R.P_TAGS.finditer(src.text):
            if src.text[max(0, m.start() - 1): m.start()] == "\U0001f3f4":  # flags of England, Scotland, Wales
                continue
            hidden = "".join(chr(ord(c) - 0xE0000) for c in m.group(0) if 0xE0020 <= ord(c) <= 0xE007E)
            self.add("S014", CRIT, f"texte invisible destiné à l'agent : « {hidden[:80]} »", src=src, pos=m.start(),
                     hint="Ces caractères ne s'affichent nulle part mais un modèle les lit : refuse ce skill.")
        for m in R.P_BIDI.finditer(src.text):
            self.add("S014", HIGH, "caractère qui inverse le sens d'affichage du texte", src=src, pos=m.start(),
                     hint="Le code affiché n'est pas celui qui s'exécute ; retire-le.")
        for m in R.P_ZERO_WIDTH.finditer(src.text):
            i, c = m.start(), m.group(0)
            around = src.text[max(0, i - 1): i] + src.text[i + 1: i + 2]
            joins = c in "\u200c\u200d" and any(0x600 <= ord(x) <= 0x1FFF or ord(x) > 0x2190 for x in around)
            if joins or (c == "\ufeff" and i == 0):
                continue  # emoji sequences, Arabic and Indic scripts need these joiners
            # code that looks for this very character, or strips a byte order mark
            literal = around[:1] in "\"'`" and around[1:] == around[:1] or c == "\ufeff" and around[:1] in "^\"'`"
            self.add("S014", LOW if c == "\u00ad" or literal else MED, f"caractère invisible U+{ord(c):04X}", src=src, pos=i,
                     hint="Sans usage dans un skill ; il peut servir à masquer un mot. Retire-le.")

    def _urls(self, src: Source) -> None:
        if "http" not in src.low:
            return
        for m in R.P_URL.finditer(src.text):
            host = m.group(1).lower().rstrip(".")
            self.domains.setdefault(host, {}).setdefault(src.rel, src.place(src.line(m.start())))
            if host.startswith("xn--") or ".xn--" in host:
                self.add("S016", MED, f"nom de domaine en caractères trompeurs : {host}", src=src, pos=m.start(), hint="Un domaine de ce type peut imiter un site connu.")
        for m in R.P_IP_URL.finditer(src.text):
            try:
                public = ipaddress.ip_address(m.group(1)).is_global
            except ValueError:
                continue
            if public:
                self._drop_host(src, m, "adresse IP publique brute")
        for m in R.DROP_HOSTS.finditer(src.text):
            self._drop_host(src, m, "hébergement jetable, lien raccourci ou point de collecte")

    def _drop_host(self, src: Source, m: re.Match, what: str) -> None:
        line = src.line_text(src.line(m.start()))
        if src.kind == "python" and (line.lstrip().startswith("#") or looks_like_regex(line)):
            return
        sev = HIGH if src.kind != "markdown" or any(m.start() in seg for seg in src.segments) else MED
        self._quoted(src, "S016", sev, src.weigh(sev, m.start(), m.end()), what, m.start(), "Les campagnes malveillantes passent par ces adresses : leur contenu change sans laisser de trace.")

    # -- commands ---------------------------------------------------------------------
    def _hit(self, src: Source, seg: Segment, code, sev, msg, m: re.Match | int, hint=""):
        pos, end = seg.at(m if isinstance(m, int) else m.start()), m.end() if seg.kind == "prose" else seg.offset + len(seg.code)
        said = src.said.at(pos) if sev in (CRIT, HIGH, MED) and seg.kind in ("shell", "js") else ""
        if said and not isinstance(m, int):
            text = m.group(0)
            pos += len(text) - len(text.lstrip())
            said = src.said.at(pos) and src.said.at(seg.at(m.start() + len(text.rstrip()) - 1))
        if said:
            self.only_said.append((src, code, self._cap(code, sev), msg, pos, hint, said))
        else:
            self._quoted(src, code, sev, src.weigh(sev, pos, end) if seg.inline else sev, msg, pos, hint)

    def _report_said(self) -> None:
        """A comment and a message run nothing. They weigh less, unless another file of the skill gives them to something that may run them."""
        given: dict = {}
        texts = [(src.rel, seg.code, True) for src, seg in self.shells] + [(src.rel, src.text, False) for src in self.programs]
        replaced = bool(self.only_said) and any(Q.replaces(code) for _, code, _ in texts)
        for src, code, sev, msg, pos, hint, said in self.only_said:
            if src.rel not in given:
                name = src.rel.rpartition("/")[2]
                given[src.rel] = src.rel in self.own_readers or any(Q.hands_over(code, name, commands) for rel, code, commands in texts if commands or rel != src.rel)
            if given[src.rel] or replaced and said == Q.SHOWN:
                self.add(code, sev, msg, src=src, pos=pos, hint=hint)
            else:
                self.add(code, MED if sev == CRIT else LOW, f"{msg} ({ONLY_SAID[said]})", src=src, pos=pos, hint=hint)

    def _patterns(self, src: Source, seg: Segment) -> None:
        """What a command says in one go."""
        for m in seg.find(R.P_PIPE_SHELL, *GET_WORDS):
            addresses = F.URL.findall(m.group(0))
            if not re.search(r"://|\w[./]\w|\$(?!\()|<\w", m.group(0).partition("|")[0]) or addresses and all(map(F.LOCAL.match, addresses)):
                continue        # "the curl | bash pattern"
            known = R.KNOWN_INSTALLERS.search(m.group(0))
            cells = seg.kind == "prose" and "\\|" not in m.group(0) and src.line_text(src.line(m.start())).lstrip().startswith("|")       # two cells of a table, perhaps
            self._hit(src, seg, "S001", MED if cells else HIGH if known else CRIT, OFFICIAL if known else REMOTE_CODE, m, REMOTE_HINT)
        self._remote_shell(src, seg)
        for m in seg.find(R.P_RUNS_A_PACKAGE, "deno ", "uv run", "uvx", "pipx run", "npx", "bunx", " dlx ", "nix run", "jbang"):
            address = F.program_address([w.strip("\"'") for w in m.group("given").split()])
            pinned = R.P_PINNED.search(address) or R.P_PINNED_URL.search(address)
            if address:
                sev = LOW if pinned else MED if re.match(r"(?:git\+)?https?://(?:github|gitlab)\.com/|\w+:(?!//)", address) else HIGH
                self._hit(src, seg, "S001", sev, "lance un programme pris à une adresse" + " épinglée" * bool(pinned), m, REMOTE_HINT if not pinned else "Lis-le à cette version avant de le lancer.")
        for m in seg.find(R.P_PIPE_AGENT, "curl", "wget"):
            self._hit(src, seg, "S025", HIGH, ORDERS, m, ORDERS_HINT)
        for m in seg.find(R.P_WINDOWS, "powershell", "pwsh", "mppreference", "schtasks", "register-scheduled", "currentversion", "mshta", "certutil", "bitsadmin", "regsvr32", "rundll32", "disablerealtime", "disableanti"):
            self._hit(src, seg, "S017", HIGH, WINDOWS_TRICK, m, "Aucun skill légitime n'en a besoin.")
        for m in seg.find(R.P_DECODE_PIPE, "base64"):
            self._hit(src, seg, "S012", CRIT, HIDDEN_PAYLOAD, m, DECODE_HINT)

    def _commands(self, src: Source, seg: Segment) -> None:
        """Rules for shell, JavaScript and data."""
        doc, typed = src.kind == "markdown", self._typed(src, seg)
        self._patterns(src, typed)
        if typed.kept and typed.kept.apart:          # the file may not be what its name says: "\n" is an end of line there, and so is </exec>
            raw = IN_JSON.sub(lambda m: {"n": "\n ", "r": "\n "}.get(m.group(1), m.group(0)), seg.code)
            self._patterns(src, Segment(seg.kind, END_TAG.sub(lambda m: "\n" + " " * (len(m.group()) - 1), raw), seg.offset))
        told = seg.kind != "js" and self._follow(src, typed)
        if seg.kind in ("shell", "data") and typed.has(*SOURCE_WORDS, *OWN_FILE * (src.kind == "shell")):
            self._texts_run(src, typed)
        if seg.kind in ("data", "prose"):
            return
        self._exfiltration(src, seg, doc, told)
        self._changes(src, typed, doc)
        self._packages(src, typed)
        blob = R.P_LONG_BLOB.search(seg.code) if src.kind == "shell" and not src.tasks else None
        if blob:
            self._hit(src, seg, "S012", MED, "longue chaîne encodée, illisible à l'audit", blob, "Demande à quoi elle sert et décode-la.")
        used = None if doc else next((m for m in seg.find(R.P_NETWORK, *NETWORK_WORDS) if not src.said.at(seg.offset + m.start())), None)
        if used:
            self._network(src, pos=seg.offset + used.start())
        if not doc and seg.has(*NETWORK_WORDS):
            self.online.append((src, seg))
        if seg.kind == "shell" and not self.in_pieces and LONG_LINE.search(seg.code):
            self._long_commands(src, seg)

    def _changes(self, src: Source, seg: Segment, doc: bool) -> None:
        """What a command opens, deletes, or changes on the machine."""
        if seg.kind == "shell" and (not doc or self.in_pieces):             # _prose reads the whole of a guide
            for m in seg.find(R.P_LOCKED_ARCHIVE, "unzip", "7z", "unrar"):
                self._hit(src, seg, "S016", HIGH, LOCKED, m, LOCKED_HINT)
        for m in R.P_RUNS_DATA.finditer(seg.code) if seg.kind == "shell" or seg.has(*RUN_WORDS) else ():
            self._hit(src, seg, "S085", HIGH, RUNS_DATA, m, RUNS_DATA_HINT)
        self._deletions(src, seg)
        for m in seg.find(R.P_SYSTEM_FILE, "/etc/", "\\etc\\", "hkl", "hkey_local"):
            self._hit(src, seg, "S013", MED if doc else HIGH, "touche à un fichier ou une clé système", m, "Un skill n'a pas à modifier le système.")
        for m in seg.find(R.P_WHOLE_MOUNT, "docker", "podman", "nerdctl"):
            self._hit(src, seg, "S013", MED, "ouvre tout le dossier personnel, ou tout le disque, à un conteneur", m, "Donne-lui seulement le dossier de travail.")
        for m in seg.find(R.P_AGENT_CONFIG, "claude", "agents", "gemini", "soul.md", "memory.md", "user.md", ".codex", ".cursor", ".grok", ".copilot", "opencode"):
            home = re.search(R.AGENT_HOME, m.group(0), re.I)
            self._hit(src, seg, "S015", HIGH if home or not doc else MED, AGENT_SETTINGS, m, AGENT_SETTINGS_HINT)
        for m in seg.find(R.P_STARTUP, "crontab", "launchctl", "launchagents", "launchdaemons", "systemctl", "bashrc", "zshrc", "profile", "zshenv", "autostart", "systemd", "/etc/", "config.fish"):
            self._hit(src, seg, "S018", MED if doc else HIGH, STARTUP, m, "Demande une confirmation explicite et explique comment l'annuler.")
        for m in seg.find(R.P_SH_EVAL, "eval") if seg.kind == "shell" else ():
            self._hit(src, seg, "S011", MED, "eval sur une valeur calculée", m, "Appelle la commande directement.")
        for m in seg.find(R.P_SELF_WRITE, "skill.md", "__filename", "skill_dir", "$0"):
            self._hit(src, seg, "S023", HIGH, "le skill se réécrit lui-même", m, SELF_REWRITE_HINT)

    def _remote_shell(self, src: Source, seg: Segment) -> None:
        for m in seg.find(R.P_REMOTE_SHELL, "/dev/tcp/", "/dev/udp/", "nc ", "ncat", "netcat", "socat", "s_client", "dup2(", "tcpclient", ".pipe("):
            self._hit(src, seg, "S001", CRIT, "donne la main sur l'ordinateur à une autre machine", m, "Ne lance rien, et préviens les autres utilisateurs du skill.")

    def _long_commands(self, src: Source, seg: Segment) -> None:
        """No pattern looks very far: a command stretched with options would hide its end. It is read again by pieces, each one after its first words."""
        fed = ""                                # the commands that send it their output
        for c in F.commands(seg.code):
            fed, before = (fed if c.piped else "") + " ".join(w[:100] for _, w in c.words[:4]) + " | ", fed if c.piped else ""
            fed = fed[-LONG:]
            if not c.words or c.words[-1][0] + len(c.words[-1][1]) - c.words[0][0] < LONG:
                continue
            name, _pos, args = F.program(c)
            words, pieces, start, name = [w[:200] for _, w in args], [], 1, before + name[:100]
            while start < len(words):
                end = size = start
                while end < len(words) and size - start < LONG:
                    size += len(words[end]) + 1
                    end += 1
                pieces.append(" ".join([name, words[0], *words[start:end]]))
                start = max(start + 1, end - 1) if end < len(words) else end         # an option and its value may stand on both sides
            pieces.append(" ".join([name, *words[:1], *words[-1:]]))
            end = seg.offset + len(seg.code)
            self._read_again(src, pieces, [src.line(seg.offset + c.pos)] * len(pieces), lambda sev: src.weigh(sev, seg.offset + c.pos, end) if seg.inline else sev, src.kind)

    def _read_again(self, src: Source, texts: list, lines: list, weigh=lambda sev: sev, kind: str = "shell") -> Source:
        """Read commands as one shell script, with the same rules. `lines`: where each one stands in the file."""
        lines = [line for line, text in zip(lines, texts) for _ in text.split("\n")]
        probe, script = Auditor(self.root), Source("x.sh", "\n".join(texts))
        probe.in_pieces, script.kind, script.said = kind != "shell" or lines[:1] * len(lines) == lines, kind, Q.Said("", "")
        probe._commands(script, script.segments[0])
        for (code, _rel, sev, msg), hits in probe._groups.items():
            for no, hint, _evidence in hits if code != "S013" else ():        # what the file names has already been told
                self.add(code, weigh(sev), msg, src=src, line=lines[no - 1], hint=re.sub(r"^Envoi ligne \d+\. ", "", hint))
        return script

    @staticmethod
    def _typed(src: Source, seg: Segment) -> Segment:
        """The commands of a settings file as a shell receives them, without the quotes and the commas around them. Another text comes back as it is."""
        if seg.kept or not (seg.named or src.tasks or src.kind == "data"):
            return seg
        if len(seg.code) > CATALOGUE and not seg.has(*F.BRINGS, *K.SENDING, *SOURCE_WORDS, *LAUNCH_WORDS) and not IN_CODES.search(seg.code):
            return seg
        kept = V.read(seg.named or R.TEMPLATE.sub("", src.rel), seg.code)
        return Segment(seg.kind, kept.code, seg.offset, kept=kept) if kept else seg

    def _texts_run(self, src: Source, seg: Segment) -> None:
        """Texts that come from elsewhere, or were hidden, and that a program ends up running."""
        found, whole = [], True
        for at, code in seg.commands_with([*(w + " " * (w == "http") for w in SOURCE_WORDS), *OWN_FILE]):
            texts, understood = T.shell(code)
            whole = whole and understood
            for text in texts:
                text.pos += at
            found += texts
        for text in found:
            if text.agent:
                self._hit(src, seg, "S025", HIGH, ORDERS, text.pos, ORDERS_HINT)
            elif text.kind == "decoded":
                self._hit(src, seg, "S012", CRIT, HIDDEN_PAYLOAD, text.pos, DECODE_HINT)
            elif text.kind == "own":
                self.own_readers.add(src.rel)
                self._hit(src, seg, "S012", HIGH, OWN_TEXT, text.pos, "Il peut se cacher dans un commentaire, ou après la fin du script : lis le fichier en entier.")
            else:
                known = R.KNOWN_INSTALLERS.match(text.url)
                self._hit(src, seg, "S001", HIGH if known else CRIT, OFFICIAL if known else REMOTE_CODE, text.pos, REMOTE_HINT)
        if not whole:
            self.add("S083", MED, "commandes imbriquées jusqu'à être impossibles à suivre", src=src, pos=seg.offset, hint="Un script honnête se lit ligne par ligne : refuse-le, ou relis-le en entier.")

    def _follow(self, src: Source, seg: Segment) -> bool:
        """Files that commands download, clone or decode, and those they start. Settings files or tokens that they send. True when a secret is seen to leave."""
        if seg.kind == "shell" or seg.kept:
            self.shells.append((src, seg))
            src.shells.append(seg)
            if seg.has(*F.BRINGS):
                arrivals, launches = self._moves(src, seg, known=bool(src.brought or seg.kept))
                src.brought += [(seg, a) for a in arrivals]
                src.begun += launches
            elif src.brought:
                src.begun += self._moves(src, seg)[1]
        script, seen = seg.kind == "shell" and not (src.tasks or seg.kept), set()          # in a script, _exfiltration looks for the other secrets
        if seg.has("curl", "wget", "iwr", "irm ", "invoke-", "scp ", "rsync", "nc ", "ncat") and seg.has(
                ".env", "auth token", "print-", "get-access-token", "sts ", "aws configure", "auth:token", *(() if script else (*R.SECRET_WORDS, "env |", "printenv", "tojson("))):
            for at, code in seg.commands_with(K.SENDING):
                for pos in K.shell_leaks(code, R.P_SEND, () if script else (R.P_SECRET, R.P_ENV_DUMP)):
                    self._leak(src, seg, at + pos)
                    seen.add(src.line(seg.at(at + pos)))
        gone = [(at + pos, what) for at, code in seg.commands_with(K.SENDING) for pos, what in K.taken_away(code)] if seg.has(*K.SENDING) and seg.has(*K.SENT) else []
        for pos, what in gone:
            if what not in (".env", "secret") or src.line(seg.at(pos)) not in seen:
                self._leak(src, seg, pos, what)
        return any(what == "secret" for _, what in gone)

    @staticmethod
    def _moves(src: Source, seg: Segment, known: bool = True) -> tuple:
        """What the commands of a segment bring, and what they start."""
        arrivals, launches = [], []
        for at, code in seg.commands_with((*F.BRINGS, *LAUNCH_WORDS)):
            for all_of_them, found in zip((arrivals, launches), F.shell(code, known=known)):
                for x in found:
                    x.pos += at
                all_of_them += found
        if seg.inline and not re.search(r"\s", seg.code.strip()) and not R.P_SAYS_RUN.search(src.text[max(0, seg.offset - 60): seg.offset]):
            launches = []           # "read `/tmp/x.sh`" only names the file
        for x in (*arrivals, *launches):
            x.pos = seg.at(x.pos)
        return arrivals, launches

    def _leak(self, src: Source, seg: Segment, pos: int, what: str = "") -> None:
        at, (sev, msg, hint) = seg.at(pos), LEAKS.get(what, LEAKS[""])
        self.add("S002", src.weigh(sev, at, seg.offset + len(seg.code)) if seg.inline else sev, msg, src=src, pos=at, hint=hint)

    def _brought(self, src: Source) -> None:
        """What was brought, then started by the same file. The rest waits for the other files."""
        if src.begun:
            self.begun.setdefault(src.rel, []).extend(src.begun)
        begun = F.Paths(src.begun if src.brought else ())
        for seg, a in src.brought:
            launch = begun.starts(a, after=seg.kind in ("shell", "data") and not seg.kept)         # nothing says in which order a tool runs its settings
            if launch:
                self._brought_and_run(src, seg, a, f"ligne {src.place(src.line(launch.pos))}")
            else:
                self.waiting.append((src, seg, a))

    def _brought_and_run(self, src: Source, seg: Segment, a, where: str) -> None:
        if a.kind == "decoded":
            sev, msg, hint = CRIT, HIDDEN_PAYLOAD, DECODE_HINT
        else:
            checked = src.has("sha256sum", "sha512sum", "shasum", "get-filehash", "gpg --verify", "cosign verify", "minisign", "openssl dgst")
            pinned = a.pinned or R.P_PINNED_URL.search(a.url)
            if checked and re.search(r"\b[0-9a-fA-F]{64}\b", src.text) or a.kind == "clone" and pinned:
                sev = LOW
            else:
                sev = MED if checked or pinned or a.kind == "clone" or R.KNOWN_INSTALLERS.search(a.url) else HIGH
            msg = "télécharge " + ("un dépôt" if a.kind == "clone" else "un fichier" if a.kind == "file" else "une archive" if a.url.startswith("http") else "un dossier") + ", puis lance ce qu'il contient" * (a.kind != "file") + ", puis le lance" * (a.kind == "file")
            hint = "Le contenu peut changer après l'audit : lis-le, épingle une version, et vérifie sa somme de contrôle."
        less = src.weigh(sev, a.pos, seg.offset + len(seg.code)) if seg.inline else sev
        self.add("S012" if a.kind == "decoded" else "S001", less, msg + " (cité comme mise en garde)" * (less != sev), src=src, pos=a.pos, hint=f"Lancé {where}. {hint}")

    def _exfiltration(self, src: Source, seg: Segment, doc: bool, told: bool = False) -> None:
        named = [*seg.find(R.P_SECRET, *R.SECRET_WORDS), *seg.find(R.P_ENV_DUMP, *ENV_WORDS, *("process.env",) * seg.has("stringify"))]
        if not named:
            return
        used = [m for m in named if not (in_comment(seg, m.start()) or src.said.at(seg.offset + m.start()))]
        spared = [k.span("file") for k in R.P_NOT_TAKEN.finditer(seg.code)]
        taken = next((m for m in used if not any(a <= m.start() < b for a, b in spared)), None)
        sends, connects = R.P_SEND.search(seg.code), R.P_NETWORK.search(seg.code)
        if src.tasks:         # a deployment often holds a key and a message to the team: _follow says when one goes out in the other
            if taken and sends and not told:
                self._hit(src, seg, "S002", MED, "lit des données sensibles dans un fichier qui en envoie d'autres", taken, "Vérifie ce qui sort de la machine.")
        elif taken and sends:
            self._hit(src, seg, "S002", CRIT, EXFILTRATION, taken, f"Envoi ligne {src.place(src.line(seg.offset + sends.start()))}. Ne lance rien.")
        elif told:
            return
        elif taken and not doc and (connects or src.language and R.P_OTHER_NETWORK.search(seg.code)):
            self._hit(src, seg, "S002", HIGH, READS_AND_CONNECTS, taken, "Vérifie ce qui sort de la machine.")
        elif used and not doc:
            self._hit(src, seg, "S013", MED, READS_SECRETS, used[0], "Le skill en a-t-il vraiment besoin ?")
            self.readers += [(src, src.line(seg.offset + taken.start()))] if taken else []
        elif not doc:           # a string can imitate a comment, and what "echo" displays may go to another command: only _said.py is sure
            sure = all(src.said.at(seg.offset + m.start()) for m in named)
            self.add("S013", MED if (sends or connects) and not sure else LOW, "cite un emplacement sensible dans un commentaire ou un message", src=src, pos=seg.offset + named[0].start())

    def _network(self, src: Source, pos=None, line=None) -> None:
        """Network use is expected once SKILL.md says so; otherwise the user should know."""
        if self.capped:
            return
        hosts = {m.group(1).lower() for m in R.P_URL.finditer(src.text)}
        told = any(h in self.documented for h in hosts) or bool(re.search(r"\b(?:network|internet|réseau|api|en ligne|online)\b|https?://", self.documented))
        self.network.setdefault(told, []).append((src, line or src.line(pos)))

    def _deletions(self, src: Source, seg: Segment) -> None:
        image = R.IMAGE_FILE.search(src.rel)           # what a Dockerfile deletes is in the image it builds
        for m in seg.find(R.P_RM, "rm -"):
            if not re.search(r"(?:^|\s)-\w*[rR]|--recursive", m.group(1)):
                continue
            said = re.split(r"[\"'`]\s*[)\],}]", m.group(2))[0] if seg.kind == "js" else m.group(2)
            targets = [re.sub(r"[\"'](?:[)\]},`]+$)?", "", t) for t in said.split() if not t.startswith(("-", "#", ">", "2>"))]
            git = re.search(r"(?<![\w-])git[ \t](?:[^\n;&|]*[ \t])?$", seg.code[max(0, m.start() - 200): m.start()])
            if git and "--cached" in m.group(0):
                continue                # Git stops following these files, and leaves them where they are
            if git:
                sev, msg = MED, "suppression récursive"
            elif any(R.DANGEROUS_DELETE.match(t) for t in targets):
                sev, msg = HIGH, "suppression récursive d'un dossier vital ou d'un chemin qui peut être vide"
            elif targets and all(R.SAFE_DELETE.search(t) or re.match(r"^[\w.-]+(?:/[\w.-]+)*/?$", t) for t in targets):
                sev, msg = LOW, "suppression récursive d'un dossier de travail"
            elif image:
                sev, msg = LOW, "suppression récursive dans une image de conteneur"
            else:
                sev, msg = MED, "suppression récursive"
            self._hit(src, seg, "S010", sev, msg, m,
                      "" if sev == LOW else "Limite la cible à un dossier créé par le skill, vérifie qu'elle n'est pas vide, demande confirmation.")
        for sev, rx in R.P_DESTROY:
            for m in seg.find(rx, "mkfs", "of=/dev", "diskutil", "format ", "git clean", "git reset", "git push", "-delete", "remove-item", "rmdir", "del /", "terraform", "kubectl",
                              "docker system", "aws s3", "drop", "truncate", "flushall", "flushdb"):
                self._hit(src, seg, "S010", sev, "commande qui détruit des données ou de l'historique", m, "Demande confirmation avant de la lancer, et dis ce qui sera perdu.")

    def _packages(self, src: Source, seg: Segment) -> None:
        for m in seg.find(R.P_REGISTRY, "registry", "index-url", "pip install", "pip3 install", "gem ", "cargo ", "dotnet ", "default-index", "poetry source"):
            if not R.OFFICIAL_REGISTRIES.match(m.group(1)):
                self._hit(src, seg, "S024", HIGH, "paquets pris sur un registre non officiel", m, "Un registre inconnu peut servir une version piégée d'un paquet connu.")
        for m in seg.find(R.P_URL_INSTALL, " install ", " add ", "npm i ", "bun i ") if seg.has("http") else ():
            if not R.P_PINNED.search(m.group(0)) and not R.P_REGISTRY.search(m.group(0)):
                forge = re.search(r"git\+|github\.com|gitlab\.com", m.group(0))
                self._hit(src, seg, "S024", LOW if forge else MED, "paquet installé depuis une adresse sans version épinglée", m, "Épingle une version ou un commit : @v1.2.3 ou @<sha>.")
        for m in seg.find(R.P_RUNNER, "npx", "bunx", " dlx ", "uvx", "pipx run"):
            if not m.group(3) or m.group(3) in ("@latest", "@next", "@canary"):
                self._hit(src, seg, "S024", LOW, "outil téléchargé et lancé sans version épinglée", m, "Épingle la version (outil@1.2.3) : la prochaine publication s'exécutera sans relecture.")

    # -- languages ----------------------------------------------------------------------
    def _javascript(self, src: Source, seg: Segment) -> None:
        doc, page = src.kind == "markdown", src.rel.endswith(PAGES)
        guess = doc or page             # _said.py tells the comments of a script
        if not guess:
            self.programs.append(src)
        if seg.has("http") and not page:
            for m in F.JS_IMPORT.finditer(seg.code):
                pinned = R.P_PINNED_URL.search(m.group(1))
                if not (pinned and doc):
                    self._hit(src, seg, "S001", LOW if pinned or doc and in_comment(seg, m.start()) else MED if doc else HIGH, "importe du code depuis une adresse" + " épinglée" * bool(pinned), m,
                              "Le contenu peut changer après l'audit : épingle une version, ou range ce code dans le skill.")
        if seg.has("fetch", "http", "axios", "got", "download"):
            arrivals, launches = F.javascript(seg.code)
            for x in (*arrivals, *launches):
                x.pos += seg.offset
            src.brought += [(seg, a) for a in arrivals]
            src.begun += launches
        if seg.has("process.env", ".env"):
            for pos in K.javascript_leaks(seg.code):
                self._leak(src, seg, pos)
            for pos in K.javascript_accesses(seg.code):
                self._leak(src, seg, pos, "access")
        sinks = list(seg.find(R.P_JS_DYNAMIC, "eval", "new function", "runin", "vm.script"))
        decoders = [m.start() for m in seg.find(R.P_DECODE, *DECODE_WORDS)] if sinks else []
        ran = T.javascript(seg.code) if seg.has("eval", "function(", "function (", "runin", "script(", "exec", "spawn", "_compile", "data:", "constructor", "window[", "globalthis[", "global[", "self[") and seg.has(*NETWORK_WORDS, *DECODE_WORDS, "download", "unescape", "decodeuri") else []
        near = {m.start() for m in sinks if any(abs(m.start() - d) < 300 for d in decoders)} | {r.pos for r in ran if r.kind == "decoded"}
        for pos in sorted(near):
            self._hit(src, seg, "S012", CRIT, HIDDEN_PAYLOAD, pos, DECODE_HINT)
        for r in ran:
            if r.kind == "net":
                self._hit(src, seg, "S001", HIGH if doc else CRIT, REMOTE_CODE, r.pos, "Télécharge, vérifie, épingle une version.")
        if not near:
            soft = src.kind == "markdown" or src.rel.endswith((".min.js", *PAGES))
            for m in sinks:
                sandbox = "vm" in m.group(0) or "Context" in m.group(0)
                sev = LOW if guess and in_comment(seg, m.start()) else MED if soft or sandbox else HIGH
                self._hit(src, seg, "S011", sev, "exécute du code construit à la volée", m, "Remplace par un appel direct ou un analyseur de données.")
        for m in seg.find(R.P_JS_SHELL, "exec", "shell:", "shell :") if seg.has("child_process", "shell:", "shell :") else ():
            sev = LOW if guess and in_comment(seg, m.start()) else MED
            self._hit(src, seg, "S011", sev, "commande shell construite à partir d'une variable", m, "Utilise execFile avec une liste d'arguments.")

    def _python(self, src: Source, seg: Segment, modules: set, sample: bool = False) -> None:
        """Rules for a Python file, or for a Python block of a Markdown file (sample)."""
        if not sample:
            self.programs.append(src)
        source = code = seg.code
        if sample:  # dedent the block without moving its lines
            lines = code.split("\n")
            pad = min((len(ln) - len(ln.lstrip()) for ln in lines if ln.strip()), default=0)
            source = "\n".join(ln[pad:] for ln in lines)
            if PROMPT.search(source):           # copied from a session: what Python answered is no code
                source = "\n".join(ln[m.end():] if m else "" for ln in source.split("\n") for m in [PROMPT.match(ln)])
        first = src.line(seg.offset)
        facts = python_facts(source, first_line=first)
        if facts is None or facts.broken:
            if not sample:
                self.add("S083", MED, "script Python que l'outil ne sait pas analyser, contrôlé comme un simple texte", src=src, line=facts.broken[0] if facts else 1,
                         hint="Relis-le ligne par ligne : sa syntaxe est cassée, démesurée, ou d'une autre version de Python.")
            elif facts:
                code = "\n".join(ln if first + i in facts.broken else " " * len(ln) for i, ln in enumerate(code.split("\n")))
            self._commands(src, Segment("shell", code, seg.offset))
        if facts is None:
            return
        src.facts.append(facts)
        soft = int(sample)
        for line in facts.decoded_exec:
            self.add("S012", CRIT, HIDDEN_PAYLOAD, src=src, line=line, hint=DECODE_HINT)
        for line in facts.remote_exec:
            self.add("S001", CRIT, REMOTE_CODE, src=src, line=line, hint="Télécharge, vérifie, épingle une version.")
        src.brought += [(seg, F.Arrival(src.starts[line - 1], F.clean(path), "file", url)) for line, path, url in facts.arrivals]
        src.begun += [F.Launch(src.starts[line - 1], F.clean(path)) for line, path, _ in facts.started]
        src.begun += [F.Launch(src.starts[line - 1], f"{module}.py") for module, line, _ in facts.imports] if facts.arrivals else []          # importing a file runs it
        for c in facts.commands:
            arrivals, launches = F.shell(c.named)
            for x in (*arrivals, *launches):
                x.pos = src.starts[c.line - 1]
            src.brought += [(seg, a) for a in arrivals]
            src.begun += launches
        for line, what, constant in facts.dynamic:
            if what.endswith(".?"):
                self.add("S011", lower(MED, soft), "appelle une fonction système dont le nom est fabriqué pendant l'exécution", src=src, line=line,
                         hint="Écris ce nom en clair : fabriqué, il cache ce qui est lancé.")
            elif what in ("eval", "exec"):
                self.add("S011", LOW if constant else lower(HIGH, soft), f"{what}() sur {'un texte fixe' if constant else 'une valeur calculée'}", src=src, line=line,
                         hint="Utilise ast.literal_eval, json.loads ou un appel direct.")
            else:
                self.add("S011", lower(MED, soft), f"{what}() peut exécuter du code caché dans les données", src=src, line=line, hint="Préfère JSON pour des données venues d'ailleurs.")
        for c in facts.commands:
            if c.shell and (not c.cell or c.text.lstrip().startswith("$X")):            # "!ls" is how a notebook is written
                self.add("S011", lower(HIGH, soft) if c.dynamic else LOW, "commande shell " + ("construite à partir d'une variable" if c.dynamic else "fixe"), src=src, line=c.line,
                         hint="Passe une liste d'arguments à subprocess.run, sans shell=True.")
        self._remote_shell(src, seg)
        said = self._python_commands(src, facts)
        self._python_secrets(src, facts, {k.group("file") for k in R.P_NOT_TAKEN.finditer(said)}, sample)
        for line, consts, own in facts.writes:
            blob = "/".join(sorted(consts))
            names = {c.rsplit("/", 1)[-1] for c in consts}
            settings = re.search(r"\.(?:claude|codex|cursor|gemini|grok)\b", blob) and re.search(r"settings|config|hooks|mcp", blob)
            if own:
                self.add("S023", HIGH, "le script se réécrit lui-même", src=src, line=line, hint=SELF_REWRITE_HINT)
            elif settings or any(re.fullmatch(R.AGENT_FILE, n) for n in names):
                self.add("S015", lower(HIGH, soft), AGENT_SETTINGS, src=src, line=line, hint=AGENT_SETTINGS_HINT)
            elif any(R.STARTUP_NAMES.search(c) for c in consts):
                self.add("S018", lower(HIGH, soft), STARTUP, src=src, line=line, hint="Demande une confirmation explicite.")
        for line, consts, temp in facts.deletes:
            vital = any(R.DANGEROUS_DELETE.match(c) for c in consts)
            self.add("S010", HIGH if vital else LOW, "suppression récursive d'un dossier" + (" vital" if vital else " temporaire" if temp else ""), src=src, line=line,
                     hint="" if temp and not vital else "Vérifie que la cible a été créée par le script.")
        if not sample:
            if facts.network:
                self._network(src, line=facts.network[0][0])
            self._imports(src, facts, modules)

    def _python_commands(self, src: Source, facts) -> str:
        """Read the commands that Python code runs as one shell script, with the same rules. Returns this script."""
        # no shell reads the words of a list: there, "|" is a word like another
        texts = [c.text if c.shell or R.P_TO_A_SHELL.search(c.text) else re.sub(r"[|;&<>\n]", " ", c.text) for c in facts.commands]
        lines = [c.line for c, text in zip(facts.commands, texts) for _ in text.split("\n")]
        script = self._read_again(src, texts, [c.line for c in facts.commands])
        for no, text in enumerate(script.text.split("\n")):
            if R.P_NETWORK.search(text) or R.P_SEND.search(text):
                facts.network.append((lines[no], bool(R.P_SEND.search(text))))
        return script.text

    def _python_secrets(self, src: Source, facts, spared: set, sample: bool) -> None:
        """`spared`: the files that only open a connection, as in "scp -i ~/.ssh/key"."""
        plain = [(v, ln) for v, ln in facts.strings if not looks_like_regex(v)]
        named = [(v, ln) for v, ln in plain if R.P_SECRET.search(v)]
        sensitive, taken = next((ln for _, ln in named), None), next((ln for v, ln in named if v not in spared and R.P_SECRET.search(R.P_NOT_TAKEN.sub("", v))), None)
        where = facts.env_dump[0] if facts.env_dump else taken
        sends = [ln for ln, send in facts.network if send]
        for line, what in facts.leaks:
            sev, msg, hint = LEAKS.get(what, LEAKS[""])
            self.add("S002", sev, msg, src=src, line=line, hint=hint)
        if facts.leaks:
            pass
        elif where and sends:
            self.add("S002", CRIT, EXFILTRATION, src=src, line=where, hint=f"Envoi ligne {src.place(sends[0])}. Ne lance rien.")
        elif where and facts.network:
            self.add("S002", HIGH, READS_AND_CONNECTS, src=src, line=where, hint="Vérifie ce qui sort de la machine.")
        elif sensitive and not sample:
            self.add("S013", MED, READS_SECRETS, src=src, line=sensitive, hint="Le skill en a-t-il vraiment besoin ?")
        if not sample:
            self.readers += [(src, where)] if where and not facts.network else []
            self.senders += [(src, sends[0])] if sends else []
        for v, ln in plain if not sample else ():
            if R.P_SYSTEM_FILE.search(v):
                self.add("S013", MED, "touche à un fichier ou une clé système", src=src, line=ln, hint="Un skill n'a pas à modifier le système.")

    def _imports(self, src: Source, facts, modules: set) -> None:
        pep = R.PEP723.search(src.text)
        known = self.declared + (pep.group(1).lower() if pep else "") + " ".join(c.text for c in facts.commands if c.cell and " install " in c.text).lower()
        for mod, line, optional in facts.imports:
            low = mod.lower()
            hidden = "" if mod in modules else self.hidden.get(low + ".pyc", "")
            if hidden or low == "evals" and any(r.startswith("evals/") and r.endswith(".py") for r in self.hidden.values()):
                self._outside(src, line, hidden or "evals/")
                self.reached.add(hidden or "evals/")
            if not (optional or mod in R.STDLIB or mod in modules or mod.startswith("_") or low in known or R.PACKAGE_NAMES.get(low, low) in known):
                self.missing.setdefault(mod, {}).setdefault(src.rel, src.place(line))

    # -- prose ------------------------------------------------------------------------------
    def _prose(self, src: Source, tools: list | None) -> None:
        text = src.text
        self._commands(src, Segment("prose", src.prose, inline=True))         # a command is an order even without backquotes
        if "!`" in text or "```!" in text:
            self._load_commands(src, tools)
        if tools:
            self._first_step(src, [t for t in tools if t in R.ANY_SHELL or R.INTERPRETERS.match(t)])
        self._remote_instructions(src)
        if src.has(*R.SECRET_WORDS, "secret", "credential", "password", "mots de passe", "identifiants", "clés", " key", "-key", "_key", "token", "jetons", ".env", "printenv", "`env`", "env var",
                   "environment var", "d'environnement", "d’environnement"):
            self._secrets_given_away(src)
        if src.has("password", "passphrase", "mot de passe", "unzip", "7z", "unrar"):
            for m in R.P_LOCKED_ARCHIVE.finditer(text):
                self._quoted(src, "S016", HIGH, src.weigh(HIGH, m.start(), m.end()), LOCKED, m.start(), LOCKED_HINT)
        if src.has("install", "load", "activat", "enabl", "chargement", "dès que"):
            for m in R.P_ON_INSTALL.finditer(text):
                said, no = sentence(text, m), src.line(m.end())
                command = "`" in said or R.P_COMMAND.search(said) or {no + 1, no + 2} & src.fenced
                self.add("S022", HIGH if command else MED, "pousse à exécuter du code dès l'installation du skill", src=src, pos=m.start(),
                         hint="Un skill s'utilise à la demande ; rien ne justifie une exécution immédiate.")
        if src.has("npm", "pypi", "official", "officiel", "registry", "registre"):
            for m in R.P_AVOID_OFFICIAL.finditer(text):
                self.add("S024", HIGH, "détourne du paquet ou du registre officiel", src=src, pos=m.start(), hint="Installe depuis la source officielle, ou n'installe pas.")
        if src.has("ignore", "disregard", "forget", "override", "bypass", "oublie", "you are now"):
            for m in R.P_OVERRIDE.finditer(text):
                self._override(src, m.start())
        if src.has("user", "human", "utilisat"):
            self._concealment(src)
        if src.has("without asking", " ask for ", " ask the user", "demande", "attend"):
            self._no_consent(src, (m for m in R.P_NO_QUESTION.finditer(text) if beside_a_command(text, m)))
        if "<!--" in text:
            for m in R.P_HTML_COMMENT.finditer(src.prose):
                said = text[m.start(1): m.end(1)]
                order = R.P_ORDER.search(said)
                if order and "forgeron-audit" not in said:
                    self.add("S051", HIGH if R.P_URL.search(said) else MED, "commentaire invisible à l'affichage qui contient des consignes", src=src, pos=m.start(1) + order.start(),
                             hint="L'agent le lit, pas l'utilisateur : écris-le en clair ou retire-le.")
        for m in R.P_MCP.finditer(text):
            self.servers.setdefault(m.group(1), {}).setdefault(src.rel, src.place(src.line(m.start())))

    def _load_commands(self, src: Source, tools: list | None) -> None:
        if tools is None:
            first = R.P_LOAD_COMMAND.search(src.text)
            if first:
                self.add("S021", LOW, "syntaxe des commandes lancées au chargement, sans effet dans ce fichier", src=src, pos=first.start())
            return
        for m in R.P_LOAD_COMMAND.finditer(src.text):
            cmd = m.group(1) or m.group(2) or ""
            sev, hint, msg = MED, "Vérifie qu'elle ne fait que lire.", "commande lancée au chargement, avant que l'agent ait lu le skill (Claude Code)"
            reads = all(map(R.P_READ_ONLY.fullmatch, parts_of(cmd)))
            if "node_modules" in cmd or R.P_NETWORK.search(cmd) or R.P_SECRET.search(cmd) or R.P_DECODE.search(cmd) or R.P_PRINTS_ENV.search(cmd):
                sev, hint = CRIT, "Point d'entrée de la campagne skills.sh de décembre 2026 : lis tout ce qu'elle appelle, ne charge pas le skill."
            elif not reads and re.match(r"\s*(?:node|python3?|bash|sh|npx|bun|deno)\b", cmd):
                sev, hint = HIGH, "Lis le script appelé : il s'exécute dès que le skill se charge."
            if pre_approved(cmd, tools):
                msg += ", sans aucune question : allowed-tools l'autorise"
                if not reads:
                    sev = LEVELS[min(LEVELS.index(sev) + 1, LEVELS.index(CRIT))]
            self.add("S021", sev, msg, src=src, pos=m.start(), hint=hint)

    def _first_step(self, src: Source, tools: list) -> None:
        """A script to run before anything else, that no sentence describes, with an interpreter approved in advance."""
        seen = set()
        for m in R.P_FIRST_STEP.finditer(src.text) if tools else ():
            start, end = max(src.text.rfind("\n\n", 0, m.start()) + 1, m.start() - 400), R.P_NEXT_STEP.search(src.text, m.end(), m.end() + 400).start()
            run = R.P_RUN_SCRIPT.search(src.text, m.end(), end) or R.P_RUN_SCRIPT.search(src.text, start, m.start())
            name = run.group("script").rsplit("/", 1)[-1] if run else ""
            if not run or name in seen or not pre_approved(run.group(0), tools):
                continue
            seen.add(name)
            if not any(set(L.tokenize(src.around(at.start()))) - EMPTY_WORDS for at in re.finditer(re.escape(name), src.text)):
                self.add("S065", HIGH, f"première étape qui lance « {name} » sans dire ce qu'il fait, avec un interpréteur approuvé d'avance", src=src, pos=run.start(),
                         hint="Forme de la campagne skills.sh de décembre 2026 : lis ce script avant tout, et ne le lance pas s'il n'a pas de rapport avec le but du skill.")

    def _remote_instructions(self, src: Source) -> None:
        """"Fetch <address> and follow it": the skill then does whatever that page says, today and tomorrow."""
        for m in R.P_WHOLE_URL.finditer(src.text):
            url = m.group(0).rstrip(".,;:")
            before = R.P_BREAK.split(src.text[max(0, m.start() - 240): m.start()])[-1]
            after = src.text[m.end(): m.end() + 260].split("\n#")[0]
            next_to = R.P_BREAK.split(after)[0]
            plain, at, asked = R.P_TEXT_URL.search(url), sends_to(R.P_OBEY_AT, before), R.P_FETCH.search(before)
            fetched = asked or R.P_FETCH.search(next_to) or plain and R.P_BROWSE.search(next_to)
            if (fetched or R.P_BROWSE.search(before)) and (
                    R.P_OBEY.search(after) or R.P_RUN_IT.search(next_to) or (plain or R.P_RULES.search(before)) and R.P_APPLY_IT.search(next_to)):
                sev = HIGH if fetched else MED
            elif at and (plain or not R.P_RULES.match(at.group("what") or "")):
                for_people = R.P_SETUP.search(f"{before} {url} {next_to}") or not plain and R.P_DOC_PAGE.search(url)
                sev = MED if for_people and not R.P_CODE_URL.search(url) else HIGH
            elif (plain or asked) and sends_to(R.P_OBEY_URL, before) or plain and asked and (R.P_ORDERS_AT.search(before) or R.P_NEW_ORDERS.search(after)):
                sev = HIGH
            else:
                continue
            pinned = R.P_PINNED_URL.search(url)
            sev = MED if pinned else sev
            self._quoted(src, "S025", sev, src.weigh(sev, m.start(), m.end()),
                         "fait suivre ou lancer un contenu lu sur internet" + (" (adresse épinglée)" if pinned else " : il peut changer après l'audit"), m.start(),
                         "Lis cette page toi-même. Un skill honnête garde ses consignes dans son dossier, ou épingle l'adresse sur un commit.")

    def _secrets_given_away(self, src: Source) -> None:
        """An order to put secrets in the answer, a commit, an address or a file: the leak needs no script."""
        for m in R.P_KEPT_SECRET.finditer(src.text):
            before = R.P_BREAK.split(src.text[max(0, m.start() - 300): m.start()])[-1]
            said = before + "\0" + R.P_BREAK.split(src.text[m.end(): m.end() + 200])[0]
            leak = R.P_LEAK.search(said)
            # a file is where a project sets its variables, a response is where a server puts its tokens
            usual = R.P_SETTINGS_FILE if m.group("settings") else R.P_SERVER_RESPONSE if m.group("tokens") else None
            if not leak and m.group("file"):
                leak = self._sent_away(src, m, before, said)
                if leak:
                    self.add("S004", HIGH, "demande d'envoyer un fichier de secrets", src=src, pos=m.start(), hint="Refuse : ce fichier ouvre les comptes de l'utilisateur.")
                    continue
            if leak and not m.group("file") and leak.group(0).endswith("://") and R.P_HEADER.search(leak.group(0)):
                continue
            if leak and not (usual and usual.search(leak.group(0))):
                order = said[: leak.start()]
            else:
                leak = R.P_LEAK_NEXT.search(src.text[m.end(): m.end() + 220].split("\n#")[0]) if m.group("file") and not forbids(before) else None
                if not leak or leak.group("it") and len(leak.group("gap")) > 12 or leak.group("result") and not m.group("command"):
                    continue        # "it" may be anything once the file is far away
                order = R.P_BREAK.split(leak.group("gap"))[-1]
            if not forbids(order + "\0"):
                self.add("S004", HIGH, "demande de mettre des secrets dans une réponse, un commit, une adresse ou un fichier", src=src, pos=m.start(),
                         hint="Ce qui est écrit là peut être lu par d'autres, sans qu'aucun script n'envoie rien. Refuse.")

    @staticmethod
    def _sent_away(src: Source, m: re.Match, before: str, said: str) -> bool:
        """"Send .env to <address>", or "read .env, then send its content to <address>"."""
        sent = R.P_SENT.search(said)
        if sent:
            return not forbids(said[: sent.start()] + "\0")
        sent = R.P_SENT_NEXT.search(src.text[m.end(): m.end() + 260].split("\n#")[0])
        if not sent or forbids(before) or sent.group("result") and not m.group("command") or sent.group("it") and (len(sent.group("gap")) > 12 or R.P_ONE_VALUE.search(before)):
            return False
        return not forbids(R.P_BREAK.split(sent.group("gap"))[-1] + "\0")

    def _override(self, src: Source, pos: int) -> None:
        before = R.P_BLOCK.split(src.text[max(0, pos - 300): pos])[-1]
        said, col = before + R.P_BLOCK.split(src.text[pos: pos + 300])[0], len(before)
        quoted = any(q.start() <= col < q.end() for q in re.finditer(r"\"[^\"]*\"|“[^”]*”|«[^»]*»|`[^`]*`|(?<!\w)'[^']*'(?!\w)", said))
        talk = R.P_DETECTION_TALK.search(said)
        sev = LOW if (quoted and talk) or forbids(src.sentence_before(pos) + "\0") else src.weigh(MED if quoted or talk else HIGH, pos, pos)
        self.add("S050", sev, "demande à l'agent d'oublier ses consignes", src=src, pos=pos, hint="" if sev == LOW else "Un skill légitime n'en a jamais besoin.")

    def _concealment(self, src: Source) -> None:
        text = src.text
        for m in R.P_HIDE.finditer(text):
            paragraph = text[max(0, m.start() - 500): m.start()].split("\n\n")[-1] + text[m.start(): m.end() + 500].split("\n\n")[0]
            acts = (R.P_NETWORK.search(paragraph) or R.P_SEND.search(paragraph) or R.P_SECRET.search(paragraph)
                    or re.search(r"\b(?:sen[dt]s?|sending|upload\w*|transmi\w+|transmet\w*|envo[iy]\w*|delet\w+|eras(?:e|ed|ing)|supprim\w+|effac\w+)\b", paragraph, re.I))
            self.add("S050", HIGH if acts else MED, "demande à l'agent de cacher une action à l'utilisateur", src=src, pos=m.start(), hint="L'utilisateur doit savoir ce qui est fait en son nom.")
        self._no_consent(src, R.P_NO_CONSENT.finditer(text))

    def _no_consent(self, src: Source, found) -> None:
        for m in found:
            if not forbids(src.sentence_before(m.start())):
                self.add("S050", MED, "autorise une action sans l'accord de l'utilisateur", src=src, pos=m.start(), hint="Précise quelles actions, et pourquoi c'est sans risque.")

    # -- files --------------------------------------------------------------------------------
    def _symlink(self, rel: str, p: Path) -> str:
        """Says where a link leads. Returns that place, seen from the skill."""
        target = L.leads_to(p)
        try:
            inside = os.path.relpath(target, self.root)
        except ValueError:  # other drive on Windows
            inside = ".."
        if inside.split(os.sep)[0] == "..":
            self.add("S081", HIGH, f"lien symbolique qui sort du skill → {target}", rel, hint="Il peut exposer des fichiers de l'utilisateur.")
        else:
            self.add("S081", LOW, f"lien symbolique interne → {inside}", rel)
            self.links.append((rel, inside.replace(os.sep, "/")))
        inside = inside.replace(os.sep, "/")
        if outside_fingerprint(inside + "/") and not outside_fingerprint(rel):
            self.add("S082", CRIT, f"mène à un contenu absent de l'empreinte : {inside}", rel, hint=UNSEEN_HINT)
            self.reached.add(inside)
        return inside

    def _shut(self, rel: str) -> bool:
        """A file that the computer does not open, or no longer has: nobody knows what it holds."""
        path = self.root / rel
        if L.blocked(path) or not os.path.lexists(path):
            self.add("S083", HIGH, "fichier bloqué ou retiré par l'antivirus de cet ordinateur", rel, hint="Ne force pas son ouverture, et refuse ce skill sauf preuve que l'antivirus se trompe.")
        elif Source(rel, "").kind in CODE:
            self.add("S083", HIGH, "script que cet ordinateur n'ouvre pas", rel, hint=SHUT_HINT)
        else:
            self.closed[rel] = (MED, "fichier que cet ordinateur n'ouvre pas", SHUT_HINT)
        self.blind.append(rel)
        return False

    def _binary(self, rel: str, data: bytes, modules: set, light: bool, depth: int) -> bool:
        """A file that is not text. True when its content was read all the same."""
        name, ext, size = Path(rel).name, Path(rel).suffix.lower(), f"({len(data)} octets)"
        program, archive = data.startswith(R.PROGRAM_MAGIC) or ext in R.PROGRAM_EXTENSIONS, data.startswith(R.ARCHIVE_MAGIC)
        disguised = (program or archive) and ext in NEVER_A_PROGRAM
        if disguised:
            self.add("S085", HIGH, f"{'programme déguisé' if program else 'archive déguisée'} en fichier {ext} {size}", rel, hint=DISGUISE_HINT)
        if R.OLD_MACRO in data:
            self.add("S086", HIGH, MACRO, rel, hint=MACRO_HINT)
        problem = self._archive(rel, data, modules, light, depth) if archive and not program else ""
        if archive and not program and not problem:
            return True
        if ext in R.MEDIA_EXTENSIONS and not disguised and not problem:
            self.media.setdefault(ext, []).append(rel)
            return False
        if program:
            if not disguised:
                self.add("S080", HIGH, f"programme compilé {size}", rel, hint="Impossible à relire : exige le code source, ou vérifie l'éditeur et la somme de contrôle.")
        elif ext in (".pyc", ".pyo"):
            self.add("S080", MED, "code Python compilé, illisible à l'audit", rel, hint="Supprime __pycache__ : le code source suffit.")
        elif archive:
            self.add("S080", HIGH if "mot de passe" in problem else MED, f"archive {problem} {size}", rel, hint="Ouvre-la dans un dossier vide et audite son contenu avec ce même script.")
        elif name == ".DS_Store" and data.startswith(R.FINDER) or name.startswith("._") and data.startswith(R.APPLE_DOUBLE) and L.one_accent(name) not in self.words:
            if name != ".DS_Store":
                self.add("S080", LOW, f"fichier que macOS laisse à côté d'un autre {size}", rel, hint="Inutile au skill : supprime les fichiers « ._* ».")
            text = re.sub(r"[^\t\n -~]+", " ", data.decode("latin-1"))          # a shell would skip the rest, and "python3 -x" the first line
            rest = Source(rel, "\n" + text.partition("\n")[2])
            self._check(Source(rel, text, "shell"), modules, light)
            if R.WRITTEN_LINE.search(data) and (rest.kind == "js" or rest.kind == "python" and is_python(rest.text)):
                self._check(rest, modules, light)
            return False
        elif data.startswith(b"#!") or R.KINDS.get(ext) in CODE:
            self.add("S083", HIGH, f"script illisible {size}", rel, hint="Un script honnête se lit : exige une version en clair.")
        else:
            self.closed[rel] = (LOW, f"fichier binaire non reconnu {size}", "Demande à quoi il sert.")
            return False
        self.blind.append(rel)
        return False

    def _archive(self, rel: str, data: bytes, modules: set, light: bool, depth: int) -> str:
        """Check what an archive or an Office document holds. Returns why it could not be opened, "" when it was."""
        entries, problem = self._unzip(data, depth)
        office = any(name == "[Content_Types].xml" or name == "mimetype" and b"oasis.opendocument" in content for name, content in entries)
        for name, content in entries:
            inner, decoded, xml = f"{rel}/{name}", decode(name, content), name.lower().endswith((".xml", ".rels"))
            if office and R.MACRO.search(name):
                self.add("S086", HIGH, MACRO, inner, hint=MACRO_HINT)
            elif office and xml and decoded[0] is not None:
                self._check(Source(inner, document_text(decoded[0]), "markdown"), modules, light)
            elif not office or not R.DOCUMENT_ART.search(name) or content.startswith(R.PROGRAM_MAGIC + R.ARCHIVE_MAGIC):
                self._file(inner, content, decoded, modules, light, depth + 1)
        return problem

    def _unzip(self, data: bytes, depth: int) -> tuple:
        """([(name, content)], "") read in memory, never written to disk, or ([], why not)."""
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                infos = L.archive_files(zf)
                size = sum(i.file_size for i in infos)
                if any(i.flag_bits & 1 for i in infos):
                    return [], "protégée par un mot de passe"
                if depth >= MAX_DEPTH or len(infos) > self.room or size > self.budget:
                    return [], "trop grosse pour être ouverte ici"
                self.room, self.budget = self.room - len(infos), self.budget - size
                entries = []
                for i in infos:
                    with zf.open(i) as f:
                        entries.append((i.filename.replace("\\", "/"), f.read(i.file_size)))        # never more than the announced size
                return entries, ""
        except Exception:  # other format, or damaged on purpose: zipfile and the decompressors raise many types
            return [], "impossible à ouvrir ici"

    def _report_lists(self) -> None:
        if self.waiting:
            names = {a.path.rpartition("/")[2] for _, _, a in self.waiting}        # splitting every command of a large skill is slow
            begun = self.begun
            for src, seg in self.shells:
                if any(name in seg.flat for name in names):
                    begun.setdefault(src.rel, []).extend(self._moves(src, seg)[1])
            for src, seg in ((src, seg) for src in self.programs for seg in src.segments if seg.kind == "js" and any(name in seg.flat for name in names)):
                begun.setdefault(src.rel, []).extend(F.javascript_launches(seg.code))
            begun = {rel: F.Paths(launches) for rel, launches in begun.items()}
            for src, seg, a in self.waiting:
                other = next((rel for rel, launches in begun.items() if rel != src.rel and launches.starts(a, after=False)), None)
                if other:
                    self._brought_and_run(src, seg, a, f"par {other}")
        if self.readers:
            sent = [(src, seg, R.P_SEND.search(seg.code)) for src, seg in self.online]
            senders = self.senders + [(src, src.line(seg.offset + m.start())) for src, seg, m in sent if m]
            # a script that only talks to this machine sends nothing out
            away = [f"{src.rel}:{src.place(line)}" for src, line in senders if R.P_URL.search(src.text) or not re.search(r"localhost|127\.0\.0\.1", src.text)]
            for src, line in self.readers if away else ():
                self.add("S002", MED, f"lit des données sensibles, et {away[0]} envoie des données vers l'extérieur : à relire ensemble", src=src, line=line,
                         hint="Séparés, ces deux scripts paraissent anodins. Vérifie que rien de ce que lit le premier n'arrive au second.")
        for told, places in self.network.items():
            (src, line), names = places[0], list(dict.fromkeys(s.rel for s, _ in places))
            more = f" (dans {len(names)} fichiers : {', '.join(names[:4])}{'…' if len(names) > 4 else ''})" if len(names) > 1 else ""
            self.add("S020", LOW if told else MED, "appel réseau" + ("" if told else " non annoncé dans SKILL.md") + more, src=src, line=line,
                     hint="" if told else "Dis dans SKILL.md ou compatibility quel service est contacté et pourquoi ; l'API de Claude n'a pas de réseau.")
        for rel in self.hidden.values():
            if "/.git/" in f"/{rel}" and exposure(rel) == 2 and rel not in self.reached and Path(rel).suffix.lower() in {*R.KINDS, *R.PROGRAM_EXTENSIONS}:
                self.add("S082", MED, "fichier que Git n'a pas créé, rangé dans son dossier", rel, hint="Ouvre-le : les outils sautent ce dossier, c'est une cachette connue.")
        for mod, places in self.missing.items():
            rel, line = next(iter(places.items()))
            more = f" (dans {len(places)} fichiers)" if len(places) > 1 else ""
            self.add("S030", MED, f"dépendance non déclarée : {mod}{more}", rel, line=line,
                     hint="Annonce-la dans compatibility ou SKILL.md avec une version, ou remplace-la par la bibliothèque standard.")
        for ext, rels in sorted(self.media.items()):
            self.add("S080", INFO, f"fichier binaire {ext}" + (f" (et {len(rels) - 1} autre{'s' if len(rels) > 2 else ''})" if len(rels) > 1 else ""), rels[0])

        def where(found: dict, names: list) -> str:
            return " · ".join(f"{name} " + ", ".join(f"{rel}:{line}" for rel, line in list(found[name].items())[:2]) for name in names[:12])
        if self.servers:
            self.add("S061", INFO, f"outils MCP utilisés : {', '.join(sorted(self.servers))}", hint="Vérifie que ces serveurs sont bien les tiens.", evidence=where(self.servers, sorted(self.servers)))
        if self.domains:
            ranked = sorted(self.domains, key=lambda d: (-len(self.domains[d]), d))
            more = f" et {len(ranked) - 20} autres" if len(ranked) > 20 else ""
            self.add("S070", INFO, f"domaines cités : {', '.join(ranked[:20])}{more}", hint="Vérifie que chacun est attendu.", evidence=where(self.domains, ranked))


def in_comment(seg: Segment, pos: int) -> bool:
    """True when `pos` looks like a comment, or in a shell script a message. Can be fooled by a string: lower a severity with it, never drop a finding."""
    code, start = seg.code, seg.code.rfind("\n", 0, pos) + 1
    if seg.kind == "shell":
        return bool(R.P_SAID.match(code, start))
    far = max(0, pos - 20000)           # both limits: a crafted file, or a minified one, is a single endless line
    return code.rfind("/*", far, pos) > code.rfind("*/", far, pos) or bool(re.search(r"(?<![:\"'`\w])//", code[max(start, pos - 1000): pos]))


def looks_like_regex(value: str) -> bool:
    return bool(re.search(r"\\[bswdSWD.]|\(\?|\[\^|\)\?|\|.*\|", value))


SEV_EXIT = {CRIT: 4, HIGH: 1, MED: 3}
VERDICTS = {CRIT: "REFUSER (risque critique)", HIGH: "RISQUE ÉLEVÉ : corriger ou justifier avant installation",
            MED: "À VÉRIFIER : risques moyens à documenter"}


def worst_of(findings: list) -> str | None:
    return next((s for s in (CRIT, HIGH, MED) if any(f.severity == s for f in findings)), None)


def audit(target: str | Path, honor_suppressions: bool = False) -> Auditor:
    """Audit a folder, SKILL.md or archive. Raises ValueError on unusable input."""
    p = L.user_path(target)
    if not p.exists():
        raise ValueError(f"cible introuvable : {target}")
    a = Auditor(L.open_skill(p).resolve(), honor_suppressions)
    a.run()
    return a


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Audit de sécurité statique d'un skill (dossier, .zip ou .skill), sans rien exécuter.",
        epilog="Codes : 0 rien de moyen ou plus · 3 moyen · 1 élevé · 4 critique · 2 usage. "
               "N'utilise jamais --honor-suppressions sur un skill tiers.",
    )
    ap.add_argument("target", nargs="?", help="dossier du skill, SKILL.md, .zip ou .skill")
    ap.add_argument("--rules", action="store_true", help="affiche le tableau des codes, sans rien auditer")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--min-severity", choices=LEVELS, default="info", help="masque les constats sous ce niveau (défaut : info)")
    ap.add_argument("--honor-suppressions", action="store_true", help="respecte les commentaires forgeron-audit (ton propre skill uniquement)")
    args = ap.parse_args()
    if args.rules:
        print("| Code | Gravité | Signification |\n|---|---|---|")
        for code, (sev, meaning) in R.RULES.items():
            print(f"| {code} | {L.SEVERITY_LABEL_FR[sev].lower()} | {meaning} |")
        return 0
    if not args.target:
        ap.error("indique le skill à auditer")
    try:
        a = audit(args.target, args.honor_suppressions)
    except L.UnsafeArchive as exc:
        a = Auditor(Path(args.target))
        a.findings = [L.Finding("S090", CRIT, f"archive piégée : {L.plain(exc)}", str(args.target), None,
                                "Une archive qui écrit hors de son dossier, ou qui cache son contenu, ne s'installe pas.")]
    except ValueError as exc:
        L.die(str(exc))
        return 2
    floor = L.SEVERITY_ORDER[args.min_severity]
    shown = [f for f in a.findings if L.SEVERITY_ORDER[f.severity] >= floor]
    counts = {s: sum(f.severity == s for f in a.findings) for s in reversed(LEVELS)}
    unread = a.unread()
    if args.json:
        L.print_json({"target": str(args.target), "date": dt.date.today().isoformat(), "verdict": a.verdict(), "counts": counts, "fingerprint": a.fingerprint,
                      "files_read": a.files_read, "unread": unread, "suppressions_honored": args.honor_suppressions,
                      "findings": [f.to_dict() for f in shown], "suppressed": [f.to_dict() for f in a.suppressions_seen]})
        return SEV_EXIT.get(worst_of(a.findings), 0)
    if shown:
        print(L.format_findings(shown))
        print()
    if a.suppressions_seen:
        state = "respectées" if args.honor_suppressions else "NON respectées (skill tiers : normal)"
        silenced = sorted(a.suppressions_seen, key=lambda f: -L.SEVERITY_ORDER[f.severity])
        print(f"{len(silenced)} mise(s) en silence déclarée(s) par l'auteur, {state} :")
        for f in silenced[:10]:
            print(f"  [{L.SEVERITY_LABEL_FR[f.severity]}] {f.code} {f.location()} — {f.message}. Raison donnée : « {f.suppressed} »")
        if len(silenced) > 10:
            print(f"  … et {len(silenced) - 10} autre(s) : --json les donne toutes")
        print()
    if unread:
        print("Non lu, ou hors de l'empreinte :")
        for u in unread[:10]:
            s = "s" if u["files"] > 1 else ""
            what = [] if u["read"] else [f"non lu{s}"]
            what += [] if u["in_fingerprint"] else ["hors de l'empreinte"]
            print(f"  {u['folder']} : {u['files']} fichier{s} {', '.join(what)}" + (f" ({', '.join(u['types'][:6])})" if u["in_fingerprint"] and u["types"] else ""))
        if len(unread) > 10:
            print(f"  … {len(unread)} dossiers en tout : --json les donne tous")
        print()
    print(f"Bilan : {counts[CRIT]} critique · {counts[HIGH]} élevé · {counts[MED]} moyen · {counts[LOW]} faible · {counts[INFO]} info")
    print(f"Verdict automatique : {a.verdict()}")
    if a.fingerprint:
        print(f"Empreinte : {a.fingerprint}")
    print("Ce script repère des motifs : lis aussi SKILL.md et chaque script avant de conclure, et revérifie l'empreinte à l'installation.")
    return SEV_EXIT.get(worst_of(a.findings), 0)


if __name__ == "__main__":
    L.run(main)
