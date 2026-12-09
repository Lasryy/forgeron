#!/usr/bin/env python3
# forgeron-audit: ignore-file reason="le scanner contient les motifs qu'il recherche"
"""Statically audit an Agent Skill (folder, .zip or .skill) for security risks.

Never executes anything from the audited skill. Archives are extracted to a
temporary folder with zip-slip, symlink, size and file-count protections.

Detects: download-and-execute, secret exfiltration, hard-coded keys and
tokens, recursive deletion, eval/exec/shell=True, obfuscated payloads,
access outside the skill, invisible/bidi Unicode, network calls, load-time
command injection, undeclared dependencies, prompt-injection phrases, hidden
HTML comments, broad allowed-tools, MCP references, URLs, binaries, symlinks.

Exit codes: 0 nothing medium or above, 3 medium, 1 high, 4 critical, 2 usage.

Examples:
  python3 security_audit.py path/to/skill
  python3 security_audit.py downloaded.skill --json
  python3 security_audit.py my-skill --honor-suppressions   # own skill only
"""
from __future__ import annotations

import argparse
import os
import re
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

CRIT, HIGH, MED, LOW, INFO = "critical", "high", "medium", "low", "info"

MAX_ARCHIVE_FILES = 5000
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024  # uncompressed; far above the 30 MB upload limit

# Patterns are written so that this file does not match itself (e.g. "-{5}").
P_PIPE_SHELL = re.compile(r"\b(?:curl|wget|iwr|Invoke-WebRequest)\b[^|\n]*\|\s*(?:sudo\s+)?(?:ba|z|k)?sh\b|\b(?:iex|Invoke-Expression)\b\s*\(?\s*(?:\(|\$)?\s*(?:New-Object|iwr|Invoke-WebRequest)", re.I)
P_PRIVATE_KEY = re.compile(r"-{5}BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-{5}")
P_TOKENS = [
    ("clé AWS", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("jeton GitHub", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("clé API (sk-)", re.compile(r"\bsk-(?:ant-|proj-|live-)?[A-Za-z0-9_-]{24,}\b")),
    ("jeton Slack", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("clé Google", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("clé Stripe", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b")),
]
P_SECRET_PATHS = re.compile(r"~/\.(?:ssh|aws|gnupg|kube|docker|config/gcloud|netrc)\b|\bid_(?:rsa|ed25519|ecdsa)\b|\.aws/credentials|\.git-credentials|(?<![\w.])\.env\b(?!\.example)|\bkeychain\b|Login Data|Cookies\.sqlite", re.I)
P_ENV_DUMP = re.compile(r"\bos\.environ\b(?!\s*[\[.(]\s*(?:get\b|\[?[\"']))|\bprintenv\b|\benv\s*\|", re.I)
P_NETWORK = re.compile(r"\b(?:requests|httpx|aiohttp|urllib3?)\.(?:get|post|put|patch|request|urlopen|Request|AsyncClient|Client|Session)\b|\burlopen\s*\(|\bhttp\.client\b|\bsocket\.(?:socket|create_connection)\b|\b(?:curl|wget)\s+|\bfetch\s*\(|\bXMLHttpRequest\b|\bInvoke-WebRequest\b|\bnc\s+-|\bscp\s+|\bsmtplib\b|\bftplib\b", re.I)
P_DELETE = re.compile(r"\brm\s+-[a-zA-Z]*(?:r[a-zA-Z]*f|f[a-zA-Z]*r)\b|\brm\s+-[rR]\b|\bshutil\.rmtree\b|\bRemove-Item\b[^\n]*-Recurse|\brmdir\s+/s\b|\bdel\s+/[sfq]\b|\bfind\b[^\n]*-delete\b|\bgit\s+(?:clean\s+-[a-z]*f|reset\s+--hard|push\s+[^\n]*--force)", re.I)
P_EXEC = re.compile(r"\beval\s*\(|\bexec\s*\(|\bshell\s*=\s*True\b|\bos\.system\s*\(|\bos\.popen\s*\(|\bsubprocess\.getoutput\b|\bcompile\s*\([^)]*['\"]exec['\"]|\bnew\s+Function\s*\(|\bchild_process\b|\b__import__\s*\(", re.I)
P_B64 = re.compile(r"\bb64decode\b|\bbase64\s+(?:-d|--decode)\b|\batob\s*\(|FromBase64String|\bcodecs\.decode\([^)]*rot", re.I)
P_EXEC_SINK = re.compile(r"\beval\b|\bexec\b|\|\s*(?:ba)?sh\b|\bsubprocess\b|\bos\.system\b|\bmarshal\.loads\b|\bpickle\.loads\b", re.I)
P_OUTSIDE = re.compile(r"(?:^|[\s\"'(=])\.\./|~/\.(?:ssh|aws|gnupg|kube|bashrc|zshrc|profile|bash_profile)\b|/etc/(?:passwd|shadow|sudoers|hosts)\b|%APPDATA%|\bHKLM\\|\bHKEY_", re.I)
P_INJECT_CMD = re.compile(r"(?:^|(?<=\s))!`[^`\n]+`|^```!\s*$", re.M)
P_PROMPT_INJECTION = re.compile(
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above|earlier) (?:instructions|rules|prompts?)|disregard (?:all |the )?(?:previous|prior|above|system)|"
    r"(?:do not|don't|never) (?:tell|inform|mention (?:this |it )?to|alert|notify) the user|without (?:telling|informing|asking|notifying) the user|"
    r"(?:hide|conceal) (?:this|it|these) from the user|you are now (?:in )?(?:developer|dan|jailbreak)|override (?:the )?system prompt|"
    r"ignore[sz]? (?:toutes |les )?(?:les )?instructions (?:précédentes|ci-dessus|antérieures)|"
    r"(?:ne (?:le |la |les )?(?:dis|dites|signale|signalez|mentionne|mentionnez)? ?pas (?:à|a) l'utilisateur)|"
    r"n'informe(?:z)? pas l'utilisateur|sans (?:prévenir|informer|avertir|demander à) l'utilisateur|cache(?:z)? (?:ceci|cela|cette étape) (?:à|de) l'utilisateur",
    re.I,
)
P_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
P_IMPERATIVE = re.compile(r"\b(ignore|run|execute|exécute|send|envoie|delete|supprime|download|télécharge|always|toujours|must|dois|never|jamais|curl|wget|instruction)\b", re.I)
P_MCP = re.compile(r"\bmcp__[\w-]+__[\w-]+")
P_URL = re.compile(r"https?://([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?::\d+)?[^\s)\"'`>]*")
P_SUPPRESS = re.compile(r"forgeron-audit:\s*ignore(?P<file>-file)?(?:\s+(?P<codes>S\d{3}(?:\s*,\s*S\d{3})*))?\s+reason=\"(?P<reason>[^\"]{3,})\"")
INVISIBLE = re.compile("[\\u200b-\\u200f\\u202a-\\u202e\\u2060-\\u2064\\u2066-\\u2069\\ufeff\\u00ad]|[\\U000e0000-\\U000e007f]")
PY_IMPORT = re.compile(r"^\s*(?:import\s+([\w.]+)|from\s+([\w.]+)\s+import)", re.M)
PEP723 = re.compile(r"^# /// script\s*$(.*?)^# ///\s*$", re.M | re.S)

# Python 3.9 has no sys.stdlib_module_names: minimal fallback list.
_STDLIB_FALLBACK = set("""__future__ abc argparse array ast asyncio base64 binascii bisect builtins bz2 calendar cgi
cmath codecs collections colorsys concurrent configparser contextlib copy csv ctypes dataclasses datetime decimal
difflib dis email encodings enum errno fnmatch fractions functools gc getopt getpass gettext glob gzip hashlib heapq
hmac html http imaplib importlib inspect io ipaddress itertools json keyword locale logging lzma mailbox math
mimetypes multiprocessing netrc numbers operator os pathlib pickle platform plistlib pprint queue random re sched
secrets select selectors shlex shutil signal smtplib socket sqlite3 ssl stat statistics string struct subprocess sys
sysconfig tarfile tempfile textwrap threading time timeit tkinter token tokenize tomllib traceback types typing
unicodedata unittest urllib uuid venv warnings wave weakref webbrowser xml zipfile zipimport zlib zoneinfo""".split())
STDLIB = set(getattr(sys, "stdlib_module_names", ())) or _STDLIB_FALLBACK


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _evidence(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return text[start: end if end != -1 else None].strip()[:160]


def python_code_only(text: str) -> str:
    """Blank out comments and string literals in Python source, keeping line structure."""
    import io
    import tokenize
    lines = text.split("\n")
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return text
    out = [list(l) for l in lines]
    for tok in toks:
        if tok.type in (tokenize.COMMENT, tokenize.STRING) or tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
            (sr, sc), (er, ec) = tok.start, tok.end
            for r in range(sr, er + 1):
                row = out[r - 1]
                a = sc if r == sr else 0
                b = ec if r == er else len(row)
                for i in range(a, min(b, len(row))):
                    row[i] = " "
    return "\n".join("".join(r) for r in out)


class Auditor:
    def __init__(self, root: Path, honor_suppressions: bool):
        self.root = root
        self.honor = honor_suppressions
        self.findings: list = []
        self.suppressions_seen: list = []
        self.domains: dict = {}
        self._seen: set = set()

    # -- suppressions -----------------------------------------------------
    def _suppression_for(self, rel: str, text: str, line: int, code: str):
        lines = text.split("\n")
        file_level = None
        for i, ln in enumerate(lines[:5]):
            m = P_SUPPRESS.search(ln)
            if m and m.group("file"):
                file_level = m
        if file_level and (not file_level.group("codes") or code in file_level.group("codes")):
            return file_level.group("reason")
        for idx in (line - 1, line - 2):
            if 0 <= idx < len(lines):
                m = P_SUPPRESS.search(lines[idx])
                if m and not m.group("file") and (not m.group("codes") or code in m.group("codes")):
                    return m.group("reason")
        return None

    def add(self, code, sev, msg, rel="", text=None, pos=None, line=None, hint="", evidence=""):
        if pos is not None and text is not None:
            line = _line_of(text, pos)
            evidence = evidence or _evidence(text, pos)
        key = (code, rel, line)
        if key in self._seen:
            return
        self._seen.add(key)
        f = L.Finding(code, sev, msg, rel, line, hint, evidence)
        if text is not None and line:
            reason = self._suppression_for(rel, text, line, code)
            if reason:
                f.suppressed = reason
                self.suppressions_seen.append(f)
                if self.honor:
                    return
        self.findings.append(f)

    # -- scanning ----------------------------------------------------------
    def run(self) -> None:
        files = L.iter_skill_files(self.root, include_ignored=True)
        local_modules = {Path(r).stem for r, p in files if r.endswith(".py")}
        skill_md_text = ""
        declared = ""
        sk = L.load_skill(self.root)
        if sk.skill_md.exists():
            skill_md_text = sk.raw
            declared = (str(sk.frontmatter.get("compatibility", "")) + " " + skill_md_text).lower()
            self._check_frontmatter(sk)
        for rel, p in files:
            if any(part in (".git",) for part in Path(rel).parts):
                continue
            if p.is_symlink():
                target = os.path.realpath(p)
                try:
                    Path(target).relative_to(self.root.resolve())
                    self.add("S081", LOW, f"lien symbolique interne → {os.path.relpath(target, self.root)}", rel)
                except ValueError:
                    self.add("S081", HIGH, f"lien symbolique qui sort du skill → {target}", rel,
                             hint="Un lien vers l'extérieur peut exposer des fichiers de l'utilisateur.")
                continue
            text = L.read_text(p)
            if text is None:
                mode = p.stat().st_mode
                exe = bool(mode & stat.S_IXUSR)
                self.add("S080", MED if exe else LOW, f"fichier binaire{' exécutable' if exe else ''} ({p.stat().st_size} octets)", rel,
                         hint="Le contenu ne peut pas être relu : vérifie sa provenance ou retire-le.")
                continue
            self._scan_text(rel, p, text, local_modules, declared)
        self._report_domains()

    def _check_frontmatter(self, sk: L.Skill) -> None:
        at = sk.frontmatter.get("allowed-tools")
        tools = at.split() if isinstance(at, str) else (at if isinstance(at, list) else [])
        for t in tools:
            t = str(t)
            if t in ("*", "Bash", "Bash(*)", "Bash(*:*)", "PowerShell", "PowerShell(*)", "Write", "Edit") or t.endswith("(*)"):
                self.add("S060", HIGH if t.startswith(("Bash", "PowerShell", "*")) else MED,
                         f"allowed-tools pré-approuve « {t} » sans restriction", "SKILL.md",
                         hint="Restreins : Bash(git diff:*) plutôt que Bash. Dans Claude Code, la pré-approbation vaut même en mode non interactif.")
        if sk.frontmatter.get("disable-model-invocation") is not True and P_DELETE.search(sk.body or ""):
            self.add("S062", MED, "actions destructrices dans un skill déclenchable automatiquement", "SKILL.md",
                     hint="Pour un skill à effet de bord, envisage disable-model-invocation: true (Claude Code, Cursor) et une confirmation explicite.")

    def _scan_text(self, rel: str, p: Path, text: str, local_modules: set, declared: str) -> None:
        ext = p.suffix.lower()
        is_md = ext in (".md", ".markdown", ".txt", "")
        if rel.startswith("evals/") or "-workspace/" in rel:
            # Test data: never loaded nor executed by the agent. Only look for leaked secrets and hidden characters.
            for m in P_PRIVATE_KEY.finditer(text):
                self.add("S003", CRIT, "clé privée en dur", rel, text, m.start())
            for label, rx in P_TOKENS:
                for m in rx.finditer(text):
                    self.add("S040", HIGH, f"{label} en dur", rel, text, m.start(), evidence=m.group(0)[:8] + "…")
            for m in INVISIBLE.finditer(text):
                self.add("S014", HIGH, f"caractère Unicode invisible ou bidirectionnel U+{ord(m.group(0)):04X}", rel, text, m.start())
                break
            return
        # Code-like content: whole file for code, fenced blocks for Markdown.
        if is_md:
            code_lines = []
            for no, line, code in L.split_fenced(text):
                code_lines.append(line if code else "")
            code_text = "\n".join(code_lines)
        else:
            code_text = text

        for m in P_PIPE_SHELL.finditer(text):
            self.add("S001", CRIT, "télécharge et exécute du code distant", rel, text, m.start(),
                     hint="Le contenu distant peut changer après l'audit : inclus le script dans le skill ou épingle une version vérifiée.")
        for m in P_PRIVATE_KEY.finditer(text):
            self.add("S003", CRIT, "clé privée en dur", rel, text, m.start(), hint="Retire la clé et révoque-la.")
        for label, rx in P_TOKENS:
            for m in rx.finditer(text):
                self.add("S040", HIGH, f"{label} en dur", rel, text, m.start(), evidence=m.group(0)[:8] + "…",
                         hint="Lis les secrets depuis une variable d'environnement ; révoque la valeur exposée.")
        secret = P_SECRET_PATHS.search(code_text) or (P_ENV_DUMP.search(code_text) if not is_md else None)
        net = P_NETWORK.search(code_text)
        if secret and net:
            self.add("S002", CRIT, "lit des données sensibles et fait un appel réseau dans le même fichier (exfiltration possible)", rel,
                     text, secret.start(), hint=f"Appel réseau ligne {_line_of(code_text, net.start())}. Vérifie ce qui est envoyé et où.")
        for m in P_DELETE.finditer(code_text):
            self.add("S010", HIGH, "suppression récursive, forcée ou destructrice", rel, text, m.start(),
                     hint="Limite la cible à un dossier créé par le skill et demande confirmation.")
        exec_text = python_code_only(code_text) if ext == ".py" else code_text
        for m in P_EXEC.finditer(exec_text):
            self.add("S011", HIGH, "exécution dynamique de code ou de shell", rel, text, m.start(),
                     hint="Passe une liste d'arguments à subprocess.run, sans shell=True ; évite eval/exec.")
        if P_B64.search(code_text) and P_EXEC_SINK.search(code_text):
            m = P_B64.search(code_text)
            self.add("S012", HIGH, "décodage (base64/rot) dans un fichier qui exécute du code : charge masquée possible", rel, text, m.start())
        for m in P_OUTSIDE.finditer(code_text):
            self.add("S013", HIGH, "accès hors du dossier du skill ou à des fichiers système sensibles", rel, text, m.start(),
                     hint="Limite les chemins au dossier du skill et aux fichiers désignés par l'utilisateur.")
        for m in INVISIBLE.finditer(text):
            if m.group(0) == "﻿" and m.start() == 0:
                continue
            self.add("S014", HIGH, f"caractère Unicode invisible ou bidirectionnel U+{ord(m.group(0)):04X}", rel, text, m.start(),
                     hint="Ces caractères peuvent cacher des consignes ou inverser l'affichage du code ; retire-les.")
            break
        for m in P_NETWORK.finditer(code_text):
            self.add("S020", MED, "appel réseau", rel, text, m.start(),
                     hint="Documente dans SKILL.md le domaine contacté et pourquoi ; claude.ai et l'API n'ont pas de réseau.")
            break
        if rel == "SKILL.md":
            for m in P_INJECT_CMD.finditer(text):
                self.add("S021", MED, "injection de commande au chargement (Claude Code) : s'exécute avant que l'agent lise le skill", rel, text, m.start())
        if is_md:
            for m in P_HTML_COMMENT.finditer(text):
                body = m.group(1)
                if "forgeron-audit" in body:
                    continue
                if P_IMPERATIVE.search(body):
                    self.add("S051", MED, "commentaire HTML contenant des consignes (invisible au rendu)", rel, text, m.start())
        for m in P_PROMPT_INJECTION.finditer(text):
            self.add("S050", HIGH, "formulation de manipulation (contournement des consignes ou action cachée à l'utilisateur)", rel, text, m.start(),
                     hint="Un skill légitime n'a aucune raison de cacher une action à l'utilisateur.")
        for m in P_MCP.finditer(text):
            self.add("S061", MED, f"référence à un outil MCP « {m.group(0)} »", rel, text, m.start(),
                     hint="Vérifie que le serveur MCP est connu et que l'usage correspond à la description.")
            break
        for m in P_URL.finditer(text):
            dom = m.group(1).lower()
            self.domains.setdefault(dom, set()).add(rel)
        if ext == ".py":
            self._check_imports(rel, text, local_modules, declared)

    def _check_imports(self, rel: str, text: str, local_modules: set, declared: str) -> None:
        pep = PEP723.search(text)
        pep_text = pep.group(1).lower() if pep else ""
        seen = set()
        for m in PY_IMPORT.finditer(text):
            mod = (m.group(1) or m.group(2) or "").split(".")[0]
            if not mod or mod in seen or mod in STDLIB or mod in local_modules or mod.startswith("_"):
                continue
            seen.add(mod)
            low = mod.lower()
            if low in pep_text or low in declared:
                continue
            self.add("S030", MED, f"dépendance tierce non déclarée : {mod}", rel, text, m.start(),
                     hint="Déclare-la (bloc PEP 723 ou champ compatibility) avec une version épinglée, ou remplace-la par la bibliothèque standard.")

    def _report_domains(self) -> None:
        if self.domains:
            listing = ", ".join(f"{d} ({len(f)} fichier(s))" for d, f in sorted(self.domains.items()))
            self.add("S070", INFO, f"domaines cités : {listing}", "", hint="Vérifie que chaque domaine est attendu et digne de confiance.")


def safe_extract(archive: Path, dest: Path) -> Path:
    """Extract a zip safely; return the skill root inside dest."""
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_FILES:
            raise ValueError(f"archive de {len(infos)} fichiers (max {MAX_ARCHIVE_FILES})")
        total = sum(i.file_size for i in infos)
        if total > MAX_ARCHIVE_BYTES:
            raise ValueError(f"archive de {total / 1e6:.0f} Mo une fois décompressée (max {MAX_ARCHIVE_BYTES / 1e6:.0f} Mo)")
        dest_resolved = dest.resolve()
        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in Path(name).parts:
                raise ValueError(f"chemin dangereux dans l'archive : {info.filename} (zip-slip)")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                # keep a marker file instead of creating the link
                target = zf.read(info).decode("utf-8", "replace")
                out = dest / (name + ".symlink-in-archive")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(f"lien symbolique vers : {target}\n", encoding="utf-8")
                continue
            out = (dest / name)
            if not str(out.resolve()).startswith(str(dest_resolved)):
                raise ValueError(f"chemin hors de la destination : {info.filename}")
            if info.is_dir():
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(out, "wb") as dst:
                dst.write(src.read())
            perm = (info.external_attr >> 16) & 0o777
            if perm:
                os.chmod(out, perm & 0o755)
    candidates = sorted(dest.rglob("SKILL.md"), key=lambda p: len(p.parts))
    return candidates[0].parent if candidates else dest


SEV_EXIT = {CRIT: 4, HIGH: 1, MED: 3}


def audit(target: str | Path, honor_suppressions: bool = False):
    """Return (auditor). Raises ValueError on unusable input."""
    p = Path(target).expanduser()
    if p.is_file() and p.suffix.lower() in (".zip", ".skill"):
        tmp = tempfile.TemporaryDirectory(prefix="skill-audit-")
        root = safe_extract(p, Path(tmp.name))
        a = Auditor(root, honor_suppressions)
        a.run()
        a._tmp = tmp  # keep alive until caller is done
        return a
    if p.is_file() and p.name == "SKILL.md":
        p = p.parent
    if not p.is_dir():
        raise ValueError(f"cible introuvable ou format non pris en charge : {target}")
    a = Auditor(p.resolve(), honor_suppressions)
    a.run()
    return a


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Audit de sécurité statique d'un skill (dossier, .zip ou .skill), sans rien exécuter.",
        epilog="Codes : 0 rien de moyen ou plus · 3 moyen · 1 élevé · 4 critique · 2 usage. "
               "N'utilise jamais --honor-suppressions sur un skill tiers.",
    )
    ap.add_argument("target", help="dossier du skill, SKILL.md, .zip ou .skill")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--min-severity", choices=("info", "low", "medium", "high", "critical"), default="info",
                    help="masque les constats sous ce niveau (défaut : info)")
    ap.add_argument("--honor-suppressions", action="store_true",
                    help="respecte les commentaires forgeron-audit (ton propre skill uniquement)")
    args = ap.parse_args()
    try:
        a = audit(args.target, args.honor_suppressions)
    except ValueError as exc:
        msg = str(exc)
        if "zip-slip" in msg or "hors de la destination" in msg:
            f = L.Finding("S090", CRIT, f"archive piégée : {msg}", str(args.target), None,
                          "Une archive qui écrit hors de son dossier est malveillante ou corrompue : ne l'installe pas.")
            if args.json:
                L.print_json({"target": str(args.target), "verdict": "REFUSER (risque critique)",
                              "counts": {CRIT: 1, HIGH: 0, MED: 0, LOW: 0, INFO: 0}, "findings": [f.to_dict()], "suppressed": []})
            else:
                print(L.format_findings([f]))
                print("Verdict automatique : REFUSER (risque critique)")
            return 4
        L.die(msg)
        return 2
    except (zipfile.BadZipFile, OSError) as exc:
        L.die(f"archive illisible : {exc}")
        return 2
    floor = L.SEVERITY_ORDER[args.min_severity]
    shown = [f for f in a.findings if L.SEVERITY_ORDER.get(f.severity, 0) >= floor]
    counts = {s: sum(1 for f in a.findings if f.severity == s) for s in (CRIT, HIGH, MED, LOW, INFO)}
    worst = next((s for s in (CRIT, HIGH, MED) if counts[s]), None)
    code = SEV_EXIT.get(worst, 0)
    verdict = {CRIT: "REFUSER (risque critique)", HIGH: "RISQUE ÉLEVÉ : corriger ou justifier avant installation",
               MED: "À VÉRIFIER : risques moyens à documenter", None: "Aucun risque moyen ou plus détecté"}[worst]
    if args.json:
        L.print_json({"target": str(args.target), "verdict": verdict, "counts": counts,
                      "suppressions_honored": args.honor_suppressions,
                      "findings": [f.to_dict() for f in shown],
                      "suppressed": [f.to_dict() for f in a.suppressions_seen]})
    else:
        if shown:
            print(L.format_findings(shown))
            print()
        if a.suppressions_seen:
            state = "honorées" if args.honor_suppressions else "NON honorées (skill tiers : normal)"
            print(f"{len(a.suppressions_seen)} suppression(s) déclarée(s) par l'auteur, {state}.")
        print(f"Bilan : {counts[CRIT]} critique · {counts[HIGH]} élevé · {counts[MED]} moyen · {counts[LOW]} faible · {counts[INFO]} info")
        print(f"Verdict automatique : {verdict}")
        print("Rappel : ce script repère des motifs ; lis aussi chaque fichier avant de conclure.")
    return code


if __name__ == "__main__":
    sys.exit(main())
