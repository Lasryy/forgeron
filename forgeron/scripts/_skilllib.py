"""Shared helpers for forgeron scripts (standard library only, Python 3.9+).

Contents: skill loading, safe archive opening, LF-only and all-or-nothing
writing, content fingerprint, Markdown helpers, description heuristics, and a
small findings/report model. YAML lives in _yaml.py, text comparison in _text.py,
agent folders in _agents.py. Not meant to be run directly.
"""
from __future__ import annotations

import atexit
import codecs
import concurrent.futures
import contextlib
import errno
import functools
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field, asdict
from pathlib import Path
from urllib.parse import unquote

from _text import STOPWORDS, TfIdf, heading, strip_accents, tokenize  # noqa: F401  (re-exported)
from _yaml import YamlError, YamlUnsupported, parse_yaml  # noqa: F401  (re-exported)

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

STANDARD_FIELDS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")

# Fields Claude Code understands on top of the standard (code.claude.com/docs/en/skills).
CLAUDE_CODE_FIELDS = (
    "when_to_use", "argument-hint", "arguments", "disable-model-invocation", "user-invocable",
    "disallowed-tools", "model", "effort", "context", "agent", "background", "hooks", "paths", "shell",
    "version",
)
# Fields other agents document (Cursor). Accepted silently by Claude Code.
OTHER_AGENT_FIELDS = ("icon", "color")

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NAME_MAX = 64
DESCRIPTION_MAX = 1024
COMPATIBILITY_MAX = 500
CLAUDE_LISTING_MAX = 1536          # description + when_to_use cap in Claude Code listings
RESERVED_WORDS = ("anthropic", "claude")
CLAUDE_RESERVED_DIRS = ("synced", "anthropic-skills")
CLAUDE_RESERVED_NAMES = ("ship", "ship-local", "steward")   # Claude Code does not load a skill of that name
# Commands, aliases and bundled skills of Claude Code 2.1.35x (its page "commands", 2026-12-30): a skill of the same name can take their place.
CLAUDE_COMMANDS = frozenset("""
    access add-dir advisor agents allowed-tools android app artifact-capabilities artifact-diagramming artifacts auto-mode-setup autocompact
    autofix-pr background batch bg big-bets branch btw buddy bug cd changelog checkpoint checkup chrome claude-api claude-approvals
    claude-in-chrome clear code-review color compact config context continue copy cost dataviz debug deep-research design design-sync desktop
    diff doctor effort eval-builder exit export fast feedback fewer-permission-prompts focus fork goal heapdump help hooks ide import init
    insights install-github-app install-slack-app ios keybindings list-agents login logout loop mcp memory mobile model motion new
    notifications output-style passes permissions plan plugin plugin-authoring powerup privacy-settings proactive project quit radio
    rate-limit-options rc recap release-notes reload-plugins reload-skills remote-control remote-env rename reset restart resume review rewind
    routines run run-skill-generator sandbox schedule scroll-speed security-review settings setup-bedrock setup-vertex share simplify
    skill-doctor skills slides stats status statusline stickers stop subtask tags tasks team-onboarding teleport terminal-setup theme tui
    ultrareview undo update update-config upgrade usage usage-credits verify voice web-setup whiteboard workflow-authoring workflows
""".split())
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024
MAX_ARCHIVE_FILES = 10000
BODY_MAX_LINES = 500
BODY_TARGET_LINES = 300
BODY_MAX_TOKENS = 5000
CHARS_PER_TOKEN = 2.5
TOC_THRESHOLD_LINES = 100
UPLOAD_MAX_BYTES = 30 * 1024 * 1024

# Caches and editor folders: never part of a skill, whatever they contain.
CACHE_DIRS = {".git", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".idea", ".vscode"}
# Folders skipped by quality checks and packaging; the security audit still reads them.
IGNORED_DIRS = CACHE_DIRS | {"node_modules", ".venv", "venv"}
IGNORED_FILES = {".DS_Store", "Thumbs.db"}

TEXT_EXTENSIONS = {
    ".md", ".txt", ".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".csv", ".tsv", ".html", ".htm", ".css", ".xml", ".ps1", ".rb", ".go", ".rs",
    ".sql", ".j2", ".jinja", ".tmpl", ".svg", ".env", "",
}
NOTICE = r"(?:LICEN[CS]E|NOTICE|COPYING)(?:[.-][^/]*)?"   # LICENSE, LICENSE-MIT, LICENSE-<old skill>: no text names them, and nobody may delete them
CODE_EXTENSIONS = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".rb", ".go", ".rs"}

# What init_skill.py leaves to fill in. Its {{name}} marks are looked for in the frontmatter only: in the text, they belong to Vue, Jinja, Mustache…
PLACEHOLDER_RE = re.compile(r"\[À COMPLÉTER|\[TO COMPLETE")
TEMPLATE_MARK_RE = re.compile(r"\{\{(?:name|license|extra_frontmatter)\}\}")


# --------------------------------------------------------------------------
# What a skill says is data: it must not act on the terminal, nor on the network
# --------------------------------------------------------------------------

_BREAKS_A_LINE = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]")
_MOVES_THE_CURSOR = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]|\r(?!\n)")


def plain(text) -> str:
    """One line without control characters: the name of a skill must not write its own verdict in a report."""
    return _BREAKS_A_LINE.sub("\ufffd", str(text).replace("\t", " "))


class _Screen(codecs.IncrementalEncoder):
    """UTF-8 without what clears the screen or shows a line in another order."""

    def encode(self, text, final=False):
        return _MOVES_THE_CURSOR.sub("\ufffd", text).encode("utf-8", self.errors)


codecs.register(lambda name: codecs.CodecInfo(codecs.utf_8_encode, codecs.utf_8_decode, incrementalencoder=_Screen, name=name) if name == "forgeron_screen" else None)


def ensure_utf8_stdio() -> None:
    """Accents on any console, and no control character that a skill may hold."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="forgeron_screen", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def read_json(path: Path):
    """The content of a JSON file, None when it cannot be read. A few thousand brackets are enough to stop the reader of Python."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None


def is_remote(written: str) -> bool:
    """True for //server/share in any spelling. Under Windows, asking whether such a path exists connects to that server with the user's account."""
    return unquote(str(written)).replace("\\", "/").lstrip().startswith("//")


def one_accent(text: str) -> str:
    """The same text with each accent stored the usual way: some tools of macOS store it apart from its letter, in the names of files too."""
    return unicodedata.normalize("NFC", text)


def named_file(base: Path, written: str) -> Path | None:
    """The file that a skill names, seen from the folder `base`. None for anything but a relative path: another drive, another machine, the home folder."""
    rel = unquote(str(written)).replace("\\", "/")
    return base / rel if re.match(r"[^/~\s:\x00][^:\x00]*$", rel) else None


def inside(base: Path, written) -> Path | None:
    """The same for a path read in a file that anyone may have written: it must also stay in `base`."""
    path = named_file(base, written) if isinstance(written, str) else None
    return path if path and ".." not in path.relative_to(base).parts else None


@functools.lru_cache(maxsize=None)
def python_command() -> str:
    """Command that really starts Python 3.9+ here: "python3", "python" or "py -3".

    On Windows, "python3" is often a Microsoft Store shortcut that only prints
    a message, so each candidate is run before being suggested.
    """
    for cmd in ("python3", "python", "py -3"):
        if not shutil.which(cmd.split()[0]):
            continue
        try:
            out = subprocess.run([*cmd.split(), "-I", "-c", "import sys; print(sys.version_info >= (3, 9))"],
                                 capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            continue
        if out.stdout.strip() == "True":
            return cmd
    return "python3"


# --------------------------------------------------------------------------
# Skill loading
# --------------------------------------------------------------------------

@dataclass
class Skill:
    root: Path
    skill_md: Path
    raw: str = ""
    has_bom: bool = False
    has_crlf: bool = False
    frontmatter: dict = field(default_factory=dict)
    frontmatter_text: str = ""
    frontmatter_error: YamlError | None = None
    frontmatter_unsupported: YamlUnsupported | None = None
    frontmatter_found: bool = False
    body: str = ""
    body_start_line: int = 1
    decode_error: str | None = None

    @property
    def name(self) -> str:
        v = self.frontmatter.get("name")
        return plain(v if isinstance(v, str) else self.root.name)

    @property
    def description(self) -> str:
        v = self.frontmatter.get("description")
        return v if isinstance(v, str) else ""

    @property
    def headless(self) -> bool:
        """No agent can read its header: it never starts."""
        return not self.frontmatter_found or bool(self.frontmatter_error) and not self.frontmatter_error.repaired


def split_frontmatter(text: str) -> tuple[str | None, str, int]:
    """Return (frontmatter_text or None, body, body_start_line)."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None, text, 1
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") in ("---", "..."):
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1:]), i + 2
    return None, text, 1


def _salvage(fm: str) -> dict:
    """Read the top-level keys that parse on their own when the whole block does not."""
    found: dict = {}
    for chunk in re.split(r"\n(?=[^\s#-])", fm):
        try:
            found.update(parse_yaml(chunk))
        except YamlError:
            m = re.match(r"([A-Za-z_][\w-]*):[ \t]+(\S.*)$", chunk.split("\n", 1)[0])
            if m and m.group(1) in ("name", "description"):
                found[m.group(1)] = re.sub(r"^[&!]\S+\s+", "", m.group(2)).strip().strip("\"'")
    return found


def find_skill_md(path: Path) -> Path | None:
    if path.name == "SKILL.md" and path.is_file():
        return path
    try:
        names = [n for n in os.listdir(path) if n.lower() == "skill.md"]       # the real name: Windows would find skill.md under the name SKILL.md
    except OSError:
        return None
    return next((path / n for n in sorted(names) if not (is_link(path / n) and is_remote(leads_to(path / n))) and (path / n).is_file()), None)


def load_skill(path: str | Path) -> Skill:
    p = user_path(path)
    skill_md = find_skill_md(p)
    root = p.parent if p.is_file() else p
    sk = Skill(root=root.resolve() if root.exists() else root, skill_md=skill_md or root / "SKILL.md")
    if skill_md is None:
        return sk
    data = skill_md.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        sk.has_bom = True
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        sk.decode_error = str(exc)
        text = data.decode("utf-8", errors="replace")
    sk.has_crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    sk.raw = text
    fm, body, start = split_frontmatter(text)
    sk.body, sk.body_start_line = body, start
    if fm is not None:
        sk.frontmatter_found = True
        sk.frontmatter_text = fm
        try:
            sk.frontmatter = parse_yaml(fm)
        except YamlError as exc:
            if exc.line:
                exc.line += 1  # account for the opening '---'
            sk.frontmatter = _salvage(fm)
            if isinstance(exc, YamlUnsupported):
                sk.frontmatter_unsupported = exc
            else:
                sk.frontmatter_error = exc
    return sk


class UnsafeArchive(ValueError):
    """The archive tries to escape its folder or to hide its content."""


_DEVICE = re.compile(r"(?:con|prn|aux|nul|(?:com|lpt)[\d¹²³]|conin\$|conout\$)(?:\.|$)", re.I)


def kept_by_windows(name: str) -> bool:
    """A name of device, such as "aux" or "con.md": Windows makes no file or folder of that name."""
    return bool(_DEVICE.match(name))


def _entry_parts(name: str) -> list:
    """Folders and file of an archive entry. Raises UnsafeArchive when some system would put it elsewhere, or under another name."""
    parts = [p for p in name.replace("\\", "/").split("/") if p != "."]
    if any(not p or p != p.rstrip(" .") or re.search(r"[\x00-\x1f\x7f:]", p) or kept_by_windows(p) for p in parts):
        raise UnsafeArchive(f"chemin dangereux dans l'archive : {name!r}")
    return parts


def archive_files(zf: zipfile.ZipFile) -> list:
    """The files of an open archive. Windows PowerShell writes a folder "name\\", which Linux and macOS take for a file: with a text in it, it is one."""
    return [i for i in zf.infolist() if i.file_size or not i.filename.replace("\\", "/").endswith("/")]


_UNPACKED: dict = {}         # {skill folder: folder of the archive it comes from}
_WRITTEN: dict = {}          # {folder of an archive: the files unpacked in it}


def beside(root: Path) -> list:
    """[(relative path, path)] of what an archive holds beside its skill folder: whoever unpacks it receives that too."""
    real = Path(os.path.realpath(root))
    box = _UNPACKED.get(real)
    return [(rel, path) for rel, path in iter_skill_files(box, include_ignored=True) if rel.split("/")[0] != real.name] if box else []


def taken_away(root: Path) -> list:
    """The files of an archive that are no longer there once it is unpacked: an antivirus removes what it takes for a virus."""
    real = Path(os.path.realpath(root))
    return [os.path.relpath(path, real).replace(os.sep, "/") for box in (real, real.parent) for path in _WRITTEN.get(box, ()) if not os.path.lexists(path)]


def open_skill(path: str | Path) -> Path:
    """Return the skill folder for a folder, a SKILL.md or a .skill/.zip archive.

    Archives are unpacked, never executed, into a temporary folder removed at
    exit. Raises UnsafeArchive on a trapped one, ValueError on an unreadable one.
    """
    p = user_path(path)
    if not p.is_file() or p.suffix.lower() not in (".skill", ".zip"):
        return p.parent if p.is_file() else p
    dest = Path(os.path.realpath(tempfile.mkdtemp(prefix="forgeron-")))
    atexit.register(shutil.rmtree, dest, ignore_errors=True)
    written = _WRITTEN[dest] = []
    try:
        with zipfile.ZipFile(p) as zf:
            infos = archive_files(zf)
            if len(infos) > MAX_ARCHIVE_FILES or sum(i.file_size for i in infos) > MAX_ARCHIVE_BYTES:
                raise UnsafeArchive("archive anormalement grosse une fois décompressée : refusée")
            seen = set()
            for i in infos:
                parts = _entry_parts(i.filename)
                if (i.external_attr >> 16) & 0o170000 == 0o120000:
                    raise UnsafeArchive(f"lien symbolique dans l'archive : {i.filename!r}")
                twin = unicodedata.normalize("NFC", "/".join(parts)).casefold()
                if twin in seen:
                    raise UnsafeArchive(f"deux fichiers du même nom dans l'archive : {i.filename!r}. Selon le logiciel qui l'ouvre, l'un ou l'autre serait installé")
                seen.add(twin)
                if i.flag_bits & 0x1:
                    raise UnsafeArchive("archive protégée par mot de passe : son contenu échappe à l'audit, refusée")
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(i) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                written.append(target)
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError) as exc:
        raise ValueError(f"archive illisible : {trouble(exc) if isinstance(exc, OSError) else exc}") from None
    if find_skill_md(dest) is None:
        inner = [d for d in sorted(dest.iterdir()) if d.is_dir() and find_skill_md(d)]
        if len(inner) == 1:
            _UNPACKED[inner[0]] = dest
            return inner[0]
    return dest


STARTS_ALONE = (b"#!", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")       # a script that names its program, a program for Linux, for macOS (one processor, several)


def write_text(path: Path, text: str, newline: str = "\n") -> None:
    """Write UTF-8 text with the given line ending, LF by default on every platform."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").replace("\n", newline).encode("utf-8"))


# --------------------------------------------------------------------------
# All or nothing: a full disk, a file in use or an interruption never leaves half a result
# --------------------------------------------------------------------------

LOCK_WAIT, LOCK_STALE = 15, 60          # seconds


def move(source: Path, target: Path, replace: bool = False) -> None:
    """Rename a file or a folder, waiting for an antivirus that may hold what was just written. `replace`: `source` is only the draft of `target`."""
    for pause in (0.2, 0.4, 0.6, 0.8, 1, 0):
        try:
            (os.replace if replace else os.rename)(source, target)
            return
        except (PermissionError, IsADirectoryError):          # the second one: Linux and macOS, for a file that would replace a folder
            if not pause or os.path.isdir(target):
                if replace and os.path.isdir(target):
                    raise IsADirectoryError(f"{target} est un dossier : donne le nom d'un fichier") from None
                what = f"d'écrire {target}" if replace else f"de déplacer {source} vers {target}"
                raise PermissionError(f"impossible {what} : un programme l'utilise, ou le dossier est protégé. Ferme ce programme, puis relance.") from None
            time.sleep(pause)


def replace_text(path: Path, text: str, newline: str = "\n") -> None:
    """write_text in one go: whoever reads the file sees the old content or the new one."""
    path = Path(path)
    draft = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        write_text(draft, text, newline)
        move(draft, path, replace=True)
    finally:
        with contextlib.suppress(OSError):
            draft.unlink()


@contextlib.contextmanager
def whole_folder(target: Path):
    """Gives a draft folder beside `target`, which takes its name once it is complete."""
    if os.path.lexists(target):
        raise FileExistsError(f"{target} existe déjà")
    draft = target.with_name(f".{os.getpid()}.{target.name}")          # never shorter than the final name: Windows limits the length of a path
    shutil.rmtree(draft, ignore_errors=True)
    draft.mkdir(parents=True)
    try:
        yield draft
        move(draft, target)
    finally:
        shutil.rmtree(draft, ignore_errors=True)


@contextlib.contextmanager
def alone(path: Path):
    """Hold a file while it is read, changed and written back: agents start several commands at once."""
    lock, end = path.with_name(f".{path.name}.lock"), time.monotonic() + LOCK_WAIT
    lock.parent.mkdir(parents=True, exist_ok=True)
    refused = 0
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError) as exc:
            refused = refused + 1 if isinstance(exc, PermissionError) else 0          # Windows refuses a name that is being deleted, for a moment
            if refused > 50:
                raise
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > LOCK_STALE:        # its command was stopped
                    lock.unlink()
                    continue
            if time.monotonic() > end:
                raise OSError(f"{path} est utilisé par une autre commande. Attends qu'elle finisse ; si aucune ne tourne, supprime {lock}") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


def folder_name(name: str) -> str:
    """The name of a skill as the name of a folder: it comes from a file that anybody may have written."""
    clean = re.sub(r"[^\w-]+", "-", str(name)).strip("-_")[:80] or "skill"
    return clean + "-skill" * kept_by_windows(clean)


# --------------------------------------------------------------------------
# Files of a skill
# --------------------------------------------------------------------------

def is_link(path: Path) -> bool:
    """True for a symbolic link or a Windows junction, which Python takes for an ordinary folder."""
    try:
        return Path(path).is_symlink() or getattr(os.lstat(path), "st_reparse_tag", 0) == 0xA0000003
    except OSError:
        return False


def leads_to(path: Path) -> str:
    """The real place of a link. Only its written address when that is on another machine: following it would connect to that machine."""
    with contextlib.suppress(OSError):
        written = re.sub(r"^\\\\\?\\(UNC\\)?", lambda m: "\\\\" if m[1] else "", os.readlink(path))
        if is_remote(written):
            return written
    return os.path.realpath(path)


def loaded_files(root: Path) -> list:
    """[(relative path, path)] of what an agent may load: everything but the caches and the tests (root evals/ folder)."""
    kept = []
    for rel, path in iter_skill_files(root, include_ignored=True):
        parts = rel.split("/")
        if not (parts[0] == "evals" or CACHE_DIRS & set(parts[:-1]) or parts[-1] in IGNORED_FILES or rel.endswith((".pyc", ".pyo"))):
            kept.append((rel, path))
    return kept


def digest(contents: dict) -> str:
    """Hash of {relative path: bytes}: same files, same hash, on any system. Line endings are normalised."""
    h = hashlib.sha256()
    for rel, data in sorted(contents.items()):
        if b"\x00" not in data[:8192]:
            data = data.replace(b"\r\n", b"\n")
        h.update(os.fsencode(rel) + b"\x00" + hashlib.sha256(data).digest())
    return "sha256:" + h.hexdigest()


def fingerprint(root: Path) -> str:
    """Content hash of what an agent loads. A link counts for the place it leads to."""
    kept = loaded_files(root)
    contents = read_files(kept)
    return digest({rel: b"-> " + os.readlink(path).encode("utf-8", "surrogateescape") if is_link(path) else contents[rel] or b"" for rel, path in kept})


def tested_mark(root: Path) -> str:
    """Hash of what can change the work of an agent: the fingerprint without the version number and the changelog, which every release rewrites."""
    contents = {rel: b"" if data is None else data for rel, data in read_files([f for f in loaded_files(root) if f[0].lower() != "changelog.md"]).items()}
    for rel in contents:
        if rel.lower() == "skill.md":
            contents[rel] = _without_version(contents[rel].replace(b"\r\n", b"\n"))
    return digest(contents)


def _without_version(data: bytes) -> bytes:
    """A SKILL.md without its version: the values of its header, since a first version may add "metadata" to it, then its text."""
    head, body, _ = split_frontmatter(data.decode("utf-8", "surrogateescape").lstrip("\ufeff"))
    if head is None:
        return data
    try:
        front = parse_yaml(head)
    except YamlError:
        kept = re.sub(r"(?m)^[ \t]*[\"']?version[\"']?[ \t]*:.*\n?", "", head + "\n")
    else:
        meta = front.get("metadata")
        meta = {k: v for k, v in meta.items() if k != "version"} if isinstance(meta, dict) else meta
        kept = json.dumps({**{k: v for k, v in front.items() if k not in ("version", "metadata")}, **({"metadata": meta} if meta else {})})
    return f"{kept}\n---\n{body}".encode("utf-8", "surrogateescape")


def walk(top: Path, onerror=None):
    """os.walk, but a link is never followed, not even to know what it is: that would connect to the machine it names. Symbolic links come with the files."""
    waiting = [Path(top)]
    while waiting:
        folder = waiting.pop()
        try:
            with os.scandir(folder) as entries:
                found = sorted((e.name, e.is_dir(follow_symlinks=False)) for e in entries)
        except OSError as exc:
            if onerror:
                onerror(exc)
            continue
        folders = [name for name, is_folder in found if is_folder]
        yield folder, folders, [name for name, is_folder in found if not is_folder]
        waiting += [folder / name for name in folders]


def unreadable(exc: OSError) -> None:
    """For walk(): stop at a folder that cannot be read rather than leave it out."""
    raise OSError(f"dossier illisible, ou chemin trop long : {exc.filename}") from exc


def iter_skill_files(root: Path, include_ignored: bool = False):
    """[(relative posix path, absolute Path)] of the files of the skill, sorted. Raises OSError rather than leave a folder out."""
    def ignored(name: str) -> bool:
        return not include_ignored and (name in IGNORED_DIRS or name.endswith("-workspace"))
    out = []
    for folder, folders, names in walk(root, unreadable):
        folders[:] = [d for d in folders if not ignored(d)]
        links = [d for d in folders if is_link(folder / d)]
        folders[:] = [d for d in folders if d not in links]
        for name in links + names:
            if not include_ignored and (name in IGNORED_FILES or name.endswith((".pyc", ".pyo"))) or ignored(name) and is_link(folder / name):
                continue
            out.append(((folder / name).relative_to(root).as_posix(), folder / name))
    out.sort(key=lambda t: t[0])
    return out


def decode_text(data: bytes | None) -> str | None:
    """UTF-8 text with LF line endings; None if the bytes look binary."""
    if data is None or b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None


def user_path(text) -> Path:
    """A path as the user writes it, "~" included. "~somebody" stays as it is when nobody has this name: Path.expanduser stops there."""
    return Path(os.path.expanduser(text))


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() else None          # a named pipe would wait for ever
    except OSError:
        return None


def blocked(path: str | Path) -> bool:
    """The antivirus of Windows keeps this file closed: Python only says "Invalid argument"."""
    try:
        import _winapi          # absent elsewhere
        _winapi.CloseHandle(_winapi.CreateFile(str(path), _winapi.GENERIC_READ, 7, 0, _winapi.OPEN_EXISTING, 0, 0))          # 7: shared with everybody
    except (ImportError, OSError) as exc:
        return getattr(exc, "winerror", 0) in (225, 226)          # it holds a virus, it was deleted for that
    return False


def read_text(path: Path) -> str | None:
    """Read a file as UTF-8 text; None if it looks binary or cannot be read."""
    return decode_text(_read_bytes(path))


def read_files(files: list) -> dict:
    """{relative path: bytes or None} for (rel, path) pairs, links left out.

    Reads in parallel: opening files one by one takes milliseconds each on
    Windows, which adds up on skills with thousands of files.
    """
    regular = [(rel, p) for rel, p in files if not is_link(p)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        return dict(zip((rel for rel, _ in regular), pool.map(_read_bytes, (p for _, p in regular))))


# --------------------------------------------------------------------------
# Markdown helpers
# --------------------------------------------------------------------------

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def split_fenced(md: str):
    """Yield (line_no, line, in_code_block) for each line; fence lines count as code."""
    fence = ""
    for i, line in enumerate(md.split("\n"), start=1):
        m = FENCE_RE.match(line)
        if fence:
            if m and m.group(1).startswith(fence) and not m.group(2).strip():
                fence = ""
            yield i, line, True
        elif m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = m.group(1)
            yield i, line, True
        else:
            yield i, line, False


@dataclass
class Section:
    """A heading and the text below it, up to the next heading. Level 0 = text before any heading."""
    level: int
    title: str
    start: int   # 1-based line of the heading (or first line)
    text: str


def sections(md: str) -> list:
    out = [Section(0, "", 1, "")]
    lines: list = [[]]
    for no, line, code in split_fenced(md):
        title = None if code else heading(line)
        if title:
            out.append(Section(*title, no, ""))
            lines.append([])
        else:
            lines[-1].append(line)
    for sec, content in zip(out, lines):
        sec.text = "\n".join(content).strip("\n")
    return out if out[0].text.strip() else out[1:]


def strip_code(md: str) -> str:
    """Return Markdown without fenced code blocks and inline code."""
    kept = [line for _, line, code in split_fenced(md) if not code]
    return re.sub(r"`[^`\n]*`", "", "\n".join(kept))


_TARGET = r"((?:[^()\s]|\([^()\s]*\))+)"      # "guide_(v2).md" is one file
LINK_RE = re.compile(rf"(?<!!)\[[^\[\]\n]*\]\({_TARGET}(?:\s+\"[^\"]*\")?\)")
IMG_RE = re.compile(rf"!\[[^\[\]\n]*\]\({_TARGET}\)")


def extract_links(md: str):
    """Return [(line_no, target)] for local Markdown links/images outside code blocks and comments."""
    links, hidden = [], False
    for no, line, code in split_fenced(md):
        if code:
            continue
        clean = ""
        for part in re.split(r"(<!--|-->)", re.sub(r"`[^`\n]*`", "", line)):
            if part in ("<!--", "-->"):
                hidden = part == "<!--"
            elif not hidden:
                clean += part
        for rx in (LINK_RE, IMG_RE):
            for m in rx.finditer(clean):
                target = m.group(1)
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]+:", target) or target.startswith("#") or target.startswith("mailto:"):
                    if target.startswith("#"):
                        links.append((no, target))
                    continue
                links.append((no, target))
    return links


def github_slug(heading: str) -> str:
    s = heading.strip().lower()
    s = re.sub(r"[`*_~]", "", s)
    s = re.sub(r"[^\w\- ]", "", s, flags=re.UNICODE)
    return s.replace(" ", "-")


def heading_slugs(md: str) -> set:
    slugs, counts = set(), {}
    for _, line, code in split_fenced(md):
        if code:
            continue
        title = heading(line)
        if title:
            base = github_slug(title[1])
            n = counts.get(base, 0)
            slugs.add(base if n == 0 else f"{base}-{n}")
            counts[base] = n + 1
    return slugs


def has_toc(md: str, window: int = 40) -> bool:
    head = "\n".join(md.split("\n")[:window])
    if re.search(r"^#{1,6}\s*(sommaire|table des mati[eè]res|contents|table of contents|toc|index)\b", head, re.I | re.M):
        return True
    return len(re.findall(r"\]\(#", head)) >= 3


def estimate_tokens(text: str) -> int:
    """Rough token estimate for Claude 4.7 and later, whose tokenizer cuts finer than before.

    Measured on real sessions: 2.3 characters per token in French and in code,
    2.7 in English. Other agents may count up to a third less.
    """
    return math.ceil(len(text) / CHARS_PER_TOKEN)


# --------------------------------------------------------------------------
# Description heuristics
# --------------------------------------------------------------------------

_FIRST_PERSON_RE = re.compile(
    r"\bI(?:['’](?:m|ll|ve|d))?\b|\b(?:[Mm]y|[Mm]ine|[Ww]e|[Ww]e['’](?:re|ll|ve)|[Oo]urs?)\b|"
    r"(?<![\w'’-])(?:[Jj]e|[Jj]['’](?=\w)|[Mm]oi|[Mm]on|[Mm]a|[Mm]es|[Nn]ous|[Nn]otre|[Nn]os)(?![\w'’-])")
_SECOND_PERSON_RE = re.compile(
    r"\b(?:you|you['’](?:re|ll|ve)|your|yours)\b|(?<![\w'’-])(?:tu|toi|ton|ta|tes|vous|votre|vos)(?![\w'’-])", re.I)
# French for "tone", not for "your": "le ton", "un nouveau ton", "ton de la marque", "style, ton et longueur".
_TONE_RE = re.compile(r"\b((?:le|un|du|au|ce|son|mon|notre|votre|leur|quel|chaque|aucun)(?: (?:même|bon|juste|seul|autre|nouveau))?) ton\b|\bton(?=\s*(?:[,.;:!?)]|$)|\s+(?:d(?:e|u|es)|et|ou)\b|\s+d['’])", re.I)
_QUOTED_RE = re.compile(r"\"[^\"]*\"|“[^”]{0,1000}”|«[^»]{0,1000}»|(?<!\w)'[^']{0,1000}'(?!\w)")

_WHEN_EN = (
    r"\buse(?:d)? (?:it |this |them |proactively )?(?:skill )?(?:when|whenever|for|if|to|any ?time|before|after|during|while|as soon as|on|with)\b|"
    r"\b(?:read|load|run|invoke|call|apply|consult|activate)\b[^.]{0,60}\b(?:when|whenever|before|after|if|any ?time|at the start|every|for any)\b|"
    r"\btrigger(?:s|ed)?\b(?: (?:on|when|for|whenever|include)|:)|\bwhen(?:ever)? (?:the |a )?(?:user|someone|you|asked|working|writing|creating|editing)\b|"
    r"\b(?:applies|activates) (?:when|to|for|on)\b"
)
_WHEN_FR = (
    r"\bà (?:utiliser|lire|charger|appliquer|lancer)(?: en premier| d['’]abord)? (?:quand|lorsqu|pour|si|dès|avant|après|chaque fois|à chaque)|"
    r"\butilise[rz]?(?:-le|-la| ce skill| cette compétence| ce guide)? (?:quand|lorsqu|pour|dès|si|avant|après|chaque fois)|"
    r"\bquand l['’]utilisat|\blorsqu[e'’]|\bdès qu[e'’]|\bs['’](?:utilise|applique|emploie) (?:quand|pour|dès|à|lorsqu|si)|\bse déclenche\b"
)
WHEN_RE = re.compile(_WHEN_EN + "|" + _WHEN_FR, re.I)


def unquoted(text: str) -> str:
    """Drop quoted passages: they show the user's words, not the description's own voice."""
    return _QUOTED_RE.sub(" ", text)


def person_issues(desc: str) -> list:
    """First- or second-person words used by the description itself.

    "Use when you have a spec" addresses the agent inside a trigger clause and
    is fine; "You can use this to…" and "I can help…" are not.
    """
    words = set()
    for sentence in re.split(r"(?<=[.!?;])\s+", _TONE_RE.sub(r"\1 ", unquoted(desc))):
        words.update(m.group(0) for m in _FIRST_PERSON_RE.finditer(sentence))
        when = WHEN_RE.search(sentence)
        subject = re.match(r"\s*(?:you can|you could|you may|vous pouvez|tu peux)\b", sentence, re.I)
        if subject or not when:
            words.update(m.group(0) for m in _SECOND_PERSON_RE.finditer(sentence))
    return sorted(words)


def has_when_clause(desc: str) -> bool:
    return bool(WHEN_RE.search(desc))


# --------------------------------------------------------------------------
# Findings and reports
# --------------------------------------------------------------------------

SEVERITY_ORDER = {"critical": 5, "high": 4, "error": 4, "medium": 3, "warning": 2, "low": 1, "info": 0}
SEVERITY_LABEL_FR = {"critical": "CRITIQUE", "high": "ÉLEVÉ", "error": "ERREUR", "medium": "MOYEN",
                     "warning": "AVERT.", "low": "FAIBLE", "info": "INFO"}


@dataclass
class Finding:
    code: str
    severity: str
    message: str
    file: str = ""
    line: int | None = None
    hint: str = ""
    evidence: str = ""
    suppressed: str = ""

    def location(self) -> str:
        if self.file and self.line:
            return f"{self.file}:{self.line}"
        return self.file

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", None)}


def format_findings(findings: list, show_hint: bool = True) -> str:
    lines = []
    for f in sorted(findings, key=lambda f: (-SEVERITY_ORDER.get(f.severity, 0), f.file, f.line or 0, f.code)):
        loc = f.location()
        head = f"[{SEVERITY_LABEL_FR.get(f.severity, f.severity.upper())}] {f.code}"
        lines.append(f"{head} {loc + ' — ' if loc else ''}{f.message}")
        if f.evidence:
            lines.append(f"      preuve : {f.evidence[:160]}")
        if show_hint and f.hint:
            lines.append(f"      → {f.hint}")
        if f.suppressed:
            lines.append(f"      (supprimé : {f.suppressed})")
    return "\n".join(map(plain, lines))


def print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def die(message: str, code: int = 2) -> None:
    print(f"Erreur : {message}", file=sys.stderr)
    sys.exit(code)


def trouble(exc: OSError) -> str:
    """A file problem in plain words."""
    if not exc.filename or not exc.strerror:
        return str(exc)
    place = exc.filename2 or exc.filename
    reason = ("l'antivirus de cet ordinateur bloque ce fichier, où il voit un virus" if blocked(place) else "un programme utilise ce fichier, ou il est protégé" if isinstance(exc, PermissionError) else
              "chemin trop long pour Windows" if os.name == "nt" and len(str(place)) > 247 else exc.strerror)
    return f"{place} : {reason}"


class _Output(io.RawIOBase):
    """An output that keeps taking the text once its reader has left, as "| head" does: the script finishes its work, and its code stays true."""

    def __init__(self, raw):
        self._raw, self._nobody = raw, False

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        return self._raw.fileno()

    def write(self, data) -> int | None:
        if not self._nobody:
            try:
                return self._raw.write(data)
            except OSError as exc:
                if not isinstance(exc, BrokenPipeError) and exc.errno != errno.EINVAL:      # the second is what Windows says
                    raise
                self._nobody = True
        return len(data)


def run(main) -> None:
    """End a script with the code of its `main`. A file that cannot be read or written gives a message, not a trace."""
    code = 0
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            raw = getattr(stream.buffer, "raw", stream.buffer)          # no buffer under "python -u"
            setattr(sys, name, io.TextIOWrapper(io.BufferedWriter(_Output(raw)), encoding=stream.encoding, errors=stream.errors,
                                                line_buffering=stream.line_buffering or raw is stream.buffer))
    try:
        try:
            code = main()
        except SystemExit as exc:
            code = exc.code
        if sys.stdout:               # none with ">&-", or in a service
            sys.stdout.flush()       # what is still waiting would otherwise fail after the last line of this function
    except KeyboardInterrupt:
        print("Interrompu.", file=sys.stderr)
        sys.exit(130)
    except OSError as exc:
        die(trouble(exc))
    except RuntimeError as exc:
        loop = re.match(r"Symlink loop from (['\"])(.*)\1$", str(exc), re.S)       # Path.resolve(), up to Python 3.12
        if not loop:
            raise
        die(f"ce lien mène à lui-même : {loop[2]}")
    sys.exit(code)
