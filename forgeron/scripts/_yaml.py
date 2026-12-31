"""YAML parser for SKILL.md frontmatter (standard library only, Python 3.9+).

Covers what real skills write: nested mappings and lists, lists of mappings
(Claude Code hooks), inline {…} and […] collections over several lines, quoted
and plain scalars over several lines, | and > blocks, comments. Scalars follow
YAML 1.1 like PyYAML, which Anthropic's packager uses ("on" is a boolean).

Raises YamlError on invalid YAML and YamlUnsupported (a subclass) on valid
YAML that no SKILL.md needs: anchors, aliases, tags, complex keys.
Not meant to be run directly.
"""
from __future__ import annotations

import re


class YamlError(Exception):
    """Invalid YAML. `line` is 1-based inside the parsed text; `repaired` is true when Claude Code copes with it."""

    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.repaired = False

    def __str__(self) -> str:
        return f"ligne {self.line} : {self.message}" if self.line else self.message


class YamlUnsupported(YamlError):
    """Valid YAML that this parser does not handle."""


_INT_RE = re.compile(r"^[-+]?(?:0|[1-9][0-9_]*)$")
_HEX_RE = re.compile(r"^[-+]?0x[0-9a-fA-F_]+$")
_FLOAT_RE = re.compile(r"^[-+]?(?:\d[\d_]*\.\d*|\.\d+|\d[\d_]*(?:\.\d*)?[eE][-+]?\d+)$")
_BLOCK_HEADER_RE = re.compile(r"^([|>])(?:([+-])([1-9])?|([1-9])([+-])?)?\s*(?:#.*)?$")
_ESCAPES = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r", "e": "\x1b",
    " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}
_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}

COLON_HINT = ("« : » suivi d'un espace dans une valeur non entre guillemets (YAML invalide) : "
              "mets la valeur entre guillemets ou utilise `>-`")


def convert_plain(value: str):
    """Convert an unquoted scalar the way YAML 1.1 does."""
    low = value.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", ""):
        return None
    if _INT_RE.match(value):
        return int(value.replace("_", "")) if len(value) < 300 else value          # Python refuses to read a longer one
    if _HEX_RE.match(value):
        return int(value.replace("_", ""), 16)
    if _FLOAT_RE.match(value):
        return float(value.replace("_", ""))
    return value


def _strip_comment(text: str) -> str:
    """Drop a trailing comment (a # at the start or after a space) from unquoted text."""
    m = re.search(r"(?:^|\s)#", text)
    return text[: m.start()].rstrip() if m else text.rstrip()


def _has_mapping_colon(text: str) -> bool:
    return bool(re.search(r":(?:\s|$)", text))


class _Parser:
    def __init__(self, text: str):
        self.lines = [ln.rstrip("\r") for ln in text.split("\n")]

    # -- line helpers -------------------------------------------------------
    def _is_blank(self, i: int) -> bool:
        s = self.lines[i].strip()
        return not s or s.startswith("#")

    def _next_content(self, i: int) -> int:
        while i < len(self.lines) and self._is_blank(i):
            i += 1
        return i

    def _indent(self, i: int) -> int:
        line = self.lines[i]
        lead = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in lead:
            raise YamlError("tabulation dans l'indentation (YAML n'accepte que des espaces)", i + 1)
        return len(lead)

    @staticmethod
    def _is_seq_item(text: str) -> bool:
        return text == "-" or text.startswith(("- ", "-\t"))

    # -- keys ---------------------------------------------------------------
    def _split_key(self, text: str, i: int):
        """Return (key, rest) when text is "key: rest", else None."""
        if text.startswith("? ") or text == "?":
            raise YamlUnsupported("clé complexe « ? » non prise en charge", i + 1)
        if text[0] in "\"'":
            end = self._closing_quote(text)
            if end is None:
                return None
            after = text[end + 1:]
            m = re.match(r"\s*:(?:\s+|$)", after)
            if not m:
                return None
            key = self._quoted_inline(text[: end + 1], i)
            return key, after[m.end():]
        if text[0] in "[]{},#|>@`%":
            return None
        m = re.search(r":(?:\s+|$)", text)
        if not m:
            return None
        key = text[: m.start()]
        if re.search(r"\s#", key):
            return None
        if key[:1] in "&*!":
            raise YamlUnsupported("ancres, alias et étiquettes YAML non pris en charge", i + 1)
        return key.rstrip(), text[m.end():]

    @staticmethod
    def _closing_quote(text: str) -> int | None:
        quote, i = text[0], 1
        while i < len(text):
            c = text[i]
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote:
                if quote == "'" and text[i + 1: i + 2] == "'":
                    i += 2
                    continue
                return i
            i += 1
        return None

    def _quoted_inline(self, text: str, i: int) -> str:
        return self._unescape(text[1:-1], i) if text[0] == '"' else text[1:-1].replace("''", "'")

    @staticmethod
    def _unescape(text: str, i: int) -> str:
        out, k = [], 0
        while k < len(text):
            c = text[k]
            if c != "\\":
                out.append(c)
                k += 1
                continue
            n = text[k + 1: k + 2]
            if n in _HEX_ESCAPES:
                size = _HEX_ESCAPES[n]
                digits = text[k + 2: k + 2 + size]
                if not re.fullmatch(r"[0-9a-fA-F]{%d}" % size, digits):
                    raise YamlError(f"séquence d'échappement incomplète \\{n}{digits}", i + 1)
                if int(digits, 16) > 0x10FFFF:
                    raise YamlError(f"caractère qui n'existe pas : \\{n}{digits}", i + 1)
                out.append(chr(int(digits, 16)))
                k += 2 + size
            elif n in _ESCAPES and n:
                out.append(_ESCAPES[n])
                k += 2
            else:
                raise YamlError(f"séquence d'échappement inconnue \\{n}", i + 1)
        text = "".join(out)
        return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace") if re.search("[\ud800-\udfff]", text) else text          # two halves of a character

    # -- nodes --------------------------------------------------------------
    def parse_document(self) -> dict:
        i = self._next_content(0)
        if i >= len(self.lines):
            return {}
        if self._indent(i) != 0:
            raise YamlError("la première clé ne doit pas être indentée", i + 1)
        if self.lines[i].startswith("{"):
            value, i = self._flow(i, 0)
        else:
            value, i = self._mapping(i, 0)
        i = self._next_content(i)
        if i < len(self.lines):
            raise YamlError("contenu inattendu", i + 1)
        return value

    def _node(self, i: int, indent: int):
        """Parse the node that starts on line i, whose first character is at `indent`."""
        text = self.lines[i][indent:]
        if self._is_seq_item(text):
            return self._sequence(i, indent)
        if self._split_key(text, i) is not None:
            return self._mapping(i, indent)
        return self._value(text, i, indent, indent - 1)

    def _mapping(self, i: int, indent: int):
        result: dict = {}
        while True:
            i = self._next_content(i)
            if i >= len(self.lines):
                break
            cur = self._indent(i)
            if cur < indent:
                break
            text = self.lines[i][cur:]
            if cur > indent:
                raise YamlError("indentation inattendue", i + 1)
            if self._is_seq_item(text):
                raise YamlError("élément de liste inattendu à ce niveau", i + 1)
            split = self._split_key(text, i)
            if split is None:
                raise YamlError(f"ligne non reconnue : « {text[:60]} » (attendu « clé: valeur »)", i + 1)
            key, rest = split
            if key in result:
                raise YamlError(f"clé « {key} » en double", i + 1)
            if _strip_comment(rest).strip():
                col = len(self.lines[i]) - len(rest)
                result[key], i = self._value(rest, i, col, indent)
            else:
                result[key], i = self._child(i + 1, indent, allow_same_indent_list=True)
        return result, i

    def _child(self, i: int, indent: int, allow_same_indent_list: bool):
        """Parse the block nested under a key or a dash; None when there is nothing."""
        j = self._next_content(i)
        if j < len(self.lines):
            cur = self._indent(j)
            if cur > indent:
                return self._node(j, cur)
            if allow_same_indent_list and cur == indent and self._is_seq_item(self.lines[j][cur:]):
                return self._sequence(j, cur)
        return None, i

    def _sequence(self, i: int, indent: int):
        items: list = []
        while True:
            i = self._next_content(i)
            if i >= len(self.lines):
                break
            cur = self._indent(i)
            text = self.lines[i][cur:]
            if cur < indent or (cur == indent and not self._is_seq_item(text)):
                break
            if cur > indent:
                raise YamlError("indentation inattendue dans la liste", i + 1)
            rest = text[1:].lstrip(" \t")
            if not _strip_comment(rest).strip():
                value, i = self._child(i + 1, indent, allow_same_indent_list=False)
            elif self._is_seq_item(rest) or self._split_key(rest, i) is not None:
                # "- key: value" and "- - x": reparse the rest as a block of its own
                col = len(self.lines[i]) - len(rest)
                self.lines[i] = " " * col + rest
                value, i = self._node(i, col)
            else:
                value, i = self._value(rest, i, len(self.lines[i]) - len(rest), indent)
            items.append(value)
        return items, i

    # -- values -------------------------------------------------------------
    def _value(self, text: str, i: int, col: int, parent_indent: int):
        """Parse a scalar or inline collection starting at column `col` of line i."""
        text = text.rstrip()
        first = text[0]
        if first in "|>":
            return self._block_scalar(text, i, parent_indent)
        if first in "\"'":
            return self._quoted(i, col, parent_indent)
        if first in "[{":
            return self._flow(i, col)
        if first in "&*!" and (first != "*" or re.fullmatch(r"\*[\w-]+\s*(?:#.*)?", text)):
            raise YamlUnsupported("ancres, alias et étiquettes YAML non pris en charge", i + 1)
        if first in "@`%*":
            raise YamlError(f"une valeur non entre guillemets ne peut pas commencer par « {first} »", i + 1)
        return self._plain(text, i, parent_indent)

    def _plain(self, text: str, i: int, parent_indent: int):
        value = _strip_comment(text)
        if _has_mapping_colon(value):
            raise YamlError(COLON_HINT, i + 1)
        ended = value != text.rstrip()  # a comment closes a plain scalar
        parts, blanks, i = [value], 0, i + 1
        while i < len(self.lines) and not ended:
            line = self.lines[i]
            if not line.strip():
                blanks += 1
                i += 1
                continue
            if self._indent(i) <= parent_indent or line.strip().startswith("#"):
                break
            piece = _strip_comment(line.strip())
            if _has_mapping_colon(piece):
                raise YamlError("ligne de suite qui ressemble à « clé: valeur » : indentation incorrecte ?", i + 1)
            ended = piece != line.strip()
            parts.append("\n" * blanks + piece if blanks else " " + piece)
            blanks = 0
            i += 1
        if len(parts) == 1:
            return convert_plain(value), i
        return "".join(parts), i

    def _quoted(self, i: int, col: int, parent_indent: int):
        """Quoted scalar, possibly folded over several lines."""
        start, quote = i, self.lines[i][col]
        chunk = self.lines[i][col:]
        raw = chunk
        while True:
            end = self._closing_quote(raw)
            if end is not None:
                break
            i += 1
            if i >= len(self.lines):
                kind = "guillemet double non fermé" if quote == '"' else "apostrophe non fermée"
                raise YamlError(kind, start + 1)
            if self.lines[i].strip() and self._indent(i) <= parent_indent:
                kind = "guillemet double non fermé" if quote == '"' else "apostrophe non fermée"
                raise YamlError(kind, start + 1)
            raw += "\n" + self.lines[i]
        rest = raw[end + 1:]
        if _strip_comment(rest).strip():
            raise YamlError("texte inattendu après la chaîne entre guillemets", i + 1)
        return self._quoted_inline(self._fold_quoted(raw[: end + 1], quote), start), i + 1

    @staticmethod
    def _fold_quoted(raw: str, quote: str) -> str:
        lines = raw.split("\n")
        if len(lines) == 1:
            return raw
        out, blanks = lines[0].rstrip(" \t"), 0
        for k, line in enumerate(lines[1:], start=1):
            piece = line.strip(" \t") if k < len(lines) - 1 else line.lstrip(" \t")
            if not piece:
                blanks += 1
                continue
            if quote == '"' and re.search(r"(?<!\\)(?:\\\\)*\\$", out) and not blanks:
                out = out[:-1] + piece  # escaped line break: join without a space
            else:
                out += ("\n" * blanks if blanks else " ") + piece
            blanks = 0
        return out

    def _block_scalar(self, header: str, i: int, parent_indent: int):
        m = _BLOCK_HEADER_RE.match(header)
        if not m:
            raise YamlError(f"en-tête de bloc invalide « {header} »", i + 1)
        style = m.group(1)
        chomp = m.group(2) or m.group(5) or ""
        explicit = m.group(3) or m.group(4)
        block_indent = parent_indent + int(explicit) if explicit else None
        if explicit and parent_indent < 0:
            block_indent = int(explicit)
        content: list = []
        i += 1
        while i < len(self.lines):
            line = self.lines[i]
            if not line.strip():
                content.append(line[block_indent:] if block_indent is not None and len(line) > block_indent else "")
                i += 1
                continue
            ind = len(line) - len(line.lstrip(" "))
            if block_indent is None:
                if ind <= parent_indent:
                    break
                block_indent = ind
            if ind < block_indent:
                break
            content.append(line[block_indent:])
            i += 1
        trailing = 0
        while content and not content[-1].strip():
            content.pop()
            trailing += 1
        text = "\n".join(content) if style == "|" else self._fold_block(content)
        if chomp == "+":
            # split("\n") yields one empty string after the final line break: do not count it as a blank line
            extra = trailing - (1 if i >= len(self.lines) and trailing else 0)
            text += "\n" * (1 + extra) if content else "\n" * extra
        elif chomp == "" and content:
            text += "\n"
        return text, i

    @staticmethod
    def _fold_block(content: list) -> str:
        out, blanks, prev_more = "", 0, False
        for k, line in enumerate(content):
            if not line.strip():
                blanks += 1
                continue
            more = line.startswith((" ", "\t"))
            if k == 0 or not out and not blanks:
                out += line
            elif more or prev_more:
                out += "\n" * (blanks + 1) + line
            else:
                out += ("\n" * blanks if blanks else " ") + line
            blanks, prev_more = 0, more
        return out

    # -- inline collections ---------------------------------------------------
    def _flow(self, i: int, col: int):
        """Parse {…} or […] starting at (line i, column col); may span lines."""
        self._fl, self._fc, start = i, col, i
        value = self._flow_node(start)
        rest = self.lines[self._fl][self._fc:]
        if _strip_comment(rest).strip():
            raise YamlError("texte inattendu après la collection entre crochets ou accolades", self._fl + 1)
        return value, self._fl + 1

    def _flow_skip(self, start: int) -> str:
        """Move to the next significant character and return it."""
        while self._fl < len(self.lines):
            line = self.lines[self._fl]
            while self._fc < len(line) and line[self._fc] in " \t":
                self._fc += 1
            if self._fc < len(line) and not (line[self._fc] == "#" and (self._fc == 0 or line[self._fc - 1] in " \t")):
                return line[self._fc]
            self._fl += 1
            self._fc = 0
        raise YamlError("crochet ou accolade non fermé", start + 1)

    def _flow_node(self, start: int):
        c = self._flow_skip(start)
        if c == "[":
            return self._flow_list(start)
        if c == "{":
            return self._flow_map(start)
        return self._flow_scalar(start)[0]

    def _flow_list(self, start: int) -> list:
        self._fc += 1
        items: list = []
        while True:
            c = self._flow_skip(start)
            if c == "]":
                self._fc += 1
                return items
            if c == ",":
                raise YamlError("virgule en trop dans la liste", self._fl + 1)
            value = self._flow_node(start)
            c = self._flow_skip(start)
            if c == ":":  # "[a: 1]" is a single-pair mapping
                self._fc += 1
                value = {value: self._flow_node(start)}
                c = self._flow_skip(start)
            items.append(value)
            if c == ",":
                self._fc += 1
            elif c != "]":
                raise YamlError(f"« , » ou « ] » attendu, trouvé « {c} »", self._fl + 1)

    def _flow_map(self, start: int) -> dict:
        self._fc += 1
        result: dict = {}
        while True:
            c = self._flow_skip(start)
            if c == "}":
                self._fc += 1
                return result
            if c in ",[{":
                raise YamlError(f"clé attendue, trouvé « {c} »", self._fl + 1)
            key, line = self._flow_scalar(start)
            if key in result:
                raise YamlError(f"clé « {key} » en double", line)
            value = None
            c = self._flow_skip(start)
            if c == ":":
                self._fc += 1
                c = self._flow_skip(start)
                if c not in ",}":
                    value = self._flow_node(start)
                    c = self._flow_skip(start)
            result[key] = value
            if c == ",":
                self._fc += 1
            elif c != "}":
                raise YamlError(f"« , » ou « }} » attendu, trouvé « {c} »", self._fl + 1)

    def _flow_scalar(self, start: int):
        """Return (value, line number) for a quoted or plain scalar inside a collection."""
        line_no = self._fl
        line = self.lines[self._fl]
        if line[self._fc] in "\"'":
            raw, quote = line[self._fc:], line[self._fc]
            while self._closing_quote(raw) is None:
                self._fl += 1
                if self._fl >= len(self.lines):
                    raise YamlError("guillemet non fermé", line_no + 1)
                raw += "\n" + self.lines[self._fl]
            end = self._closing_quote(raw)
            tail = raw[end + 1:]
            self._fc = len(self.lines[self._fl]) - len(tail)
            return self._quoted_inline(self._fold_quoted(raw[: end + 1], quote), line_no), line_no + 1
        if line[self._fc] in "&*!":
            raise YamlUnsupported("ancres, alias et étiquettes YAML non pris en charge", line_no + 1)
        m = re.match(r"(?:(?!:(?:[\s,\[\]{}]|$))(?!\s#)[^,\[\]{}])+", line[self._fc:])
        if not m:
            raise YamlError(f"caractère inattendu « {line[self._fc]} »", line_no + 1)
        self._fc += m.end()
        return convert_plain(m.group(0).strip()), line_no + 1


def _repaired(lines: list, line: int | None) -> bool:
    """Claude Code adds the missing quotes itself when a value of the first level holds on one line.

    Observed with version 2.1.352. Strict readers (the validator of the standard, claude.ai) refuse the file.
    """
    m = re.match(r"[\w-]+:\s+(\S.*)", lines[line - 1]) if line else None
    if not m:
        return False
    value = m.group(1).rstrip()
    quoted = value[0] in "\"'" and value[0] == value[-1]
    following = next((ln for ln in lines[line:] if ln.strip()), "")
    return not quoted and not following[:1].isspace() and (value[0] in "[{&*!%@`" or _has_mapping_colon(value))


def parse_yaml(text: str) -> dict:
    """Parse frontmatter text (without the --- lines) into Python objects."""
    try:
        return _Parser(text).parse_document()
    except YamlError as exc:
        exc.repaired = _repaired(text.splitlines(), exc.line)
        raise
    except (RecursionError, TypeError):
        raise YamlError("trop de niveaux imbriqués, ou une clé qui n'est pas un simple mot") from None
