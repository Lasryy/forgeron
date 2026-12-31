"""The commands of a settings file, as a shell receives them: hooks.json, a workflow, a Dockerfile, a service.

There they stand between quotes, after a key, or cut into a list of words. Used
by security_audit.py. Nothing is run. Not meant to be run directly.
"""
from __future__ import annotations

import bisect
import html
import json
import re
import shlex

_JSON = re.compile(r"\.(?:json[c5]?|jsonl|webmanifest|code-workspace|har)$", re.I)
_MARKUP = re.compile(r"\.(?:xml|plist|\w*proj|props|targets|xaml|wxs|resx|config)$", re.I)
_BARE = re.compile(r"\.(?:conf|cfg|ini|service|timer|socket|desktop|properties|toml|inf|reg)$", re.I)               # name = value, without quotes
_LINES = re.compile(r"\.ya?ml$|(?:^|[/.])(?:docker|container|(?:gnu)?make|just|proc|brew|earth)file(?:\.[\w-]+)?$|\.mk$", re.I)
_MAKEFILE = re.compile(r"(?:^|[/.])(?:gnu)?makefile(?:\.[\w-]+)?$|\.mk$", re.I)
_LANGUAGES = {"json": "a.json", "jsonc": "a.json", "json5": "a.json", "yaml": "a.yml", "yml": "a.yml", "toml": "a.toml", "ini": "a.ini", "conf": "a.conf", "systemd": "a.service", "xml": "a.xml", "plist": "a.xml", "dockerfile": "Dockerfile", "docker": "Dockerfile", "makefile": "Makefile", "make": "Makefile"}

_JSON_TOKEN = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"?|'(?:[^'\\\n]|\\.)*'?|//[^\n]*|/\*(?:[^*]|\*(?!/))*(?:\*/|\Z)|[{}\[\],:]", re.S)
_PROCFILE = re.compile(r"(?:^|[/.])procfile(?:\.[\w-]+)?$", re.I)          # there, every value is a command
_CODES = re.compile(r"\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|U([0-9a-fA-F]{8})|(\r?\n[ \t]*|.))", re.S)
_LETTERS = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "0": "\0", "e": "\x1b"}
_RULE = re.compile(r"\w+\(.*\)", re.S)                     # "Bash(curl *)" says what an agent may do, and runs nothing
_WORDY = re.compile(r"\S\s+\S")
_PLAIN = re.compile(r"[\w@%+=:,./~$-]+")
_LONE_QUOTE = re.compile(r"\\.|'[^']*'|\"(?:[^\"\\]|\\.)*\"|([\"'])", re.S)
_PROGRAMS = {"command", "cmd", "program", "executable", "exec", "run", "script", "shell", "entrypoint", "runtimeexecutable", "bash", "sh"}       # keys whose value is a command
_WORDS = {"args", "arguments", "argv", "commandargs", "runtimeargs"}                                                     # keys whose value is a list of its words

_KEY = r"(?:[\w.$/@+-]{1,80}|\"[^\"\n]{1,80}\"|'[^'\n]{1,80}')"
_LINE = re.compile(rf"(?P<indent>[ \t]*)(?:-[ \t]+){{0,9}}(?:(?P<order>(?:ONBUILD[ \t]+|HEALTHCHECK[ \t]+(?:--[\w=.-]{{1,40}}[ \t]+){{0,5}})?(?:RUN|CMD|ENTRYPOINT|SHELL)[ \t]+(?:--[\w=,./:@-]{{1,200}}[ \t]+){{0,9}})|(?P<key>{_KEY})[ \t]*(?P<sign>[+?:]?=|:(?=\s|$))[ \t]*)?")
_QUOTED = re.compile(r"\"(?:[^\"\\]|\\.){0,20000}\"|'(?:[^']|''){0,20000}'", re.S)
_ENDS = re.compile(r"[ \t]*[,;]?[ \t]*(?:#[^\n]*)?(?=\n|\Z)")
_FOLDED = re.compile(r">[+-]?\d?[+-]?[ \t]*(?:#[^\n]*)?(?=\n|\Z)")
_IN_A_LIST = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"?|'[^'\n]*'?|[^\[\],\s][^\[\],\n]*")
_STRINGS = re.compile(r"<string>[^<]*</string>(?:\s*<string>[^<]*</string>)+")
_STRING = re.compile(r"<string>([^<]*)</string>")
_MARK = re.compile(r"<!--.*?(?:-->|\Z)|<!\[CDATA\[(?P<raw>.*?)(?:\]\]>|\Z)|=[ \t]*\"(?P<a>[^\"<]{3,})\"|=[ \t]*'(?P<b>[^'<]{3,})'|>(?P<text>[^<]{3,})", re.S)


class Kept:
    """Commands made of pieces of a file. `at` gives the place there of a place in `code`, and `parts` where each command begins.
    `apart`: each one stands alone, in a file that is not made of lines of commands."""

    def __init__(self) -> None:
        self._pieces, self._starts, self._places, self._size, self.parts, self.apart = [], [], [], 0, [], False

    @property
    def code(self) -> str:
        return "".join(self._pieces)

    def add(self, text: str, at: int, length: int, end: str = "\n", first: bool = True) -> None:
        if first:
            self.parts.append(self._size)
        self._starts.append(self._size)
        self._places.append((at, max(length, 1) - 1))
        self._pieces.append(text + end)
        self._size += len(text) + len(end)

    def at(self, pos: int) -> int:
        i = max(0, bisect.bisect_right(self._starts, pos) - 1)
        place, last = self._places[i]
        return place + min(pos - self._starts[i], last)


def file_for(language: str) -> str:
    """The name of a file written in the language of a block of code."""
    return _LANGUAGES.get(language, "")


def _decoded(token: str) -> str:
    """The text that stands between two quotes, with its codes."""
    if "\\" not in token:
        return token[1:-1]
    try:
        return json.loads(token, strict=False)
    except ValueError:
        def letter(m: re.Match) -> str:
            code = next((g for g in m.groups()[:3] if g), None)
            return (chr(int(code, 16)) if int(code, 16) < 0x110000 else "?") if code else "" if m.group(4).strip() == "" else _LETTERS.get(m.group(4), m.group(4))
        return _CODES.sub(letter, token[1:-1])


def _word(text: str) -> str:
    """One word of a command, between the quotes that leave its own ones readable."""
    return text if _PLAIN.fullmatch(text) else f'"{text}"' if "'" in text and not re.search(r"[\"$`\\]", text) else shlex.quote(text)


def _join(kept: Kept, words: list, first: bool = True) -> None:
    for i, (text, at, length) in enumerate(words):
        said = _word(text)
        kept.add(said, at - (said != text), length + 2 * (said != text), "\n" if i == len(words) - 1 else " ", first and not i)


def _json(text: str, kept: Kept) -> None:
    """Every text of several words, every list of words, and every program with its arguments."""
    found, open_ = [], []             # for each open bracket: sign, key, words of a list or None, program and arguments of an object
    for m in _JSON_TOKEN.finditer(text):
        sign = m.group()
        if sign in "{[":
            open_.append([sign, None, [], {}])
        elif sign in "}]":
            if not open_:
                continue
            kind, _key, words, known = open_.pop()
            above = open_[-1] if open_ else None
            if kind == "[" and words:
                if above and above[0] == "{" and str(above[1]).lower() in _WORDS:
                    above[3]["words"] = words
                elif len(words) > 1 and not re.search(r"\s", words[0][0]):
                    found.append(words)
            elif kind == "{" and len(known) == 2:
                found.append([known["program"], *known["words"]])
            if above and above[0] == "[":
                above[2] = None               # a list of objects is no list of words
        elif not open_ or sign[0] == "/":
            continue
        elif sign == ",":
            open_[-1][1] = None
        elif sign == ":":
            open_[-1][1] = open_[-1][1] or ""         # a key without quotes
        elif len(sign) < 2 or sign[-1] != sign[0]:
            continue
        elif open_[-1][0] == "{" and open_[-1][1] is None:
            open_[-1][1] = _decoded(sign)
        else:
            said, here = (_decoded(sign), m.start() + 1, len(sign) - 2), open_[-1]
            if here[0] == "[" and here[2] is not None:
                here[2].append(said)
            elif here[0] == "{" and str(here[1]).lower() in _PROGRAMS:
                here[3]["program"] = said
            if _WORDY.search(said[0]) and not _RULE.fullmatch(said[0]) and not (here[0] == "[" and said[0].lstrip().startswith(("$(", "`"))):
                found.append([said])
    for words in sorted(found, key=lambda words: words[0][1]):
        if len(words) == 1:
            kept.add(*words[0])
        else:
            _join(kept, words)


def _markup(text: str, kept: Kept) -> None:
    for listed in _STRINGS.finditer(text):                      # <string>rm</string><string>-rf</string>: a command cut into words
        words = [(html.unescape(m.group(1)), m.start(1), len(m.group(1))) for m in _STRING.finditer(text, *listed.span())]
        if not re.search(r"\s", words[0][0]):
            _join(kept, words)
    for m in _MARK.finditer(text):
        said = m.group(m.lastgroup) if m.lastgroup else ""
        if _WORDY.search(said):
            kept.add(said if m.lastgroup == "raw" else html.unescape(said), m.start(m.lastgroup), len(said))


def _alone(said: str) -> str:
    """A value on a line of its own: a quote that is never closed there does not swallow the next lines."""
    return _LONE_QUOTE.sub(lambda m: " " if m.group(1) else m.group(), said)


def _lines(name: str, text: str, kept: Kept) -> None:
    """The lines of a file: those that need no change, and values without their quotes, folded over several lines, or cut into words."""
    recipes, bare, at, first = _MAKEFILE.search(name), _BARE.search(name), 0, True
    text = text.replace('"""', "   ").replace("'''", "   ") if name.lower().endswith(".toml") else text
    while at < len(text):
        end = text.find("\n", at)
        end = len(text) if end < 0 else end
        line, start, at = text[at:end], at, end + 1
        said, place, length = line, start, len(line)
        m = _LINE.match(line)
        value, key = line[m.end():], (m.group("key") or "").strip("\"'").lower()
        run = bool(m.group("order")) or key in _PROGRAMS or key.startswith("exec") or bool(_PROCFILE.search(name))          # ExecStart, ExecStop…
        given = m.group("sign") and not run and re.match(r"[\"']?(?:\$\(|`)", value)          # V: "$(curl …)" keeps what the command displays, and does not run it
        if recipes:
            said = re.sub(r"^\t[ \t]*[@+-]*", lambda m: " " * len(m.group()), line).replace("$$", "$") if line[:1] == "\t" else line
        elif given:
            said, place, length = re.sub(r"\W", "_", m.group("key").strip("\"'")) + "=" + value, start + m.end("indent"), len(line) - m.end("indent")
        elif m.group("sign") == ":" and _FOLDED.match(value):
            rows, depth = [], len(m.group("indent"))
            while at < len(text):
                end = text.find("\n", at)
                end = len(text) if end < 0 else end
                row = text[at:end]
                if row.strip() and len(row) - len(row.lstrip()) <= depth:
                    break
                rows.append((row.strip(), at + len(row) - len(row.lstrip()), end - at))
                at = end + 1
            for i, (row, there, size) in enumerate(rows):
                kept.add(row, there, size, " " if row and i + 1 < len(rows) and rows[i + 1][0] else "\n", first)
                first = False
            continue
        elif value[:1] in ("'", '"'):
            q = _QUOTED.match(text, start + m.end())
            text_said = "" if not q else _decoded(q.group()) if value[0] == '"' else q.group()[1:-1].replace("''", "'")
            if q and _ENDS.match(text, q.end()) and _WORDY.search(text_said):
                here = q.group().count("\n")
                said, place, length = _alone(re.sub(r"\s*\n\s*", " ", text_said) if here else text_said), q.start() + 1, len(q.group()) - 2
                end = text.find("\n", q.end())
                at = (len(text) if end < 0 else end) + 1
        elif value[:1] == "[" and (m.group("sign") or m.group("order")):
            words = []
            for w in _IN_A_LIST.finditer(value):
                word, quoted = w.group().strip(), w.group()[0] in "\"'"
                words.append((_decoded(word) if word[0] == '"' == word[-1:] and len(word) > 1 else word.strip("\"'"), start + m.end() + w.start() + quoted, len(word) - 2 * quoted))
            if len(words) > (not m.group("order")) and not re.search(r"\s", words[0][0]):          # ENTRYPOINT ["/run.sh"] is a command of one word
                _join(kept, words, first)
                first = False
                continue
        elif m.group("order") or m.group("sign") and (bare or run) and _WORDY.search(value):
            value = value.lstrip("-@+!:") if key.startswith("exec") else value
            said, place, length = value, end - len(value), len(value)
        kept.add(said, place, length, "\n", first)
        first = False


def read(name: str, text: str) -> Kept | None:
    """The commands of a file, or None when nothing says how it keeps them."""
    kept, begins = Kept(), text.lstrip("\ufeff \t\r\n")[:5]
    if (_JSON.search(name) or not (_LINES.search(name) or _BARE.search(name))) and begins[:1] in tuple("{["):
        _json(text, kept)
        kept.apart = True
    elif _MARKUP.search(name) or begins == "<?xml":
        _markup(text, kept)
        kept.apart = True
    elif _LINES.search(name) or _BARE.search(name):
        _lines(name, text, kept)
    else:
        return None
    return kept
