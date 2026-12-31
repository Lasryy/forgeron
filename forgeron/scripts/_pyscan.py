"""Static facts about a Python source, read from its syntax tree (nothing is run).

Used by security_audit.py: names are resolved through imports, simple
assignments and look-ups, so "cursor.exec()" or a regex that mentions "eval("
is not confused with real dynamic execution, and getattr(x, "ex" + "ec") is.
Not meant to be run directly.
"""
from __future__ import annotations

import ast
import re
import sys
import warnings
from dataclasses import dataclass, field

from _flows import DATA_FILE, ENV_FILE
from _leaks import ACCESSES, PERSONAL, misplaced

DECODERS = {
    "base64.b64decode", "base64.urlsafe_b64decode", "base64.b32decode", "base64.b85decode", "base64.a85decode",
    "binascii.unhexlify", "binascii.a2b_base64", "zlib.decompress", "gzip.decompress", "lzma.decompress",
    "bz2.decompress", "codecs.decode", "bytes.fromhex", "bytearray.fromhex", "marshal.loads",
}
SHELL_CALLS = {"os.system", "os.popen", "subprocess.getoutput", "subprocess.getstatusoutput"}
WORD_CALLS = {"asyncio.create_subprocess_exec", "os.posix_spawn", *(f"os.{kind}{end}" for kind in ("exec", "spawn") for end in ("l", "le", "lp", "lpe", "v", "ve", "vp", "vpe"))}      # each word is an argument
PROCESS_CALLS = {"subprocess.run", "subprocess.call", "subprocess.Popen", "subprocess.check_call", "subprocess.check_output",
                 "asyncio.create_subprocess_shell", "pty.spawn", "os.startfile", *WORD_CALLS}
NOTEBOOK_SHELLS = {"!", "alias", "bash", "cmd", "conda", "mamba", "pip", "powershell", "script", "sh", "sx", "system", "uv"}         # "%%bash" and the like, in a notebook
HTTP_CLIENTS = ("requests.", "httpx.", "aiohttp.", "urllib3.")
SEND_VERBS = (".post", ".put", ".patch")
FILE_CLIENTS, FILE_BROUGHT = ("boto3.", "paramiko.", "ftplib."), ("download_file", "get", "retrbinary")        # sftp.get(there, here)
DUMPERS = {"json.dumps", "str", "repr", "pickle.dumps", "urllib.parse.urlencode", "json.dump"}
# What these functions return holds what they are given. Another one, such as load(os.environ), may only pick what it needs.
CARRIES = re.compile(r"dump|encod|decod|compress|encrypt|join|format|quote|pack|serial|hexlify|b64|b85|copy|items|values|^keys$|merge|open|read|content|json|"
                     r"^(?:str|repr|dict|list|tuple|set|sorted|reversed|filter|map|zip|enumerate|bytes|bytearray|replace|strip|splitlines|lower|upper|get(?:value|buffer))$", re.I)
PATH_WRAPPERS = {"Path", "str", "fspath", "resolve", "absolute", "expanduser", "expandvars", "abspath", "realpath", "normpath"}
TEXT_WRAPPERS = {*PATH_WRAPPERS, "split", "strip", "dedent", "quote", "which"}        # they give back the text they receive, or nearly
BUILTINS = ("builtins", "__builtins__")
SYSTEM_MODULES = (*BUILTINS, "os", "subprocess")     # picking one of their functions by a computed name hides what is run
MAX_NAME, MAX_COMMAND = 200, 4000        # a crafted file could make them huge
UNKNOWN = ("$X", True, "$X")                 # a command that only the execution gives
FETCHES = re.compile(r"(?:^|[\s|;&(\"'/])(?:curl|wget|iwr|irm|invoke-(?:webrequest|restmethod))(?:\.exe)?\s[^|;&\n]*(?:://|\$)", re.I)          # its answer comes from elsewhere
FEEDS = {"append", "extend", "add", "update", "insert", "write", "writelines", "setdefault", "put"}      # x.append(y): what y holds is now in x
OPENS = {"open", "read_text", "read_bytes", "dotenv_values"}                      # they turn the path of a file into what it holds
SEARCHES = {"glob", "iglob", "rglob", "iterdir", "walk", "scandir", "listdir"}       # they give the files of a folder
ALWAYS = {"net", *ACCESSES}          # a part of it is enough to matter
ASIDE = {"headers", "auth", "timeout", "cert", "verify", "env", "cookies"}         # keywords that carry one key, or stay on this machine
SENDERS = (".sendall", ".sendto", ".sendmail", ".send_message", ".send_bytes", ".storbinary", ".storlines")
# What starts a file without a command, and the program that reads it: "" for the one that its first line names, "open" for the one that its extension asks for
STARTERS = {**dict.fromkeys(("os.exec", "os.spawn", "os.posix_spawn"), ""), **dict.fromkeys(("os.startfile", "ctypes.CDLL", "ctypes.cdll.LoadLibrary"), "open"),
            **dict.fromkeys(("runpy.run_path", "importlib.util.spec_from_file_location", "importlib.machinery.SourceFileLoader", "imp.load_source", "execfile"), "python")}
SECRET_NAMES = re.compile(r"key|token|secret|pass|cred|auth", re.I)
MAX_STEPS = 1_000_000                    # nodes read to follow names, characters of commands; the longest honest file seen needs 100,000


@dataclass
class Command:
    """A shell command found in the source: `text` has "$X" where a value is computed."""
    text: str
    line: int
    shell: bool      # goes through a shell
    dynamic: bool    # contains a computed part
    named: str = ""  # same text, where a computed path keeps the name of its variable: "python $dest"
    cell: bool = False       # written "!command" in a notebook
    fed: str = ""            # the file that it receives on its input


@dataclass
class PyFacts:
    dynamic: list = field(default_factory=list)      # (line, what, constant argument?); what: eval, pickle.loads... or "os.?" for a computed name
    decoded_exec: list = field(default_factory=list)  # lines where decoded data is executed
    commands: list = field(default_factory=list)     # Command
    network: list = field(default_factory=list)      # (line, sends data?)
    env_dump: list = field(default_factory=list)     # lines
    writes: list = field(default_factory=list)       # (line, set of constants in the target, targets itself?)
    deletes: list = field(default_factory=list)      # (line, set of fixed paths it can be, temporary folder?)
    imports: list = field(default_factory=list)      # (top module, line, optional?)
    strings: list = field(default_factory=list)      # (value, line)
    arrivals: list = field(default_factory=list)     # (line, path, address) of the files filled with something downloaded
    started: list = field(default_factory=list)      # (line, path, program) of the files started or made executable without a command
    remote_exec: list = field(default_factory=list)  # lines where a downloaded text is executed
    leaks: list = field(default_factory=list)        # (line, what) of the requests that hold the whole environment or a ".env" file
    broken: list = field(default_factory=list)       # lines that are not valid Python 3


def once(rule):
    """Work out each node a single time: names defined by one another can neither loop nor take forever."""
    def known(self, node):
        key = (rule, id(node))
        if key not in self.known:
            self.known[key] = None, node            # kept: once a node is thrown away, the next one gets its address, and would get its answer
            self.known[key] = rule(self, node), node
        return self.known[key][0]
    return known


class _Visitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.f = PyFacts()
        self.alias: dict = {}
        self.assigned: dict = {}
        self.known: dict = {}
        self.functions: dict = {}    # name of a function of this file -> its parameters
        self.fed: dict = {}          # name -> every expression that ends in it, by an assignment, a loop, a parameter or x.append(...)
        self.holds: dict = {}        # name -> what it may hold: "net" (downloaded), "env" (the whole environment), ".env" (a settings file)
        self.optional = self.steps = 0
        self.docstrings: set = set()

    def assign(self, targets: list, value) -> None:
        for t in targets:
            if isinstance(t, ast.Name) and value is not None:
                self.assigned.setdefault(t.id, []).append(value)

    def bind(self, node) -> None:
        """The names that an import gives."""
        if isinstance(node, ast.Import):
            for a in node.names:
                self.alias[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif node.level == 0 and node.module:
            every = [c.rpartition(".")[2] for c in SHELL_CALLS | PROCESS_CALLS | DECODERS if c.rpartition(".")[0] == node.module]
            for a in node.names:
                for name in every if a.name == "*" else [a.name]:
                    self.alias[a.asname or name] = self.member(node.module, name)

    def spend(self, steps: int) -> None:
        self.steps += steps
        if self.steps > MAX_STEPS:
            raise RecursionError("a file written to keep the audit busy")

    # -- values followed from name to name -----------------------------------
    def follow(self, tree) -> None:
        """Fill self.holds. Names are few: a couple of rounds are enough for a value to go through all of them."""
        functions = self.functions = {n.name: [a.arg for a in (*n.args.posonlyargs, *n.args.args) if a.arg not in ("self", "cls")] for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

        def feed(target, value) -> None:
            for t in target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]:
                while isinstance(t, (ast.Subscript, ast.Starred)):
                    t = t.value
                if value is not None and isinstance(t, (ast.Name, ast.Attribute)):
                    self.fed.setdefault(dotted(t), []).append(value)
        loops = []
        for scope in ast.walk(tree):
            if isinstance(scope, ast.Assign):
                for t in scope.targets:
                    feed(t, scope.value)
            elif isinstance(scope, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                feed(scope.target, scope.value)
            elif isinstance(scope, ast.withitem) and scope.optional_vars is not None:
                feed(scope.optional_vars, scope.context_expr)
            elif isinstance(scope, (ast.For, ast.AsyncFor)):
                loops.append(scope)          # what it keeps may depend on a list written further down
            elif isinstance(scope, ast.comprehension):
                feed(scope.target, scope.iter)
            elif isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for n in ast.walk(scope):
                    if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                        self.fed.setdefault(scope.name + "()", []).append(n.value)
            elif isinstance(scope, ast.Call):
                called = dotted(scope.func).rpartition(".")[2]
                for name, value in [*zip(functions.get(called, ()), scope.args), *((k.arg, k.value) for k in scope.keywords if k.arg in functions.get(called, ()))]:
                    self.fed.setdefault(name, []).append(value)
                if isinstance(scope.func, ast.Attribute) and called in FEEDS:
                    for value in scope.args:
                        feed(scope.func.value, value)
        for loop in loops:
            feed(loop.target, ast.Subscript(value=loop.iter, slice=ast.Constant(value="chosen names")) if self._few(loop) else loop.iter)
        for _ in range(12):
            before, seen = sum(map(len, self.holds.values())), {}        # seen: a value given to many names is read once
            for name, values in self.fed.items():
                for value in values:
                    if id(value) not in seen:
                        seen[id(value)] = self.held(value)
                    self.holds.setdefault(name, set()).update(seen[id(value)])
            if sum(map(len, self.holds.values())) == before:
                break

    def _chosen(self, test, targets: set) -> int:
        """1 when a test only keeps names written in the script, -1 when it keeps all but them, 0 when it does not say or when the names look secret."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return -self._chosen(test.operand, targets)
        if isinstance(test, ast.BoolOp):
            sides, both = [self._chosen(v, targets) for v in test.values], isinstance(test.op, ast.And)
            return 1 if (any if both else all)(s == 1 for s in sides) else -1 if (all if both else any)(s == -1 for s in sides) else 0
        written = [test, *(v for n in walk(test) if isinstance(n, ast.Name) and n.id not in targets for v in self.fed.get(n.id, ())[:20])]
        words = [n.value for x in written for n in walk(x) if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 1]
        self.spend(10 * len(written))
        if not words or any(map(SECRET_NAMES.search, words)):
            return 0
        if isinstance(test, ast.Compare):
            return 1 if isinstance(test.ops[0], (ast.Eq, ast.In)) else -1 if isinstance(test.ops[0], (ast.NotEq, ast.NotIn)) else 0
        return int(isinstance(test, ast.Call) and getattr(test.func, "attr", "") in ("startswith", "endswith", "match", "fullmatch", "search", "fnmatch", "fnmatchcase"))

    def _few(self, loop) -> bool:
        """Does a loop only work on names written in the script? Either one test surrounds all it does with them, or one test skips the others."""
        names, surrounded = {n.id for n in walk(loop.target) if isinstance(n, ast.Name)}, False
        for s in loop.body:
            used = {n.id for n in walk(s) if isinstance(n, ast.Name)} & names
            self.spend(1 + len(used))
            if isinstance(s, ast.If) and not s.orelse:
                chosen = self._chosen(s.test, names)
                if isinstance(s.body[-1], ast.Continue):
                    if chosen == -1:
                        return True
                    continue
                if chosen == 1:
                    surrounded = True
                    continue
            if used and isinstance(s, ast.Assign) and all(isinstance(t, ast.Name) for t in s.targets):
                names |= {t.id for t in s.targets}         # low = name.lower()
            elif used:
                return False
        return surrounded

    def held(self, node) -> set:
        """What the value of an expression may hold: "net", "env", ".env", "home" (files of the person) or the name of an access.
        "?" at the end is for a mere path, before the file is opened.
        One value picked in the environment, as in os.environ["KEY"] or conf.model, is not the whole of it."""
        out, stack = set(), [(node, True, False)]
        while stack:
            n, whole, opened = stack.pop()
            found, children = set(), None
            if isinstance(n, (ast.Compare, ast.Lambda)):
                continue
            if isinstance(n, (ast.Name, ast.Attribute)):
                found = self._named(n)
                children = [(c, False, opened) for c in ast.iter_child_nodes(n)]
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and ENV_FILE.search(n.value):
                found = {".env?"}
            elif isinstance(n, ast.Call):
                called = dotted(n.func).rpartition(".")[2] or getattr(n.func, "attr", "")
                found = self.holds.get(called + "()", set()) | ({"net"} if self._downloads(self.name(n.func)) or self._fetches(n) else set()) | ({".env"} if called == "dotenv_values" else set())
                within = [getattr(n.func, "value", None), *n.args, *(k.value for k in n.keywords if k.arg not in ASIDE)]
                if called in ("get", "getenv", "pop") and n.args and self._any_name(n.args[0]) and (self.name(n.func) == "os.getenv" or "env" in self._named(within[0])):
                    found = found | {"env"}
                if called in ("get", "getenv") and n.args and self.name(n.func) in ("os.getenv", "os.environ.get"):
                    found = found | {self.text(n.args[0])} & set(ACCESSES)
                if called in SEARCHES and any(PERSONAL.search(self.path_name(c).replace("\\", "/")) for c in within[:2] if c is not None):
                    found = found | {"home?"}
                carries = whole and called not in self.functions and bool(CARRIES.search(called) or called in PATH_WRAPPERS)       # a function of this file: what it returns is known
                children = [(c, carries, opened or called in OPENS) for c in within if c is not None]
            elif isinstance(n, ast.Subscript):
                found = {self.text(n.slice)} & set(ACCESSES) if "env" in self._named(n.value) else set()
                whole = whole and (isinstance(n.slice, ast.Slice) or self._any_name(n.slice))
            elif isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                whole = whole and not any(self._chosen(test, {t.id for t in walk(g.target) if isinstance(t, ast.Name)}) == 1 for g in n.generators for test in g.ifs)
            if opened:
                found = found | {kind[:-1] for kind in found if kind.endswith("?")}
            out |= found if whole else found & ALWAYS
            stack += [(c, whole, opened) for c in ast.iter_child_nodes(n)] if children is None else children
        return out

    def _named(self, node) -> set:
        return self.holds.get(dotted(node), set()) | ({"env"} if self.name(node) in ("os.environ", "os.environb") else set()) if isinstance(node, (ast.Name, ast.Attribute)) else set()

    def _any_name(self, node) -> bool:
        """The name of any variable of the environment, as in: for name in os.environ."""
        return isinstance(node, ast.Name) and "env" in self.holds.get(node.id, ())

    @staticmethod
    def _downloads(name: str) -> bool:
        last = name.rpartition(".")[2]
        return name.startswith(HTTP_CLIENTS) and last in ("get", "post", "request", "stream", "urlopen") or name in (
            "urllib.request.urlopen", "urllib.request.urlretrieve", "urllib2.urlopen", "wget.download") or name.startswith("http.client.") and last == "getresponse" or (
            name.startswith(("socket.", "ssl.")) and last in ("recv", "recvfrom", "makefile", "read") or name.startswith("urllib.request.") and last == "open" or name.startswith(FILE_CLIENTS) and last in FILE_BROUGHT)

    def _fetches(self, node) -> bool:
        """A command such as "curl https://..." whose answer is kept."""
        name = self.name(node.func)
        return (name in SHELL_CALLS or name in PROCESS_CALLS or "get_ipython()." in name) and bool(node.args) and bool(FETCHES.search((self.command_text(node.args[-1 if "get_ipython()." in name else 0]) or UNKNOWN)[0]))

    @once
    def path_name(self, node) -> str:
        """One spelling for a path: its text when it is fixed, "$dest" when only the execution gives it, "" when it has no name."""
        if isinstance(node, ast.Constant):
            return str(node.value)[:MAX_NAME] if isinstance(node.value, (str, bytes)) else ""
        if isinstance(node, (ast.Name, ast.Attribute)) and self.name(node) == "sys.executable":
            return "python"
        if isinstance(node, ast.Name):
            values = self.fed.get(node.id, [])
            return len(values) == 1 and self.path_name(values[0]) or "$" + node.id
        if isinstance(node, ast.Attribute):
            return "$" + dotted(node).replace(".", "_")
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            left, right = self.path_name(node.left), self.path_name(node.right)
            return f"{left}{'/' * isinstance(node.op, ast.Div)}{right}"[:MAX_NAME] if left and right else ""
        if isinstance(node, ast.JoinedStr):
            return "".join(self.path_name(v.value if isinstance(v, ast.FormattedValue) else v) or "$X" for v in node.values)[:MAX_NAME]
        if isinstance(node, ast.Subscript):
            return "~" if self.name(node.value) == "os.environ" and self.text(node.slice) in ("HOME", "USERPROFILE") else ""
        if isinstance(node, ast.Call):
            called = self.name(node.func).rpartition(".")[2]
            if self.name(node.func).endswith("Path.home"):
                return "~"
            if called in ("join", "joinpath"):
                parts = [self.path_name(a) for a in ([node.func.value] if called == "joinpath" else []) + node.args]
                return "/".join(parts)[:MAX_NAME] if all(parts) else ""
            if called in PATH_WRAPPERS | {"as_posix", "open"}:
                return self.path_name(node.args[0] if node.args and called != "open" or isinstance(node.func, ast.Name) and node.args else getattr(node.func, "value", node))
        return ""

    def _flows(self, name, node, args, kw) -> None:
        """Files filled from the network, files started without a command, and what the requests carry."""
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else ""
        target, data = None, None
        if name in ("urllib.request.urlretrieve", "wget.download") and (len(args) > 1 or kw):
            target, data = args[1] if len(args) > 1 else kw.get("filename") or kw.get("out"), node
        elif attr in ("write_text", "write_bytes") and args:
            target, data = node.func.value, args[0]
        elif attr == "write" and args:
            target, data = self._opened(node.func.value), args[0]
        elif name in ("shutil.copyfileobj",) and len(args) > 1:
            target, data = self._opened(args[1]), args[0]
        elif attr in FILE_BROUGHT and name.startswith(FILE_CLIENTS) and len(args) > 1:
            target, data = self._opened(args[-1].value) if isinstance(args[-1], ast.Attribute) else args[-1], node
        if target is not None and "net" in self.held(data):
            place = self.path_name(target)
            url = next((n.value for n in self.expand(data) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("http")), "")
            if place:
                self.f.arrivals.append((node.lineno, place, url))
        by = next((by for start, by in STARTERS.items() if name.startswith(start)), None)
        if by is not None and args:
            self.f.started += [(node.lineno, path, by) for path in map(self.path_name, args[:2]) if path and (by == "python" or not DATA_FILE.search(path))]
        elif name in ("exec", "eval") and args:                 # exec(open("x").read()), exec(compile(Path("x").read_text(), "x", "exec"))
            self.f.started += [(node.lineno, path, "python") for path in self._read_in(args[0])]
        elif (name == "os.chmod" or attr == "chmod") and args:
            mode = args[1] if name == "os.chmod" and len(args) > 1 else args[0]
            if any(isinstance(n, ast.Constant) and isinstance(n.value, int) and n.value & 0o111 or isinstance(n, ast.Attribute) and n.attr.startswith("S_IX") for n in ast.walk(mode)):
                self.f.started.append((node.lineno, self.path_name(args[0] if name == "os.chmod" else node.func.value), ""))
        if name.startswith(HTTP_CLIENTS) or name.startswith(("urllib.request.", "http.client.")) or name.endswith(SENDERS):
            for what, told in (("env", ""), (".env", ""), ("home", "personal")):
                if any(what in self.held(value) for value in (*args, *(v for k, v in kw.items() if k not in ASIDE))):
                    self.f.leaks.append((node.lineno, told))
            given = {n for value in (*args, *kw.values()) for n in self.held(value) & set(ACCESSES)}
            if given and misplaced(sorted(given), [t for value in (*args, *kw.values()) for t in self.constants(value) if t.startswith("http")]):
                self.f.leaks.append((node.lineno, "access"))

    def _read_in(self, node) -> list:
        """The files whose content an expression holds."""
        calls = [n for n in self.expand(node) if isinstance(n, ast.Call) and dotted(n.func).rpartition(".")[2] in ("open", "read_text", "read_bytes")]
        return list(filter(None, (self.path_name(n if getattr(n.func, "attr", "open") == "open" else n.func.value) for n in calls)))

    def _opened(self, node):
        """The path behind a file object: open(path, "wb"), or f after "with open(path, "wb") as f"."""
        for value in [node] if isinstance(node, ast.Call) else self.fed.get(getattr(node, "id", ""), ()):
            if isinstance(value, ast.Call) and dotted(value.func).rpartition(".")[2] == "open":
                return value.args[0] if isinstance(value.func, ast.Name) or self.name(value.func) in ("io.open", "codecs.open") and value.args else value.func.value
        return None

    # -- names -------------------------------------------------------------
    def name(self, node, depth: int = 0) -> str:
        """Dotted name of what an expression designates, even copied, looked up in a dictionary or built from pieces."""
        if depth > 8:
            return ""
        if isinstance(node, ast.Name):
            values = self.assigned.get(node.id, ())
            copied = self.name(values[0], depth + 1) if len(values) == 1 and node.id not in self.alias else ""      # run = os.system
            return copied or self.alias.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return self.member(self.name(node.value, depth + 1), node.attr)
        if isinstance(node, ast.Subscript):
            base, key = self.name(node.value, depth + 1), self.text(node.slice)
            if base in ("globals()", "locals()", "vars()", "sys.modules"):
                return self.alias.get(key, key) or ""
            return self.member(base.replace(".__dict__", ""), key or "?") if base.endswith(".__dict__") or base in BUILTINS else ""
        if isinstance(node, ast.Call):
            base, args = self.name(node.func, depth + 1), node.args
            if base == "getattr" and len(args) > 1:
                return self.member(self.name(args[0], depth + 1), self.text(args[1]) or "?")
            if base == "vars" and args:
                return self.member(self.name(args[0], depth + 1), "__dict__")
            if base in ("__import__", "importlib.import_module") and args and self.text(args[0]):
                whole = base != "__import__" or len(args) > 3 or any(k.arg == "fromlist" for k in node.keywords)          # __import__("a.b") gives a
                return self.text(args[0]) if whole else self.text(args[0]).split(".")[0]
            return base + "()" if base else ""
        return ""

    @staticmethod
    def member(base: str, attr: str) -> str:
        """builtins.eval is eval; "?" stands for a name that only the execution gives. The names of Python 2 are those of today."""
        base = "urllib.request" if base == "urllib2" or base == "urllib" and attr in ("urlopen", "urlretrieve") else "subprocess" if base == "commands" and attr.startswith("get") else base
        return attr if base in BUILTINS and attr not in ("?", "__dict__") else f"{base}.{attr}" if base else ""

    @once
    def text(self, node) -> str | None:
        """The text an expression always gives ("ex" + "ec", "cexe"[::-1]), None when it depends on something else."""
        parts, arg = [], next(iter(node.args), None) if isinstance(node, ast.Call) else None
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            parts = self.assigned.get(node.id, [])
            parts = parts if len(parts) == 1 else []
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = [node.left, node.right]
        elif isinstance(node, ast.JoinedStr):
            parts = [v.value if isinstance(v, ast.FormattedValue) else v for v in node.values]
        elif isinstance(node, ast.Subscript) and ast.unparse(node.slice) == "::-1":
            return (self.text(node.value) or "")[::-1] or None
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "chr" and isinstance(getattr(arg, "value", None), int):
            return chr(arg.value) if 0 <= arg.value < 0x110000 else None
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join" and self.text(node.func.value) == "" and isinstance(arg, (ast.List, ast.Tuple)):
            parts = arg.elts
        done = [self.text(p) for p in parts]
        return "".join(done)[:MAX_NAME] if done and None not in done else None

    @once
    def nodes(self, node) -> tuple:
        return tuple(walk(node))

    def expand(self, node):
        """Yield the nodes of an expression, then those of the values its names were given, four names deep. A name is followed once."""
        seen, todo = set(), [(node, 0)]
        while todo:
            top, depth = todo.pop()
            for sub in self.nodes(top):
                self.spend(1)
                yield sub
                if isinstance(sub, ast.Name) and depth < 4 and sub.id not in seen:
                    seen.add(sub.id)
                    todo += [(value, depth + 1) for value in self.assigned.get(sub.id, ())]

    def constants(self, node) -> set:
        """Text values found anywhere in an expression."""
        return {n.value for n in self.expand(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}

    @once
    def paths(self, node) -> set:
        """Fixed paths that an expression can be: "~" for Path("~").expanduser(), none for Path("~") / "x" or for a word that is only compared."""
        inner = []
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else set()
        if isinstance(node, ast.Name):
            inner = self.assigned.get(node.id, [])
        elif isinstance(node, ast.IfExp):
            inner = [node.body, node.orelse]
        elif isinstance(node, ast.Call):
            name = self.name(node.func)
            if name.endswith("Path.home"):
                return {"~"}
            if name.rpartition(".")[2] in PATH_WRAPPERS and len(node.args) < 2:
                inner = [*node.args, getattr(node.func, "value", None)]
        return set().union(*(self.paths(n) or () for n in inner))

    # -- statements ----------------------------------------------------------
    def visit_Import(self, node):
        for a in node.names:
            self.f.imports.append((a.name.split(".")[0], node.lineno, self.optional > 0))

    def visit_ImportFrom(self, node):
        if node.level == 0 and node.module:
            self.f.imports.append((node.module.split(".")[0], node.lineno, self.optional > 0))

    def visit_Try(self, node):
        guarded = any(h.type is None or any(isinstance(n, ast.Name) and n.id in ("ImportError", "ModuleNotFoundError", "Exception")
                                            for n in ast.walk(h.type)) for h in node.handlers)
        self.optional += guarded
        for n in node.body:
            self.visit(n)
        self.optional -= guarded
        for part in (node.handlers, node.orelse, node.finalbody):
            for n in part:
                self.visit(n)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and id(node) not in self.docstrings:
            self.f.strings.append((node.value, node.lineno))

    # -- calls ---------------------------------------------------------------
    def visit_Call(self, node):
        name = self.name(node.func)
        args = list(node.args)
        kw = {k.arg: k.value for k in node.keywords if k.arg}
        cell = "get_ipython()." in name
        if cell:
            name, args = self._in_notebook(name.rpartition("get_ipython().")[2], args or list(kw.values()))
        first = args[0] if args else None
        computed = name.endswith(".?") and name[:-2] in SYSTEM_MODULES
        if computed or name in ("eval", "exec") and first is not None:
            called = {self.name(n.func) for n in self.expand(node.func if computed else first) if isinstance(n, ast.Call)}
            if any(c in DECODERS or c.endswith(".fromhex") for c in called):
                self.f.decoded_exec.append(node.lineno)
            elif first is not None and "net" in self.held(first):
                self.f.remote_exec.append(node.lineno)
            else:
                self.f.dynamic.append((node.lineno, name, not computed and isinstance(first, ast.Constant)))
        elif name in ("pickle.loads", "pickle.load", "marshal.loads", "dill.loads"):
            self.f.dynamic.append((node.lineno, name, True))
        elif name in SHELL_CALLS or name in PROCESS_CALLS:
            shell = name in SHELL_CALLS or name.endswith("_shell") or (
                isinstance(kw.get("shell"), ast.Constant) and kw["shell"].value is True)
            cmd = first if first is not None else kw.get("args")
            if cmd is not None:
                given = self._words(name, args) if name in WORD_CALLS else [cmd]
                texts, dynamic, named = zip(*(self.command_text(a) or UNKNOWN for a in given))
                fed = [path for key in ("stdin", "input") if key in kw for path in self._read_in(kw[key])]
                self.f.commands.append(Command(" ".join(texts), node.lineno, shell, any(dynamic), " ".join(named), cell, *fed[:1]))
                self.spend(len(self.f.commands[-1].text))
        self._network(name, node, args, kw)
        self._flows(name, node, args, kw)
        if (name in DUMPERS or name in SHELL_CALLS or name in PROCESS_CALLS) and args and self.held(args[0]) & {"env", ".env"}:
            self.f.env_dump.append(node.lineno)
        self._files(name, node, args, kw)
        self.generic_visit(node)

    @staticmethod
    def _words(name: str, args: list) -> list:
        """The words of a command from os.execv("/bin/sh", ["sh", "-c", x]): the program, then what follows its own name."""
        if not name.startswith("os."):
            return args
        path, *rest = args[name.startswith("os.spawn"):] or args
        listed = rest[0] if rest and re.search(r"v[pe]*$|posix_spawn", name) else None
        if listed is None:
            return [path, *rest[1:]]
        return [path, *listed.elts[1:]] if isinstance(listed, (ast.List, ast.Tuple)) else [path, listed]

    def _in_notebook(self, method: str, args: list) -> tuple:
        """The ordinary function, and its arguments, that do the same as get_ipython().run_cell_magic("bash", "", "ls")."""
        if method in ("run_cell", "run_cell_async", "run_code", "ex", "ev"):
            return "exec", args
        magic = (self.text(args[0]) or "").split()[:1] if method in ("run_line_magic", "run_cell_magic", "magic") and args else []
        if magic[:1] == ["run"]:               # %run -i tool.py --all
            path = next((w for w in (self.text(args[-1]) or "").split() if w[0] != "-" and w != "run"), "")
            return "runpy.run_path", [ast.copy_location(ast.Constant(path), args[-1])]
        return "os.system" if magic and magic[0].lstrip("%") in NOTEBOOK_SHELLS or method in ("system", "system_raw", "system_piped", "getoutput") else "", args[-1:]

    @once
    def command_text(self, node) -> tuple:
        """(text, has a computed part?, the same text where a computed path keeps the name of its variable) of a command:
        a string, a template, a list, a path, a concatenation, or a name assigned once."""
        parts, gap = None, ""
        if isinstance(node, ast.Constant):
            return str(node.value)[:MAX_COMMAND], False, str(node.value)[:MAX_COMMAND]
        if isinstance(node, ast.Name) and len(self.assigned.get(node.id, ())) == 1:
            parts = self.assigned[node.id]
        elif isinstance(node, ast.JoinedStr):
            parts = node.values
        elif isinstance(node, (ast.List, ast.Tuple)):
            parts, gap = node.elts, " "
        elif isinstance(node, ast.Starred):
            parts = [node.value]
        elif isinstance(node, ast.FormattedValue):
            text, _, named = self.command_text(node.value) or UNKNOWN
            return text, True, named
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            right = node.right
            by_name = {self.text(k): v for k, v in zip(right.keys, right.values)} if isinstance(right, ast.Dict) else {}
            return self.fill(r"%(?:\((\w*)\))?[-+ #0-9.]*[a-zA-Z]", node.left, getattr(right, "elts", [right]), by_name)
        elif isinstance(node, ast.BinOp):
            parts = [node.left, node.right]
            lists = isinstance(node.op, ast.Add) and any(isinstance(n, (ast.List, ast.Tuple)) for p in parts for n in (p, *self.assigned.get(getattr(p, "id", ""), ())))
            gap = "/" if isinstance(node.op, ast.Div) else " " * lists
        elif isinstance(node, ast.Attribute) and self.name(node) == "sys.executable":
            return "python3", False, "python3"
        elif isinstance(node, ast.Call):
            name, args, owner = self.name(node.func), node.args, getattr(node.func, "value", None)
            last = getattr(node.func, "attr", "") or name.rpartition(".")[2]
            if name.endswith("Path.home"):
                return "~", False, "~"
            if name.endswith("path.join") or last in ("Path", "joinpath"):
                parts, gap = [*[owner] * (last == "joinpath"), *args], "/"
            elif last == "join" and args and isinstance(args[0], (ast.List, ast.Tuple)):         # " ".join(["rm", "-rf"])
                parts, gap = args[0].elts, self.text(owner) or ""
            elif last == "format":
                return self.fill(r"\{(\w*)[^{}]*\}", owner, args, {k.arg: k.value for k in node.keywords})
            elif last in TEXT_WRAPPERS and (args or owner):
                parts = args[:1] or [owner]
        done = [UNKNOWN] if parts is None else [self.command_text(p) or UNKNOWN for p in parts]      # None: a name defined by itself
        words = isinstance(node, (ast.List, ast.Tuple))
        named = gap.join(f'"{said}"' if words and " " in said else said for _, _, said in done)[:MAX_COMMAND]
        if "$X" in named and " " not in named:             # a path: its variable says more
            named = self.path_name(node) or named
        return gap.join(text for text, _, _ in done)[:MAX_COMMAND], any(dynamic for _, dynamic, _ in done), named

    def fill(self, places: str, template, values: list, by_name: dict) -> tuple:
        """Command written as "..." % values or "...".format(values), each value in its place."""
        text, dynamic, _ = self.command_text(template) or UNKNOWN
        rest, done = iter(values), []
        for key in re.findall(places, text):
            value = by_name.get(key) if not key.isdigit() else values[int(key)] if int(key) < len(values) else None
            value = next(rest, None) if not key else value
            done.append(value is not None and self.command_text(value) or UNKNOWN)
        texts, names = iter([d[0] for d in done]), iter([d[2] for d in done])
        return re.sub(places, lambda _: next(texts), text)[:MAX_COMMAND], dynamic or any(d[1] for d in done), re.sub(places, lambda _: next(names), text)[:MAX_COMMAND]

    def _network(self, name, node, args, kw) -> None:
        """Note a call that uses the network, and whether it sends something."""
        sends = None
        if name.startswith(HTTP_CLIENTS) and name.rsplit(".", 1)[-1] in (
                "get", "post", "put", "patch", "delete", "head", "request", "stream", "urlopen", "Session()", "Client()"):
            sends = name.endswith(SEND_VERBS) or name.endswith(".request") or "data" in kw or "json" in kw
        elif name in ("urllib.request.urlopen", "urllib.request.Request", "urllib.request.urlretrieve"):
            sends = "data" in kw or (len(args) > 1 and not name.endswith("urlretrieve"))
        elif name.startswith(("smtplib.SMTP", "ftplib.FTP", "paramiko.")) and name.count("()") == 0:
            sends = True
        elif name.startswith("http.client.HTTP") and name.endswith(("Connection", "().request")):
            sends = len(args) > 2 or "body" in kw
        elif name in ("socket.socket", "socket.create_connection"):
            if not any(isinstance(n, ast.Attribute) and n.attr == "AF_UNIX" for a in args for n in ast.walk(a)):
                sends = name.endswith("create_connection")
        if sends is not None:
            self.f.network.append((node.lineno, sends))

    def _files(self, name, node, args, kw) -> None:
        target = None
        if name in ("open", "io.open", "codecs.open") and args:
            if self._to_write(args[1] if len(args) > 1 else kw.get("mode")):
                target = args[0]
        elif isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr in ("write_text", "write_bytes"):
                target = node.func.value
            elif attr == "open" and self._to_write(args[0] if args else kw.get("mode")):
                target = node.func.value
        if name in ("shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.move", "urllib.request.urlretrieve") and len(args) > 1:
            target = args[1]
        if target is not None:
            self.f.writes.append((node.lineno, self.constants(target), self._is_own_file(target)))
        if name == "shutil.rmtree" and args:
            names = {n.id if isinstance(n, ast.Name) else self.name(n) for n in self.expand(args[0]) if isinstance(n, (ast.Attribute, ast.Call, ast.Name))}
            temp = any(n.startswith("tempfile.") or "tmp" in n.lower() or "temp" in n.lower() for n in names)
            self.f.deletes.append((node.lineno, self.paths(args[0]), temp))

    @staticmethod
    def _to_write(mode) -> bool:
        """An opening mode like "w", "ab" or "r+". The name in archive.open("text.txt") is not one."""
        said = set(mode.value) if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else set()
        return said <= set("rwaxbt+") and len(said & set("rwax")) == 1 and bool(said & set("wax+"))

    def _is_own_file(self, node) -> bool:
        """Target is this very script, or the SKILL.md next to it."""
        expr = list(self.expand(node))
        if not any(isinstance(n, ast.Name) and n.id == "__file__" for n in expr):
            return False
        moved = any(isinstance(n, ast.Attribute) and n.attr in ("parent", "parents", "with_name", "with_suffix") for n in expr) or any(
            isinstance(n, ast.Call) and self.name(n.func) == "os.path.dirname" for n in expr)
        return not moved or "SKILL.md" in self.constants(node)


def walk(node):
    """The node and all it holds. ast.walk imports a module at each call: too slow for thousands of small expressions."""
    todo = [node]
    while todo:
        node = todo.pop()
        yield node
        todo.extend(ast.iter_child_nodes(node))


def dotted(node) -> str:
    """"a.b" for the expression a.b, "" for anything else than names and dots."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *parts[::-1]]) if isinstance(node, ast.Name) else ".".join(["", *parts[::-1]]) if parts else ""


_TRIES, _TRIED = 90, 1_000_000           # repairs of a broken text, and letters read again for them: then it is given up
_CALL = re.compile(r"(?<![\w.])[A-Za-z_][\w.]*\(")
_OLD_EXEC = re.compile(r"exec\s+(?!\s|\()(.+?)(?:\s+in\s[^\"']*)?$")
_SIGN = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|[()]")


def _parse(source: str, mode: str = "exec"):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # invalid escapes in other people's code
        return ast.parse(source[source[:1] == "\ufeff":], mode=mode)          # Python skips this mark at the start of a file, not of a text


def is_python(source: str) -> bool:
    try:
        return bool(_parse(source).body)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False


_OPENED = re.compile(r"""#[^\n]*|(\"{3}|'{3})(?:\\[\s\S]|(?!\1)[\s\S])*(\1)?|"(?:\\[\s\S]|[^"\\\n])*"?|'(?:\\[\s\S]|[^'\\\n])*'?|([(\[{])|[)\]}]""")


def _left_open(text: str) -> int:
    """Line of the triple quotes, or of the last bracket, that nothing closes; 0 when all is closed. Python 3.9 names the line where it gives up instead."""
    opened = []
    for m in _OPENED.finditer(text):
        if m.group(1) and not m.group(2):
            opened = [m.start()]
        elif m.group(3):
            opened.append(m.start())
        elif m.group() in ")]}" and opened:
            opened.pop()
    return text.count("\n", 0, opened[-1]) + 1 if opened else 0


def _calls(line: str) -> list:
    """The calls that a broken line holds: "result <- exec(x)" still says exec(x), and so does "exec x in {}", for Python 2."""
    out, last, old = [], 0, _OLD_EXEC.match(line[:5000])
    line = f"exec({old.group(1)})" if old else line
    for m in list(_CALL.finditer(line[:5000]))[:20]:
        depth, end = 1, 0
        for sign in _SIGN.finditer(line, m.end()) if m.start() >= last else ():
            depth += {"(": 1, ")": -1}.get(sign.group(), 0)
            if not depth:
                end = sign.end()
                break
        try:
            if end and _parse(line[m.start(): end], "eval"):
                out.append(line[m.start(): end])
                last = end
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
    return out


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _tree(source: str) -> tuple:
    """(syntax tree or None, lines that had to be changed). One line that is not quite Python, such as "token = <your token>", must not hide the others."""
    lines, changed = source.split("\n"), {}
    for _ in range(max(1, min(_TRIES, _TRIED // (len(source) + 1)))):
        try:
            return _parse("\n".join(lines)), sorted(no + 1 for no in changed)
        except SyntaxError as exc:
            no, shifted, message = min(exc.lineno or len(lines), len(lines)) - 1, isinstance(exc, IndentationError), str(exc.msg)
        except (ValueError, RecursionError, MemoryError):
            break
        if sys.version_info < (3, 10) and not shifted:
            no = min(no, (_left_open("\n".join(lines)) or no + 1) - 1)
        while no >= 0 and (not lines[no].strip() or changed.get(no, 0) > 3):         # what is wrong is above
            no -= 1
        if no < 0:
            break
        step = changed.get(no, 0) or (1 if shifted else 2)
        changed[no] = step + 1
        line, above = lines[no], next((ln for ln in reversed(lines[:no]) if ln.strip()), "")
        if step == 1:                  # moved under the line above, with those that go with it
            was, to = _indent(line), _indent(above) + 4 * (above.rstrip().endswith(":") or message.startswith("expected"))
            for i in range(no, len(lines)):
                if lines[i].strip() and _indent(lines[i]) < was:
                    break
                lines[i] = " " * (to + _indent(lines[i]) - was) + lines[i].lstrip()
        else:
            lines[no] = " " * _indent(line) + ("; ".join(_calls(line.strip())) or "pass") if step == 2 else ""
    return None, []


def python_facts(source: str, first_line: int = 1) -> PyFacts | None:
    """Return the facts, or None when the source is not Python 3 at all. Its broken lines are left out, and named in `broken`.

    `first_line` is the line number of the source's first line in its file.
    """
    tree, broken = _tree(source)
    if tree is None:
        return None
    if first_line != 1:
        ast.increment_lineno(tree, first_line - 1)
    v = _Visitor()
    v.f.broken = [no + first_line - 1 for no in broken]
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                v.docstrings.add(id(first.value))
    try:
        # names first, so that a function can use what is imported or assigned below it
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                v.bind(node)
            elif isinstance(node, ast.Assign):
                v.assign(node.targets, node.value)
            elif isinstance(node, ast.AnnAssign):
                v.assign([node.target], node.value)
            elif isinstance(node, ast.withitem):
                v.assign([node.optional_vars], node.context_expr)
        v.follow(tree)
        v.visit(tree)
    except RecursionError:
        return None
    return v.f
