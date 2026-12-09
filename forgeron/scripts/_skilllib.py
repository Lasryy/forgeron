"""Shared helpers for forgeron scripts (standard library only, Python 3.9+).

Contents: a restricted YAML parser for SKILL.md frontmatter, skill loading,
Markdown link extraction, heading slugs, token estimates, TF-IDF similarity,
and a small findings/report model. Not meant to be run directly.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field, asdict
from pathlib import Path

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
BODY_MAX_LINES = 500
BODY_TARGET_LINES = 300
BODY_MAX_TOKENS = 5000
TOC_THRESHOLD_LINES = 100
UPLOAD_MAX_BYTES = 30 * 1024 * 1024

# Directories never treated as part of the skill's content.
IGNORED_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".mypy_cache", ".pytest_cache", ".idea", ".vscode"}
IGNORED_FILES = {".DS_Store", "Thumbs.db"}

TEXT_EXTENSIONS = {
    ".md", ".txt", ".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".csv", ".tsv", ".html", ".htm", ".css", ".xml", ".ps1", ".rb", ".go", ".rs",
    ".sql", ".j2", ".jinja", ".tmpl", ".svg", ".env", "",
}
CODE_EXTENSIONS = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".rb", ".go", ".rs"}

# Placeholders left by init_skill.py templates.
PLACEHOLDER_RE = re.compile(r"\[À COMPLÉTER|\[TO COMPLETE|\{\{\s*(name|title|description|extra_frontmatter)\s*\}\}")


def ensure_utf8_stdio() -> None:
    """Avoid UnicodeEncodeError on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


# --------------------------------------------------------------------------
# Restricted YAML parser
# --------------------------------------------------------------------------

class YamlError(Exception):
    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line

    def __str__(self) -> str:
        return f"ligne {self.line} : {self.message}" if self.line else self.message


_PLAIN_FORBIDDEN_START = set("[]{}&*!|>%@`\"'")
_INT_RE = re.compile(r"^[-+]?\d+$")
_FLOAT_RE = re.compile(r"^[-+]?(\d+\.\d*|\.\d+|\d+(\.\d*)?[eE][-+]?\d+)$")


def _convert_plain(value: str):
    low = value.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", ""):
        return None
    if _INT_RE.match(value):
        return int(value)
    if _FLOAT_RE.match(value):
        return float(value)
    return value


def _strip_comment(s: str) -> str:
    """Remove a trailing ' #' comment from an unquoted value."""
    m = re.search(r"\s#", s)
    return s[: m.start()].rstrip() if m else s.rstrip()


def _parse_double_quoted(s: str, lineno: int) -> tuple[str, str]:
    out, i = [], 1
    escapes = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/", "r": "\r", "0": "\0", " ": " "}
    while i < len(s):
        c = s[i]
        if c == "\\":
            if i + 1 >= len(s):
                raise YamlError("échappement incomplet dans une chaîne entre guillemets", lineno)
            n = s[i + 1]
            if n in escapes:
                out.append(escapes[n]); i += 2; continue
            if n == "u" and i + 5 < len(s) + 0:
                out.append(chr(int(s[i + 2:i + 6], 16))); i += 6; continue
            raise YamlError(f"séquence d'échappement inconnue \\{n}", lineno)
        if c == '"':
            return "".join(out), s[i + 1:]
        out.append(c); i += 1
    raise YamlError("guillemet double non fermé (les chaînes sur plusieurs lignes ne sont pas prises en charge : utilise `>-`)", lineno)


def _parse_single_quoted(s: str, lineno: int) -> tuple[str, str]:
    out, i = [], 1
    while i < len(s):
        c = s[i]
        if c == "'":
            if i + 1 < len(s) and s[i + 1] == "'":
                out.append("'"); i += 2; continue
            return "".join(out), s[i + 1:]
        out.append(c); i += 1
    raise YamlError("apostrophe non fermée (les chaînes sur plusieurs lignes ne sont pas prises en charge : utilise `>-`)", lineno)


def _parse_inline_value(raw: str, lineno: int):
    """Parse a value written on the same line as its key."""
    s = raw.strip()
    if s.startswith('"'):
        val, rest = _parse_double_quoted(s, lineno)
        if _strip_comment(rest).strip():
            raise YamlError("texte inattendu après la chaîne entre guillemets", lineno)
        return val
    if s.startswith("'"):
        val, rest = _parse_single_quoted(s, lineno)
        if _strip_comment(rest).strip():
            raise YamlError("texte inattendu après la chaîne entre apostrophes", lineno)
        return val
    if s.startswith("["):
        body = _strip_comment(s)
        if not body.endswith("]"):
            raise YamlError("liste entre crochets non fermée sur la même ligne", lineno)
        inner = body[1:-1].strip()
        if not inner:
            return []
        items = []
        for part in inner.split(","):
            part = part.strip()
            if part.startswith(('"', "'")):
                items.append(_parse_inline_value(part, lineno))
            else:
                items.append(_convert_plain(part))
        return items
    if s.startswith("{"):
        if _strip_comment(s) == "{}":
            return {}
        raise YamlError("dictionnaire entre accolades non pris en charge : écris une clé par ligne", lineno)
    if s and s[0] in "&*!":
        raise YamlError("ancres, alias et étiquettes YAML non pris en charge", lineno)
    if s and s[0] in "@`%":
        raise YamlError(f"une valeur non entre guillemets ne peut pas commencer par « {s[0]} »", lineno)
    value = _strip_comment(s)
    if re.search(r":(\s|$)", value):
        raise YamlError("« : » suivi d'un espace dans une valeur non entre guillemets (YAML invalide) : mets la valeur entre guillemets ou utilise `>-`", lineno)
    return _convert_plain(value)


@dataclass
class _Line:
    no: int
    indent: int
    text: str  # stripped of indentation


def _prepare_lines(text: str) -> list[_Line]:
    lines = []
    for i, raw in enumerate(text.split("\n"), start=1):
        raw = raw.rstrip("\r")
        if not raw.strip() or raw.lstrip().startswith("#"):
            lines.append(_Line(i, -1, ""))  # blank/comment marker
            continue
        lead = raw[: len(raw) - len(raw.lstrip(" \t"))]
        if "\t" in lead:
            raise YamlError("tabulation dans l'indentation (YAML n'accepte que des espaces)", i)
        lines.append(_Line(i, len(lead), raw.lstrip(" ")))
    return lines


_KEY_RE = re.compile(r"^(?P<key>[^\s:#'\"\[\]{},][^:#]*?|\"[^\"]+\"|'[^']+')\s*:(?:\s+(?P<val>.*)|\s*$)")


def _parse_block_scalar(header: str, lines: list[_Line], idx: int, parent_indent: int, lineno: int, raw_lines: list[str]):
    m = re.match(r"^([|>])([+-]?)(\d?)\s*(#.*)?$", header)
    if not m:
        raise YamlError(f"en-tête de bloc invalide « {header} »", lineno)
    style, chomp = m.group(1), m.group(2)
    content: list[str] = []
    block_indent = None
    j = idx
    while j < len(lines):
        ln = lines[j]
        raw = raw_lines[ln.no - 1].rstrip("\r")
        if raw.strip() == "":
            content.append(""); j += 1; continue
        ind = len(raw) - len(raw.lstrip(" "))
        if block_indent is None:
            if ind <= parent_indent:
                break
            block_indent = ind
        if ind < block_indent:
            break
        content.append(raw[block_indent:])
        j += 1
    # trailing blank lines belong to chomping
    while content and content[-1] == "" and chomp != "+":
        content.pop()
    if style == "|":
        text = "\n".join(content)
    else:
        parts: list[str] = []
        para: list[str] = []
        for c in content:
            if c == "":
                if para:
                    parts.append(" ".join(para)); para = []
                parts.append("")
            elif c.startswith((" ", "\t")):
                if para:
                    parts.append(" ".join(para)); para = []
                parts.append(c)
            else:
                para.append(c)
        if para:
            parts.append(" ".join(para))
        out, prev_blank = [], False
        for p in parts:
            if p == "":
                out.append("\n"); prev_blank = True
            else:
                if out and not prev_blank and not out[-1].endswith("\n"):
                    out.append("\n" if p.startswith((" ", "\t")) else " ")
                out.append(p); prev_blank = False
        text = "".join(out)
    if chomp == "":
        text = text + "\n" if text else text
    return text, j


def _parse_mapping(lines: list[_Line], idx: int, indent: int, raw_lines: list[str]):
    result: dict = {}
    keylines: dict = {}
    while idx < len(lines):
        ln = lines[idx]
        if ln.indent == -1:
            idx += 1; continue
        if ln.indent < indent:
            break
        if ln.indent > indent:
            raise YamlError("indentation inattendue", ln.no)
        if ln.text.startswith("- ") or ln.text == "-":
            raise YamlError("élément de liste inattendu à ce niveau", ln.no)
        m = _KEY_RE.match(ln.text)
        if not m:
            raise YamlError(f"ligne non reconnue : « {ln.text[:60]} » (attendu « clé: valeur »)", ln.no)
        key = m.group("key").strip()
        if key[:1] in "\"'":
            key = key[1:-1]
        if key in result:
            raise YamlError(f"clé « {key} » en double", ln.no)
        val = m.group("val")
        idx += 1
        if val is not None and val.strip() and not val.strip().startswith("#"):
            v = val.strip()
            if v[0] in "|>" and re.match(r"^[|>][+-]?\d?\s*(#.*)?$", v):
                result[key], idx = _parse_block_scalar(v, lines, idx, indent, ln.no, raw_lines)
            else:
                parsed = _parse_inline_value(v, ln.no)
                # plain multi-line continuation
                if isinstance(parsed, str) and not v.startswith(("'", '"')):
                    cont = []
                    while idx < len(lines) and (lines[idx].indent == -1 or lines[idx].indent > indent):
                        if lines[idx].indent == -1:
                            break
                        t = lines[idx].text
                        if re.search(r":(\s|$)", t) and _KEY_RE.match(t):
                            raise YamlError("ligne de suite qui ressemble à « clé: valeur » : indentation incorrecte ?", lines[idx].no)
                        cont.append(_strip_comment(t)); idx += 1
                    if cont:
                        parsed = " ".join([parsed] + cont)
                result[key] = parsed
        else:
            # nested block: mapping or list, or null
            j = idx
            while j < len(lines) and lines[j].indent == -1:
                j += 1
            if j < len(lines) and lines[j].indent > indent:
                child_indent = lines[j].indent
                if lines[j].text.startswith("- ") or lines[j].text == "-":
                    result[key], idx = _parse_list(lines, j, child_indent, raw_lines)
                else:
                    result[key], idx = _parse_mapping(lines, j, child_indent, raw_lines)
            elif j < len(lines) and lines[j].indent == indent and (lines[j].text.startswith("- ")):
                result[key], idx = _parse_list(lines, j, indent, raw_lines)
            else:
                result[key] = None
        keylines[key] = ln.no
    return result, idx


def _parse_list(lines: list[_Line], idx: int, indent: int, raw_lines: list[str]):
    items = []
    while idx < len(lines):
        ln = lines[idx]
        if ln.indent == -1:
            idx += 1; continue
        if ln.indent < indent or not (ln.text.startswith("- ") or ln.text == "-"):
            break
        if ln.indent > indent:
            raise YamlError("indentation inattendue dans la liste", ln.no)
        rest = ln.text[1:].strip()
        idx += 1
        if not rest:
            items.append(None); continue
        if _KEY_RE.match(rest) and not rest.startswith(("'", '"')):
            raise YamlError("listes de dictionnaires non prises en charge par ce parseur", ln.no)
        items.append(_parse_inline_value(rest, ln.no))
    return items, idx


def parse_yaml(text: str) -> dict:
    """Parse the restricted YAML subset used in SKILL.md frontmatter.

    Supported: key: value scalars (plain, quoted), block scalars (| and >,
    with chomping), nested mappings, simple lists (block or [a, b]),
    comments. Unsupported constructs raise YamlError instead of guessing.
    """
    raw_lines = text.split("\n")
    lines = _prepare_lines(text)
    first = next((ln for ln in lines if ln.indent != -1), None)
    if first is None:
        return {}
    if first.indent != 0:
        raise YamlError("la première clé ne doit pas être indentée", first.no)
    result, idx = _parse_mapping(lines, 0, 0, raw_lines)
    while idx < len(lines):
        if lines[idx].indent != -1:
            raise YamlError("contenu inattendu", lines[idx].no)
        idx += 1
    return result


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
    frontmatter_found: bool = False
    body: str = ""
    body_start_line: int = 1
    decode_error: str | None = None

    @property
    def name(self) -> str:
        v = self.frontmatter.get("name")
        return v if isinstance(v, str) else self.root.name

    @property
    def description(self) -> str:
        v = self.frontmatter.get("description")
        return v if isinstance(v, str) else ""


def split_frontmatter(text: str) -> tuple[str | None, str, int]:
    """Return (frontmatter_text or None, body, body_start_line)."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None, text, 1
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") in ("---", "..."):
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1:]), i + 2
    return None, text, 1


def find_skill_md(path: Path) -> Path | None:
    if path.is_file() and path.name == "SKILL.md":
        return path
    cand = path / "SKILL.md"
    if cand.is_file():
        return cand
    for alt in ("skill.md", "Skill.md"):
        if (path / alt).is_file():
            return path / alt
    return None


def load_skill(path: str | Path) -> Skill:
    p = Path(path).expanduser()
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
            parsed = parse_yaml(fm)
            if not isinstance(parsed, dict):
                raise YamlError("le frontmatter doit être un dictionnaire clé: valeur")
            sk.frontmatter = parsed
        except YamlError as exc:
            if exc.line:
                exc.line += 1  # account for the opening '---'
            sk.frontmatter_error = exc
    return sk


def iter_skill_files(root: Path, include_ignored: bool = False):
    """Yield (relative posix path, absolute Path) for files in the skill, sorted."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root)
        keep = []
        for d in dirnames:
            if not include_ignored and (d in IGNORED_DIRS or d.endswith("-workspace")):
                continue
            full = Path(dirpath) / d
            if full.is_symlink():
                out.append(((rel_dir / d).as_posix(), full))
                continue
            keep.append(d)
        dirnames[:] = sorted(keep)
        for f in filenames:
            if not include_ignored and (f in IGNORED_FILES or f.endswith((".pyc", ".pyo"))):
                continue
            out.append(((rel_dir / f).as_posix(), Path(dirpath) / f))
    out.sort(key=lambda t: t[0])
    return out


def read_text(path: Path) -> str | None:
    """Read a file as UTF-8 text; None if it looks binary."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


# --------------------------------------------------------------------------
# Markdown helpers
# --------------------------------------------------------------------------

FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})")


def split_fenced(md: str):
    """Yield (line_no, line, in_code_block) for each line."""
    in_code, fence = False, ""
    for i, line in enumerate(md.split("\n"), start=1):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group(2)
            if not in_code:
                in_code, fence = True, marker[0] * len(marker)
                yield i, line, True
                continue
            if marker.startswith(fence):
                in_code = False
                yield i, line, True
                continue
        yield i, line, in_code


def strip_code(md: str) -> str:
    """Return Markdown without fenced code blocks and inline code."""
    kept = [line for _, line, code in split_fenced(md) if not code]
    return re.sub(r"`[^`\n]*`", "", "\n".join(kept))


LINK_RE = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMG_RE = re.compile(r"!\[[^\]\n]*\]\(([^)\s]+)\)")


def extract_links(md: str):
    """Return [(line_no, target)] for local Markdown links/images outside code blocks."""
    links = []
    for no, line, code in split_fenced(md):
        if code:
            continue
        clean = re.sub(r"`[^`\n]*`", "", line)
        for rx in (LINK_RE, IMG_RE):
            for m in rx.finditer(clean):
                target = m.group(1)
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("#") or target.startswith("mailto:"):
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
        m = re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            base = github_slug(m.group(1))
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
    """Rough token estimate: ~4 characters per token (English); French runs ~10% higher."""
    return math.ceil(len(text) / 3.6)


# --------------------------------------------------------------------------
# Description heuristics
# --------------------------------------------------------------------------

PERSON_EN = re.compile(r"\b(I|I'm|I'll|I've|me|my|mine|we|we're|we'll|us|our|you|you're|you'll|your|yours)\b")
PERSON_FR = re.compile(r"(?<![\w'])(je|j'|moi|mon|nous|notre|nos|tu|toi|ton|vous|votre|vos)(?![\w])", re.I)
WHEN_RE = re.compile(
    r"\b(use (it |this( skill)? )?(when|whenever|for|if|to)|when (the )?user|whenever|trigger(s|ed)? (on|when)|invoke when|"
    r"applies when|à utiliser (quand|lorsque|pour|si|dès)|utilise[rz]?( ce skill)? (quand|lorsque|pour)|"
    r"quand l'utilisateur|lorsque|dès que|s'utilise (quand|pour))",
    re.I,
)
THIRD_PERSON_START = re.compile(
    r"^(This skill|Ce skill|Cette compétence|[A-Z][a-z]+(s|es)\b|[A-ZÀ-Ý][a-zà-ÿ]+(e|t|it|ise|ige|ère)\b)"
)


def person_issues(desc: str) -> list:
    words = set()
    for rx in (PERSON_EN, PERSON_FR):
        for m in rx.finditer(desc):
            words.add(m.group(0))
    # "us" inside acronyms like "US" is ignored by case-sensitivity of PERSON_EN
    return sorted(words)


def has_when_clause(desc: str) -> bool:
    return bool(WHEN_RE.search(desc))


# --------------------------------------------------------------------------
# Text similarity (TF-IDF, stdlib)
# --------------------------------------------------------------------------

STOPWORDS = set(
    """a an and are as at be but by for from has have how if in into is it its of on or that the their them then
    there these this to was were what when where which who will with without can do does done not no use used using
    user users want wants asks ask also only any all more most other some such than too very via
    le la les un une des du de d l et ou en au aux pour par sur dans avec sans ce cet cette ces qui que quoi dont
    est sont être a ont son sa ses leur leurs plus moins ne pas se s il elle ils elles on y quand lorsque si
    utilise utiliser utilisateur tout tous toute toutes comme mais donc car vers chez
    """.split()
)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _stem(w: str) -> str:
    for suf in ("ations", "ation", "ements", "ement", "ings", "ing", "ers", "ies", "ied", "eurs", "euse", "ees",
                "es", "ed", "er", "ly", "s", "e"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokenize(text: str) -> list:
    text = strip_accents(text.lower())
    words = re.findall(r"[a-z0-9]+(?:[.\-_][a-z0-9]+)*", text)
    out = []
    for w in words:
        if w in STOPWORDS or len(w) < 2:
            continue
        out.append(_stem(w))
    return out


class TfIdf:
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
# Skill discovery across agents
# --------------------------------------------------------------------------

PROJECT_SKILL_DIRS = (".claude/skills", ".agents/skills", ".cursor/skills", ".gemini/skills", ".codex/skills")
USER_SKILL_DIRS = ("~/.claude/skills", "~/.agents/skills", "~/.cursor/skills", "~/.gemini/skills", "~/.codex/skills")


def default_skill_roots(start: Path | None = None) -> list:
    roots = []
    cur = (start or Path.cwd()).resolve()
    home = Path.home().resolve()
    seen = set()
    while True:
        for d in PROJECT_SKILL_DIRS:
            p = cur / d
            if p.is_dir() and p.resolve() not in seen:
                seen.add(p.resolve()); roots.append(p)
        if (cur / ".git").exists() or cur == home or cur.parent == cur:
            break
        cur = cur.parent
    for d in USER_SKILL_DIRS:
        p = Path(d).expanduser()
        if p.is_dir() and p.resolve() not in seen:
            seen.add(p.resolve()); roots.append(p)
    plugins = Path("~/.claude/plugins").expanduser()
    if plugins.is_dir():
        for p in sorted(plugins.glob("**/skills")):
            if p.is_dir() and p.resolve() not in seen and len(p.relative_to(plugins).parts) <= 6:
                seen.add(p.resolve()); roots.append(p)
    return roots


def discover_skills(roots: list, max_depth: int = 4) -> list:
    """Return [(Path to SKILL.md)] found under roots (recursive, like Cursor)."""
    found = []
    for root in roots:
        root = Path(root).expanduser()
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
            depth = len(Path(dirpath).relative_to(root).parts)
            dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.endswith("-workspace") and depth < max_depth]
            if "SKILL.md" in filenames:
                found.append(Path(dirpath) / "SKILL.md")
    return found


def quick_meta(skill_md: Path) -> tuple:
    """Return (name, description) without failing on bad YAML."""
    sk = load_skill(skill_md)
    if sk.frontmatter and isinstance(sk.frontmatter.get("description"), str):
        return sk.name, sk.description
    m_name = re.search(r"^name:\s*(.+)$", sk.frontmatter_text, re.M)
    m_desc = re.search(r"^description:\s*(.+)$", sk.frontmatter_text, re.M)
    return (m_name.group(1).strip().strip("\"'") if m_name else skill_md.parent.name,
            m_desc.group(1).strip().strip("\"'") if m_desc else "")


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
    return "\n".join(lines)


def print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def die(message: str, code: int = 2) -> None:
    print(f"Erreur : {message}", file=sys.stderr)
    sys.exit(code)
