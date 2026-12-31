"""Where each agent keeps its skills, and what is really installed on this machine.

Single source of truth for folder paths (verified on 2026-12-30, sources in
references/platforms.md). Reads local files only. Not meant to be run directly.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import _skilllib as L


@dataclass(frozen=True)
class Agent:
    label: str
    project: str            # folder inside a project
    user: str               # folder in the home directory
    invoke: str             # how a user calls a skill by name
    reload: str             # what to do after installing
    also: tuple = field(default=())  # other folders this agent reads
    cli: tuple = field(default=())   # folders that only its command line reads: installing there would leave its other apps out
    flat: bool = False      # reads <folder>/<skill>/SKILL.md and nothing deeper, by its documentation or its code

    @property
    def folders(self) -> tuple:
        return (self.project, self.user, *self.also, *self.cli)


AGENTS = {
    "claude-code": Agent("Claude Code", ".claude/skills", "~/.claude/skills", "/{name}",
                         "pris en compte aussitôt ; si le dossier skills vient d'être créé : /reload-skills ou nouvelle session", flat=True),
    "codex": Agent("Codex", ".agents/skills", "~/.agents/skills", "${name}",
                   "détecté automatiquement ; sinon redémarrer Codex"),
    "cursor": Agent("Cursor / Grok Build", ".cursor/skills", "~/.cursor/skills", "/{name}",
                    "détecté automatiquement",
                    (".agents/skills", ".claude/skills", ".codex/skills", "~/.agents/skills", "~/.claude/skills", "~/.codex/skills")),
    "gemini-cli": Agent("Gemini CLI", ".gemini/skills", "~/.gemini/skills", "demande explicite",
                        "/skills reload", (".agents/skills", "~/.agents/skills"), flat=True),
    "antigravity": Agent("Antigravity", ".agents/skills", "~/.gemini/config/skills", "/{name}",
                         "/skills reload (CLI) ou nouvelle conversation",
                         (".agent/skills", "~/.agents/skills"), ("~/.gemini/antigravity-cli/skills", "~/.gemini/skills"), flat=True),
    "copilot": Agent("GitHub Copilot", ".github/skills", "~/.copilot/skills", "/{name}",
                     "nouvelle conversation", (".claude/skills", ".agents/skills", "~/.agents/skills")),      # only VS Code reads ~/.claude/skills
    "opencode": Agent("OpenCode", ".opencode/skills", "~/.config/opencode/skills", "@{name}",
                      "nouvelle session", (".claude/skills", ".agents/skills", "~/.claude/skills", "~/.agents/skills")),
    "grok": Agent("Grok Build (terminal)", ".grok/skills", "~/.grok/skills", "/{name}",
                  "nouvelle session", (".claude/skills", "~/.agents/skills", "~/.claude/skills")),
}

# Folders managed by an administrator, read only if they exist.
ADMIN_DIRS = (
    ("codex", "/etc/codex/skills"),
    ("claude-code", "/etc/claude-code/.claude/skills"),
    ("claude-code", "/Library/Application Support/ClaudeCode/.claude/skills"),
    ("claude-code", "C:/Program Files/ClaudeCode/.claude/skills"),
)


def admin_dirs(system: str = os.name) -> list:
    """Those of this system. "C:/…" is an ordinary folder name elsewhere, which a repository could hold."""
    return [(agent, place) for agent, place in ADMIN_DIRS if (place[1:2] == ":") == (system == "nt")]


MAX_DEPTH = 4
_VERSION = re.compile(r"v?\d+\.\d+\.\d+\S*")   # Antigravity also reads <skill>/<version>/SKILL.md

# What the setting skillOverrides of Claude Code hides from the model. "name-only" still shows the name.
_OVERRIDES = {"off": "désactivé par le réglage skillOverrides (« off »)",
              "user-invocable-only": "seulement quand tu l'appelles par son nom (réglage skillOverrides, « user-invocable-only »)"}
# One [[skills.config]] entry of ~/.codex/config.toml. Read by hand: Python 3.9 has no TOML parser.
_CODEX_ENTRY = re.compile(r"^[ \t]*\[\[[ \t]*skills\.config[ \t]*\]\][^\n]*\n(.*?)(?=^[ \t]*\[|\Z)", re.M | re.S)
_CODEX_LINE = re.compile(r"""^[ \t]*(path|name|enabled)[ \t]*=[ \t]*("(?:[^"\\\n]|\\.)*"|'[^'\n]*'|true|false)""", re.M)

# Claude Code lists the skills in 1 % of the context window, counted in characters (code.claude.com/docs/en/skills).
# About 3 characters per token were measured on 2.1.289; other versions gave 4. An estimate, not a promise.
LISTING_SHARE, LISTING_CHARS_PER_TOKEN = 0.01, 3
# Haiku 5.5, Sonnet 5, Opus 4.7, Fable and later have a million tokens by default, older models 200,000 (code.claude.com/docs/en/model-config)
OLD_WINDOW, WINDOW = 200_000, 1_000_000


@dataclass(frozen=True)
class Root:
    path: Path
    scope: str              # projet | utilisateur | plugin | synchronisé | administrateur | choisi
    agents: tuple = ()
    plugin: str = ""
    off: str = ""           # why no agent reads it, when a setting turned it off


@dataclass
class Installed:
    name: str
    description: str
    path: Path
    scope: str
    agents: tuple = ()      # agents that read the folder where it is; `seen_by` leaves out those that miss it
    plugin: str = ""
    listed: int = -1        # characters of description and when_to_use, -1 when not read
    manual: bool = False    # disable-model-invocation: the model never sees it
    name_only: bool = False # the setting skillOverrides keeps its name and hides its description
    unseen: dict = field(default_factory=dict)   # {agent: why it does not see this skill}
    file: str = "SKILL.md"  # its real name: some agents miss a "skill.md"

    @property
    def skill_md(self) -> Path:
        return self.path / self.file

    @property
    def seen_by(self) -> tuple:
        return tuple(a for a in self.agents if a not in self.unseen)

    @property
    def in_listing(self) -> bool:
        """Does Claude Code name it to the model at every turn?"""
        return not self.manual and (not self.agents or "claude-code" in self.seen_by)

    @property
    def listing_chars(self) -> int:
        """Room taken by its description in the listing of Claude Code."""
        if not self.in_listing or self.name_only:
            return 0
        return min(L.CLAUDE_LISTING_MAX, len(self.description) if self.listed < 0 else self.listed)

    def also_at(self, other: Installed) -> None:
        """The same folder, reached from a second place: one skill, read by the agents of both."""
        seen = {*self.seen_by, *other.seen_by}
        self.agents = tuple(dict.fromkeys(self.agents + other.agents))
        self.unseen = {a: why for a, why in {**other.unseen, **self.unseen}.items() if a not in seen}


def readers(folder: str) -> tuple:
    """Keys of the agents that read a given skills folder."""
    return tuple(k for k, a in AGENTS.items() if folder in a.folders)


def _folders(user: bool) -> list:
    seen: dict = {}
    for a in AGENTS.values():
        for f in a.folders:
            if f.startswith("~/") == user:
                seen.setdefault(f, None)
    return list(seen)


def _around(start: Path | None, home: Path | None) -> tuple:
    """(home, folder we start from, root of its repository)"""
    here = (start or Path.cwd()).resolve()
    return (home or Path.home()).resolve(), here, next((p for p in (here, *here.parents) if os.path.exists(p / ".git")), here)


def holding(path: Path) -> Path | None:
    """The skills folder of an agent that holds this path, None for a draft kept elsewhere."""
    known = {tuple(f.replace("~/", "").split("/")) for f in (*_folders(user=True), *_folders(user=False))}
    return next((p for p in Path(os.path.abspath(path)).parents if any(p.parts[-len(k):] == k for k in known)), None)


def _plugin_skill_dirs(plugin_dir: Path) -> list:
    """Skill folders of one installed plugin: skills/ plus what plugin.json declares."""
    dirs = [plugin_dir / "skills"]
    manifest = L.read_json(plugin_dir / ".claude-plugin" / "plugin.json")
    declared = manifest.get("skills") if isinstance(manifest, dict) else None
    for d in [declared] if isinstance(declared, str) else declared or []:
        if isinstance(d, str):
            dirs.append(plugin_dir / d)
    return dirs


def claude_setting(key: str, start: Path | None = None, home: Path | None = None) -> dict:
    """One table of the Claude Code settings: user, then project, then local, the last word winning.
    The administrator's settings are not read."""
    home, here, repo = _around(start, home)
    out: dict = {}
    for file in (home / ".claude/settings.json", *(p / ".claude" / name for name in ("settings.json", "settings.local.json") for p in (repo, here))):
        data = L.read_json(file)
        value = data.get(key) if isinstance(data, dict) else None
        out.update(value if isinstance(value, dict) else {})
    return out


def _codex_rules(start: Path | None, home: Path | None) -> list:
    """[(selector, value, enabled)] of the [[skills.config]] entries of Codex. The last one that matches wins."""
    home, here, repo = _around(start, home)
    rules = []
    for folder in dict.fromkeys((home, repo, here)):
        try:
            text = (folder / ".codex/config.toml").read_text(encoding="utf-8-sig")
        except (OSError, ValueError):
            continue
        for entry in _CODEX_ENTRY.findall(text):
            said = {}
            for key, value in _CODEX_LINE.findall(entry):
                try:
                    said[key] = json.loads(value) if value[0] != "'" else value[1:-1]
                except ValueError:       # an escape that only TOML knows
                    pass
            rules += [(key, said[key], said.get("enabled", True)) for key in ("path", "name") if isinstance(said.get(key), str)]
    return rules


def _plugin_roots(home: Path, enabled: dict) -> list:
    """Installed plugins only: marketplace catalogs on disk are not loaded by any agent."""
    base = home / ".claude" / "plugins"
    found: list = []
    data = L.read_json(base / "installed_plugins.json")
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if isinstance(plugins, dict):
        for key, entries in plugins.items():
            for e in entries if isinstance(entries, list) else [entries]:
                where = e.get("installPath") if isinstance(e, dict) else None
                if isinstance(where, str):
                    found.append((key.split("@", 1)[0], Path(where), "plugin désactivé (réglage enabledPlugins)" if enabled.get(key) is False else ""))
    synced = base / "synced"
    if os.path.isdir(synced):          # Path.is_dir() stops at a closed folder, before Python 3.14
        for p in sorted(synced.glob("*/*")):
            if p.is_dir():
                manifest = L.read_json(p / ".claude-plugin" / "plugin.json")
                name = manifest.get("name") if isinstance(manifest, dict) else None
                found.append((name if isinstance(name, str) else p.name, p, ""))
    return [Root(d, "plugin", ("claude-code",), name, off) for name, p, off in found for d in _plugin_skill_dirs(p)]


def skill_roots(start: Path | None = None, home: Path | None = None) -> list:
    """Every skills folder an agent would read from `start` (project up to the repository root, then user)."""
    home, here, repo = _around(start, home)
    roots: list = []
    for folder in (here, *here.parents):
        if folder == home:
            break
        roots += [Root(folder / d, "projet", readers(d)) for d in _folders(user=False)]
        if folder == repo:
            break
    roots += [Root(home / d[2:], "utilisateur", readers(d)) for d in _folders(user=True)]
    roots += _plugin_roots(home, claude_setting("enabledPlugins", start, home))
    roots += [Root(Path(p), "administrateur", (k,)) for k, p in admin_dirs()]
    found: dict = {}
    for r in roots:
        if os.path.isdir(r.path):       # Path.is_dir() stops on a folder closed to us, up to Python 3.13
            real = os.path.realpath(r.path)
            first = found.get(real, r)      # a skills folder that is a link to another one: the agents of both read it
            found[real] = replace(first, agents=tuple(dict.fromkeys(first.agents + r.agents)))
    return list(found.values())


def custom_roots(paths) -> list:
    return [Root(L.user_path(p), "choisi") for p in paths]


def _skill_dirs(folder: Path, depth: int = 0):
    """Yield folders holding a SKILL.md, whatever its case; never look inside a skill for another one."""
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        if depth:               # _installed then says that it cannot be read
            yield folder
        return
    names = {e.name for e in entries}
    if depth and "SKILL.md" in names:
        yield folder
        return
    if depth and "skill.md" in map(str.lower, names):       # not a skill for every agent: those go on looking below
        yield folder
    if depth >= MAX_DEPTH:
        return
    for e in entries:
        try:
            is_dir = e.is_dir()
        except OSError:
            continue
        workspace = e.name.endswith("-workspace") and not os.path.isfile(os.path.join(e.path, "SKILL.md"))   # test runs, unless it is a skill
        if is_dir and e.name not in L.IGNORED_DIRS and not workspace:
            yield from _skill_dirs(Path(e.path), depth + 1)


def _installed(r: Root, d: Path) -> Installed:
    inside = d.relative_to(r.path).parts
    synced = r.scope == "utilisateur" and inside[0] == "synced"
    out = Installed(d.name, "", d, "synchronisé" if synced else r.scope, r.agents, r.plugin, 0, unseen=dict.fromkeys(r.agents, r.off) if r.off else {})
    if len(inside) > 1 and out.scope not in ("synchronisé", "plugin"):
        up = "remonte-le d'un niveau" if len(inside) == 2 else f"remonte-le de {len(inside) - 1} niveaux"
        out.unseen.update((a, f"dossier trop profond, {up}") for a in r.agents
                          if AGENTS[a].flat and not (a == "antigravity" and len(inside) == 2 and _VERSION.fullmatch(d.name)))
    try:
        sk = L.load_skill(d)
        if not sk.raw:
            os.listdir(d)       # an empty file, or a folder that cannot be opened
    except OSError as exc:
        out.unseen = dict.fromkeys(r.agents, f"SKILL.md illisible ({L.trouble(exc)})")
        return out
    out.file = sk.skill_md.name
    if out.file != "SKILL.md" and not os.path.isfile(d / "SKILL.md"):        # a system where the case counts
        out.unseen = dict.fromkeys(r.agents, f"son fichier s'appelle {out.file}, renomme-le SKILL.md")
    also = sk.frontmatter.get("when_to_use")
    out.name, out.description = sk.name, " ".join(sk.description.split())
    out.listed = len(sk.description) + (len(also) if isinstance(also, str) else 0)
    out.manual = sk.frontmatter.get("disable-model-invocation") is True
    return out


def discover(roots: list, every: bool = False) -> list:
    """Installed skills under the given roots. A folder reached by a link from a second place is listed once, with the
    agents of both; `every` keeps one entry per place, to remove them all."""
    seen, out = {}, []
    for r in roots:
        for d in _skill_dirs(r.path):
            one, real = _installed(r, d), os.path.realpath(d)
            if real in seen and not every:
                seen[real].also_at(one)
                continue
            seen[real] = one
            out.append(one)
    return out


def installed_skills(start: Path | None = None, home: Path | None = None, every: bool = False) -> list:
    """What is installed on this machine, and in `unseen` why an agent misses it: too deep, or turned off in its settings."""
    found = discover(skill_roots(start, home), every)
    overrides = claude_setting("skillOverrides", start, home)
    rules = [(key, os.path.normcase(os.path.realpath(value)) if key == "path" else value, on) for key, value, on in _codex_rules(start, home)]
    for s in found:
        if "claude-code" in s.agents and s.scope != "plugin":
            state = overrides.get(s.path.name, overrides.get(s.name))
            s.name_only = state == "name-only"
            if isinstance(state, str) and state in _OVERRIDES:
                s.unseen.setdefault("claude-code", _OVERRIDES[state])
        if "codex" in s.agents and rules:
            known = {"name": s.name, "path": os.path.normcase(os.path.realpath(s.skill_md))}
            if [True, *(on for key, value, on in rules if value == known[key])][-1] is False:
                s.unseen.setdefault("codex", "désactivé dans config.toml ([[skills.config]])")
    return found


def skill_usage(home: Path | None = None, file: Path | None = None) -> dict:
    """{skill name: {"count", "last"}} from ~/.claude.json, {} when absent.

    Internal Claude Code file with no documented format: treat it as a hint.
    """
    data = L.read_json(file or (home or Path.home()) / ".claude.json")
    raw = data.get("skillUsage") if isinstance(data, dict) else None
    out: dict = {}
    for name, v in raw.items() if isinstance(raw, dict) else ():
        if isinstance(v, dict) and isinstance(v.get("usageCount"), int):
            last = v.get("lastUsedAt")
            try:
                day = dt.datetime.fromtimestamp(last / 1000, tz=dt.timezone.utc).date().isoformat()
            except (TypeError, ValueError, OverflowError, OSError):
                day = ""
            out[name] = {"count": v["usageCount"], "last": day}
    return out


_NEVER = {"count": 0, "last": ""}


def _test_uses(home: Path | None) -> Path:
    return (home or Path.home()) / ".forgeron" / "test-uses.json"


def real_usage(usage: dict, home: Path | None = None) -> dict:
    """These counts without the calls that live tests provoked: testing a skill is not needing it."""
    tests, out = L.read_json(_test_uses(home)), dict(usage)
    for name, used in usage.items():
        with contextlib.suppress(KeyError, TypeError, AttributeError):          # no test called this one
            t = tests[name]
            since = used["count"] - t["tests"] - t["uses"]
            if since >= 0:                                                      # else the counts started again, without these tests
                out[name] = {"count": t["uses"] + since, "last": used["last"] if since else str(t["last"])}
    return out


def set_tests_apart(before: dict, home: Path | None = None) -> None:
    """Note the calls that a live test has just added to the counts of Claude Code. `before`: these counts when it started."""
    now, path = skill_usage(home), _test_uses(home)
    added = {name: before.get(name, _NEVER) for name, used in now.items() if used["count"] > before.get(name, _NEVER)["count"]}
    if added:
        with L.alone(path):
            known = L.read_json(path)
            new = {name: {"tests": now[name]["count"] - real["count"], "uses": real["count"], "last": real["last"]} for name, real in real_usage(added, home).items()}
            L.replace_text(path, json.dumps({**(known if isinstance(known, dict) else {}), **new}, ensure_ascii=False, indent=2) + "\n")


def uses(name: str, plugin: str, usage: dict) -> dict:
    """{"count", "last"} of one skill. A plugin or synced skill is recorded as "source:name"."""
    names = {name, f"{plugin}:{name}"}
    seen = [v for k, v in usage.items() if k in names or not plugin and k.endswith(f":{name}")]
    return {"count": sum(v["count"] for v in seen), "last": max((v["last"] for v in seen), default="")}


def listing_size(skills: list) -> int:
    """Characters of the skill listing Claude Code reads at every turn: every name, and the descriptions."""
    return sum(len(s.name) + 4 + s.listing_chars for s in skills if s.in_listing)


def hidden_descriptions(skills: list, usage: dict, window: int) -> list:
    """Names of the skills whose description would vanish from the listing, the least used first."""
    room = window * LISTING_SHARE * LISTING_CHARS_PER_TOKEN
    size = listing_size(skills)
    ranked = sorted(enumerate(skills), key=lambda t: (uses(t[1].name, t[1].plugin, usage)["count"], uses(t[1].name, t[1].plugin, usage)["last"], -t[0]))
    hidden = []
    for _, s in ranked:
        if size <= room:
            break
        if s.listing_chars:
            size -= s.listing_chars
            hidden.append(s.name)
    return hidden


def expand(folder: str, home: Path | None = None, project: Path | None = None) -> Path:
    """Turn a table entry ("~/x" or ".x/skills") into a real path."""
    if folder.startswith("~/"):
        return (home or Path.home()) / folder[2:]
    return (project or Path.cwd()) / folder


if __name__ == "__main__":
    print(__doc__, file=sys.stderr)
