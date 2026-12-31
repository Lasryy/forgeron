"""What becomes of a text that was downloaded or decoded: does something run it? (standard library only)

Used by security_audit.py. A download piped to a shell is seen at a glance. The
same text may first go through other commands, a variable, a file, a loop or a
function. This module reads the commands in order, remembers what each variable
and each file holds, and tells when such a text reaches a program that runs it,
or an agent that will follow it. A script that runs a part of its own file is
followed in the same way. Nothing is run. Files that are started by their name
are in _flows.py.
Not meant to be run directly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from _flows import _FIRST, _NESTED, _TOKEN, COMMAND_LINES, INPUT, URL, WRAPPERS, Command, _decodes, _downloads, _short, _variables, clean, commands, fill, program, program_of, take_out, wrapped


@dataclass
class Run:
    """A text from another machine, or a hidden one, that something runs."""
    pos: int
    kind: str               # net | decoded | own (a part of the file of the script)
    url: str = ""
    agent: bool = False     # given to an agent, which will follow it


# --------------------------------------------------------------------------
# What each command does with a text
# --------------------------------------------------------------------------

_AGENTS = {"claude", "codex", "gemini", "cursor-agent", "copilot", "opencode", "aider", "llm"}
_SAYS = {"echo", "printf", "print", "write-output", "write-host"}
_SHOWS = {"cat", "bat", "less", "more", "tac", "nl", "head", "tail", "sort", "uniq", "grep", "egrep", "fgrep", "rg", "sed", "awk", "gawk", "cut", "paste", "jq", "yq", "tr", "rev", "fold", "column", "strings", "envsubst",
          "iconv", "get-content", "gc", "type", "gzip", "bzip2", "xz", "zstd"}
_PRINT_NOTHING = {"wc", "sha1sum", "sha256sum", "sha512sum", "shasum", "md5sum", "md5", "cksum", "b2sum", "diff", "cmp", "test", "[", "[["}         # nothing of what they read
_UNPACKS = {"zcat", "gzcat", "bzcat", "xzcat", "zstdcat", "gunzip", "bunzip2", "unxz", "unzstd"}
_LISTS = {":::": "names", "::::": "files", "-a": "file", "--arg-file": "file"}              # what follows in xargs and parallel
_GIVE_NAMES = {"xargs", "find", "fd", "fdfind", "parallel", "entr"}             # they start a program with the names of files
_ASSIGNS = {"export", "local", "readonly", "declare", "typeset", "set", "const"}
_KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!"}
_SET = re.compile(r"\w+(?:\[[^\]]*\])?\+?=")
_ITSELF = re.compile(r"\$\{?(?:0|bash_source(?:\[0\])?)\}?|\$pscommandpath|\$myinvocation\.mycommand\.(?:path|definition)", re.I)
_OF_A_FUNCTION = ("input", "1", "2", "3", "@")         # what a function receives, known only when it is called
_OPENS, _CLOSES = {"for", "while", "until", "if", "case", "select"}, {"done", "fi", "esac"}
_SPARED = re.compile(r"\\(?=[ '\"()&;,!#\[\]])")            # "my\\ file" is one name; the other ones may be the folders of Windows
_NAME = re.compile(r"\$(?:([\ue000-\uf8fe])|\{?([\w@*]+))")                                   # a mark, or a variable
_ONLY_A_TEXT = re.compile(r"(?:\$(?:[\ue000-\uf8fe]\uf8ff*|\{\w+[^}]*\}|[\w@*]+))+")
_IS_RUN = re.compile(r"(?:^|[;\n]|\b(?:exec|eval|system|Function|compile|runInThisContext)\s*\([\s\"'`]*)\s*$")       # what stands before a text that another language runs
_FETCHES = re.compile(r"https?://|\burlopen\b|\brequests\.get\b|\bfetch\(|\bLWP\b|\bopen-uri\b", re.I)
_LETTERS = re.compile(r"[a-z]-[a-z]|[a-z]{8}", re.I)
_GIVEN_TO_RUN = re.compile(r"(?:\b(?:iex|Invoke-[E]xpression)\b|\[scriptblock\]::Create\()[\s(\"'&{]{0,20}\$\{?(\w+)", re.I)


def _both(*texts) -> dict:
    out: dict = {}
    for text in texts:
        for kind, origin in text.items():
            out.setdefault(kind, origin)
    return out


def _from_afar(short: str, args: list) -> tuple | None:
    """(file or "", address or "") when a command brings something from another machine."""
    words = [w for _, w in args]
    found, low = _downloads(short, args), " ".join(words).lower()
    if found:
        hidden = next((w for w in words if any(c >= "\ue000" for c in w)), "")          # curl "$(…)"
        return (found[0], found[1] or hidden) if found[1] or hidden else None
    host = next((w for w in words if re.search(r"[\w-]\.[\w-]|\$", w)), "")
    if short in ("dig", "nslookup", "host", "drill", "kdig") and re.search(r"\btxt\b", low) or short in ("nc", "ncat", "netcat", "socat", "telnet") or short in ("lynx", "links", "elinks", "w3m") and re.search(r"-(?:source|dump)", low) \
            or short in ("http", "https", "xh", "xhs"):
        return ("", host) if host else None
    if short == "gh" and words[:1] in (["api"], ["gist"]) or short in ("aws", "gsutil", "gcloud", "az") and re.search(r"\bcat\b|\s(?:-|/dev/stdout)(?:\s|$)", low):
        return "", low
    return None


def _reveals(short: str, args: list, piped: dict) -> bool:
    """The command turns something unreadable into a text. What comes from the network and is only compressed is not hidden."""
    words = [w for _, w in args]
    if _decodes(short, args) or short in ("base32", "basenc", "uudecode") and (short == "uudecode" or {"-d", "-D", "--decode"} & set(words)) or short == "openssl" and "base64" in words[:1] and "-d" in words:
        return True
    if short == "tr" and len(words) > 1 and not words[0].startswith("-"):
        return bool(_LETTERS.search(words[0]) and _LETTERS.search(words[1])) and not re.fullmatch(r"a-z\W*A-Z|A-Z\W*a-z|\[:\w+:\]\[:\w+:\]", words[0] + words[1])
    unpacks = short in _UNPACKS or short in ("gzip", "bzip2", "xz", "zstd") and re.search(r"(?:^| )-\w*d", " ".join(words)) or short == "unzip" and "-p" in words or short == "tar" and re.search(r"(?:^| )-?[a-z]*x[a-z]*O|--to-stdout", " ".join(words))
    return short == "rev" or bool(unpacks) and "net" not in piped


@dataclass
class _Block:
    """Commands between brackets, or between "do" and "done"."""
    sign: str
    given: dict                                       # what they receive
    prints: dict = field(default_factory=dict)
    reads: list = field(default_factory=list)         # variables that "read" fills
    function: str = ""
    runs: set = field(default_factory=set)            # function: which of its texts it runs, "input", "1"…
    gives: set = field(default_factory=set)           # function: which ones _leaks.py saw it send, (text, as the name of a file?)


class _Reader:
    """Reads commands in order. A text is known by where it comes from: {kind: (position, address)}."""

    def __init__(self, code: str):
        self.code = code
        self.marks: list = []            # (position, content, what opened it)
        self.printed: dict = {}          # mark -> what it prints
        self.holds: dict = {}            # "$variable" or file -> text
        self.functions: dict = {}        # name -> _Block
        self.values: set = set()         # variables of PowerShell: their name alone shows what they hold
        self.inside: list = []           # functions being read
        self.runs: dict = {}
        self.again = False
        self.here = 0                    # place of the command being read
        self.by = "sh"                   # family of the program that runs a text
        self.names: dict = {}
        self.paths: dict = {}            # word -> the file it names
        self.room = 4 * len(code) + 100_000        # letters that may be read again inside other commands: a crafted script nests them for ever

    def follow(self) -> list:
        text = re.sub("[\ue000-\uf8ff]", "?", self.code)
        text = re.sub(r"\$\{IFS\}|\$IFS(?:\$9)?", lambda m: " " * len(m.group()), text)
        for m in re.finditer(r"(?<!\d)(\d{1,4})<>[ \t]*[\"']?/dev/(?:tcp|udp)/", text):
            self.holds["&" + m.group(1)] = {"net": (m.start(), "")}
        text, rest = self._take(text, 0), []
        cmds = commands(text, rest)
        self.paths.clear()
        self.names = {name: value for name, value in _variables(cmds).items() if len(value) <= 500 and not any(c >= "\ue000" for c in value)}
        self._follow(text, 0, {}, 0, cmds, rest)
        if self.again:
            self.printed.clear()
            self._follow(text, 0, {}, 0, cmds, rest)
        for m in _GIVEN_TO_RUN.finditer(text):
            self._run(self.holds.get("$" + m.group(1).lower(), {}))
        return sorted(self.runs.values(), key=lambda r: r.pos)

    # -- texts ---------------------------------------------------------------
    def _take(self, code: str, at: int) -> str:
        code, found = take_out(code, len(self.marks))
        self.marks += [(at + pos, inner, opening) for pos, inner, opening in found]
        return code

    def _mark(self, n: int, given: dict, depth: int) -> dict:
        """What a mark prints. It is read once, like the shell does."""
        if n not in self.printed and n < len(self.marks):
            self.printed[n] = {}
            pos, inner, opening = self.marks[n]
            if opening.startswith("<<"):
                self.printed[n] = {} if opening == "<<'" else self._said(self._take(inner, pos), given, depth + 1)
            else:
                self.printed[n] = self._read(inner, pos, given, depth + 1)
        return self.printed.get(n, {})

    def _said(self, word: str, given: dict, depth: int) -> dict:
        """What the text of a word holds, through its variables and what its $(…) print."""
        found: dict = {}
        for m in _NAME.finditer(word) if "$" in word else ():
            found = _both(found, self._mark(ord(m.group(1)) - _FIRST, given, depth) if m.group(1) else self.holds.get("$" + m.group(2).lower(), {}))
        return found

    def _path(self, word: str) -> str:
        if word not in self.paths:
            self.paths[word] = clean(_SPARED.sub("", word), self.names)
        return self.paths[word]

    def _in_file(self, word: str, given: dict, depth: int, named: bool = True) -> dict:
        """What a file holds. <(…) is a file too; the others are left out without `named`, because _flows.py follows those that are run by their name."""
        n = ord(word[1]) - _FIRST if word[:1] == "$" and word[1:2] >= "\ue000" else -1
        if 0 <= n < len(self.marks):
            return self._mark(n, given, depth) if self.marks[n][2] == "<(" else {}
        path = self._path(word) if named else ""
        return {"own": (self.here, "")} if path[:1] == "$" and _ITSELF.fullmatch(path) else self.holds.get(path, {}) if named else {}

    def _keep(self, name: str, text: dict, adds: bool) -> None:
        self.holds[name] = _both(text, self.holds.get(name, {})) if adds else text

    def _run(self, text: dict, agent: bool = False) -> None:
        for kind, (pos, url) in text.items():
            if kind in _OF_A_FUNCTION:
                if self.inside:
                    self.inside[-1].runs.add(kind)
            elif kind == "net" or not agent:
                self.runs.setdefault((pos, kind, agent), Run(pos, kind, url, agent))

    # -- commands ------------------------------------------------------------
    def _read(self, code: str, at: int, given: dict, depth: int) -> dict:
        """The same as _follow, for commands written inside another one."""
        self.room -= len(code)
        if depth > 2 * _NESTED or self.room < 0:
            return {}
        rest: list = []
        cmds = commands(code, rest)
        return self._follow(code, at, given, depth, cmds, rest)

    def _follow(self, code: str, at: int, given: dict, depth: int, cmds: list, rest: list) -> dict:
        """Follows commands that receive `given`. Returns what they print."""
        blocks, before, feed = [_Block("", given)], {}, None        # `before`: what the last command printed, `feed`: what the next one receives
        waiting, last = "", ""              # variable of PowerShell whose value follows, name of the last command
        for c in [*cmds, None]:
            seen: list = []
            for sign in c.after if c else [*rest, "\n"]:
                if sign in ("|", "|&"):
                    feed, before = before, {}
                elif sign in ("(", "{", "$(", "`"):
                    self._flush(blocks, before)
                    before = {}
                    blocks.append(_Block(sign, blocks[-1].given if feed is None else feed))
                    feed = None
                    if sign == "{" and (seen[-2:] == ["(", ")"] or last.startswith("function ")):
                        self._define(blocks[-1], last.split(" ")[-1])
                elif sign in (")", "}"):
                    self._flush(blocks, before)
                    before = {}
                    if len(blocks) > 1 and blocks[-1].sign == {")": "(", "}": "{"}[sign]:
                        before = self._close(blocks)
                elif sign != "\n" or feed is None:
                    if waiting and sign in ("\n", ";"):
                        self._keep(waiting, _both(self.holds.get(waiting, {}), before), False)
                        waiting = ""
                    self._flush(blocks, before)
                    before, feed = {}, None
                if sign != "\n":
                    seen.append(sign)
            if not c:
                break
            words, self.here = c.words, at + c.pos
            first = words[0][1] if words else ""
            if first in _CLOSES and len(blocks) > 1 and blocks[-1].sign == "do":
                block = blocks[-1]
                fed = self._source(c, {}, depth) if c.source else {}
                if fed and block.reads:         # "done < file": the commands of the loop were read before their input
                    self.again = True
                    for name in block.reads:
                        self._keep(name, fed, True)
                before = self._close(blocks)
                if c.into:
                    before = self._write(c, before, True)
                last = ""
                continue
            receives = blocks[-1].given if feed is None else feed
            feed = None
            if first in _OPENS:
                blocks.append(_Block("do", receives))
            if len(words) > 1 and first.startswith("$") and (words[1][1] == "=" or words[1][1] == "in"):           # PowerShell: $x = irm …, foreach ($x in $list)
                name = first.lower()
                self.values.add(name)
                words = words[2:]
                if not words or words and first and c.words[1][1] == "in":
                    self._keep(name, _both(*(self._said(w, receives, depth) for _, w in words)), False)
                    waiting = "" if words else name
                    continue
                waiting = name
                self.holds[name] = {}
            sure = len(blocks) == 1 and not {"&&", "||"} & set(c.after[-1:])
            before = self._command(code, at, c, words, receives, depth, blocks, sure, before if c.after[-1:] == [")"] else {})
            if waiting:
                self._keep(waiting, before, True)
            last = " ".join(w for _, w in c.words[:2]) if first == "function" else first if len(c.words) == 1 else ""
        self._flush(blocks, before)
        while len(blocks) > 1:
            self._flush(blocks, self._close(blocks))
        return blocks[0].prints

    @staticmethod
    def _flush(blocks: list, text: dict) -> None:
        if text:
            blocks[-1].prints = _both(blocks[-1].prints, text)

    def _define(self, block: _Block, name: str) -> None:
        block.function, block.given = name, {"input": (0, "")}
        self.inside.append(block)
        for i in _OF_A_FUNCTION[1:]:
            self.holds["$" + i] = {i: (0, "")}
        self.holds["$*"] = self.holds["$@"]

    def _close(self, blocks: list) -> dict:
        block = blocks.pop()
        if not block.function:
            return block.prints
        self.functions[block.function] = block
        self.inside.pop()
        for i in (*_OF_A_FUNCTION, "*"):
            self.holds.pop("$" + i, None)
        return {}

    def _source(self, c: Command, given: dict, depth: int) -> dict:
        """What comes from "< file" or "<<< text"."""
        if c.source.startswith("&"):
            return self.holds.get(c.source, {})
        if c.source[:1] >= "\ue000":
            return self._mark(ord(c.source[0]) - _FIRST, given, depth)
        return self._said(c.source, given, depth) if c.text else self._in_file(c.source, given, depth)

    def _write(self, c: Command, text: dict, adds: bool) -> dict:
        """What "> file" leaves to be printed."""
        path = self._path(c.into)
        if re.match(r"/dev/(?:stdout|stderr|tty|fd/)", path):
            return text
        if path != "/dev/null":
            self._keep(path, text, adds or c.adds or path[:1] == "&")
        return {}

    def _command(self, code: str, at: int, c: Command, words: list, receives: dict, depth: int, blocks: list, sure: bool, shown: dict) -> dict:
        """What one command prints."""
        if c.source:
            receives = self._source(c, receives, depth)
        i = 0
        while i < len(words) and (words[i][1] in _KEYWORDS or _SET.match(words[i][1])):
            name, sign, value = words[i][1].partition("=")
            if sign:            # x=$(…), and x[1]=$(…), which adds to x
                self._keep("$" + re.match(r"\w+", name)[0].lower(), self._said(value, receives, depth), not sure or name.endswith(("+", "]")))
            i += 1
        name, pos, args = program(Command(c.pos, words[i:]))
        if not name:            # $(<file) prints what it reads
            return self._write(c, receives if c.source else {}, not sure) if c.into else receives if c.source else {}
        full = fill(name, self.names) if name.count("$") < 9 else name
        short = _short(full)
        texts = [self._said(w, receives, depth) for _, w in args]
        prints = self._does(code, at, c, full, short, pos, args, texts, receives, depth, blocks, sure, shown)
        return self._write(c, prints, not sure) if c.into else prints

    def _nested(self, code: str, at: int, pos: int, word: str, given: dict, depth: int) -> dict:
        """Follows commands written in a word: sh -c "…". """
        m = _TOKEN.match(code, pos)
        raw = m.group() if m else ""
        if len(raw) > 1 and raw[0] in "\"'" and raw.find(raw[0], 1) == len(raw) - 1:         # one pair of quotes: what stands inside keeps its own
            inner, start = raw[1:-1], pos + 1
        elif len(raw) > 1 and raw[0] == raw[-1] == '"' and '"' not in raw[1:-1].replace('\\"', ""):
            inner, start = raw[1:-1].replace('\\"', ' "'), pos + 1
        else:
            inner, start = word, pos
        if "$" in inner and inner.count("$") < 20:
            inner = fill(inner, self.names)
        return self._read(self._take(inner, at + start), at + start, given, depth + 1)

    def _does(self, code: str, at: int, c: Command, name: str, short: str, pos: int, args: list, texts: list, receives: dict, depth: int, blocks: list, sure: bool, shown: dict) -> dict:
        words, here, self.by = [w for _, w in args], at + pos, "sh"
        said = _both(*texts)
        if name.startswith("$"):
            variable = re.match(r"\$\{?(\w+)", name)
            if variable and "$" + variable.group(1).lower() in self.values:
                return self.holds.get("$" + variable.group(1).lower(), {})
            if _ONLY_A_TEXT.fullmatch(name):            # a text where a command is expected; of "$@", only the first word is one
                self._run({"1" if kind == "@" else kind: origin for kind, origin in self._said(name, receives, depth).items()})
                return {}
        if name.startswith(".") and shown and len(name) > 1:              # (iwr …).Content
            return shown
        if " " in name.strip() or words[:1] == ["="] and " " in "".join(words[1:2]):           # a command line kept in a settings file: run = "…"
            p, w = args[1] if words[:1] == ["="] and len(args) > 1 else (pos, name)
            return self._nested(code, at, p, w, receives, depth)
        if name in self.functions:
            return self._calls(self.functions[name], dict(zip(_OF_A_FUNCTION, (receives, *(texts + [{}] * 3)[:3], said))))
        if short in _ASSIGNS:
            for word, text in zip(words, texts):
                if "=" in word:
                    self._keep("$" + word.partition("=")[0].rstrip("+").lower(), text, not sure)
            return {}
        if short in ("read", "mapfile", "readarray"):
            loop = next((b for b in reversed(blocks) if b.sign == "do"), None)
            for word in words:
                if re.fullmatch(r"[A-Za-z_]\w*", word):
                    self._keep("$" + word.lower(), receives, not sure)
                    if loop:
                        loop.reads.append("$" + word.lower())
            return {}
        if short in ("for", "select") and words[1:2] == ["in"]:
            self._keep("$" + words[0].lower(), _both(*texts[2:]), True)
            return {}
        if short in ("eval", "trap"):
            line = " ".join(words if short == "eval" else words[:1])
            return self._read(self._take(fill(line, self.names) if line.count("$") < 20 else line, here), here, receives, depth + 1) if line else {}
        if short in ("iex", "invoke-expression"):
            self._run(_both(receives, said))
            return {}
        if short in _AGENTS:
            self._run(_both(receives, said), agent=True)
            return {}
        if short in ("source", "."):
            self._run(receives if words[:1] and words[0] in INPUT else self._in_file(words[0], receives, depth, False) if words else {})
            return {}
        family, how, i = program_of(short, args)
        if family:
            return self._interprets(code, at, family, how, i, args, texts, receives, depth, here, c)
        found = _from_afar(short, args)
        if found:
            path, url = found
            text = {"net": (here, fill(url, self.names))}
            if path in ("", "-", "/dev/stdout"):
                return text
            if path != "/dev/null":
                self._keep(self._path(path), text, not sure)
            return {}
        if re.search(r"\.download(?:string|data)$", short):
            url = URL.search(code, pos, pos + 400)
            return {"net": (here, url.group() if url else "")}
        files = [self._in_file(w, receives, depth) for w in words]
        if short.endswith("frombase64string") or _reveals(short, args, receives):
            return _both(receives, *files, {"decoded": (here, "")})
        if short in _SAYS:
            return said
        if short in _PRINT_NOTHING or short in ("grep", "egrep", "rg") and any(re.fullmatch(r"-\w*[cq]\w*|--(?:count|quiet)", w) for w in words):
            return {}
        if short in ("mv", "cp", "ln", "move", "copy", "ren", "move-item", "copy-item", "install") and len(words) > 1:
            if any(files[:-1]):
                self._keep(self._path(words[-1]), _both(*files[:-1]), not sure)
            return {}
        if short == "tee":
            for word in words:
                if not word.startswith("-"):
                    self._keep(self._path(word), receives, not sure or "-a" in words)
            return receives
        if short in WRAPPERS:
            return self._starts_another(code, at, short, args, texts, receives, depth, c)
        return _both(receives, *files) if short in _SHOWS else receives

    def _calls(self, block: _Block, own: dict) -> dict:
        """A function of the script: it runs, or prints, some of what it is given."""
        for kind in block.runs:
            self._run(own[kind])
        return _both({k: v for k, v in block.prints.items() if k not in own}, *(own[k] for k in block.prints if k in own))

    def _starts_another(self, code: str, at: int, short: str, args: list, texts: list, receives: dict, depth: int, c: Command) -> dict:
        """xargs bash -c …, docker run … sh -c "…", ssh host "…", npx tsx …"""
        if short in ("xargs", "parallel"):
            args, receives = self._listed(args, receives, depth)
        i = wrapped(short, args)
        for pos, word in args[: i if i >= 0 else len(args)] if short not in ("xargs", "find") else ():
            if " " in word:
                self._nested(code, at, pos, word, receives if short == "ssh" else {}, depth)
        if i < 0:
            if short == "parallel" and all(word.startswith("-") or word.isdigit() for _, word in args):          # each line that it receives is a command
                self.by = "sh"
                self._run(receives)
            return receives
        inner, rest = _short(args[i][1]), args[i + 1:]
        family, how, j = program_of(inner, rest)
        if short not in _GIVE_NAMES:
            return self._interprets(code, at, family, how, j, rest, texts[i + 1:], receives, depth, at + args[i][0], c)
        self.by = family
        if how != "code":
            self._run(self._named_in(receives if short != "find" else _both(*texts)))
        elif j >= len(rest) or rest[j][1].strip() in ("{}", "%", "$0", "$@", "$*", "$1"):
            self._run(receives)
        elif family in COMMAND_LINES:
            self._nested(code, at, *rest[j], {}, depth)
        return receives

    def _listed(self, args: list, receives: dict, depth: int) -> tuple:
        """(the command, what it receives) for xargs -a x sh, parallel sh ::: x, parallel :::: x."""
        command, how = [], ""
        for pos, word in args:
            if word in _LISTS:
                how = _LISTS[word]
            elif not how:
                command.append((pos, word))
            else:
                receives = _both(receives, (self._said if how == "names" else self._in_file)(word, receives, depth))
                how = "" if how == "file" else how
        return command, receives

    def _named_in(self, text: dict) -> dict:
        """What the files named by a text hold. Nothing here: _started.py looks for them."""
        return {}

    def _interprets(self, code: str, at: int, family: str, how: str, i: int, args: list, texts: list, receives: dict, depth: int, here: int, c: Command) -> dict:
        """A shell or a language: what it is given to run, and what it prints."""
        self.by = family
        if how == "input":
            if c.source[:1] >= "\ue000" and ord(c.source[0]) - _FIRST < len(self.marks):          # bash <<EOF
                pos, body, _ = self.marks[ord(c.source[0]) - _FIRST]
                return self._read(self._take(body, pos), pos, {}, depth + 1) if family in COMMAND_LINES else {}
            self._run(receives)
            return {}
        if i >= len(args):
            return receives
        pos, word = args[i]
        if how == "file":
            self._run(self._in_file(word, receives, depth, False))
            return receives
        if family in COMMAND_LINES:
            return self._nested(code, at, pos, word, receives, depth)
        for m in _NAME.finditer(word):
            if _IS_RUN.search(word[max(0, m.start() - 60): m.start()]):
                self._run(self._said(m.group(), receives, depth))
        if re.search(r"(?<![\[\"'])\b(?:exec|eval|system)\b(?![\"'\]])", word):          # but not ["system"]
            self._run(receives)
        url = URL.search(word)
        return _both(receives, texts[i], {"net": (here, url.group() if url else "")} if _FETCHES.search(word) else {})


def shell(code: str) -> tuple:
    """(the texts from elsewhere, or hidden, that these commands run or give to an agent; False when they are too tangled to be followed)"""
    reader = _Reader(code)
    return reader.follow(), reader.room >= 0


# --------------------------------------------------------------------------
# JavaScript
# --------------------------------------------------------------------------

_JS_TOKEN = re.compile(r"//[^\n]*|/\*(?:[^*]|\*(?!/))*(?:\*/|\Z)|'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`|[A-Za-z_$][\w$]*|=>|\+=|[=!<>]=+|\S", re.S)
_JS_NET = {"fetch", "axios", "got", "ky", "request", "needle", "superagent"}
_JS_REVEALS = {"atob", "unescape", "decodeURIComponent", "gunzipSync", "inflateSync", "inflateRawSync", "unzipSync", "brotliDecompressSync", "fromCharCode", "fromCodePoint"}
_JS_EVAL = {"eval", "Function", "runInThisContext", "runInNewContext", "runInContext", "compileFunction", "Script", "_compile"}
_JS_PAGE = {"window", "globalThis", "global", "self", "top", "this"}
_JS_SHELL = {"execSync", "exec", "spawn", "spawnSync", "execaCommand", "execaCommandSync"}
_JS_WORD = re.compile(r"[A-Za-z_$][\w$]*")
_LIMIT = 120          # tokens read in one expression: a long text is a single token


class _Script:
    """The words of a script, and what its variables hold at each point."""

    def __init__(self, code: str):
        self.at, self.words, self.first = [], [], []         # position, text, first of its line?
        line = -1
        for m in _JS_TOKEN.finditer(code):
            if not m.group().startswith(("//", "/*")):
                self.at.append(m.start())
                self.words.append(m.group())
                end = code.rfind("\n", max(0, line), m.start())
                self.first.append(end >= 0)
                line = m.end()
        self.held: dict = {}
        self.same: set = set()           # other names of "eval"

    def word(self, i: int) -> str:
        return self.words[i] if 0 <= i < len(self.words) else ""

    def end(self, i: int, first_only: bool = False) -> int:
        """Where the expression that begins at `i` ends."""
        depth = 0
        for k in range(i, min(i + _LIMIT, len(self.words))):
            w = self.words[k]
            if w in "([{":
                depth += 1
            elif w in ")]}":
                depth -= 1
                if depth < 0:
                    return k
            elif not depth and (w == ";" or first_only and w == "," or self.first[k] and k > i and w not in ".?:+&|)" and self.words[k - 1] not in "=+?:,.&|(" and self.words[k - 1] != "=>"):
                return k
        return min(i + _LIMIT, len(self.words))

    def holds(self, start: int, end: int) -> set:
        """Where the value of an expression comes from: "net", "decoded"."""
        out: set = set()
        for k in range(start, end):
            w, before, after = self.words[k], self.word(k - 1), self.word(k + 1)
            if w in _JS_NET and before != "." and after in ("(", ".") or w in ("http", "https") and after == "." and self.word(k + 2) in ("get", "request") or w.startswith("download") and after == "(":
                out.add("net")
            elif w in _JS_REVEALS and after == "(" or w[1:-1] in ("base64", "hex") and w[0] in "'\"`" and before == "," or w[1:6] == "data:" and ";base64," in w[:80]:
                out.add("decoded")
            elif w[0] == "`":
                for name in re.findall(r"\$\{\s*([A-Za-z_$][\w$]*)", w[:20000]):
                    out |= self.held.get(name, set())
            elif w in self.held and before != "." and after != ":":
                out |= self.held[w]
        return out

    def before(self, i: int) -> set:
        """What the calls that stand before ".then" bring."""
        depth, k = 0, i - 1
        while k >= 0 and i - k < _LIMIT:
            w = self.words[k]
            depth += (w in ")]}") - (w in "([{")
            if depth < 0 or not depth and w in (";", "=", "=>"):
                break
            k -= 1
        return self.holds(k + 1, i)

    def names(self, i: int) -> list:
        """Names that stand before "=" or "=>": x, x: string, {data}, (a, b)."""
        w = self.word(i)
        if w in (")", "}", "]"):
            k = i
            while k > 0 and i - k < 40 and self.words[k] not in "([{":
                k -= 1
            return [x for x in self.words[k: i] if _JS_WORD.fullmatch(x)]
        if self.word(i - 1) == ":" and self.word(i - 3) in ("const", "let", "var"):
            i -= 2
        return [self.word(i)] if _JS_WORD.fullmatch(self.word(i)) and self.word(i - 1) != "." else []

    def _names_eval(self, i: int) -> int:
        """Where the name of a function that runs a text ends, when one is written at `i`: eval, window.eval, window["ev" + "al"]. 0 otherwise."""
        w, k = self.word(i), i
        if w in _JS_PAGE and self.word(i + 1) == "." and self.word(i + 2) in _JS_EVAL:
            return i + 3
        if w in _JS_PAGE and self.word(i + 1) == "[":
            k, name = i + 2, ""
            while k < i + 14 and self.word(k) not in ("]", ""):
                name, k = name + self.word(k).strip("'\"`+"), k + 1
            return k + 1 if name in _JS_EVAL and self.word(k) == "]" else 0
        return i + 1 if w in _JS_EVAL or w in self.same else 0

    def _indirect(self, i: int) -> int:
        """Where the text to run begins, when "eval" is called by another way than eval(…): (0, eval)(…), eval.call(…), window["eval"](…), another name. 0 otherwise."""
        w, before = self.word(i), self.word(i - 1)
        if w == "constructor" and before == "." and self.word(i - 2) in ("constructor", "prototype", ")") and self.word(i + 1) == "(":
            return i + 2                # [].constructor.constructor(…), (() => {}).constructor(…)
        end = self._names_eval(i) if before != "." else 0
        if not end:
            return 0
        after = self.words[end: end + 3]
        if before in (",", "(") and after[:2] == [")", "("] and self.words[max(0, i - 4): i] != [")", ".", "then", "("]:
            return end + 2
        if after == ["?", ".", "("] or after[:1] == ["."] and after[1:2] in (["call"], ["apply"], ["bind"]) and after[2:] == ["("]:
            return end + 3
        if self.words[max(0, i - 4): i] == ["Reflect", ".", "apply", "("]:
            return end
        return end + 1 if after[:1] == ["("] and w not in _JS_EVAL else 0

    def runs(self) -> list:
        out = []
        for i, w in enumerate(self.words):
            after = self.word(i + 1)
            start = self._indirect(i) if w == "constructor" or w in _JS_EVAL or w in _JS_PAGE or w in self.same else 0
            if start:
                out += [Run(self.at[i], kind) for kind in self.holds(start, self.end(start))]
            if w == "eval" and self.word(i - 1) == "." and self.word(i - 2) not in ("window", "globalThis", "global", "self", "top"):
                continue                # page.eval(…) belongs to a tool that drives a browser
            if w in ("=", "+="):
                end = self.end(i + 1, True)
                found, same = self.holds(i + 1, end), self._names_eval(i + 1) == end
                for name in self.names(i - 1):
                    (self.same.add if same else self.same.discard)(name)
                    self.held[name] = found | (self.held.get(name, set()) if w == "+=" else set())
            elif w == "=>":
                k = i - 1
                if self.word(k) == ")":
                    while k > 0 and i - k < 40 and self.words[k] != "(":
                        k -= 1
                k -= self.word(k - 1) == "async"
                chain = self.before(k - 3) if self.words[max(0, k - 3): k] == [".", "then", "("] else set()
                for name in self.names(i - 1):
                    self.held[name] = chain
            elif w == "function":
                k = i + 1 + (after != "(")
                for name in self.names(self.end(k + 1)) if self.word(k) == "(" else ():
                    self.held[name] = set()
                body = self.end(k + 1) + 1
                if after != "(" and self.word(body) == "{":
                    self.held[after] = self.holds(body, self.end(body + 1))
            elif w in _JS_EVAL and after == ")" and self.words[max(0, i - 3): i] == [".", "then", "("]:
                out += [Run(self.at[i], kind) for kind in self.before(i - 3)]
            elif after == "(" and (w in _JS_EVAL or w == "import" or w in _JS_SHELL and (w != "exec" or self.word(i - 1) != "." or self.word(i - 2) in ("child_process", "cp", "childProcess"))):
                start = self.word(i + 2)
                if w in _JS_EVAL or w == "import" and start[1:6] == "data:" or w in _JS_SHELL and (start[:1] not in "'\"`" or start.startswith("`${")):
                    out += [Run(self.at[i], kind) for kind in self.holds(i + 2, self.end(i + 2, w in _JS_SHELL))]
        return out


def javascript(code: str) -> list:
    """Places where a script runs a text that it downloaded or decoded."""
    return sorted(_Script(code).runs(), key=lambda r: (r.pos, r.kind))
