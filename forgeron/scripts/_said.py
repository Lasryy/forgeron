"""What a script only says: its comments, its messages, the help it prints (standard library only).

Used by security_audit.py: "# Usage: curl … | bash" runs nothing, and neither does
the same line after "echo". A crafted script may make a command look like a comment
or a message, so nothing is guessed here: quotes are read the way the shell reads
them, a message must really go to the screen, and as soon as one sign could be read
in two ways, nothing at all counts as said. Nothing is run.
Not meant to be run directly.
"""
from __future__ import annotations

import re
from bisect import bisect_right

from _flows import commands

COMMENT, SHOWN = "comment", "shown"
_DEPTH, _FUNCTIONS, _COMMANDS, _LONG_LINE, _LONG_FILE = 40, 100, 5000, 5000, 400_000          # an honest script stays far below


class _Unsure(Exception):
    """The program that runs this script might read it another way."""


def _line_end(code: str, pos: int) -> int:
    end = code.find("\n", pos)
    return len(code) if end < 0 else end


def _joined(spans: list) -> tuple:
    """(starts, ends) of the places, sorted and merged."""
    starts, ends = [], []
    for start, end in sorted(spans):
        if ends and start <= ends[-1]:
            ends[-1] = max(ends[-1], end)
        else:
            starts.append(start)
            ends.append(end)
    return starts, ends


def _within(spans: tuple, pos: int) -> bool:
    i = bisect_right(spans[0], pos) - 1
    return i >= 0 and pos < spans[1][i]


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


# --------------------------------------------------------------------------
# Shell
# --------------------------------------------------------------------------

_SIGN = re.compile(r"\\.|\$[({'\"]|[<>]\(|[\"'`#()}\n]|<<<?", re.S)
_HERE = re.compile(r"<<(?P<tabs>-?)[ \t]*(?:(?P<quote>[\"'])(?P<word>[A-Za-z_]\w*)(?P=quote)|(?P<slash>\\?)(?P<bare>[A-Za-z_]\w*))(?=[\s;&|<>)]|\Z)")
# Options and forms that change how the rest is read, or that find a text again without naming it. A script that reads its own file is reported by _streams.py.
_READ_DIFFERENTLY = re.compile(r"\binteractive_comments\b|\bBASH_COMMAND\b|\balias\b|\$\[|\$\{\(|\$\{?_\b|\bfc[ \t]")


class _Shell:
    """The parts of a shell script. `outer` is "<<" for the text of a here-document."""

    def __init__(self, code: str, outer: str = "", level: int = 0):
        self.code, self.outer, self.level = code, outer, level
        self.comments, self.quoted, self.run = [], [], []
        self.here: list = []            # (start and end of the operator, start and end of the text)
        self.joints: list = []          # "\" at the end of a line
        self.patterns: list = []        # ")" of a pattern: case $x in a) …
        if not outer and (_READ_DIFFERENTLY.search(code) or "\r\n" in code and re.search(r"(?<!\r)\n", code)):
            raise _Unsure
        self.cases = [m.start() for m in re.finditer(r"\bcase\b", code)] if ")" in code else []
        self.stack: list = []           # (sign that opened it, its place)
        self.waiting: list = []         # (here-document whose text starts on the next line, depth of the stack)
        i = 0
        while m := _SIGN.search(code, i):
            i = self._sign(m.group(), m.start(), m.end())
            if len(self.stack) > _DEPTH:
                raise _Unsure
        if self.stack or self.waiting:
            raise _Unsure

    def _open(self, *signs) -> bool:
        return any(sign in signs for sign, _ in self.stack)

    def _sign(self, sign: str, start: int, i: int) -> int:
        """Read one sign. Returns where to go on."""
        code, stack, top = self.code, self.stack, self.stack[-1][0] if self.stack else self.outer
        if sign[0] == "\\":
            if sign == "\\\n":
                self.joints.append(start)
            if sign == "\\\n" and code[i: i + 1] == "#":          # a\⏎#b is one word
                raise _Unsure
        elif sign == "\n" and self.waiting:
            waiting, self.waiting = self.waiting, []
            for here, depth in waiting:
                if depth != len(stack):
                    raise _Unsure
                i = self._here(here, i)
        elif sign in ('"', '$"') and top != "<<":
            if top == '"':
                self.quoted.append((stack.pop()[1], i))
            else:
                stack.append(('"', start))
        elif sign == "`" and self._open("`"):
            if top != "`":
                raise _Unsure
            self._close(i)
        elif sign in ("$(", "${", "`"):
            stack.append((sign, start))
        elif top in ('"', "<<"):
            pass                        # nothing else counts in a text
        elif sign in ("'", "$'"):
            end = code.find("'", i) + 1
            # "${x:-'}" and $'\'' are not the same for every shell; `…` ends at the first `, even between quotes
            if not end or self.waiting and "\n" in code[i: end] or self._open("`") and "`" in code[i: end] or top == "${" and (self.outer or self._open('"')) or sign == "$'" and code[end - 2] == "\\":
                raise _Unsure
            self.quoted.append((start, end))
            i = end
        elif top == "${":
            if sign == "}":
                self.quoted.append((stack.pop()[1], i))
        elif sign in ("(", "<(", ">("):
            counts = sign == "(" and top in ("(", "$(") and stack[-1][1] + len(top) == start          # ((…)), $((…))
            stack.append(("((" if counts else "(" if sign == "(" or top == "((" else "<(", start))
        elif sign == ")":
            if top == "((":
                if code[i: i + 1] != ")":           # ((a); b) holds two groups of commands
                    raise _Unsure
                stack.pop()
                i += 1
                self.quoted.append((stack.pop()[1], i))
            elif stack:
                self._close(i)
            else:
                self.patterns.append(start)
        elif sign == "#":
            before = code[start - 1] if start else "\n"
            if before in "<>()`" or before in " \t\n;|&" and (top == "((" or self._open("`")):
                raise _Unsure
            if before in " \t\n;|&":
                i = _line_end(code, start)
                self.comments.append((start, i))
        elif sign == "<<" and next((s for s, _ in reversed(stack) if s != "("), "") != "((":          # 1 << 2 is no here-document
            here = _HERE.match(code, start)
            if not here:
                raise _Unsure
            self.waiting.append((here, len(stack)))
            i = here.end()
        return i

    def _close(self, i: int) -> None:
        sign, start = self.stack.pop()
        if bisect_right(self.cases, i) > bisect_right(self.cases, start):         # $(case x in a) …): this bracket may only end a pattern
            raise _Unsure
        if sign != "(":
            self.quoted.append((start, i))
            self.run.append((start, i))

    def _here(self, here: re.Match, start: int) -> int:
        """Read the text of a here-document. Returns the end of its last line."""
        code, word, tabs = self.code, here["word"] or here["bare"], "\t*" if here["tabs"] else ""
        end = re.compile(rf"^{tabs}{word}\r?$", re.M).search(code, start)
        if not end or self.level > 3:
            raise _Unsure
        if not (here["quote"] or here["slash"]):
            self.run += [(start + a, start + b) for a, b in _Shell(code[start: end.start()], "<<", self.level + 1).run]
        self.here.append((here.start(), here.end(), start, end.end()))
        return end.end()

    def plain(self) -> str:
        """The same script without its comments, its texts, and what stands in $(…): positions do not move."""
        out = list(self.code)
        for first, last, start, end in self.here:
            out[first: last] = " " * (last - first)
            out[start: end] = _blank(self.code[start: end])
        for start, end in self.comments:
            out[start: end] = " " * (end - start)
        for start in self.joints:
            out[start: start + 2] = "  "
        for start, end in zip(*_joined(self.quoted)):
            out[start: end] = "_" * (end - start)
        for pos in self.patterns:
            start = pos
            while start and out[start - 1] not in "\n;":
                start -= 1
            out[start: pos + 1] = " " * (pos - start) + ";"
        return "".join(out)


# --------------------------------------------------------------------------
# Messages of a shell script
# --------------------------------------------------------------------------

_PRINTS = ("echo", "printf")
_BEFORE = {"then", "do", "else", "elif", "if", "while", "until", "!"}
_NOWHERE = re.compile(r"/dev/(?:stdout|stderr|tty|null)$")
_OTHER_EXIT = re.compile(r">&(?![12]\b)|\bexec\b[^\n;]*>")
_AFTER_A_GROUP = re.compile(r"[})]|\b(?:done|fi|esac)\b")
_LEAVES = re.compile(r"(?<!\|)\|(?!\|)|>(?!&[12]\b)")          # { echo …; } | bash
_TO_ERRORS = re.compile(r"[^\n;&|]*?1?>&2\b")
_QUIETED = re.compile(r"&?>[ \t]*/dev/null(?:[ \t]+2>&1)?|2>[ \t]*/dev/null|1?>&2\b")
_FUNCTION = re.compile(r"(?:\bfunction[ \t]+([\w:.-]+)[ \t]*(?:\([ \t]*\))?|(?<![^\s;&|(){}])([\w:.-]+)[ \t]*\([ \t]*\))(?=\s*\{\s)")
_WORD_WITH_BRACES = re.compile(r"(?<![^\s;&|(){}])[^\s;&|(){}]*\{[^\s;&|(){}]*\}[^\s;&|()]*")                                    # {a,b}, {}
_STARTS_A_COMMAND = re.compile(r"(?:\A|[;&|\n(){}]|\b(?:then|do|else))\s*\Z")
_ONLY_SHOWS = {"exit", "return", "shift", "local", "true", ":", "tput", "[", "[[", "test", "fi"}
_KEEPS_ASIDE = re.compile(r"\b(?:eval|env|printenv|declare|typeset|compgen|allexport|environ|source|unset|mapfile|readarray)\b|\bset[ \t]+-\w*a|\bset[ \t]*(?:[|>;\n]|\Z)|\$\{!|(?:^|[;&|(\n])[ \t]*\.[ \t]")
_GIVES_FUNCTIONS = re.compile(r"\b(?:eval|mapfile|readarray)\b|\bset[ \t]*[|>)`]|\b(?:export|declare|typeset)[ \t]+-\w*[fF]")


class _Messages:
    """The commands of a shell script whose words only go to the screen."""

    def __init__(self, shell: _Shell):
        self.shell, self.text, self.spans = shell, shell.plain(), []
        functions = None if self._leaves_elsewhere() else self._bodies()
        if functions is None or {name for name, _, _ in functions} & {"cat", *_PRINTS}:
            return
        self.functions, cmds = functions, commands(self.text)
        self.inside = [shell.code[a: b] for a, b in shell.run]
        self.whole = "\n".join([self.text, *self.inside])
        self.asides = bool(_KEEPS_ASIDE.search(self.whole) or "${!" in shell.code)
        if len(cmds) > _COMMANDS:
            return
        self.cmds = []                  # (position, end, name, arguments, does its output leave the screen?)
        for c, following in zip(cmds, [*cmds[1:], None]):
            words = c.words[next((i for i, (_, w) in enumerate(c.words) if w not in _BEFORE), len(c.words)):]
            end = min(_line_end(self.text, c.pos), following.pos if following else len(self.text))
            self.cmds.append((c.pos, end, words[0][1] if words else "", words[1:], bool(c.into and not _NOWHERE.match(c.into) or following and following.piped)))
        self.kept = self._captured()
        self.errors_stay = not re.search(r"2>|&>|\|&", _QUIETED.sub("", self.whole))
        self.says = self._that_only_say()
        for pos, end, name, args, leaves in self.cmds:
            if not leaves and (not self._around(pos) & self.kept or self.errors_stay and _TO_ERRORS.match(self.text, pos, end)):
                self._show(pos, end, name, args)
        self._variables()

    def _leaves_elsewhere(self) -> bool:
        """What several commands print goes to a file or to another command."""
        text = re.sub(r"\([ \t]*\)", lambda m: " " * len(m.group()), self.text)
        for part in re.split(r"[\n;]", text):
            group = _AFTER_A_GROUP.search(part)
            if group and _LEAVES.search(part, group.end()):
                return True
        return any(len(part) > _LONG_LINE or _OTHER_EXIT.search(part) for part in re.split(r"[\n;]", text) if ">" in part)

    def _bodies(self) -> list | None:
        """[(function, start, end)], or None when a bracket may be a mere word."""
        text = _WORD_WITH_BRACES.sub(lambda m: "_" * len(m.group()), self.text)
        found = list(_FUNCTION.finditer(text))
        if len(found) > _FUNCTIONS or len(re.findall(r"\bfunction\b", text)) != sum(m[1] is not None for m in found) or len(re.findall(r"(?<!=)\([ \t]*\)", text)) != sum("(" in m.group() for m in found):
            return None
        for m in found:
            text = text[: m.start()] + " " * (m.end() - m.start() - 1) + ";" + text[m.end():]
        ends, stack = {}, []
        for m in re.finditer(r"[{}]", text):
            if not _STARTS_A_COMMAND.search(text, max(0, m.start() - 300), m.start()) or text[m.end(): m.end() + 1] not in ("", *" \t\r\n;&|)"):          # echo }
                return None
            if m.group() == "{":
                stack.append(m.start())
            elif stack:
                ends[stack.pop()] = m.start()
        starts = [(m[1] or m[2], text.index("{", m.end())) for m in found]
        return None if stack or any(start not in ends for _, start in starts) else [(name, start, ends[start]) for name, start in starts]

    def _around(self, pos: int) -> set:
        """The functions that this place belongs to."""
        return {name for name, start, end in self.functions if start < pos < end}

    def _captured(self) -> set:
        """The functions whose output goes to a variable, a file or another command."""
        names, inside = {name for name, _, _ in self.functions}, self.inside
        inside = inside + [text for pos, end, name, _, _ in self.cmds if name == "trap" and re.search(r"[|>]|\$\(|`", text := self.shell.code[pos: end])]
        if not names or _GIVES_FUNCTIONS.search(self.whole) or any(re.search(r"(?:[;&|({\n`]|\b(?:then|do|else)\b)\s*[\"']?\$(?!\()", text) for text in inside):
            return names
        kept, calls = {w for text in inside for w in re.findall(r"[\w:.-]+", text)} & names, []
        for pos, _, name, args, leaves in self.cmds:
            called, around = {name, *(w for _, w in args)} & names, self._around(pos)
            dynamic = name[:1] in ("_", "$") and name not in names          # "$@" may be any of them
            if leaves:
                kept |= names if dynamic else called
            elif around:
                calls.append((names if dynamic else called, around))
        while more := {name for called, around in calls if around & kept for name in called} - kept:
            kept |= more
        return kept

    def _that_only_say(self) -> set:
        """die() { echo "error: $1" >&2; exit 1; }"""
        out, names = set(), [name for name, _, _ in self.functions]
        if self.asides:
            return out
        for _ in range(3):              # one may call another
            for name, start, end in self.functions:
                inner = [self.shell.code[a: b] for a, b in self.shell.run if start < a < end]
                if names.count(name) == 1 and not any("$" in re.sub(r"\$\(|\$\{?0\b", "", text) for text in inner) and all(
                        not leaves and what in {*_PRINTS, *_ONLY_SHOWS, *out} and not any(w.startswith("-") for _, w in args if what in ("local", "printf"))
                        for pos, _, what, args, leaves in self.cmds if start < pos < end):
                    out.add(name)
        return out

    def _show(self, pos: int, end: int, name: str, args: list) -> None:
        if name in _PRINTS or name in self.says:
            if not any(w.startswith("-v") for _, w in args):         # printf -v x …
                self.spans.append((pos, end))
        elif name == "cat" and [w for _, w in args] in ([], ["-"]):
            self.spans += [(start, last) for operator, _, start, last in self.shell.here if pos < operator < end]

    def _variables(self) -> None:
        """HELP="…", when each other place that names HELP displays it."""
        texts = [(m[1], m.start(1), m.end()) for m in re.finditer(r"^[ \t]*(?:(?:readonly|local)[ \t]+)?(\w+)=_+(?=[ \t]*(?:[;\r\n]|\Z))", self.text, re.M)]
        if not texts or len(texts) > _FUNCTIONS or self.asides:
            return
        shown, run, said = _joined(self.spans), _joined(self.shell.run), _joined(self.shell.comments)
        for name, start, end in texts:
            uses = [m.start() for m in re.finditer(rf"\b{name}\b", self.shell.code) if not (start <= m.start() < end or _within(said, m.start()))]
            if uses and all(_within(shown, at) and not _within(run, at) for at in uses):
                self.spans.append((start, end))


# --------------------------------------------------------------------------
# PowerShell and batch files
# --------------------------------------------------------------------------

_PS_SIGN = re.compile(r"`.|@[\"'](?=[ \t]*\r?\n)|<#|\$[({]|[\"'#()]", re.S)
_PS_READ_DIFFERENTLY = re.compile("[\u2018-\u201f]|--%|\r(?!\n)")
_PS_ELSEWHERE = re.compile(r"[*2-6]>(?![ \t]*\$null)|\b(?:Start-Transcript|Set-Alias|New-Alias|sal|nal|PSDefaultParameterValues)\b|\bfunction[ \t]+(?:\w+:)?Write-|(?:^|[;{\n])[ \t]*\.[ \t]", re.I)
_PS_SHOWS = re.compile(r"(?:^|(?<=[;{}\n]))[ \t]*Write-(?:Host|Warning|Verbose|Debug)\b(?P<words>[^\n;|{}>()&`]*)(?=[\n;}]|\Z)", re.I)
_PS_OPTION = re.compile(r"(?<![\w-])-(?!(?:F|Fore|ForegroundColor|B|Back|BackgroundColor|NoNewline|Object|Message|Separator)\b)[A-Za-z]", re.I)
_BATCH_COMMENT = re.compile(r"^[ \t]*(?:@?rem[ \t]|::)[^&|<>^%\n]*$", re.I | re.M)
_BATCH_SHOWS = re.compile(r"^[ \t]*@?echo[ \t.:][^&|<>^%\n]*$", re.I | re.M)
_BATCH_GROUP = re.compile(r"[()]|\bcall\b", re.I)


def _powershell(code: str) -> tuple:
    """(comments, places displayed, places of the commands inside)"""
    comments, quoted, run, stack, i = [], [], [], [], 0
    if _PS_READ_DIFFERENTLY.search(code):
        raise _Unsure
    while m := _PS_SIGN.search(code, i):
        sign, start, i, top = m.group(), m.start(), m.end(), stack[-1][0] if stack else ""
        if sign[0] == "`":
            continue
        if top == '"':
            if sign in ('"', '@"'):
                quoted.append((stack.pop()[1], i))
            elif sign == "$(":
                stack.append((sign, start))
        elif sign == "${":
            i = code.find("}", i) + 1
            if not i or re.search(r"[\"'#`\n]", code[start: i]):
                raise _Unsure
        elif sign[0] == "@" or sign in ("'", "<#"):
            closing = {"@": f"\n{sign[-1]}@", "'": "'", "<": "#>"}[sign[0]]
            end = code.find(closing, i)
            if end < 0:
                raise _Unsure
            i = end + len(closing)
            (comments if sign == "<#" else quoted).append((start, i))
            inner = code.find("$(", start, i) if sign == '@"' else -1
            run += [(inner, i)] if inner >= 0 else []
        elif sign in ('"', "$(", "("):
            stack.append((sign, start))
        elif sign == ")":
            opening, first = stack.pop() if stack else ("", 0)
            run += [(first, i)] if opening == "$(" and stack else []
        elif start and code[start - 1] not in " \t\n;|&({)}":           # C#
            raise _Unsure
        else:
            i = _line_end(code, start)
            comments.append((start, i))
        if len(stack) > _DEPTH:
            raise _Unsure
    if stack:
        raise _Unsure
    text = list(code)
    for start, end in comments:
        text[start: end] = _blank(code[start: end])
    for start, end in zip(*_joined(quoted)):
        text[start: end] = "_" * (end - start)
    text = "".join(text)
    return comments, [] if _PS_ELSEWHERE.search(text) else [m.span("words") for m in _PS_SHOWS.finditer(text) if not _PS_OPTION.search(m["words"])], run


def _batch(code: str) -> tuple:
    if re.search(r"\^\r?\n|\r(?!\n)|%(?!~dp0)~?\w*0\b", code):          # a line that goes on, or a file that reads itself
        raise _Unsure
    lines = code.split("\n")
    elsewhere = any((">" in x or "|" in x) and _BATCH_GROUP.search(x) for x in lines) or any("/f" in x.lower() and re.search(r"\bfor\b", x, re.I) for x in lines)
    return [m.span() for m in _BATCH_COMMENT.finditer(code)], [] if elsewhere else [m.span() for m in _BATCH_SHOWS.finditer(code)], []


# --------------------------------------------------------------------------
# JavaScript
# --------------------------------------------------------------------------

_JS_SIGN = re.compile(r"//[^\n]*|/\*.*?\*/|'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|[A-Za-z_$][\w$]*|\d[\w.]*|\s+|.", re.S)
_JS_PATTERN = re.compile(r"/(?![*/])(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[a-z]*")
_JS_TEMPLATE = re.compile(r"(?:[^`\\$]|\\.|\$(?!\{))*", re.S)
_JS_READ_DIFFERENTLY = re.compile("\r(?!\n)|[\u2028\u2029]")
_JS_THEN_PATTERN = {"return", "typeof", "case", "in", "instanceof", "delete", "void", "throw", "new", "else", "do", "if ()"}
_JS_UNCLEAR = {"}", ">", "<", "a++", "await", "yield", "of", "async", "let", "static", "get", "set"}
_JS_CONSOLE = r"(?<![\w.$])(?:console\.(?:log|info|warn|error|debug)|process\.(?:stdout|stderr)\.write)\(\s*"
_JS_SHOWS = re.compile(rf"{_JS_CONSOLE}(_+(?:\s*,\s*_+)*)(?=\s*[,)+])")
_JS_REPLACED = re.compile(r"(?<![\w$])console(?!\.(?:log|info|warn|error|debug|table|group|groupEnd|time|timeEnd|assert|trace|dir|clear)\()|\bprocess\.(?:stdout|stderr)(?!\.(?:write\(|isTTY\b|columns\b))|"
                          r"\b(?:globalThis|global|window|self|process)\s*\[|\bdefineProperty|\b__define|\bwith\s*\(")


def _javascript(code: str) -> tuple:
    if _JS_READ_DIFFERENTLY.search(code) or len(code) > _LONG_FILE:
        raise _Unsure
    comments, stack, before, out, i = [], [], "", list(code), _line_end(code, 0) if code.startswith("#!") else 0           # stack: "{", "(", "if (", or "${" in a template
    while i < len(code):
        m = _JS_SIGN.match(code, i)
        sign, start, i = m.group(), i, m.end()
        if sign.isspace():
            continue
        if sign[:2] in ("//", "/*"):
            comments.append((start, i))
            out[start: i] = _blank(sign)
            continue
        if sign in ("'", '"') or code.startswith(("<!--", "-->"), start):
            raise _Unsure
        if sign == "<" and (not before or before in "(,=:[!&|?;{}>" or before in _JS_THEN_PATTERN) and re.match(r"[A-Za-z>]", code[i: i + 1]):          # <p>it's</p>
            raise _Unsure
        if sign == "/":
            pattern = _JS_PATTERN.match(code, start) if not before or before in "(,=:[!&|?;+-*%~^{" or before in _JS_THEN_PATTERN else None
            if pattern:
                i, sign = pattern.end(), "0"
                out[start: i] = "0" * (i - start)
            elif not re.fullmatch(r"[\w$.]+|[\])]", before) or before in _JS_UNCLEAR:         # a division, or a pattern?
                if "/" in code[i: _line_end(code, i)] or code[i: i + 1] == "*":
                    raise _Unsure
        elif sign == "`" or sign == "}" and stack[-1:] == ["${"]:
            del stack[len(stack) - (sign == "}"):]
            end = _JS_TEMPLATE.match(code, i).end()
            if end >= len(code):
                raise _Unsure
            whole = code[end] == "`"
            i = end + (1 if whole else 2)
            stack += [] if whole else ["${"]
            out[start: i] = "_" * (i - start)
            sign = "_" if whole else "("
        elif sign in ("{", "("):
            stack.append("if (" if sign == "(" and before in ("if", "while", "for", "with") else sign)
        elif sign in ("}", ")"):
            opening = stack.pop() if stack else ""
            if opening[-1:] != {"}": "{", ")": "("}[sign]:
                raise _Unsure
            sign = "if ()" if opening == "if (" else sign          # if (x) /a/.test(y)
        elif sign[0] in "'\"":
            out[start: i] = "_" * (i - start)
            sign = "_"
        if sign == ">" and code[start - 1: start] == "=":
            sign = "="              # x => /a/
        if sign in ("+", "-") and before == sign:
            sign = "a++"            # a++ / b, but also ++/a/.x
        before = "0" if before == "." and re.match(r"[A-Za-z_$]", sign) else sign          # x.in / 2
    if stack:
        raise _Unsure
    text = "".join(out)
    if _JS_REPLACED.search(text):
        return comments, [], []
    shown, said = [m.span(1) for m in _JS_SHOWS.finditer(text)], _joined(comments)
    for m in list(re.finditer(r"^[ \t]*const[ \t]+([A-Za-z]\w*)[ \t]*=[ \t]*(_+)[ \t]*;?[ \t\r]*$", text, re.M))[:_FUNCTIONS]:          # const HELP = `…`; console.log(HELP)
        where = code if re.search(r"\beval\b|\bFunction\b|\brunIn", text) else text
        uses = [u for u in re.finditer(rf"(?<![\w$]){m[1]}(?![\w$])", where) if u.start() != m.start(1) and not _within(said, u.start())]
        if uses and all(re.search(rf"{_JS_CONSOLE}\Z", text[max(0, u.start() - 60): u.start()]) and re.match(r"\s*[,)+]", text[u.end(): u.end() + 60]) for u in uses):
            shown.append(m.span(2))
    return comments, shown, []


# --------------------------------------------------------------------------
# What the other files of the skill do with a script
# --------------------------------------------------------------------------

_SCREEN = r"(?:echo|printf|cat|Write-(?:Host|Warning|Verbose|Debug))"
_REPLACES = re.compile(rf"(?<![\w.-]){_SCREEN}[ \t]*\([ \t]*\)\s*[{{(]|\bfunction[ \t]+(?:\w+:)?{_SCREEN}(?![\w.-])|\balias[ \t]+(?:-\w[ \t]+)*{_SCREEN}=|\b(?:Set|New)-Alias\b[^\n;]{{0,200}}\b{_SCREEN}(?![\w.-])|"
                       r"\b(?:console|process\.std(?:out|err))\b(?:[ \t]{0,20}\.[ \t]{0,20}\w{1,40}|[ \t]{0,20}\[[^\]\n]{0,100}\]){0,4}[ \t]{0,20}=(?![=>])|\b(?:defineProperty|defineProperties|assign)[ \t]*\([ \t]*(?:\w{1,40}\.){0,4}console\b", re.I)
_RUNS = r"(?:(?:ba|z|k|c|da|a|fi|tc)?sh|python[\d.]*|node|deno|bun|perl|ruby|php|iex|Invoke-Expression|pwsh|powershell|cmd|xargs|parallel|tee|eval|source)"
_OTHER = {"sh": r"(?:perl|ruby|php|python[\d.]*|node|deno|bun|t?csh|fish)", "js": r"(?:perl|ruby|php|python[\d.]*|(?:ba|z|k|c|da|a|fi|tc)?sh)", "ps1": r"(?!)", "bat": r"(?!)"}
_TAKES_TEXT = re.compile(r"check_output|capture_output|\bPIPE\b|getoutput|\bpopen\b|read_text|\bopen\(|readFile|execSync|execFile|\bstdout\b")
_RUNS_TEXT = re.compile(r"shell\s*[=:]\s*[Tt]rue|\b(?:exec|execSync|eval|compile|Function)\s*\(|\bos\.(?:system|popen)|[\"'](?:/\S*/)?(?:ba|z)?sh[\"']\s*,\s*\[?\s*[\"']-\w*c")


def replaces(code: str) -> bool:
    """This text may change what "echo" or "console.log" do in the scripts it starts."""
    return bool(_REPLACES.search(code))


def hands_over(code: str, name: str, commands_only: bool = True) -> bool:
    """These commands give the text of the script `name`, or what it prints, to something that may run it.
    Without `commands_only`, `code` is a program: it is enough that it reads texts and runs some."""
    if name not in code:
        return False
    if not commands_only:
        return bool(_TAKES_TEXT.search(code) and _RUNS_TEXT.search(code))
    who = rf"(?<![\w.-]){re.escape(name)}(?![\w-]|\.\w)"
    code = re.sub(r"(?<!\|)(\|)[ \t]*\r?\n|\\\r?\n|\r?\n(?=[ \t]*\|(?!\|))", r"\1 ", code)         # a command that goes on
    for line in code.split("\n"):
        if name not in line:
            continue
        if len(line) > _LONG_LINE:      # not read: the script is not trusted
            return True
        for _ in range(3):              # "$(dirname "$0")/a.sh" captures nothing of a.sh
            line = re.sub(r"\$\([^()]*\)|`[^`]*`", lambda m: m.group() if name in m.group() else "", line)
        if re.search(rf"{who}[^\n]*?(?<!\|)\|(?!\|)[^\n]*?(?<![\w-]){_RUNS}(?![\w-])|{who}[^\n;]*?(?<![2-9>])>(?![ \t]*(?:&|/dev/(?:null|stderr|tty)))|(?:^|[;&|({{\s])(?:source|\.)[ \t]+[^\n;|&]*?{who}|(?:\$\(|`|<\(|<[ \t]*)[^\n;|&]*?{who}|"
                     rf"(?<![\w-]){_OTHER.get(dialect(name, ''), '(?!)')}(?:[ \t]+-\S+)*[ \t]+[^\s;|&]*{who}", line, re.I):
            return True
    return False


# --------------------------------------------------------------------------
# One script
# --------------------------------------------------------------------------

_SHEBANG = re.compile(r"#![ \t]*(?:\S*/)?(?:env[ \t]+(?:-\S+[ \t]+)*)?(?:\S*/)?(?:(?P<shell>(?:ba|z|k|da|a)?sh)|node|bun)(?=[ \t\r\n]|\Z)")
_LANGUAGES = {"sh": "sh", "bash": "sh", "zsh": "sh", "ksh": "sh", "command": "sh", "ps1": "ps1", "psm1": "ps1", "bat": "bat", "cmd": "bat",
              "js": "js", "mjs": "js", "cjs": "js", "ts": "js", "mts": "js", "cts": "js"}


def dialect(name: str, code: str) -> str:
    """ "sh", "ps1", "bat", "js", or "" for a script that this module does not read."""
    _, dot, suffix = name.lower().rpartition("/")[2].rpartition(".")
    by_name, first = _LANGUAGES.get(suffix, ""), _SHEBANG.match(code)
    if not code.startswith("#!"):
        return by_name if dot else ""
    by_line = "" if not first else "sh" if first["shell"] else "js"
    return by_line if by_line == by_name or not dot else ""


class Said:
    """Tells whether a place of a script is only read, or displayed."""

    def __init__(self, name: str, code: str):
        comments, shown, run = [], [], []
        language = dialect(name, code)
        try:
            if language == "sh":
                shell = _Shell(code)
                shown, run = _Messages(shell).spans, shell.run
                comments = shell.comments
            elif language:
                comments, shown, run = {"ps1": _powershell, "bat": _batch, "js": _javascript}[language](code)
        except _Unsure:
            pass
        self.comments, self.shown, self.run = _joined(comments), _joined(shown), _joined(run)

    def at(self, pos: int) -> str:
        """COMMENT, SHOWN, or "" for what may be run."""
        if _within(self.comments, pos):
            return COMMENT
        return SHOWN if _within(self.shown, pos) and not _within(self.run, pos) else ""
