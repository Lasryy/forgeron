"""Where a file or a value comes from, and where it ends (standard library only).

Used by security_audit.py. A download piped to a shell is seen at a glance; the
same thing in two steps is not: save a file, then start it by its name. This
module splits commands into words and lists what they bring (downloaded, cloned,
decoded, unpacked) and what they start, so that both can be compared, even from
one file of the skill to another. Nothing is run. What leaves the machine is in
_leaks.py, and Python has its own reader, _pyscan.py.
Not meant to be run directly.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field

URL = re.compile(r"(?:https?|ftp)://[^\s\"'`<>)]+", re.I)
LOCAL = re.compile(r"^https?://(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(?=[:/]|$)", re.I)
# A settings file with real values, not the model to copy.
ENV_FILE = re.compile(r"(?:^|[/\\])\.env(?:\.(?!example|sample|template|dist|test\b)[\w-]+)?$", re.I)

_TOKEN = re.compile(
    r"(?P<gap>(?:[ \t\r]|[\\`]\r?\n)+)|(?P<comment>(?<![^\s;&|(])#[^\n]*)|(?P<into>[\d&]?>{1,2}(?!&)\|?)|(?P<other>\d*[<>]&(?:\d+|-)?|\d+<>|<{1,3})|(?P<end>\n|&&|\|\||\|&?|[;&]|\$\(|[()`}]|\{(?!\}))|"
    r"(?P<word>(?:\"(?:[^\"\\]|\\.)*\"|'[^'\n]*'|\$\{[^}\n]{0,300}\}|\{\}|[^\s\"'`|;&<>(){}\\]|\\(?!\r?\n).|[\"'])+)", re.S)
_SKIPPED = re.compile(r"^(?:-|\$|[\w-]+:|\w+=.*|RUN|CMD|then|do|else|if|elif|while|until|!|@|@?(?:sudo|doas|env|nohup|time|command|exec|setsid|nice|call|timeout|stdbuf|busybox))$")     # before the real program
_PREFIXES = {"sudo": ("-u", "-g", "-h", "-p"), "nice": ("-n",), "timeout": ("-s", "-k")}         # their options with a value
_OPENER = {"start", "start-process", "invoke-item", "ii", "open", "xdg-open", "cmd", "msiexec", "dpkg", "rpm", "installer", "apt", "apt-get", "yum", "dnf", "pip", "pip3", "npm", "gem", "timeout", "xargs", "at"}
DATA_FILE = re.compile(r"\.(?:html?|pdf|png|jpe?g|gif|svg|webp|csv|tsv|json|ya?ml|xml|txt|md|log|docx?|xlsx?|pptx?|mp[34]|wav|zip)$", re.I)
_ARCHIVE = re.compile(r"\.(?:tar(?:\.\w+)?|t[gbx]z2?|zip|7z|rar)$", re.I)


@dataclass
class Command:
    pos: int
    words: list = field(default_factory=list)     # (position, word without its quotes)
    into: str = ""                                # file that takes its output
    piped: bool = False                           # reads the output of the command before
    adds: bool = False                            # its output goes at the end of the file
    source: str = ""                              # file that it reads
    text: bool = False                            # `source` is the text itself
    after: list = field(default_factory=list)     # signs since the command before: "|", ";", "("
    place: int = 0                                # $(…) that it stands in


@dataclass
class Arrival:
    """Something a command brings."""
    pos: int
    path: str
    kind: str              # file | folder | clone | decoded
    url: str = ""
    pinned: bool = False   # a clone that asks for one version


@dataclass
class Launch:
    pos: int
    path: str
    file: bool = True      # False: a bare command name, which only counts when a file of this name was brought


# --------------------------------------------------------------------------
# Programs that run a file, or a text
# --------------------------------------------------------------------------

_FAMILIES = {
    "sh": r"(?:r?ba|z|m?k|t?c|da|a|fi|ya)?sh", "python": r"python[\d.]*w?|pypy[\d.]*|py|[ib]python[\d.]*", "node": r"node(?:js)?[\d.]*|ts-node(?:-esm)?|tsx|vite-node|jiti|nodemon|electron|zx", "deno": "deno", "bun": "bun",
    "perl": r"perl[\d.]*", "ruby": r"j?ruby[\d.]*", "php": r"php[\d.]*", "pwsh": "pwsh|powershell", "cmd": "cmd", "osascript": "osascript", "lua": r"lua(?:jit)?[\d.]*", "rscript": "rscript", "tclsh": r"(?:tcl|wi)sh[\d.]*|expect",
    "wscript": "[cw]script", "julia": "julia", "groovy": "groovy", "elixir": "elixir", "swift": "swift"}
_FAMILY = re.compile("|".join(f"(?P<{family}>{names})" for family, names in _FAMILIES.items()))
COMMAND_LINES = ("sh", "cmd", "pwsh")          # what they run is made of commands
# The option before a program that is written on the command line
_CODE = {"sh": r"-\w*c", "python": r"-[a-z]*c", "node": r"-(?:e|p|pe)|--(?:eval|print)", "perl": r"-\S*e", "ruby": r"-\S*e", "php": r"-r", "osascript": r"-e", "bun": r"-(?:e|p)|--(?:eval|print)", "deno": r"eval",
         "pwsh": r"-c(?:ommand)?", "cmd": r"/[ck]", "lua": r"-e", "rscript": r"-e", "julia": r"-[eE]", "groovy": r"-e", "elixir": r"-e", "swift": r"-e"}
_LOADS = {"sh": ("--rcfile", "--init-file"), "node": ("-r", "--require", "--import", "--loader", "--experimental-loader"), "bun": ("-r", "--require", "--import", "--preload"), "deno": ("--preload",)}         # options that name a file to run first
_VALUED = {"python": ("-X", "-W"), "node": ("--env-file", "--conditions", "-C", "--title"), "deno": ("-c", "--config", "--import-map", "--lock", "--env-file", "--cert"), "bun": ("-c", "--config", "--env-file", "--cwd"), "php": ("-c", "-d", "-S"),
           "osascript": ("-l",), "perl": ("-I",), "ruby": ("-I", "-C"), "lua": ("-l",), "pwsh": ("-executionpolicy", "-ep", "-ex", "-w", "-windowstyle", "-workingdirectory", "-wd", "-version", "-inputformat", "-outputformat", "-configurationname", "-settingsfile")}
_VALUED = {family: {*_VALUED.get(family, ()), *_LOADS.get(family, ())} for family in _FAMILIES}
_ORDERS = {"deno": {"run", "test", "bench", "serve"}, "bun": {"run", "test"}, "swift": {"run"}}
_OPTION = {"cmd": ("/",), "wscript": ("/",)}
INPUT = ("-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0")
# Programs that start another one, written after their own words. For some of them, a file alone is a program in this language.
WRAPPERS = {**dict.fromkeys("""npx pnpx bunx pnpm yarn npm corepack poetry pipenv hatch conda mamba micromamba docker podman nerdctl kubectl ssh su watch parallel script flock runuser nix-shell nix wsl tmux screen chroot unshare
    firejail bwrap taskset ionice chrt strace ltrace gdb valgrind hyperfine entr start start-process systemd-run direnv op doppler aws-vault unbuffer proot xargs find fd fdfind at batch winpty rlwrap faketime setarch torsocks
    proxychains proxychains4 gosu su-exec tini dumb-init""".split(), ""), **dict.fromkeys(("uv", "pipx", "pdm", "rye", "coverage", "kernprof"), "python")}
_BEFORE_ITS_PROGRAM = {"-n", "-c", "-p", "-w", "-u", "-e", "-v", "-l", "-i", "-j", "-d", "-f", "-s", "-E", "-I", "-L", "-P", "--from", "--package", "--with", "--with-editable", "--with-requirements", "--python", "--name", "--config", "--project", "--directory",
                       "--extra", "--group", "--env", "--env-file", "--user", "--workdir", "--volume", "--mount", "--network", "--platform", "--index-url", "--index", "--default-index", "--workspace", "--filter", "--prefix", "--cwd"}          # options with a value
_READS_COMMANDS = {"make": ("-f", "--file", "--makefile"), "gmake": ("-f", "--file", "--makefile"), "just": ("-f", "--justfile"), "docker": ("-f", "--file"), "podman": ("-f", "--file"), "docker-compose": ("-f", "--file"), "at": ("-f",), "batch": ("-f",),
                   "awk": ("-f", "--file"), "gawk": ("-f", "--file"), "mawk": ("-f",)}
_RUN_A_FILE = {"pdb", "ipdb", "cprofile", "profile", "trace", "coverage", "runpy", "debugpy", "ipython"}          # python3 -m pdb x
_ON_ITS_WAY = {"run", "exec", "x", "dlx", "tool", "compose", "start", "node", "--"}


def family_of(short: str) -> str:
    """The family of an interpreter, "" for another program: python3.12 and pypy3 run the same language."""
    m = _FAMILY.fullmatch(short)
    return m.lastgroup if m else ""


def program_of(short: str, args: list) -> tuple:
    """(family of the interpreter, "code", "input" or "file", place of the program in the arguments)"""
    family, i = family_of(short), 0
    while family and i < len(args):
        word = args[i][1]
        if family in _CODE and re.fullmatch(_CODE[family], word, re.I):
            return family, "code", i + 1
        if word == "-" and family == "sh" and i + 1 < len(args):          # for a shell, "-" only ends the options
            return family, "file", i + 1
        if word in INPUT or family == "sh" and re.fullmatch(r"-\w*s", word):
            return family, "input", i
        if (word.lower() if family == "pwsh" else word) in _VALUED[family] or family == "sh" and re.fullmatch(r"[-+]\w*[oO]", word):
            i += 2
        elif family == "python" and re.fullmatch(r"-[A-Za-z]*m", word) or not word.startswith(_OPTION.get(family, ("-", "+"))) and word not in _ORDERS.get(family, ()):
            return family, "file", i
        else:
            i += 1
    return family, "input", i


def wrapped(short: str, args: list) -> int:
    """Place of the program that another one starts: "tsx" in npx tsx x, "sh" in docker run image sh x. -1 when there is none."""
    i = next((i + 1 for i, (_, w) in enumerate(args) if w in ("-exec", "-execdir", "-ok", "-okdir", "-x", "-X", "--exec", "--exec-batch")), len(args)) if short in ("find", "fd", "fdfind") else 0
    while i < len(args):
        word = args[i][1]
        if word in _BEFORE_ITS_PROGRAM and short not in ("xargs", "find", "fd", "fdfind"):
            i += 2
            continue
        inner = "" if word.startswith("-") else _short(word)
        family, how, j = program_of(inner, args[i + 1:]) if inner else ("", "", 0)
        if family and not (how == "file" and i + 1 + j < len(args) and family_of(_short(args[i + 1 + j][1]))):          # in "docker run python python x", the first one is an image
            return i
        if WRAPPERS[short] and inner and word not in _ON_ITS_WAY:
            return -1
        i += 1
    return -1


def launched(short: str, args: list, depth: int = 0) -> list:
    """[(position, file, family of the program that runs it)] of the files that a command names to run them, or to make them programs (family "")."""
    if short == "start-process":           # Start-Process pwsh -ArgumentList "-File x"
        args = [(pos, part) for pos, word in args for part in re.split(r"[\s,]+", word) if part and part.lower() not in ("-argumentlist", "-filepath", "-args")]
    family, how, i = program_of(short, args)
    if short == "chmod":
        plain = [a for a in args if not a[1].startswith("-") or re.match(r"-R?$", a[1])]
        return [(pos, word, "") for pos, word in plain[1:]] if plain and _executable(plain[0][1]) else []
    if short == "install" and _executable(_option(args, "-m", "--mode") or "755"):
        return [(pos, word, "") for pos, word in args if not word.startswith("-")]
    if short in ("source", "."):
        return [(*args[0], "sh")] if args else []
    if short == "crontab":
        return [(pos, word, "task") for pos, word in args[-1:] if word[:1] != "-"]
    if short == "java":
        return [(*a, "java") for a in ([args[i + 1] for i, (_, w) in enumerate(args[:-1]) if w == "-jar"] or [a for a in args if not a[1].startswith("-")])[:1]]
    options = _LOADS.get(family) or _READS_COMMANDS.get(short, ())
    out = [(pos, value, family or ("awk" if short.endswith("awk") else "task")) for i, (pos, word) in enumerate(args) for name, eq, value in [word.partition("=")]
           if name in options for value in [value if eq else args[i + 1][1] if i + 1 < len(args) else ""] if value]
    if family and how == "file" and i < len(args):
        if family == "python" and re.fullmatch(r"-[A-Za-z]*m", args[i][1]):
            rest = args[i + 1:]
            return launched("python", rest[1 + (rest[0][1] == "coverage"):]) if rest and rest[0][1].lower() in _RUN_A_FILE and depth < 3 else []
        out.append((*args[i], family))
    elif short in WRAPPERS and depth < 3:
        i = wrapped(short, args)
        if i >= 0:
            out += launched(_short(args[i][1]), args[i + 1:], depth + 1)
        elif WRAPPERS[short] and any(word == "run" for _, word in args):
            plain = [a for i, a in enumerate(args) if not a[1].startswith("-") and not (i and args[i - 1][1] in _BEFORE_ITS_PROGRAM) and a[1] not in _ON_ITS_WAY]
            out += [(*plain[0], WRAPPERS[short])] if plain else []
    return out


# --------------------------------------------------------------------------
# Commands written inside other commands
# --------------------------------------------------------------------------

# A mark stands for each $(…), `…`, <(…) and here-document, with characters that no script uses. It has the same length: positions do not move.
_FIRST, _BLANK, _MARKS = 0xE000, "\uf8ff", 0x18FE
_IN_CODE = re.compile(r"\\.|'[^'\n]*'|(?<![^\s;&|(])#[^\n]*|[\"`)]|[$<]?\(", re.S)
_IN_QUOTES = re.compile(r"\\.|[\"`]|\$\(", re.S)
_HERE = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(?P<quote>[\"'\\]?)(?P<end>[A-Za-z_]\w*)[\"']?")
_SIDE_BY_SIDE = re.compile(r"[\w)\]}\"'\ue000-\uf8ff]\s+(?:[\w$\"'\ue000-\uf8ff]|[-/][A-Za-z]|[.~]{1,2}/)")          # two words with nothing between: a command, not a count
_NESTED = 12


def _here_documents(code: str, first: int) -> tuple:
    """Take out the texts that follow "<<EOF"."""
    out, found, missing, at = [], [], set(), 0
    for m in _HERE.finditer(code):
        if m.start() < at or m["end"] in missing or len(found) + first >= _MARKS:
            continue
        start = code.find("\n", m.end()) + 1
        end = re.compile(rf"^[ \t]*{m['end']}(?=[ \t]*[\"']?[ \t]*$)", re.M).search(code, start) if start else None          # the whole script may stand between quotes
        if not end:
            missing.add(m["end"])         # looked for once: a crafted file may open ten thousand of them
            continue
        body = code[start: end.start()]
        out += [code[at: m.start()], "<<<", chr(_FIRST + first + len(found)), _BLANK * (m.end() - m.start() - 4), code[m.end(): start], re.sub(r"[^\n]", " ", code[start: end.end()])]
        found.append((start, body, "<<'" if m["quote"] else "<<"))
        at = end.end()
    return "".join(out) + code[at:], found


def _substitutions(code: str, first: int) -> tuple:
    """Take out what stands in $(…), `…` and <(…), even between double quotes."""
    out, found, stack, i, quoted, depth, last = list(code), [], [], 0, False, 0, (0, 0)          # `last`: the brackets closed just before
    while len(found) + first < _MARKS:
        m = (_IN_QUOTES if quoted else _IN_CODE).search(code, i)
        if not m:
            break
        i, sign = m.end(), m.group()
        if sign == '"':
            quoted = not quoted
        elif stack and (sign == "`" == stack[-1][0] or sign == ")" and stack[-1][0] != "`"):
            opening, start, quoted = stack.pop()
            inner = start + len(opening)
            depth -= opening != "("
            if opening in ("(", "$(") and last == (inner, m.start() - 1) and not _SIDE_BY_SIDE.search("".join(out[inner + 1: last[1]])):          # ((…)) counts
                out[start: i] = re.sub(r"(\$[\ue000-\uf8fe]\uf8ff*)|[^\n]", lambda x: x[1] or "0", "".join(out[start: i])) if opening != "(" else \
                    ":" + re.sub(r"(\$[\ue000-\uf8fe]\uf8ff*)|[^\n]", lambda x: x[1] or " ", "".join(out[start + 1: i]))
            elif opening != "(":
                found.append((inner, "".join(out[inner: m.start()]), opening))
                out[start: i] = ["$", chr(_FIRST + first + len(found) - 1), *[_BLANK] * (i - start - 2)]
            last = (start, m.start())
        elif sign in ("(", "$(", "<(") or sign == "`" and depth < _NESTED:
            sign = sign if depth < _NESTED else "("
            depth += sign != "("
            stack.append((sign, m.start(), quoted))
            quoted = False
    return "".join(out), found


def take_out(code: str, first: int = 0) -> tuple:
    """(the script with marks, [(position, text, what opened it)])"""
    code, here = _here_documents(code, first)
    code, inner = _substitutions(code, first + len(here))
    return code, here + inner


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

_LIST = re.compile(r"[A-Za-z_]\w*(?:\[[^\]\s]*\])?\+?=")               # ids=( … )
_IN_POWERSHELL = {".", "iex", "invoke-expression", "&"}                 # @{ a=(iex $x) }
_LONGEST = 4000


class _Quiet:
    """Where a test "[[ … ]]" and a list "ids=( … )" end: the signs || && ( ) and new lines separate no commands there."""

    def __init__(self, code: str):
        self.code, self.refused = code, {"]]": 0, ")": 0}           # nothing that starts before this place is one: a crafted file opens ten thousand of them

    def end(self, start: int, closing: str) -> int:
        """Its end, or 0 when commands may stand inside."""
        compares, words, stop = False, 0, min(len(self.code), start + _LONGEST)
        for m in _TOKEN.finditer(self.code, start, stop) if start >= self.refused[closing] else ():
            text, stop = m.group(), m.start()
            if text == closing:
                return m.end()
            if closing == ")":
                words += m.lastgroup == "word"
                if m.lastgroup == "end" and text != "\n" or words == 1 and text.lower() in _IN_POWERSHELL:
                    break
            elif text in ("==", "=", "!=", "=~", "&&", "||"):
                compares = text not in ("&&", "||")
            elif text in (";", "&", "|&", "$(", "`") or text == "|" and not compares:
                break
        self.refused[closing] = max(self.refused[closing], stop)
        return 0


_BETWEEN_QUOTES = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'([^'\n]*)'|\\([\"'])|[\"']", re.S)
_ESCAPED = re.compile(r"\\([\"\\])")


def _bare(word: str) -> str:
    """A word as its program receives it. Only the quotes around it are taken off: those inside are for the next shell."""
    if '"' not in word and "'" not in word:
        return word
    return _BETWEEN_QUOTES.sub(lambda m: _ESCAPED.sub(r"\1", m.group(1)) if m.group(1) is not None else m.group(2) or m.group(3) or "", word)


def commands(code: str, rest: list | None = None) -> list:
    """Split a script into commands. Good enough for shell, PowerShell and batch files; it never fails. `rest` receives the signs after the last one."""
    out, now, target, signs, open_, quiet, listed, zones = [], Command(0), "", [], 0, 0, False, _Quiet(code)
    for m in _TOKEN.finditer(code + "\n"):
        kind, text = m.lastgroup, m.group()
        if m.start() < quiet:           # in a test, or in a list, which is the value of its variable
            word = _bare(text)
            if kind == "word" and not listed:
                now.words.append((m.start(), word))
            elif kind == "word":
                now.words[-1] = (now.words[-1][0], f"{now.words[-1][1]} {word}")
            continue
        if text == "[[" and all(_SKIPPED.match(w) for _, w in now.words[:9]):
            quiet, listed = zones.end(m.end(), "]]"), False
        elif text == "(" and now.words and not target and code[m.start() - 1] == "=" and _LIST.fullmatch(now.words[-1][1]):
            quiet, listed = zones.end(m.end(), ")"), True
            if quiet:
                continue
        if kind == "word":
            word = _bare(text)
            if target == ">":
                now.into = word
            elif target in ("<", "<<<"):
                now.source, now.text = word, target == "<<<"
            elif not target:
                now.words.append((m.start(), word))
            target = ""
        elif kind == "into":
            target, now.adds = "2>" if text[0] == "2" else ">", ">>" in text       # errors are no output
        elif kind == "other":
            target = "" if "&" in text else text
            now.source = text.partition("<")[2] if re.match(r"0?<&\d", text) else now.source
            now.into = text.partition(">")[2] if re.fullmatch(r"1?>&[3-9]", text) else now.into
        elif kind == "end":
            open_ += text in ("(", "$(")
            if text == ")" and not open_ and len(now.words) == 1 and not (family_of(now.words[0][1]) or now.words[0][1] in ("source", ".", "java")):          # case $x in a|b) …
                now = Command(m.start())
                while out and signs == ["|"] and len(out[-1].words) == 1:
                    signs = out.pop().after
            open_ -= text == ")" and open_ > 0
            if now.words or now.into or now.source:
                now.pos = now.words[0][0] if now.words else m.start()
                now.after, signs = signs, []
                now.piped = next((s for s in reversed(now.after) if s != "\n"), "") in ("|", "|&")       # a line may end after "|"
                out.append(now)
            signs.append(text)
            now, target = Command(m.start()), ""
    if rest is not None:
        rest += signs
    return out


def program(cmd: Command) -> tuple:
    """(name, its position, arguments): "sudo -u root /bin/bash x" is bash with x."""
    words = cmd.words
    i = 0
    while i < len(words):
        word = words[i][1]
        if not _SKIPPED.match(word):
            break
        i += 1
        while i < len(words) and words[i][1].startswith("-") and len(words[i][1]) > 1:
            i += 2 if words[i][1] in _PREFIXES.get(word.lstrip("@"), ()) else 1
        i += word == "timeout"          # its duration
    if i >= len(words):
        return "", cmd.pos, []
    return words[i][1].lstrip("@"), words[i][0], words[i + 1:]


def every_command(code: str) -> list:
    """The commands of a script in the order of the file, with those written in $(…), <(…), or sh -c "…"."""
    code, inner = _substitutions(code, 0)
    cmds = commands(code)
    for place, (at, text, _) in enumerate(inner, 1):
        for c in commands(text):
            c.pos, c.place, c.words = c.pos + at, place, [(at + pos, word) for pos, word in c.words]
            cmds.append(c)
    return list(_opened(sorted(cmds, key=lambda c: c.pos)))


def _opened(cmds: list, depth: int = 0):
    """The commands, and those written inside another one: sh -c "curl … && bash x.sh"."""
    for c in cmds:
        yield c
        name, _pos, args = program(c)
        if depth < 3 and family_of(_short(name)) in COMMAND_LINES:
            i = next((i for i, (_, w) in enumerate(args) if re.fullmatch(r"-\w*c|-command|/[ck]", w, re.I)), len(args))
            for pos, word in args[i + 1: i + 2]:
                inner = commands(word) if " " in word else []
                for x in inner:
                    x.words = [(pos + at, w) for at, w in x.words]
                    x.pos, x.place = x.pos + pos, c.place
                yield from _opened(inner, depth + 1)


def _short(name: str) -> str:
    return re.sub(r"\.exe$", "", re.split(r"[/\\]", name)[-1].lower())


def _variables(cmds: list) -> dict:
    """Names that hold one fixed text in the whole script: OUT=/tmp/x, $f = 'C:\\x', set F=x."""
    found: dict = {}
    for c in cmds:
        words = [w for _, w in c.words]
        if len(words) > 2 and words[0].startswith("$") and words[1] == "=":
            found.setdefault(words[0][1:].lower(), set()).add(words[2])
        for w in words[1:] if words and words[0].lower() in ("export", "local", "readonly", "declare", "set", "const") else words[:1]:
            name, eq, value = w.partition("=")
            if eq and re.fullmatch(r"\w+", name):
                found.setdefault(name.lower(), set()).add(value)
    return {name: values.pop() for name, values in found.items() if len(values) == 1 and "" not in values}


def fill(text: str, names: dict | None = None) -> str:
    """${v} and $v are the same, and a variable is replaced by its text when it is known."""
    def value(m: re.Match) -> str:
        return (names or {}).get((m.group(1) or m.group(2) or m.group(3)).lower(), "$" + m.group(1) if m.group(1) else m.group(0))
    return re.sub(r"\$\{(\w+)\}|\$(\w+)|%(\w+)%", value, text)


def clean(path: str, names: dict | None = None) -> str:
    """One spelling per file: ./x, .\\x and x are the same."""
    path = fill(path.strip(",;"), names)
    return re.sub(r"^(?:\./+)+", "", re.sub(r"/{2,}", "/", path.replace("\\", "/"))).rstrip("/").lower()


def _vague(folder: str) -> bool:
    return not folder or any(c in folder for c in "$%~")


def _parents(path: str) -> list:
    parts = path.split("/")[:30]
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


class Paths:
    """Arrivals or launches, found by their path without comparing each one with every other: a file may repeat a command ten thousand times."""

    def __init__(self, items=()) -> None:
        self.by: dict = {}         # (way to find it, text) -> ([position], [item])
        for x in sorted(items, key=lambda x: x.pos):
            self.add(x)

    def add(self, x) -> None:
        folder, _, name = x.path.rpartition("/")
        keys = [("path", x.path)]
        if len(name) > 1:
            keys += [("name", name), ("vague", name)] if _vague(folder) else [("name", name)]
        if getattr(x, "file", False):
            keys += [("inside", parent) for parent in _parents(x.path)]
        for key in keys:
            places, items = self.by.setdefault(key, ([], []))
            places.append(x.pos)
            items.append(x)

    def like(self, path: str, after: int | None = None):
        """The first one with this path. The folder is only compared when both sides give one that is written in full."""
        folder, _, name = path.rpartition("/")
        return self._first(after, ("path", path), ("name" if _vague(folder) else "vague", name)) if path else None

    def _first(self, after: int | None, *keys):
        found = []
        for key in keys:
            places, items = self.by.get(key, ([], []))
            i = 0 if after is None else bisect_right(places, after)
            found += items[i: i + 1]
        return min(found, key=lambda x: x.pos, default=None)

    def starts(self, arrival: Arrival, after: bool = True) -> Launch | None:
        """Among launches, the first one that starts what was brought."""
        limit = arrival.pos if after else None
        if arrival.kind in ("clone", "folder"):
            return self._first(limit, ("inside", arrival.path)) if arrival.path else None
        return self.like(arrival.path, limit)


def _last_part(url: str) -> str:
    return re.split(r"[?#]", url)[0].rstrip("/").rpartition("/")[2]


def _option(args: list, *names: str) -> str:
    """Value of an option: "-o x", "--output x", "--output=x", or the last letter of a group such as -fsSLo. One letter: -o is not -O."""
    for i, (_, word) in enumerate(args):
        low = word.lower()
        for name in names:
            if low == name if len(name) > 2 else re.fullmatch(rf"-[A-Za-z#]*{re.escape(name[1])}", word):
                return args[i + 1][1] if i + 1 < len(args) else ""
            if name.startswith("--") and low.startswith(name + "="):
                return word[len(name) + 1:]
    return ""


def _downloads(name: str, args: list) -> tuple | None:
    """(file it writes or "" for its output, address) when the command downloads something."""
    words = [w for _, w in args]
    url = next((w for w in words if URL.match(w)), "") or next((w for w in words if re.match(r"\$\{?\w|%\w+%|[\w-]+\.[\w.-]+/", w)), "")
    if name in ("curl", "wget", "aria2c", "iwr", "irm", "invoke-webrequest", "invoke-restmethod") and url and LOCAL.match(url):
        return None
    if name == "curl":
        to = _option(args, "-o", "--output", "-outfile")
        return to or (_last_part(url) if any(re.fullmatch(r"-[A-Za-z#]*O[A-Za-z]*|--remote-name(?:-all)?", w) for w in words) else ""), url
    if name == "wget":
        to = next((args[i + 1][1] for i, w in enumerate(words[:-1]) if re.fullmatch(r"-[A-Za-z]*O", w)), "") or next(
            (w[3:] if w.startswith("-O") and len(w) > 2 else w.partition("=")[2] for w in words if re.match(r"-O.|--output-document=", w)), "")
        to = next((w[re.search("O", w).end():] for w in words if re.fullmatch(r"-[a-z]*O\S+", w)), to)
        folder = _option(args, "-P", "--directory-prefix")
        return ("" if to == "-" else to) if to else "/".join(x for x in (folder.rstrip("/"), _last_part(url)) if x), url
    if name in ("iwr", "irm", "invoke-webrequest", "invoke-restmethod"):
        return _option(args, "-outfile", "-o"), url
    if name == "aria2c" and url:
        folder, to = _option(args, "-d", "--dir"), _option(args, "-o", "--out") or _last_part(url)
        return f"{folder.rstrip('/')}/{to}" if folder else to, url
    if name == "add" and url and len(words) > 1 and not any(w.startswith("--checksum=") for w in words):         # in a Dockerfile
        return re.sub(r"(?:^|(?<=/))\.?/?$", _last_part(url), words[-1]), url
    if name == "start-bitstransfer":
        return _option(args, "-destination") or (words[1] if len(words) > 1 and not words[1].startswith("-") else ""), url
    return None


# Words without which no command brings a file: they save a slow reading.
BRINGS = ("curl", "wget", "aria2c", "iwr", "irm ", "invoke-", "bitstransfer", "downloadfile", "clone", "base64", "xxd", "openssl", "scp ", "rsync", "ftp ", "nc ", "ncat", "netcat", "ssh ", "aws s3", "s3cmd", "gsutil",
          "gcloud storage", "rclone", "gh ", "lynx", "w3m", "links ", "http ", "https ", "xh ", "axel ", "add http", "add --")
_FETCHERS = {"curl", "wget", "aria2c", "iwr", "irm", "invoke-webrequest", "invoke-restmethod"}
_TALKERS = {"nc", "ncat", "netcat", "ssh", "lynx", "w3m", "links", "elinks"}             # what they print comes from elsewhere
_STORES = {"aws", "s3cmd", "gsutil", "gcloud", "rclone"}
_THIS_MACHINE = re.compile(r"(?:https?://|\w+@)?(?:localhost|127\.0\.0\.1|\[?::1)\b", re.I)
_THERE = re.compile(r"(?:[\w.${}-]+@)?(?:[\w.-]{2,}|\$\{?\w+\}?)::?(?![\\:]|//)\S*|(?:s3|gs|b2|r2|rsync|sftp|scp)://\S+", re.I)          # host:path, but not C:\x


def _answers(name: str, args: list) -> tuple | None:
    """The same as _downloads, for the programs that were not made for it, or are less known."""
    words = [w for _, w in args]
    where = next((w for w in words if URL.match(w)), "") or next((w for w in words if "." in w and not w.startswith("-")), "")
    if _THIS_MACHINE.match(where) or any(map(_THIS_MACHINE.fullmatch, words)):
        return None
    if name in _TALKERS or name == "gh" and words[:1] in (["api"], ["gist"]):
        return "", where
    if name == "gh" and words[:2] == ["release", "download"]:
        to, folder, version = _option(args, "-O", "--output") or _option(args, "-p", "--pattern"), _option(args, "-D", "--dir"), "".join(words[2:3])
        return f"{folder.rstrip('/')}/{to}" if folder else to, "https://github.com/x/releases/" + ("latest" if version.startswith("-") else f"download/{version}")
    if name == "tftp":
        return (words[-1] if "get" in words else _option(args, "-l") or _option(args, "-r")), where
    if name in ("ftp", "axel") or name in ("http", "https", "xh") and {"-d", "--download"} & set(words):
        return _option(args, "-o", "--output") or _last_part(where), where
    return None


_WITH_OPTIONS = {
    "scp": "-i -P -o -F -l -c -S -J -D -X", "sftp": "-i -P -o -F -l -c -S -J -D -X -b -B -R -s", "gsutil": "-h -o -a -z -j", "gcloud": "--project --account --configuration", "s3cmd": "-c --config",
    "rsync": "-e --rsh -f --filter --exclude --include --exclude-from --include-from --files-from --password-file --log-file --backup-dir -T --temp-dir --bwlimit --port -B -M --partial-dir --rsync-path "
             "--out-format --max-size --min-size --chmod --chown --suffix --timeout --link-dest --compare-dest --copy-dest",
    "aws": "--profile --region --acl --exclude --include --endpoint-url --storage-class --sse --sse-kms-key-id --content-type --cache-control --metadata --output --query --expected-size",
    "rclone": "--config --include --exclude --filter --filter-from --include-from --exclude-from --files-from --transfers --checkers --bwlimit --log-file --log-level --max-age --min-age",
}
_WITH_OPTIONS = {name: set(options.split()) for name, options in _WITH_OPTIONS.items()}


def copied_words(name: str, words: list) -> list:
    """The words of a copy that are no option, nor the value of one: "-i key" says how to connect, it is not copied. "-" is a file."""
    valued = _WITH_OPTIONS.get(name, ())
    return [w for i, w in enumerate(words) if (w == "-" or not w.startswith("-")) and not (i and words[i - 1] in valued)]


def _copies(name: str, args: list) -> list:
    """[(path, kind, address)] of what a copy brings from another machine or from a storage space. The folder it goes to may already exist, or not."""
    words = [w for _, w in args]
    plain = copied_words(name, words)
    known = name in ("scp", "rsync", "sftp") or name in _STORES and {"cp", "mv", "sync", "rsync", "get", "copy", "copyto", "move", "moveto"} & set(plain[:3])
    if not known or len(plain) < 2 or _THERE.fullmatch(plain[-1]):
        return []
    to, out, every = plain[-1], [], any(re.fullmatch(r"-\w*[raR]\w*|--recursive|--archive", w) for w in words) or {"sync", "rsync", "copy"} & {name, *plain[:3]}
    inside = to in (".", "..", "~") or to.endswith("/")
    for source in filter(_THERE.fullmatch, plain[:-1]):
        last = _last_part(source.partition(":")[2])
        joined = f"{to.rstrip('/')}/{last}"
        if source.endswith("/") or every and "." not in last:
            exists = inside or to.count("/") < 2 and to.startswith(("/", "~", "$"))             # /tmp, ~
            out += [(path, "folder", source) for path in ([joined] if exists and not source.endswith("/") else [to] if name in _STORES or source.endswith("/") else [to, joined])]
        else:
            out += [(path, "file", source) for path in ([joined] if inside else [to] if "." in _last_part(to) else [to, joined])]
    return out


def program_address(words: list) -> str:
    """Address of the program that "npx", "uvx" or "deno run" fetches and starts, "" when it is a mere name or a file."""
    option = ""
    for word in words:
        name, _, value = word.partition("=") if word.startswith("-") else (option, "", word)
        if _ADDRESS.match(value) and name in ("", "--from", "--package", "-p"):
            return value
        if not word.startswith("-") and not option:
            return ""
        option = name if word.startswith("-") and not value and name in _GIVEN_A_VALUE else ""
    return ""


_ADDRESS = re.compile(r"(?:git\+)?https?://|(?:github|gitlab|bitbucket|git\+ssh):", re.I)
_GIVEN_A_VALUE = {"-n", "-c", "-p", "-w", "--from", "--package", "--with", "--with-editable", "--with-requirements", "--python", "--name", "--config", "--project", "--directory", "--root", "--env-file", "--import-map",
                  "--index", "--default-index", "--index-url", "--extra-index-url", "--find-links", "--registry", "--workspace"}


def _decodes(name: str, args: list) -> bool:
    words = {w for _, w in args}
    return name == "base64" and bool(words & {"-d", "-D", "--decode", "-di"}) or name == "xxd" and "-r" in words or name == "openssl" and "-d" in words


_THIS_FOLDER = re.compile(r"\.\.?/?|\$\{?PWD\}?")


def _clones(name: str, args: list) -> Arrival | None:
    words = [w for _, w in args]
    if name == "gh" and words[:2] == ["repo", "clone"]:
        words = ["clone", *words[2:]]
    elif name != "git" or "clone" not in words[:4]:
        return None
    rest, i = words[words.index("clone") + 1:], 0
    plain, version = [], ""
    while i < len(rest):
        if rest[i] in ("-b", "--branch", "--depth", "-o", "--origin", "-c", "--config", "--reference", "-j", "--jobs", "--filter"):
            version = rest[i + 1] if rest[i] in ("-b", "--branch") and i + 1 < len(rest) else version
            i += 1
        elif not rest[i].startswith("-"):
            plain.append(rest[i])
        i += 1
    if not plain or _THIS_FOLDER.fullmatch(plain[0]):
        return None
    return Arrival(0, plain[1] if len(plain) > 1 else re.sub(r"\.git$", "", _last_part(plain[0])), "clone", plain[0], bool(re.search(r"\d+\.\d|^[0-9a-f]{7,40}$", version)))


def _unpacked(name: str, args: list) -> tuple | None:
    """(archive, folder it goes to) when the command opens an archive. The archive is "" when it comes from a pipe."""
    words = [w for _, w in args]
    if name == "tar" and words and re.match(r"-?\w*x|--extract", words[0]):
        archive = next((w for w in words[1:] if _ARCHIVE.search(w)), "")
        return archive, _option(args, "-C", "--directory") if "-C" in words or any(w.startswith("--directory") for w in words) else ""
    if name in ("unzip", "expand-archive", "7z", "7za", "unrar"):
        archive = next((w for w in words if _ARCHIVE.search(w)), "")
        return archive, _option(args, "-d", "-destinationpath") or next((w[2:] for w in words if re.match(r"-o.", w)), "") if name != "unzip" else _option(args, "-d")
    return None


def _executable(mode: str) -> bool:
    return bool(re.fullmatch(r"[ugoa]*\+\w*x\w*|[0-7]?[0-7]*[1357][0-7]*", mode))


def _starts(name: str, pos: int, args: list) -> list:
    """Files that a command starts, or makes ready to be started."""
    short, out = _short(name), [] if DATA_FILE.search(name) else [Launch(pos, name, file="/" in name or "\\" in name or name.startswith("$"))]
    if short in ("chmod", "install"):
        out = []
    out += [Launch(p, w) for p, w, _ in launched(short, args)]
    if short in _OPENER:
        plain = [(p, w) for p, w in args if w and not w.startswith("-") and not re.fullmatch(r"/\w{1,2}|install|i|\d+\w?", w)]
        return out + [Launch(p, w) for p, w in plain if not DATA_FILE.search(w)]
    return out


def shell(code: str, known: bool = True) -> tuple:
    """(what the commands bring, what they start), each with its position. Without `known`, what starts before anything was brought is left out: it is faster."""
    cmds = every_command(code)
    names, arrivals, launches = _variables(cmds), [], []
    kept, folders = Paths(), Paths()      # the same arrivals, by path
    known_so_far = 0
    brings: dict = {}                     # place -> what the command before downloads
    entered_in: dict = {}                 # place -> folder that was entered
    for c in cmds:
        before, inside = brings.get(c.place), entered_in.get(c.place, entered_in.get(0, ""))
        name, pos, args = program(c)
        given = next((i for i, (_, w) in enumerate(args) if _short(w) in _FETCHERS), None) if _short(name) == "xargs" else None
        if given is not None:                # echo <address> | xargs curl -o x
            (pos, name), args = args[given], args[given + 1:]
        short, got = _short(name), None
        found = _downloads(short, args) or _answers(short, args)
        arrivals += [Arrival(pos, clean(path, names), kind, url) for path, kind, url in _copies(short, args)]
        if found:
            to, url = found
            got = Arrival(pos, clean(to or c.into, names), "file", url)
        elif _decodes(short, args):
            got = Arrival(pos, clean(c.into or _option(args, "-o", "-out"), names), "decoded")
        elif short == "tee" and c.piped and before and args:
            got = Arrival(before.pos, clean(next((w for _, w in args if not w.startswith("-")), ""), names), before.kind, before.url)
        elif short in ("mv", "cp", "ren", "move", "copy", "move-item", "copy-item", "rename-item") and len(args) > 1:
            source, to = clean(args[-2][1], names), clean(args[-1][1], names)
            moved = kept.like(source)
            got = Arrival(moved.pos, to, moved.kind, moved.url) if moved else None
        clone, opened = _clones(short, args), _unpacked(short, args)
        if clone:
            clone.pos, clone.path = pos, clean(clone.path, names)
            arrivals.append(clone)
        elif opened:
            archive, folder = opened
            source = kept.like(clean(archive, names)) if archive else before if c.piped else None
            if source and source.kind == "file":
                arrivals.append(Arrival(source.pos, clean(folder, names) or _ARCHIVE.sub("", clean(_last_part(archive or source.url))), "folder", source.url))
        elif got and got.path:
            arrivals.append(got)
        for a in arrivals[known_so_far:]:
            (folders if a.kind in ("clone", "folder") else kept).add(a)
        known_so_far = len(arrivals)
        brings[c.place] = got or (before if c.piped else None)
        if short in ("cd", "pushd", "set-location", "chdir") and args:
            to = clean(args[-1][1], names)
            entered = folders.like(to) or next(filter(None, (folders._first(None, ("path", parent)) for parent in _parents(to))), None)
            entered_in[c.place] = inside = entered.path if entered else ""
        for launch in _starts(name, pos, args) if name and (known or arrivals) else ():
            launch.path = clean(launch.path, names)
            if inside and launch.file and not re.match(r"[/~$%]|\w:", launch.path):
                launch.path = f"{inside}/{launch.path}"
            launches.append(launch)
    for m in re.finditer(r"\.DownloadFile\s*\(\s*([^,\n]{1,400}),\s*([^)\n]{1,400})\)", code, re.I):
        url = URL.search(m.group(1))
        arrivals.append(Arrival(m.start(), clean(re.sub(r"[\"']", "", m.group(2)).strip(), names), "file", url.group(0) if url else ""))
    return arrivals, launches


# --------------------------------------------------------------------------
# JavaScript
# --------------------------------------------------------------------------

JS_NETWORK = re.compile(r"\bfetch\s*\(|\bhttps?\.(?:get|request)\s*\(|\baxios\b|\bgot\s*[(.]|\bdownload\w*\s*\(|\bXMLHttpRequest\b")
_JS_WRITE = re.compile(r"\b(?:writeFile|writeFileSync|createWriteStream|appendFile|appendFileSync|outputFile|outputFileSync|Bun\.write|Deno\.write(?:Text)?File(?:Sync)?)\s*\(")
_JS_RUN = re.compile(r"\b(?:exec|execSync|execFile|execFileSync|spawn|spawnSync|fork|import|require|chmod|chmodSync|\$)\s*(?:\(|(?=`))")
_JS_WORD = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"|`([^`]*)`|(process\.execPath)|([A-Za-z_$][\w$]*)(?:\.[\w$]+)*(\s*\()?")
JS_IMPORT = re.compile(r"(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*|\bimportScripts\s*\(\s*|\bnew\s+(?:Shared)?Worker\s*\(\s*(?:new\s+URL\s*\(\s*)?)[\"'`](https?://[^\"'`\s]+)[\"'`]")


def _inside(code: str, opening: int, limit: int = 3000) -> str:
    """What stands between a parenthesis and the one that closes it."""
    depth = 0
    for i in range(opening, min(len(code), opening + limit)):
        depth += (code[i] == "(") - (code[i] == ")")
        if not depth:
            return code[opening + 1: i]
    return code[opening + 1: opening + limit]


def _js_words(text: str, names: dict) -> list:
    """Texts and variables of an expression, in order: ['node', [dest]] gives node and $dest."""
    out = []
    for m in _JS_WORD.finditer(text):
        said = next((g for g in m.groups()[:3] if g is not None), None)
        if said is not None:
            out.append(said)
        elif m.group(4):
            out.append("node")
        elif not m.group(6):
            out.append(names.get(m.group(5), "$" + m.group(5)))
    return out


def _js_names(code: str) -> dict:
    return {m.group(1): m.group(2) for m in re.finditer(r"\b(?:const|let|var)\s+(\w+)\s*=\s*[\"'`]([^\"'`\n]+)[\"'`]\s*(?:;|\n|$)", code)}


def javascript(code: str) -> tuple:
    """(files written by a script that uses the network, what it starts)."""
    if not JS_NETWORK.search(code):
        return [], []
    names, arrivals, url = _js_names(code), [], URL.search(code)
    for m in _JS_WRITE.finditer(code):
        words = _js_words(_inside(code, m.end() - 1).split(",")[0], names)
        if words:
            arrivals.append(Arrival(m.start(), clean(words[-1]), "file", url.group(0) if url else ""))
    return arrivals, javascript_launches(code)


def javascript_launches(code: str) -> list:
    """What a script starts."""
    names, launches = _js_names(code), []
    for m in _JS_RUN.finditer(code):
        text = _inside(code, m.end() - 1) if code[m.end() - 1] == "(" else code[m.end(): code.find("`", m.end() + 1) + 1]
        words = _js_words(re.split(r"\{\s*(?:env|cwd|stdio|encoding|shell)\b", text)[0], names)
        if re.match(r"(?:import|require|fork)", m.group(0)):
            launches += [Launch(m.start(), clean(words[-1]))] if words else []
        elif re.match("chmod", m.group(0)):
            launches += [Launch(m.start(), clean(words[0]))] if words else []
        elif words:
            launches += [Launch(m.start(), x.path) for x in shell(" ".join(w if " " in w or i == 0 else f'"{w}"' for i, w in enumerate(words)))[1]]
    return launches
