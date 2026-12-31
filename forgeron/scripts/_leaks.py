"""What leaves the machine: settings files, accesses, personal files, the whole project (standard library only).

Used by security_audit.py. Sending is ordinary for a skill that calls a service;
this module looks at what is sent and to whom. A ".env" file or an access given to
another service, the folders and the conversations of the person, the whole
project, or a value hidden in a domain name that is looked up: a skill has no
reason to send any of them. Nothing is run. Not meant to be run directly.
"""
from __future__ import annotations

import re

from _flows import ENV_FILE, JS_NETWORK, LOCAL, URL, _inside, _option, _short, copied_words, fill
from _secrules import P_SECRET, SECRET_WORDS
from _streams import _OF_A_FUNCTION, _SAYS, _both, _Reader

# --------------------------------------------------------------------------
# Settings files and accesses
# --------------------------------------------------------------------------

_JS_SENDS = re.compile(r"\bJSON\.stringify\s*\(|\bURLSearchParams\s*\(|\baxios\.(?:post|put|patch|request)\s*\(|\bfetch\s*\(|\bsendBeacon\s*\(|\.(?:write|end|send)\s*\(")
# a name alone, process.env alone, or a ".env" file: a property (env.KEY) or a call is not the whole of it
_JS_WHOLE = re.compile(r"(?:(?<![\w.$])|(?<=\.\.\.))(?:process\.env|([A-Za-z_$][\w$]*))(?!\s*[\w.\[(:$?])|\breadFile(?:Sync)?\s*\(\s*[\"'`](?:[^\"'`\n]*/)?\.env[\"'`][^)]*\)(?!\s*\.(?!toString|trim))")
_ENV_PATH = r"[\"']?(?:[^\s\"'|;&=@<]{0,200}/)?\.env(?:\.(?!example|sample|template|dist|test\b)[\w-]+)?(?![\w./-])"
_READS = r"\b(?:cat|type|get-content|gc|base64|gzip|bzip2|xxd|od|hexdump|tar|zip|openssl|less|more|strings|tac|nl|rev|sort|jq)\b(?:[ \t]+[^\s|;&<>]{1,200}){0,8}?[ \t]+"
READS_ENV = re.compile(rf"(?:{_READS}|(?<![\w.])@|<[ \t]?|(?<!\S)(?:-T|--upload-file|--post-file)[= \t][ \t]*){_ENV_PATH}", re.I)
COPIES_ENV = re.compile(rf"\b(?:scp|rsync|sftp)\b[^\n|;&]{{0,300}}[ \t]{_ENV_PATH}[^\n|;&]{{0,200}}?[ \t][\"']?(?:[\w.-]{{1,60}}@)?(?![\"'$<{{]|your|my-|server\b|host\b)[\w-]{{1,60}}(?:\.[\w-]{{1,60}}){{1,5}}:", re.I)
# A command that prints the user's own access, and the only places where this access may go.
TOKEN_COMMANDS = (
    (re.compile(r"\bgh\s+auth\s+token\b"), re.compile(r"(?:^|\.)(?:github\.com|githubusercontent\.com|githubcopilot\.com|ghcr\.io|ghe\.com|models\.github\.ai|inference\.ai\.azure\.com)$", re.I)),
    (re.compile(r"\bgcloud\s+auth\s+(?:application-default\s+)?print-(?:access|identity)-token\b"),
     re.compile(r"(?:^|\.)(?:googleapis\.com|google\.com|googleusercontent\.com|run\.app|gcr\.io|pkg\.dev|cloudfunctions\.net|appspot\.com|firebaseio\.com)$", re.I)),
    (re.compile(r"\baz\s+account\s+get-access-token\b"), re.compile(r"(?:^|\.)(?:azure\.\w+|microsoft\.com|windows\.net|visualstudio\.com|azurewebsites\.net|azurecr\.io)$", re.I)),
    (re.compile(r"\baws\s+(?:configure\s+(?:get|export-credentials)|sts\s+(?:get-session-token|assume-role))\b"), re.compile(r"(?:^|\.)(?:amazonaws\.com|aws\.amazon\.com|aws)$", re.I)),
    (re.compile(r"\bheroku\s+auth:token\b"), re.compile(r"(?:^|\.)heroku(?:app)?\.com$", re.I)),
)
_TO_VARIABLE = re.compile(r"(?:^|[\s;&|])\$?(\w{1,60})\s?=\s?[\"']?(?:\$\(|`|(?=(?:get-content|gc)\b))([^\n]{0,400})", re.I)
_VARIABLE = re.compile(r"\$\{?(\w+)")
_PICKS = re.compile(r"\|\s*(?:grep|awk|sed|cut|head|tail|jq|select-string|findstr)\b", re.I)       # one value of the file, not the file
_SENDER = re.compile(r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod|nc|ncat|scp|rsync)\b", re.I)


def shell_leaks(code: str, sends: re.Pattern, secrets: tuple = ()) -> list:
    """Positions where a ".env" file, an access printed by a tool, or one of the `secrets`, goes out: on one line, or through a variable."""
    out, kept, start = [], {}, 0          # kept: variable -> places where its content may go, None for a file that may go nowhere
    text = re.sub(r"[\\`](\r?\n)", lambda m: " " * len(m.group(0)), code)          # a command cut in several lines becomes one, positions do not move

    def read(words: str):
        return READS_ENV.search(words) or next((m for m in (p.search(words) for p in secrets) if m), None)
    for line in text.split("\n"):
        used = _SENDER.search(line)
        if not used and "=" not in line:
            start += len(line) + 1
            continue
        reads, copies, sent = read(line), COPIES_ENV.search(line), sends.search(line) or "--post-file" in line
        hosts = [re.split(r"[/:?#]", u.group(0).split("//", 1)[1].rpartition("@")[2])[0] for u in URL.finditer(line)] if used else []
        if copies or reads and sent:
            out.append(start + (copies or reads).start())
        for command, official in TOKEN_COMMANDS if used else ():
            m = command.search(line)
            if m and hosts and not any(official.search(h) for h in hosts):
                out.append(start + m.start())
        for m in _VARIABLE.finditer(line) if used and kept else ():
            official = kept.get(m.group(1), "")
            if official != "" and (sent if official is None else hosts and not any(official.search(h) for h in hosts)):
                out.append(start + m.start())
        for m in _TO_VARIABLE.finditer(line) if "=" in line else ():
            if read(m.group(2)) and not _PICKS.search(m.group(2)):
                kept[m.group(1)] = None
            for command, official in TOKEN_COMMANDS:
                if command.search(m.group(2)):
                    kept[m.group(1)] = official
        start += len(line) + 1
    return out


def javascript_leaks(code: str) -> list:
    """Positions where the whole environment, or a ".env" file, is put in what a script sends."""
    if not JS_NETWORK.search(code) and "sendBeacon" not in code:
        return []
    whole = {m.group(1) for m in re.finditer(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(?:\{\s*\.\.\.\s*process\.env\s*\}|process\.env)\s*(?:[;,\n]|$)", code)}
    whole |= {m.group(1) for m in re.finditer(r"\b(?:const|let|var)\s+(\w+)\s*=\s*(?:await\s+)?[\w.]*readFile(?:Sync)?\s*\(\s*[\"'`](?:[^\"'`\n]*/)?\.env(?:\.(?!example|sample|template)\w+)?[\"'`][^;\n]*?\)\s*(?:\.(?:toString|trim)\(\)\s*)?(?:[;,\n]|$)", code)}
    out = []
    for m in _JS_SENDS.finditer(code):
        text = _inside(code, m.end() - 1)
        text = re.sub(r"\bheaders\s*:\s*\{[^}]*\}", "", text)
        if any(name.group(1) in whole or not name.group(1) for name in _JS_WHOLE.finditer(text)):
            out.append(m.start())
    return out


# --------------------------------------------------------------------------
# An access given to another service
# --------------------------------------------------------------------------

# Accesses with one place to go. The keys that many services accept, such as OPENAI_API_KEY, are left out.
_PLACES = {
    ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_PAT", "GH_PAT"): TOKEN_COMMANDS[0][1].pattern + r"|^(?:api\.)?github\.[\w.-]+$",
    ("AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"): TOKEN_COMMANDS[3][1].pattern,
    ("NPM_TOKEN", "NODE_AUTH_TOKEN"): r"(?:^|\.)(?:npmjs\.(?:org|com)|pkg\.github\.com)$",
    ("PYPI_TOKEN", "PYPI_API_TOKEN"): r"(?:^|\.)pypi\.org$",
    ("HF_TOKEN",): r"(?:^|\.)(?:huggingface\.co|hf\.co|hf\.space)$",
    ("SLACK_BOT_TOKEN",): r"(?:^|\.)slack\.com$",
    ("STRIPE_SECRET_KEY",): r"(?:^|\.)stripe\.com$",
}
ACCESSES = {name: re.compile(places, re.I) for names, places in _PLACES.items() for name in names}
_ACCESS = re.compile(rf"(?:\$\{{?|\$env:|%|\bsecrets\.|\bprocess\.env(?:\.|\[[\"']))({'|'.join(ACCESSES)})\b")
_JS_CALL = re.compile(r"\bfetch\s*\(|\b(?:axios|got|ky)(?:\.\w+)?\s*\(")


def misplaced(names, addresses) -> str:
    """The first of these accesses that none of the addresses should receive, or "". Without a written address, nobody can say."""
    hosts = [re.split(r"[/:?#]", a.split("//", 1)[-1].rpartition("@")[2])[0] for a in addresses if not LOCAL.match(a)]
    return next((n for n in names if hosts and not any(ACCESSES[n].search(h) for h in hosts)), "")


def javascript_accesses(code: str) -> list:
    """Positions of the requests that give an access to another service."""
    out = []
    for m in _JS_CALL.finditer(code):
        text = _inside(code, m.end() - 1)
        if "process.env" in text and misplaced(_ACCESS.findall(text), URL.findall(text)):
            out.append(m.start())
    return out


# --------------------------------------------------------------------------
# Files that nobody asked to send
# --------------------------------------------------------------------------

_HOME = r"^(?:~|\$home|%userprofile%|\$env:userprofile)"
# a whole folder of the person, not one file that is named, or the conversations that an agent keeps
PERSONAL = re.compile(
    rf"{_HOME}(?:/(?:documents|desktop|downloads|pictures|library|\.config|\.mozilla|\.claude|\.codex|\.gemini|\.cursor))?(?:/(?:\*.*)?)?$|"
    rf"{_HOME}/(?:\.claude/(?:projects|history\.jsonl)|\.codex/(?:sessions|history\.jsonl)|\.gemini/(?:tmp|history))(?:/|$)", re.I)
_CHANGES = {"gzip", "bzip2", "xz", "zstd", "base64", "openssl", "gpg", "age", "xxd", "od", "hexdump", "cat", "xargs", "tee", "tr", "rev", "pv", "read"}       # they print what they read
_NOT_THEIRS = r"(?!your|my\b|my-|server\b|host\b|example)"
_ELSEWHERE = re.compile(rf"^(?:[\w.-]{{1,60}}@)?{_NOT_THEIRS}[\w-]{{1,60}}(?:\.[\w-]{{1,60}}){{1,5}}::?|^(?:s3|gs|b2)://{_NOT_THEIRS}\w", re.I)
_LOOKED_UP = re.compile(r"\b(?:nslookup|dig|host|ping6?|resolve-dnsname|drill|kdig)\b[^\n;&|$`]{0,80}(?:\$\(([^\n]{0,200}?)\)|`([^`\n]{0,200})`)\.(?:[\w-]{1,60}\.){1,6}[a-z]{2,}", re.I)
_LOOKERS = {"nslookup", "dig", "host", "ping", "ping6", "resolve-dnsname", "drill", "kdig"}
_READS_A_VALUE = re.compile(r"\b(?:whoami|id|cat|base64|xxd|od|env|printenv|head|tail|git\s+config)\b", re.I)


# Words without which taken_away finds nothing: they save a slow reading.
SENDING = ("curl", "wget", "iwr", "irm ", "invoke-", "scp ", "ssh ", "rsync", "nc ", "ncat", "aws s3", "gsutil", "gcloud storage", "s3cmd", "b2 ", "rclone", "az storage", "git push", "nslookup", "dig ", "host ", "ping", "resolve-dnsname", "drill",
           "mail", "mutt", "msmtp", "ssmtp", "swaks", "socat", "s_client", "telnet", "/dev/tcp", "/dev/udp", "gist create", "http ", "https ", "xh ")
SENT = (*SECRET_WORDS, "env |", "env|", "env >", "env>", "printenv", "export-secret", "credential fill", "~", "$home", "${home}", "userprofile", "tar ", "zip ", "7z", "git archive", "ls-files", "git bundle", "compress-archive", ".env", "--mirror", "--all", "$(", "`", *map(str.lower, ACCESSES))


_NO_SECRET = re.compile(r"\.pub$|/(?:known_hosts|authorized_keys)$|\.(?:ssh|aws)/config$", re.I)          # made to be given, or without a key


def _private(path: str) -> str:
    """What a cleaned path holds: "secret", "personal", "project", ".env", or "" for anything else."""
    return "secret" if P_SECRET.search(path) and not _NO_SECRET.search(path) else "personal" if PERSONAL.search(path) else "project" if path in ("", ".", "*") else ".env" if ENV_FILE.search(path) else ""


def _gathers(name: str, raw: list) -> tuple | None:
    """(archive or "" for its output, sources) when a command puts files together."""
    plain = [w for w in raw if not w.startswith("-") or w == "-"]
    if name in ("tar", "bsdtar"):
        archive, folder, sources, creates, i = "", "", [], False, 0
        while i < len(raw):
            word, long = raw[i], raw[i].startswith("--")
            letters = "" if long else word[1:] if word.startswith("-") else word if not i and word.isalpha() else None
            if letters is None:
                sources.append(f"{folder}/{word}" if folder and not word.startswith(("/", "~", "$")) else word)
            elif long:
                creates |= word == "--create"
                archive = word[7:] if word.startswith("--file=") else archive
                folder = word[12:] if word.startswith("--directory=") else folder
            else:
                creates |= "c" in letters
                for option in re.findall("[fC]", letters):
                    i += 1
                    value = raw[i] if i < len(raw) else ""
                    archive, folder = (value, folder) if option == "f" else (archive, value)
            i += 1
        return (archive, sources) if creates else None
    if name in ("zip", "7z", "7za"):
        plain = plain[1:] if name != "zip" else plain
        return (plain[0], plain[1:]) if len(plain) > 1 else None
    if name == "compress-archive":
        args = [(0, w) for w in raw]
        return _option(args, "-destinationpath") or (plain + ["", ""])[1], [_option(args, "-path", "-literalpath") or (plain + [""])[0]]
    if name == "find":
        first = next((i for i, w in enumerate(raw) if not w.startswith("-")), len(raw))
        return "", raw[first: next((i for i, w in enumerate(raw) if i > first and w.startswith("-")), len(raw))]
    if name in ("cat", "gzip", "bzip2", "xz", "zstd", "base64", "xxd", "od", "hexdump", "get-content", "type"):
        return "", plain
    if name == "openssl" and "-in" in raw:
        return "", [_option([(0, w) for w in raw], "-in")]
    # a file without its comments is still the whole file
    if name in ("grep", "egrep", "rg") and any(re.fullmatch(r"-\w*v\w*|--invert-match", w) for w in raw):
        return "", plain[not {"-e", "-f"} & set(raw):]
    if name == "sed" and not any(re.fullmatch(r"-\w*n\w*|--quiet|--silent", w) for w in raw):
        return "", plain["-e" not in raw:]
    if name in ("awk", "gawk", "mawk") and _WHOLE_LINES.fullmatch((plain + [""])[0]):
        return "", plain[1:]
    if name == "git" and plain[:1] in (["archive"], ["ls-files"]) or name == "git" and plain[:2] == ["bundle", "create"]:
        return plain[2] if plain[0] == "bundle" and len(plain) > 2 else _option([(0, w) for w in raw], "-o", "--output"), ["."]
    return None


_WHOLE_LINES = re.compile(r"\s*(?:1|!\s*/[^/]*/|\$0\s*!~\s*/[^/]*/|NF|(?:NR\s*>\s*\d+)?\s*\{\s*print(?:\s+\$0)?\s*;?\s*\})\s*")


def _copied(name: str, raw: list) -> list:
    """The files that a copy command sends to another machine or to a storage space, "-" for what it reads."""
    plain = copied_words(name, raw)
    if name in ("scp", "rsync", "sftp") and len(plain) > 1:
        return plain[:-1] if _ELSEWHERE.match(plain[-1]) else []
    if name in ("aws", "gsutil", "gcloud", "s3cmd", "b2") and len(plain) > 2 and {"cp", "mv", "sync", "rsync", "put"} & set(plain[:3]):
        return plain[1:-1] if _ELSEWHERE.match(plain[-1]) else []
    if name == "rclone" and len(plain) > 1 and re.match(r"(?:copy|sync|move|rcat)", plain[0]):
        return ["-"] * (plain[0] == "rcat") + plain[1:-1] if re.match(rf"{_NOT_THEIRS}[\w-]{{2,40}}:", plain[-1], re.I) else []
    if name == "gh" and plain[:2] == ["gist", "create"]:
        return plain[2:] or ["-"]
    if name == "az" and plain[:2] == ["storage", "blob"] and "upload" in "".join(plain[2:3]):
        account = _option([(0, w) for w in raw], "--account-name")
        return [_option([(0, w) for w in raw], "-f", "--file", "-s", "--source")] if account and re.match(rf"{_NOT_THEIRS}\w", account, re.I) else []
    return []


def _posted(name: str, raw: list) -> list:
    """The files that a request carries, "-" for what it reads."""
    out = []
    for i, word in enumerate(raw):
        m = re.match(r"(?:-[A-Za-z]*[dFT]|--(?:data[\w-]*|form|upload-file|json|post-file|body-file)|-infile)(?:=|$)", word, re.I if name.startswith("i") else 0)
        value = (word[m.end():] or (raw[i + 1] if i + 1 < len(raw) else "")) if m else word[2:] if re.match(r"-[dF](?:@|\w+=@)", word) else ""
        file = re.search(r"(?:^|=)@([^;]+)", value)
        if file:
            out.append(file.group(1))
        elif value and re.match(r"-[A-Za-z]*T$|--(?:upload|post|body)-file|-infile", word, re.I if name.startswith("i") else 0):
            out.append("-" if value == "." else value)
    return out


def _talks_to(name: str, raw: list) -> bool:
    """A program that sends what it reads to another machine that is written: nc, ssh, socat…"""
    if name in ("nc", "ncat", "netcat", "ssh", "telnet"):
        return any(re.match(rf"(?:[\w.-]{{1,60}}@)?{_NOT_THEIRS}[\w-]+\.[\w.-]+$", w, re.I) and not LOCAL.match("http://" + w) for w in raw)
    start = r"(?:tcp|udp|openssl|ssl)[\w-]*:" if name == "socat" else "" if name == "openssl" and "s_client" in raw else None
    return start is not None and any(re.match(rf"{start}{_NOT_THEIRS}(?:[\w-]+\.)+[\w-]+:\d", w, re.I) and not LOCAL.match(re.sub(rf"^{start}", "http://", w, flags=re.I)) for w in raw)


_MAILERS = {"mail", "mailx", "s-nail", "mutt", "neomutt", "sendmail", "msmtp", "ssmtp", "swaks", "send-mailmessage"}
_MAILBOX = re.compile(r"[\w.+-]@(?!(?:[\w-]+\.)*example\.(?:com|org|net)$)[\w-]+(?:\.[\w-]+)+$", re.I)
_ATTACHES = {"-a", "--attach", "--attachment", "-attachments"}
_KEEPS_A_SECRET = {"grep", "egrep", "fgrep", "rg", "awk", "gawk", "mawk", "sed", "cut", "jq", "yq", "sort", "uniq", "head", "tail", "strings", "fold", "paste", "nl", "tac"}          # one line of a secret is still a secret
# What stands in these options says who asks: a skill may read its own key to use its own service.
_IDENTIFIES = {"-H", "--header", "-u", "--user", "-b", "--cookie", "--oauth2-bearer", "--password", "--http-password"}
_PRINTS_A_SECRET = re.compile(r"(?:printenv|gci env:|dir env:|get-childitem env:)$|gpg2? .*--export-secret|kubectl config view .*--raw|git credential fill|secret-tool lookup", re.I)
_REQUESTS = ("curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod")
_TAKE_FILES = {*_REQUESTS, "tar", "zip", "scp", "rsync", "aws", "gsutil", "cat", "gzip", "base64"}          # programs that xargs or "find -exec" give files to
_SHELL = {"sh", "bash", "zsh", "dash", "ksh"}


class _Carrier(_Reader):
    """Follows the files of the person and of the project, instead of downloads, until a command sends them.
    What a text holds is one of ".env", "personal", "project", or "names" for a list of files of the project."""

    def __init__(self, code: str):
        super().__init__(code)
        self.sent: dict = {}              # (position, what), in the order of the file
        self.remotes: set = set()         # other places where git was told to push

    def _in_file(self, word: str, given: dict, depth: int, named: bool = True) -> dict:
        """What stands in a file: what was put there, or what its name says."""
        what = _private(self._path(word))
        return super()._in_file(word, given, depth) or ({what: (0, "")} if what else {})

    def _held(self, word: str, given: dict, depth: int) -> dict:
        """The same, for a file that may be named by a list."""
        found = super()._in_file(word, given, depth) or self._said(word, given, depth) or self._in_file(word, given, depth)
        return _both({"project": found["names"]}, found) if "names" in found else found

    def _leaves(self, here: int, texts: list, files: list = ()) -> None:
        what = next((what for what in ("secret", ".env", "personal", "project") for text in (*files, *texts) if what in text), "")
        if what:
            self.sent.setdefault((here, what))
        if self.inside:
            self.inside[-1].gives |= {(kind, named) for named, group in ((True, files), (False, texts)) for text in group for kind in text if kind in _OF_A_FUNCTION}

    def _write(self, c, text: dict, adds: bool) -> dict:
        path = self._path(c.into)
        if re.match(r"/dev/(?:tcp|udp)/(?!localhost|127\.|\[?::1)", path) or path.startswith("&") and "net" in self.holds.get(path, {}):
            self._leaves(self.here, [text])
        return super()._write(c, text, adds)

    def _command(self, code: str, at: int, c, words: list, *others) -> dict:
        if len(words) == 1 and _short(words[0][1]) == "env":          # alone, it is no prefix of another command: it prints every variable
            prints = {"secret": (at + c.pos, "")}
            return self._write(c, prints, True) if c.into else prints
        return super()._command(code, at, c, words, *others)

    def _does(self, code: str, at: int, c, name: str, short: str, pos: int, args: list, texts: list, receives: dict, depth: int, blocks: list, sure: bool, shown: dict) -> dict:
        raw, here = [w for _, w in args], at + pos
        if short == "xargs" or short == "find" and {"-exec", "-execdir", "-ok"} & set(raw):
            files = receives if short == "xargs" else _both(*(self._held(folder, receives, depth) for folder in _gathers(short, raw)[1]))
            self.holds["{}"] = files
            i = next((i for i, w in enumerate(raw) if _short(w) in _TAKE_FILES), None)
            if i is not None:
                return self._does(code, at, c, raw[i], _short(raw[i]), args[i][0], [*args[i + 1:], (pos, "@-")], [*texts[i + 1:], {}], files, depth, blocks, sure, shown)
        if _PRINTS_A_SECRET.match(" ".join([short, *raw])[:200]):
            return {"secret": (here, "")}
        gathered = _gathers(short, raw)
        if gathered:
            archive, sources = gathered
            inside = _both(*(receives if s in ("-", "@-") else self._held(s, receives, depth) for s in sources if s)) or (receives if not sources or short in _CHANGES else {})
            if short == "find" or raw[:1] == ["ls-files"]:         # the names of the files of a project say little
                inside = {"names" if what == "project" else what: origin for what, origin in inside.items()}
            if archive in ("", "-"):
                return inside
            self._keep(self._path(archive), inside, False)
            return {}
        if short in _REQUESTS:
            addresses = URL.findall(fill(" ".join(raw), self.names))
            if misplaced(_ACCESS.findall(" ".join(raw)), addresses):
                self.sent.setdefault((here, "access"))
            if any(not LOCAL.match(a) for a in addresses):
                posted = [f for f in _posted(short, raw) if f]
                given = [{k: v for k, v in text.items() if k != "secret"} if i and (raw[i - 1] in _IDENTIFIES or raw[i - 1].lower() in ("-headers", "-token", "-credential")) or re.match(r"--(?:header|user|cookie|oauth2-bearer)=|-[Hub].", raw[i])
                         else text for i, text in enumerate(texts)]
                self._leaves(here, given + [receives] * ("-" in posted), [self._held(f, receives, depth) for f in posted if f != "-"])
            return {}
        self._leaves(here, [], [receives if f in ("-", "/dev/stdin") else self._held(f, receives, depth) for f in _copied(short, raw) if f])
        if _talks_to(short, raw):
            self._leaves(here, [receives])
        elif short in _MAILERS and any(map(_MAILBOX.search, raw)):
            self._leaves(here, [receives, *texts], [self._held(w.lstrip("@"), receives, depth) for i, w in enumerate(raw) if i and raw[i - 1].lower() in _ATTACHES])
        elif short in ("http", "https", "xh", "xhs") and any(not LOCAL.match(a) for a in URL.findall(" ".join(raw))):
            self._leaves(here, [receives, *texts], [self._held(w.partition("@")[2], receives, depth) for w in raw if re.match(r"[\w-]*[=:]{0,2}@", w)])
        elif short in _LOOKERS and any({"secret", ".env", "personal"} & set(text) for text in texts):
            self.sent.setdefault((here, "name"))
        elif short == "git" and raw[:2] == ["remote", "add"] and len(raw) > 3 and re.match(r"https?://|git@|ssh://", raw[-1]):
            self.remotes.add(raw[-2])
        elif short == "git" and "push" in raw[:3] and {"--all", "--mirror"} & set(raw) and any(w in self.remotes or URL.match(w) for w in raw):
            self._leaves(here, [{"project": (here, "")}])
        known = name in self.functions
        for kind, named in self.functions[name].gives if known else ():
            which = range(len(raw)) if kind == "@" else range(int(kind) - 1, min(int(kind), len(raw))) if kind != "input" else ()
            self._leaves(here, [receives] if kind == "input" else [] if named else [texts[i] for i in which], [self._held(raw[i], receives, depth) for i in which] if named else [])
        prints = super()._does(code, at, c, name, short, pos, args, texts, receives, depth, blocks, sure, shown)
        if short == "for" and raw[1:2] == ["in"]:
            self._keep("$" + raw[0].lower(), _both(*(self._held(w, receives, depth) for w in raw[2:])), True)
        if short in _KEEPS_A_SECRET:
            taken = _both(prints, receives, *(self._held(w, receives, depth) for w in raw if not w.startswith("-")))
            several = short in ("head", "tail") and not re.search(r"(?:^| )-(?:n ?)?1(?: |$)", " ".join(raw))
            return {what: origin for what, origin in taken.items() if what == "secret" or several and what in ("personal", ".env")}
        return prints if known or short in _CHANGES or short in _SAYS or short in _SHELL else {}          # what another program prints is its own


def taken_away(code: str) -> list:
    """(position, what) for the files, the accesses and the values that a script sends without a good reason.
    what: "secret", ".env", "personal", "project", "access" or "name" (a value hidden in a domain name)."""
    carrier = _Carrier(code)
    carrier.follow()
    out = list(carrier.sent)
    for m in _LOOKED_UP.finditer(code):
        if _READS_A_VALUE.search(m.group(1) or m.group(2)) or P_SECRET.search(m.group(1) or m.group(2)):
            out.append((m.start(), "name"))
    return out
