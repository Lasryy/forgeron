"""Reads a Jupyter notebook as what it is for whoever runs or opens it: a script and a text.

Not meant to be run directly.
"""
from __future__ import annotations

import ast
import bisect
import itertools
import json
import re
import warnings

import _secrules as R

_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|[{}\[\],]')
_DISPLAYED = ("text", "text/plain", "text/markdown", "text/html", "evalue", "traceback")        # what a cell displayed when it was run: an agent reads it too
_LONG = 100_000                          # a longer page is a drawing, not a text
_BREAKS = re.compile("\r\n?|\n|[\x0b\x0c\x1c-\x1e\x85\u2028\u2029](?=[ \t]*[!%])")          # IPython starts a new line there, and Python does not
_PROMPTS = re.compile(r"(?:>>>|\.\.\.)(?: |$)"), re.compile(r"In \[\d+\]: |\s*\.{3,}: ?")          # copied with the code, and removed by IPython
# Programs named by "%%bash", "%%script bash" or the kernel of the notebook.
_PROGRAMS = {
    "shell": re.compile(r"(?:(?:ba|da|z|k|c|fi)?sh|bash_kernel|calysto_bash|shell|cmd|powershell|pwsh|wsl|!|sx|system)(?:\.exe)?", re.I),
    "js": re.compile(r"(?:javascript|js|typescript|node|deno|bun|tslab)(?:\.exe)?", re.I),
    "page": re.compile(r"html|svg", re.I),
    "python": re.compile(r"(?:i?python|pypy|sage)[\w.-]*", re.I)}
_OTHERS = {"perl": "Perl", "ruby": "Ruby", "r": "R", "rscript": "R", "julia": "Julia", "php": "PHP", "lua": "Lua"}
_TIMERS = {"time", "timeit", "prun", "memit", "lprun", "mprun", "debug"}       # the rest of the line is a statement
_TOLD = {"sx", "system", "shell", "alias"}                                   # the rest of the line is a command
_COMMANDS = {"pip", "conda", "mamba", "micromamba", "uv", "cat", "copy", "cp", "echo", "ldir", "less", "lf", "lk", "ll", "ls", "lx", "man", "mkdir", "more", "mv", "ren", "rm", "rmdir"}     # the line is one
_WITHOUT_SIGN = {*_TIMERS, *_TOLD, *_COMMANDS, "cd", "config", "env", "history", "load", "load_ext", "matplotlib", "pwd", "pylab", "reset", "run", "store", "who", "whos"}
_OPTIONS = re.compile(r"(?:-\w{1,20}(?:[ \t]*\d{1,9})?[ \t]+)*")
_ESCAPE = re.compile(r"([ \t]*)((?![ \t])[^=!%#\n]*=[ \t]*)?(!!?|%)(?=[^=])(.*)")
_AUTOCALL = re.compile(r"([,;/])([A-Za-z_][\w.]*)[ \t]*(.*)")
_HELP = re.compile(r"([ \t]*)(?:\?{1,2}[\w.*]+|%{0,2}[\w.*]+\?{1,2})[ \t]*")
_VALUE = re.compile(r"(?<![${])\{(?P<braces>[^{}\n]{1,200})\}(?!\})|\$(?P<name>[A-Za-z_]\w*)")
_NAME = re.compile(r"(?<![$\w{])[A-Za-z_]\w*")
_SCRIPT = re.compile(r"<script\b[^<>]*>(.*?)(?:</script|\Z)", re.S | re.I)


class Page:
    """One side of a notebook. For each line of `text`, `shown` gives the words of the file, and `lines` their place there."""

    def __init__(self, kind: str, language: str = ""):
        self.kind, self.language, self.text, self.shown, self.lines = kind, language, "", [], []
        self.segments: list = []          # (kind, code, place in `text`), when `text` holds several
        self.unread = self.other = 0        # first line that could not be understood, and first line in `language`


def _strings(text: str) -> list:
    """The objects of a JSON text, in order: for each one, the strings that a key holds, alone or in a list, with their place."""
    out, open_, lists = [], [], []
    for m in _TOKEN.finditer(text):
        sign = m.group()
        if sign == "{":
            open_.append([{}, None])
            out.append(open_[-1][0])
            lists.append(False)
        elif sign == "[":
            open_.append(open_[-1] if open_ else [{}, ""])
            lists.append(True)
        elif sign in "]}":
            open_.pop()
            lists.pop()
        elif not open_:
            break
        elif sign == ",":
            open_[-1][1] = open_[-1][1] if lists[-1] else None
        elif open_[-1][1] is None:
            open_[-1][1] = json.loads(sign)
        else:
            open_[-1][0].setdefault(open_[-1][1], []).append((m.start(), json.loads(sign)))
    return out


def _parsed(code: str, mode: str = "exec"):
    """The syntax tree of a text, or None when it is not Python."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(code, mode=mode)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def _scripts(page: str) -> str:
    """What a page runs: the rest is blanked."""
    out, last = [], 0
    for m in _SCRIPT.finditer(page):
        out += [_blank(page[last: m.start(1)]), m.group(1)]
        last = m.end(1)
    return "".join(out) + _blank(page[last:])


def _command(text: str, names: set) -> list:
    """A command as Python texts: as it is written, then with the values of the notebook that it names, as in "curl {url}" or "curl $url"."""
    pieces, last = [], 0
    for m in _VALUE.finditer(text):
        said = m.group("name") or next((s for s in (m.group("braces"), re.split(r"![rsa]\b|:", m.group("braces"))[0]) if _parsed(s.strip(), "eval")), "")
        if m.group("name") in names if m.group("name") else said and not isinstance(_parsed(said.strip(), "eval").body, (ast.Tuple, ast.Constant)):       # {a,b} is for the shell
            pieces += [repr(text[last: m.start()]), f"({said.strip()})"]
            last = m.end()
    return [repr(text), *[" + ".join([*pieces, repr(text[last:])])] * bool(pieces)]


def _statement(line: str, names: set, depth: int = 0) -> str:
    """The Python that IPython runs for a line such as "!ls", "x = !ls", "%run a.py" or ";f a b". Any other line comes back as it is."""
    m = _HELP.fullmatch(line)
    if m:
        return f"{m.group(1)}pass"
    m = _ESCAPE.fullmatch(line)
    if m and (not m.group(2) or _parsed(m.group(2).strip() + " 0")):
        indent, target, said = m.group(1), m.group(2) or "", m.group(4).strip()
        word, rest = re.match(r"(\S*)\s*(.*)", said).groups() if m.group(3) == "%" else ("system", said)
        if word in _TIMERS:
            return indent + target + _statement(rest[_OPTIONS.match(rest).end():], names, depth + 1) if depth < 9 else line
        if word in ("run", "load_ext"):
            words = rest.split()
            path = next((w.strip("\"'") for w in words if not w.startswith("-")), "")
            path = path.replace(".", "/") if word == "load_ext" or "-m" in words else path
            return f"{indent}{target}__import__('runpy').run_path({path + '.py' * (not re.search(r'[.](?:i?py|ipynb)$', path))!r})"
        if word not in _TOLD and word not in _COMMANDS:
            return f"{indent}{target or 'pass'}{'None' * bool(target)}  # {said}"
        call = "getoutput" if target or m.group(3) == "!!" else "system"
        return indent + target + " or ".join(f"get_ipython().{call}({text})" for text in _command(said if word in _COMMANDS else rest, names))
    m = _AUTOCALL.fullmatch(line)
    if m:
        how, name, rest = m.groups()
        return f"{name}({rest if how == '/' else repr(rest) if how == ';' else ', '.join(map(repr, rest.split()))})"
    return line


def _python(lines: list, names: set) -> str:
    """Lines of a cell as plain Python, as many as there were."""
    said = [i for i, ln in enumerate(lines) if ln.strip()]
    if len(said) == 1 and lines[said[0]].split()[0] in _WITHOUT_SIGN:              # alone in its cell, "pip install x" needs no sign
        lines = [f"%{ln}" if ln.strip() else ln for ln in lines]
    out, i = [], 0
    while i < len(lines):
        end = i + 1
        if _ESCAPE.match(lines[i]):
            while end < len(lines) and lines[end - 1].endswith("\\"):
                end += 1
        out += [_statement(" ".join([*(ln[:-1] for ln in lines[i:end - 1]), lines[end - 1]]), names), *[""] * (end - i - 1)]
        i = end
    return "\n".join(out)


def _cleaned(lines: list) -> list:
    """The lines without the margin of the first one, nor the prompts of a copied session."""
    said = [ln for ln in lines if ln.strip()][:2]
    margin = re.match(r"[ \t]*", "".join(said[:1])).group()
    lines = [ln[len(margin):] if ln.startswith(margin) else ln for ln in lines]
    for prompt in _PROMPTS:
        if any(prompt.match(ln[len(margin):]) for ln in said):
            lines = [prompt.sub("", ln, count=1) if prompt.match(ln) else ln for ln in lines]
    return lines


def _cell(source: str, names: set) -> list:
    """[(kind, code)] of a cell: what Python runs, then what a line such as "%%bash" gives to another program.
    The kind is "?" when nothing understands the code, and "?Perl" for a program in this language."""
    lines, start, above, kind = _cleaned(source.split("\n")), 0, [], "python"
    while kind == "python":                         # "%%time" may stand above "%%bash"
        first = next((i for i in range(start, len(lines)) if lines[i].strip()), len(lines))
        if first == len(lines) or not lines[first].startswith("%%"):
            break
        word, *words = lines[first][2:].split() or [""]
        said = _statement(lines[first][1:], names) if word in _TIMERS else ""
        if word in ("writefile", "file") and words:
            path = words[-1].strip("\"'")
            said, kind = f"open({path!r}, 'w')", R.KINDS.get("." + path.rpartition(".")[2].lower(), "data")
        else:
            called = [w.replace("\\", "/").rpartition("/")[2] for w in words if not w.startswith("-")] if word == "script" else [word]
            other = next((_OTHERS[w.lower()] for w in called if w.lower() in _OTHERS), called[-1] if word == "script" and called else "")
            kind = next((kind for kind, known in _PROGRAMS.items() if any(map(known.fullmatch, called))), "?" + other if other else "python")
        above += [*[""] * (first - start), said if _parsed(said) else ""]
        start = first + 1
    top, rest = "".join(f"{ln}\n" for ln in above), "\n".join(lines[start:])
    if kind != "python":
        return [("python", top), ("js", _scripts(rest)) if kind == "page" else (kind if kind in ("shell", "js", "data") or kind[0] == "?" else "data", rest)]
    code = next((code for code in (top + rest, top + _python(lines[start:], names)) if _parsed(code)), None)
    return [("python", top), ("shell" if above else "?", rest)] if code is None else [("python", code)]


def _language(front) -> tuple:
    """(kind, language when nothing here reads it) of the code cells. A header that says two things is taken for Python."""
    front = front if isinstance(front, dict) else {}
    spec, info = (front.get(key) if isinstance(front.get(key), dict) else {} for key in ("kernelspec", "language_info"))
    said = [x for x in (spec.get("language"), info.get("name"), spec.get("name")) if isinstance(x, str) and x]
    kinds = {kind for kind in ("python", "shell", "js") if any(map(_PROGRAMS[kind].fullmatch, said))}
    return ("python", "") if "python" in kinds or not said else (min(kinds), "") if kinds else ("shell", _OTHERS.get(said[0].lower(), said[0]))


def read(text: str) -> list | None:
    """[its code, its text, the rest] of a notebook, [] when the file holds no cell, None when it cannot be read."""
    try:
        whole = json.loads(text)
        objects = _strings(text) if isinstance(whole, dict) else []
    except (ValueError, RecursionError, MemoryError):
        return None
    cells = [(o, o.get("source") or o.get("input")) for o in objects if "cell_type" in o]
    if not any(source for _, source in cells):
        return []
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    code, prose, rest, used = Page(*_language(whole.get("metadata"))), Page("markdown"), Page("data"), []
    names = {name for _, source in cells for _, said in source or () for name in _NAME.findall(said)}
    parts: dict = {code: [], prose: []}

    def add(page: Page, pieces: list) -> None:
        used.extend(place for place, _ in pieces)
        whole, top = "".join(said for _, said in pieces), len(page.lines) + 1
        begins = [0, *itertools.accumulate(len(said) for _, said in pieces)]          # where each piece begins in the cell
        lines = [0, *(m.end() for m in _BREAKS.finditer(whole))]
        numbers = [bisect.bisect_right(starts, pieces[bisect.bisect_right(begins, at) - 1][0]) for at in lines if at < len(whole)]
        shown = _BREAKS.sub("\n", whole)
        read_as = _cell(shown, names) if page is code and page.kind == "python" else [(f"?{page.language}" if page.language else page.kind, shown)]
        for kind, body in read_as:
            if kind == "?":
                page.unread = page.unread or top
            elif kind[0] == "?":
                page.language, page.other = page.language or kind[1:], page.other or top
            parts[page].append(("shell" if kind[0] == "?" else kind, body))
        page.shown += shown.split("\n")[: len(numbers)]
        page.lines += numbers
        parts[page].append(("python", "\n" * (len(numbers) - sum(body.count("\n") for _, body in read_as))))

    for o, source in cells:
        if source:
            is_text = all(kind != "code" for _, kind in o["cell_type"]) or re.match(r"\s*%%(?:markdown|latex)\b", "".join(said for _, said in source))
            add(prose if is_text else code, source)
    for o in objects:
        for key in _DISPLAYED if "cell_type" not in o else ():
            if o.get(key) and (key != "text/html" or sum(len(said) for _, said in o[key]) < _LONG):
                add(prose, o[key])
    for page, bodies in parts.items():
        page.text = "".join(body for _, body in bodies)
    if any(kind == "python" and body.strip() for kind, body in parts[code]):         # what a cell names is known in the next ones
        code.segments.append(("python", "".join(body if kind == "python" else _blank(body) for kind, body in parts[code]), 0))
    at = 0
    for kind, body in parts[code]:
        code.segments += [(kind, body, at)] * (kind != "python" and bool(body.strip()))
        at += len(body)
    kept, last = [], 0
    for place in sorted(used):
        end = _TOKEN.match(text, place).end()
        kept += [text[last:place], '""']
        last = end
    rest.text = "".join(kept) + text[last:]
    rest.shown, rest.lines = rest.text.split("\n"), list(range(1, len(starts) + 1))
    return [page for page in (code, prose, rest) if page.text]
