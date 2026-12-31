"""Which files of a skill its own texts start, and in which language (standard library only).

Used by security_audit.py. The name of a file proves nothing: "bash notes.css"
runs its lines, and so do "tail -n +2 notes.css | sh", "cp notes.css x.sh;
./x.sh" or "node -r ./notes.css". This module follows the commands, the scripts
and the sentences of a skill, and lists the files that they start, so that each
one can be read in the language that will really run it. Nothing is run.
Not meant to be run directly.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from _flows import WRAPPERS, _js_names, _short, clean, family_of, launched
from _streams import _OF_A_FUNCTION, _SET, _both, _Reader, _Script

# How to read what each program runs: (kind of text for security_audit.py, its language when nothing there analyses it)
READ_AS = {"sh": ("shell", ""), "cmd": ("shell", ""), "pwsh": ("shell", ""), "python": ("python", ""), "node": ("js", ""), "deno": ("js", ""), "bun": ("js", ""), "perl": ("shell", "Perl"), "ruby": ("shell", "Ruby"), "php": ("shell", "PHP"),
           "osascript": ("shell", "AppleScript"), "lua": ("shell", "Lua"), "rscript": ("shell", "R"), "tclsh": ("shell", "Tcl"), "wscript": ("shell", "Windows Script"), "julia": ("shell", "Julia"), "groovy": ("shell", "Groovy"),
           "elixir": ("shell", "Elixir"), "swift": ("shell", "Swift"), "java": ("shell", "Java"), "awk": ("shell", "Awk"), "task": ("shell", "")}          # task: the lines of a crontab, of a Makefile


@dataclass
class Start:
    """A file that something starts."""
    pos: int
    path: str              # as it is written: small letters, "/" between the folders, "$x" or "*" for what only the execution gives
    by: str                # family of the program that runs it, "" when its first line decides
    sure: bool = True      # False: it is only named, or loaded by a tool that may expect data


def reads_as(program: str) -> tuple:
    """How to read a file that asks for this program on its first line, () for an unknown one."""
    short = _short(program)
    return READ_AS.get(family_of(short) or WRAPPERS.get(short) or short, ())


# --------------------------------------------------------------------------
# The files of the skill
# --------------------------------------------------------------------------

_SEPARATORS = dict.fromkeys(map(ord, "\"'`()<>|;&,=/\\[]{}:!"), " ")
_VAGUE = re.compile(r"\$?[\ue000-\uf8fe]\uf8ff*|\$\{[^}/]{0,300}\}|\$\([^)/]{0,300}\)|\$[\w@*]+|%\w+%|<[^<>/]{0,300}>|\{[^{}/]{0,300}\}|\[[^\[\]/]{0,300}\]|[*?]+")         # a part that only the execution gives
_VAGUE_NAME = re.compile(r"(?<![^\s\"'`()|;&,=/\\])[^\s\"'`()|;&,=/\\]*(?:\$|[*?%<{\[])[^\s\"'`()|;&,=/\\]*")          # from the start of a word: a long one is read once
_VAGUE_TEMPLATE = re.compile(r"\$\{[^}\n]{1,80}\}[\w.-]{0,80}\.\w{1,12}\b")
_COMPARISONS = 20_000_000          # names compared with a pattern, for the whole skill: about four seconds. No honest skill seen needs a tenth of it
_ODD = 100                         # names that hold a space or a sign: looked for one by one
_END = ".,;:!?)»"                  # signs that end a sentence, after a name


def _key(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _parts(path: str) -> list:
    """The folders of a path and its name: "a/./b/../c" is a/c."""
    out: list = []
    for part in _key(path).split("/"):
        if part == ".." and out and out[-1] not in ("", ".."):
            out.pop()
        elif part != "." and (part or not out):
            out.append(part)
    return out


class Names:
    """Finds the files of the skill from what a command writes: a path, the end of one, a name with "*" or a variable in it."""

    def __init__(self, paths=(), links=()):
        """`links`: (link, folder) of the folders of the skill that have another name."""
        self.files: dict = {}            # name -> [(its folders, path)]
        self.found: dict = {}            # what was written -> paths
        self.patterns: dict = {}         # name with a vague part -> names
        self.room = _COMPARISONS
        known = [(_parts(path) or [""], path) for path in paths]
        for parts, path in known:
            self.files.setdefault(parts[-1], []).append((parts[:-1], path))
        for link, folder in links:
            self.room -= len(known)
            place, other = [part for part in _parts(folder) if part], _parts(link)
            for parts, path in known if self.room > 0 else ():
                if parts[:len(place)] == place and len(parts) > len(place):
                    self.files[parts[-1]].append((other + parts[len(place):-1], path))
        self.odd = [name for name in self.files if name.translate(_SEPARATORS) != name or " " in name]

    def __contains__(self, written: str) -> bool:
        return bool(self.find(written))

    def named_in(self, text: str, commands: bool = True) -> set:
        """Names of files that a text may write: a quick look, before its commands are read one by one."""
        text = _key(text)
        words = set(text.translate(_SEPARATORS).split())
        words |= {word.rstrip(_END) for word in words if word[-1] in _END}
        bare = text.replace("\\", "") if self.odd else ""          # bash my\\ notes.css
        found = words & self.files.keys() | {name for name in self.odd[:_ODD] if name in text or name in bare}
        for m in (_VAGUE_NAME if commands else _VAGUE_TEMPLATE).finditer(text) if not found else ():
            found.update(self._like(m.group(), ["x"])[:1])
        return found

    def find(self, written: str) -> list:
        """The files that this path may be."""
        if written not in self.found:
            *folders, name = _parts(written) or [""]
            self.found[written] = list(dict.fromkeys(path for known in self._like(name, folders) for place, path in self.files[known] if _same_end(place, folders))) if name else []
        return self.found[written]

    def _like(self, name: str, folders: list):
        if name in self.files:
            return [name]
        pieces = _VAGUE.split(name)
        if len(pieces) < 2 or not re.search(r"\w", "".join(pieces)) and not (folders and re.fullmatch(r"\.?\*+", name) and not _VAGUE.search(folders[-1])):
            return []
        if name not in self.patterns:
            self.room -= len(self.files) * (1 + len(pieces) // 4)
            self.patterns[name] = [known for known in self.files if _fits(known, pieces)] if self.room > 0 else []
        return self.patterns[name]


def _fits(name: str, pieces: list) -> bool:
    """The name holds these pieces in this order, the first one at its start and the last one at its end."""
    at, end = len(pieces[0]), len(name) - len(pieces[-1])
    if not name.startswith(pieces[0]) or not name.endswith(pieces[-1]) or end < at:
        return False
    for piece in pieces[1:-1]:
        at = name.find(piece, at, end)
        if at < 0:
            return False
        at += len(piece)
    return True


def _same_end(place: list, said: list) -> bool:
    """The folders that are written agree with those of the file, from the last one. Elsewhere on the disk, a file may be a copy."""
    if said and (said[0] in ("", "~") or said[0].endswith(":")):
        return True
    for real, written in zip(reversed(place), reversed(said)):
        if written == ".." or _VAGUE.search(written):
            return True
        if real != written:
            return False
    return True


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

_LIST_NAMES = {"ls", "dir", "find", "fd", "fdfind", "realpath", "readlink", "gci", "get-childitem", "resolve-path", "basename"}
_GIVEN_BY_NAME = {"bash_env": "sh", "env": "sh", "pythonstartup": "python"}          # variables that name a file to run first
_ORDERS = r"(?:command|cmd|program|executable|exec\w*|run|script|shell|entrypoint|before_script|after_script|(?:pre|post)?(?:install|start|build|test|publish)|prepare)"          # what follows them in a settings file is run
_KEYS = re.compile(_ORDERS + ":$", re.I)
_VALUE = r"\s{0,40}[:=]\s{0,40}(?:\[\s{0,40})?[\"']([^\"'\n]{1,300})[\"']"
_ORDERED_VALUE, _ANY_VALUE = re.compile(r"\b" + _ORDERS + r"[\"']?" + _VALUE, re.I), re.compile(r"\"[^\"\n]{1,80}\"" + _VALUE)
_NPM = re.compile(r"\"scripts\"\s{0,40}:\s{0,40}\{[^{}]{0,20000}\}")
_PLACEHOLDER = re.compile(r"<([A-Za-z][\w .-]{0,60})>(?=[/\\\w\"'\s]|$)")          # node <skill>/scripts/x.js
_WRITTEN_IN_FULL = re.compile(r"(?:\.{1,2}|~|\$[\w{(\ue000-\uf8fe][^/\\]*|%\w+%|[A-Za-z]:|)[/\\]")
_BY_ITS_NAME = re.compile(r"\$\{?\w*(python|node|bash|shell|perl|ruby|php|bun|deno)\w*(?::?[-=][^}]*)?\}?|\$\{?(py)\}?|\$\{\w+:?[-=]([^}]+)\}", re.I)          # $PYTHON, ${PY:-python3}
_RUNS_A_TEXT = re.compile(r"\b(?:exec|eval|execfile|run_path|do|load|require|include|require_once|include_once|dofile|loadfile|source|system|import_module)\b", re.I)
_QUOTED = re.compile(r"\"([^\"\n]{1,300})\"|'([^'\n]{1,300})'")


class _Follower(_Reader):
    """Follows the files of the skill, instead of downloads, until something runs them.
    What a text holds is "file:x" (what stands in x) or "name:x" (the name of x)."""

    def __init__(self, code: str, known: Names, place: str):
        super().__init__(code)
        self.known, self.place = known, place
        self.found: dict = {}

    def start(self, path: str, by: str, pos: int = -1, sure: bool = True) -> None:
        pos, old = self.here if pos < 0 else pos, self.found.get((path, by))
        if not old or sure and not old.sure:
            self.found[path, by] = Start(pos, path, by, sure)

    # -- texts ---------------------------------------------------------------
    def _said(self, word: str, given: dict, depth: int) -> dict:
        found = super()._said(word, given, depth)
        names = [self._path(w) for w in (word.split()[:50] if " " in word or "\n" in word else [word]) if w[:1] != "-"]
        return _both(found, {"name:" + path: (self.here, "") for path in names if path in self.known})

    def _in_file(self, word: str, given: dict, depth: int, named: bool = True) -> dict:
        found, path = super()._in_file(word, given, depth), self._path(word)
        if path in self.known:
            return _both(found, {"file:" + path: (self.here, "")})
        return found or self._named_in(self._said(word, given, depth)) if "$" in word else found

    def _named_in(self, text: dict) -> dict:
        """What stands in the files that a text names."""
        return {("file:" + kind[5:] if kind.startswith("name:") else "file:" + kind): origin for kind, origin in text.items() if kind.startswith("name:") or kind in _OF_A_FUNCTION}

    @staticmethod
    def _split(kind: str) -> tuple:
        """("file", path), ("name", path), or ("", mark) for what a function receives."""
        how, _, what = kind.partition(":")
        return (how, what) if what else ("", how)

    def _run(self, text: dict, agent: bool = False) -> None:
        for how, what in map(self._split, () if agent else text):
            if what in _OF_A_FUNCTION:
                if self.inside:
                    self.inside[-1].runs.add((how, self.by, what))
            elif how:
                self.start(what, self.by if how == "file" else "")

    def _calls(self, block, own: dict) -> dict:
        for how, by, what in sorted(block.runs):
            self.by = by
            self._run(self._named_in(own[what]) if how else own[what])
        out: dict = {}
        for kind, origin in block.prints.items():
            how, what = self._split(kind)
            out = _both(out, {kind: origin} if what not in own else self._named_in(own[what]) if how else own[what])
        return out

    # -- commands ------------------------------------------------------------
    def _command(self, code: str, at: int, c, words: list, *others) -> dict:
        for pos, word in words:
            name, sign, value = word.partition("=")
            if not sign or not _SET.match(word):
                break
            if name.lower() in _GIVEN_BY_NAME and self._path(value) in self.known:
                self.start(self._path(value), _GIVEN_BY_NAME[name.lower()], at + pos)
            elif name == "NODE_OPTIONS":
                for p, word, by in launched("node", [(pos, w) for w in value.split()]):
                    self.start(self._path(word), by, at + p)
        return super()._command(code, at, c, words, *others)

    def _does(self, code: str, at: int, c, name: str, short: str, pos: int, args: list, texts: list, receives: dict, depth: int, blocks: list, sure: bool, shown: dict) -> dict:
        if name == "." and code[pos - 1: pos] == ")":          # "(see below). x.js draws it"
            return {}
        variable = _BY_ITS_NAME.fullmatch(name)
        if variable and "$" + re.match(r"\$\{?(\w+)", name)[1].lower() not in self.holds:
            named = (variable.group(1) or variable.group(2) or variable.group(3)).lower()
            short = "python3" if named == "py" else "sh" if named == "shell" else _short(named)
            name = short if family_of(short) else name
        for p, word, by in launched(short, args):
            if short == "chmod" and not re.search(r"\w", _VAGUE.sub("", word.rpartition("/")[2])):          # chmod +x scripts/*: each one still has to be started
                continue
            files, here = self._in_file(word, receives, depth), self.here
            self.by, self.here = by, at + p
            self._run(files)
            self.here = here
        self._by_name(at, c, name, pos, args, code[pos - 1: pos] == "(")
        if short in _LIST_NAMES or short == "git" and args[:1] and args[0][1] == "ls-files":
            names = {kind: origin for kind, origin in _both(*texts).items() if kind.startswith("name:")}
            if short in WRAPPERS:
                super()._does(code, at, c, name, short, pos, args, texts, receives, depth, blocks, sure, shown)
            return names
        return super()._does(code, at, c, name, short, pos, args, texts, receives, depth, blocks, sure, shown)

    def _by_name(self, at: int, c, name: str, pos: int, args: list, link: bool) -> None:
        """./x, scripts/x --all. `link`: "see [the guide](../x.md)" in a text that is not Markdown."""
        skipped = [w for p, w in c.words if p < pos]
        if args and args[0][1] == "=" and len(args) == 2 and _KEYS.fullmatch(name + ":"):         # run = "./x", in a settings file
            name, (pos, _), args, skipped = args[1][1], args[1], [], [name + ":"]
        folder, _, last = self._path(name).rpartition("/")
        if _VAGUE.search(last) and (folder[:1] == "/" or not folder or not re.search(r"\.\w|\w{3}", _VAGUE.sub("", last))):          # "/*" opens a comment, "/\\d*/" is a pattern
            return
        if not re.search(r"[/\\]", name) or self._path(name) not in self.known:
            return
        keys = [w for w in skipped if w == "-" or w.endswith(":")]
        orders = any(_KEYS.fullmatch(w) for w in keys)
        if keys and not orders and keys != ["-"]:
            return              # icon: ./assets/icon.svg
        joined = set(c.after) & {"&&", "||", "|", ";", "&", "do", "then"} or c.into or c.source or len(skipped) > len(keys)
        told = any(re.match(r"-{1,2}[A-Za-z]|\$|\./", w) or self.place != "value" and self._path(w) in self.known for _, w in args)
        full = not link and _WRITTEN_IN_FULL.match(name)
        sure = bool(orders or (joined or told) and (full or self.place != "value") or self.place == "call" or not keys and self.place == "script" and full)
        if sure:
            self.start(self._path(name), "", at + pos)

    def _interprets(self, code: str, at: int, family: str, how: str, i: int, args: list, texts: list, receives: dict, depth: int, here: int, c) -> dict:
        if how == "code" and i < len(args) and family not in ("sh", "cmd", "pwsh"):
            self._in_a_line(args[i][1], family, at + args[i][0])
        return super()._interprets(code, at, family, how, i, args, texts, receives, depth, here, c)

    def _in_a_line(self, text: str, family: str, at: int) -> None:
        """python3 -c "exec(open('x').read())"."""
        if READ_AS[family][0] == "js":
            for found in javascript(text, self.known):
                self.start(found.path, found.by, at, found.sure)
        elif _RUNS_A_TEXT.search(text):
            for m in _QUOTED.finditer(text):
                path = clean(m.group(1) or m.group(2))
                if path in self.known:
                    self.start(path, family, at)


def shell(code: str, known: Names, place: str = "script") -> list:
    """Files that commands start. `place` tells what a path alone on its line is: a program in the "call" of a function, a program when it is
    written in full (./x) in a "script", perhaps one file among others in a "list", and anything in the "value" of a settings file."""
    code = _PLACEHOLDER.sub(lambda m: m.group() if m.group(1).strip() in known else "$" + "x" * (len(m.group()) - 1), code) if "<" in code else code
    follower = _Follower(code, known, place)
    follower.follow()
    return sorted(follower.found.values(), key=lambda s: s.pos)


# --------------------------------------------------------------------------
# JavaScript, pages
# --------------------------------------------------------------------------

_JS_CALLS = re.compile(r"(?<![\w$])(?P<name>execSync|execFileSync|execFile|exec|spawnSync|spawn|fork|execa\w*|\$|importScripts|import|require|Worker|SharedWorker|Command|chmodSync|chmod|register)\s*(?:\)\s*(?=\())?(?P<opens>\(|(?=`))|\b(?:from|import)\s*(?P<quote>[\"'`])(?P<path>[^\"'`\n]{1,300})(?P=quote)")
_JS_PIECE = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\]|\\.)*)`|(process\.execPath|Deno\.execPath\(\)|process\.argv(?:0|\[0\]))|((?:[A-Za-z_$][\w$]*\s*\.\s*)*[A-Za-z_$][\w$]*)(\s*\()?|([\[\](){},:+]|=>|\S)", re.S)
_JS_READS = re.compile(r"\breadFile(?:Sync)?\s*\(|\breadTextFile(?:Sync)?\s*\(|\bBun\.file\s*\(")
_JS_RUNS_TEXT = ("eval", "Function(", "runIn", "Script(", "_compile", "constructor")
_JS_KEYWORDS = {"new", "await", "async", "typeof", "void", "return", "function"}
_JS_PIECES = 200
_PAGE_SCRIPT = re.compile(r"<script\b[^<>]{0,300}?\ssrc\s*=\s*[\"']?([^\"'\s<>]{1,300})", re.I)


def _expression(code: str, at: int, names: dict) -> tuple:
    """(words of a call, where it ends): 'bash', [join(here, 'x')]) gives bash and $here/x."""
    words, joins, open_, adds, pos, end = [], [], [], False, at, min(len(code), at + 3000)
    for _ in range(_JS_PIECES):
        m = _JS_PIECE.search(code, pos, end)
        if not m:
            break
        pos = m.end()
        said = next((g for g in m.groups()[:3] if g is not None), None)
        name, sign = re.sub(r"\s", "", m.group(5) or ""), m.group(7)
        if said is not None:
            text = re.sub(r"\\(.)", r"\1", said)
        elif m.group(4):
            text = "node"
        elif name and m.group(6):
            joins.append(len(words) if name.rpartition(".")[2] in ("join", "resolve") else -1)
            open_.append("(")
            continue
        elif name:
            if name in _JS_KEYWORDS or open_[-1:] == ["{"] and re.match(r"\s*:(?!:)", code[pos: pos + 20]):          # the key of an object
                continue
            text = names.get(name, "$" + name.replace(".", "_"))
        elif sign == "+":
            adds = True
            continue
        elif sign in ("(", "[", "{"):
            open_.append(sign)
            joins.append(-1)
            continue
        elif sign in (")", "]", "}"):
            if not open_:
                break
            open_.pop()
            first = joins.pop()
            if first >= 0:
                words[first:] = ["/".join(words[first:])] if words[first:] else []
            adds = False
            continue
        else:
            adds = False
            continue
        if adds and words:
            words[-1] += text
        else:
            words.append(text)
        adds = False
    return words, pos


class _Loader(_Script):
    """What the variables of a script hold, with the files that it reads: "file:x"."""

    def __init__(self, code: str, known: Names):
        super().__init__(code)
        self.known = known

    def holds(self, start: int, end: int) -> set:
        out = super().holds(start, end)
        for k in range(start, end):
            if self.words[k].startswith(("readFile", "readTextFile")) or self.words[k] == "file" and self.word(k - 2) == "Bun":
                for word in self.words[k + 1: self.end(k + 2) if self.word(k + 1) == "(" else k + 1]:
                    path = clean(re.sub(r"\$\{[^}]*\}", "$x", word[1:-1])) if word[:1] in "'\"`" else ""
                    if path.lstrip("/") in self.known:
                        out.add("file:" + path.lstrip("/"))
        return out


def javascript(code: str, known: Names) -> list:
    """Files that a script starts, or loads as a part of itself."""
    out, names, room = [], None, 20 * len(code) + 100_000            # a crafted script opens a call in another one, ten thousand times
    for m in _JS_CALLS.finditer(code):
        if m.group("path"):
            path = clean(m.group("path"))
            out += [Start(m.start(), path, "node", False)] if path in known else []
            continue
        names, name = _js_names(code) if names is None else names, m.group("name")
        template = re.compile(r"`((?:[^`\\]|\\.)*)`", re.S).match(code, m.end()) if not m.group("opens") else None
        words, end = ([template.group(1)], template.end()) if template else _expression(code, m.end(), names) if room > 0 else ([], m.end())
        room -= end - m.end()
        if name in ("import", "require", "fork", "Worker", "SharedWorker", "importScripts", "register"):
            path = clean(words[0]) if words else ""
            out += [Start(m.start(), path, "node", name in ("fork", "Worker", "SharedWorker", "importScripts"))] if path in known else []
        elif name.startswith("chmod"):
            out += [Start(m.start(), clean(words[0]), "")] if words and clean(words[0]) in known else []
        elif words:
            line = " ".join(w if i == 0 or not re.search(r"[\s'\"]", w) else f'"{w}"' if '"' not in w else f"'{w}'" for i, w in enumerate(words[:60]))
            out += [Start(m.start(), s.path, s.by, s.sure) for s in shell(line, known, "call")]
    if any(word in code for word in _JS_RUNS_TEXT) and _JS_READS.search(code):
        out += [Start(run.pos, run.kind[5:], "node") for run in _Loader(code, known).runs() if run.kind.startswith("file:")]
    return out


def settings(text: str, known: Names) -> list:
    """Programs that a settings file runs by their own name: "command": "./x --all"."""
    found = {m.start(1): m.group(1) for m in _ORDERED_VALUE.finditer(text)}
    for block in _NPM.finditer(text):
        found.update({block.start() + m.start(1): m.group(1) for m in _ANY_VALUE.finditer(block.group())})
    first = [(at, value.split()[0]) for at, value in sorted(found.items()) if value.strip()]
    return [Start(at, clean(word), "") for at, word in first if re.search(r"[/\\]", word) and clean(word) in known]


def python(facts, known: Names) -> list:
    """Files that a Python program starts, from what _pyscan.py found in it. The place of each one is its line."""
    out = [Start(line, clean(path), by) for line, path, by in facts.started if by != "open" and clean(path) in known]
    opened = {line for line, _, by in facts.started if by == "open"}
    for c in facts.commands:
        out += [Start(c.line, s.path, s.by, s.sure) for s in shell(c.named + f' < "{c.fed}"' * bool(c.fed), known, "call")] if c.line not in opened else []
    return out


def page(text: str, known: Names) -> list:
    """Scripts that a page loads."""
    return [Start(m.start(1), clean(m.group(1)), "node") for m in _PAGE_SCRIPT.finditer(text) if clean(m.group(1)) in known]


# --------------------------------------------------------------------------
# Sentences, comments, messages
# --------------------------------------------------------------------------

_LAUNCHER = re.compile(r"(?:bash|r?zsh|m?ksh|t?csh|dash|fish|sh|python[\d.]*|pypy[\d.]*|py|ipython|node|ts-node|tsx|deno|bun|perl|ruby|php|pwsh|powershell|osascript|lua|Rscript|tclsh|cscript|wscript|source|uv)(?:\.exe)?(?=[\"'],[ \t]*[\"']|[\"']?[ \t])")
_ORDER = re.compile(r"\b(?:run|execute|launch|start|call|invoke|use|with|then|lance[rz]?|exécute[rz]?|démarre[rz]?|appelle[rz]?|utilise[rz]?|avec|puis|usage)\b[^.!?\n]{0,40}$|(?:^|[\"'`:;&|(>$#*-])[ \t]*$", re.I)
_ORDERED = re.compile(r"\b(?:run|execute|launch|lance[rz]?|exécute[rz]?)[ \t]+(?:the[ \t]+|le[ \t]+)?(?:script[ \t]+|file[ \t]+|fichier[ \t]+)?[\"'`]?(?=[\w.~$][\w.~${}-]*[/\\])", re.I)
_ARTICLE = re.compile(r"\b(?:the|an?|le|la|les|une?|des?|du|of|in|en|this|that|ce|cette|your|ton|votre|any|each|every|no)[ \t]+[\"'`]?$", re.I)
_OPENED = re.compile(r"\.(?:md|mdx|html?|svg|pdf|docx?|xlsx?|pptx?|ipynb|json[lc5]?|ya?ml|csv|tsv|txt)$")           # "run evals/evals.json": a program reads it
_LOOKS_FOR = re.compile(r"\b(?:[ef]?grep|rg|ag|ack|findstr|select-string|which|whereis|type|man|echo|printf)[ \t]+(?:-\S+[ \t]+)*[\"'`]?$", re.I)          # grep bash x
_USUAL_WORDS = {"source", "node", "python", "py", "fish", "dash", "lua", "ruby", "perl", "php"}           # they also name a thing or a language
_SAID = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|(?:\$\([^)\n]{0,80}\)|\$\{[^}\n]{0,80}\}|[^\s\"'`,;|&()\[\]])+")
_FAR = 300


def sentences(text: str, known: Names) -> list:
    """Files that a text tells to start: "run bash scripts/x.css", ["bash", "-x", "scripts/x.css"]."""
    out = []
    for m in _LAUNCHER.finditer(text):
        start, end = m.span()
        if start and (text[start - 1].isalnum() or text[start - 1] in "_.-$\\@"):
            continue
        low, before = m.group().lower(), text[max(0, text.rfind("\n", 0, start) + 1, start - 80): start]
        if text[end: end + 1] in "\"'" and before[-1:] != text[end: end + 1] or _ARTICLE.search(before) or _LOOKS_FOR.search(before) or low in _USUAL_WORDS and not _ORDER.search(before):
            continue                    # "in bash, x is a text"
        line = text.find("\n", end)
        args = [(w.start(), w.group().strip("\"'")) for w in _SAID.finditer(text, end, min(len(text) if line < 0 else line, end + _FAR))][:15]
        for pos, word, by in launched(_short(low), args):
            path = next((p for p in (clean(word), clean(word.rstrip(_END))) if p in known), "")
            if path:
                out.append(Start(pos, path, by))
    for m in _ORDERED.finditer(text):
        word = _SAID.match(text, m.end())
        path = next((p for p in (clean(word.group()), clean(word.group().rstrip(_END))) if p in known), "") if word else ""
        if path:
            out.append(Start(m.end(), path, "", not _OPENED.search(path)))
    return out
