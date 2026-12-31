#!/usr/bin/env python3
"""Validate an Agent Skill (folder, .skill or .zip) against the agentskills.io spec and Anthropic rules.

Checks the frontmatter (fields, name, description, compatibility, metadata),
the body (length, tokens, placeholders, agent-specific syntax), requests for
written reasoning, files (links, anchors, letter case, unused files, nested
SKILL.md, paths, encoding, size, symlinks), the evals and the Codex manifest.

Exit codes: 0 valid, 1 errors found, 2 usage error, 3 warnings with --strict.

Examples:
  python3 validate_skill.py path/to/my-skill
  python3 validate_skill.py path/to/my-skill --profile claude-code --strict
  python3 validate_skill.py path/to/my-skill --json
"""
from __future__ import annotations

import argparse
import functools
import os
import posixpath
import re
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _secrules as R  # noqa: E402
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402

E, W, I = "error", "warning", "info"

CC_SYNTAX_RE = re.compile(r"\$ARGUMENTS\b|\$\{CLAUDE_[A-Z_]+\}|(?:^|\s)!`[^`\n]+`|^```!", re.M)
ABS_PATH_RE = re.compile(r"(?<![\w.~])(/Users/[^\s`)'\"]+|/home/[^\s`)'\"]+|[A-Z]:\\\\?[^\s`)'\"]+)")
BACKSLASH_PATH_RE = re.compile(r"\b(?:scripts|references|assets)\\[\w.\\-]+")
SCRIPT_MENTION_RE = re.compile(r"(?:(?<![\w$/.-])|(?<=\$FORGERON/)|(?<=_DIR\}/))((?:scripts|references|assets)/[\w./-]*[\w-]\.\w+)")
BARE_SCRIPT_CALL_RE = re.compile(r"(?:\./)?scripts/[\w.-]+\.(py|js|ts|rb)\b")
# Words that say nothing about the job: a name made only of them cannot be picked by name alone.
VAGUE_NAME_WORDS = set("skill skills helper helpers util utils utility tool tools toolkit manager assistant agent my the misc "
                       "common general data file files doc docs document documents work stuff outil outils aide gestion projet project".split())
NAME_ADVICE = "Codex ne montre par défaut que le nom des skills : dis l'action et l'objet (write-release-notes, pas release)."
READ_BY = {"claude-code": L.CLAUDE_CODE_FIELDS, "cursor": (*L.OTHER_AGENT_FIELDS, "paths", "disable-model-invocation"),      # what each agent adds to the standard
           "opencode": ("disable-model-invocation",)}
CLAUDE_CODE_VALUES = {
    "disable-model-invocation": (bool,), "user-invocable": (bool,), "background": (bool,),
    "context": ("fork",), "shell": ("bash", "powershell"), "effort": ("low", "medium", "high", "xhigh", "max"),
}
CODEX_MANIFEST_KEYS = {
    "interface": {"display_name", "short_description", "icon_small", "icon_large", "brand_color", "default_prompt"},
    "policy": {"allow_implicit_invocation"},
    "dependencies": {"tools"},
}
MAX_LISTED = 5  # beyond this many unused files in one folder, report the folder once
ELSEWHERE = "Windows et macOS le trouvent, Linux et claude.ai non."
ACCENTS = "Le fichier existe, mais les accents de son nom sont enregistrés autrement que dans ce lien, comme le font certains outils de macOS. Windows, Linux et claude.ai ne le trouvent pas : renomme-le, de préférence sans accent."
MISSING = "Corrige le chemin (relatif à la racine du skill) ou crée le fichier."
NOT_RELATIVE = "Écris un chemin relatif au skill, sans « : » ni « ~ » (references/x.md), ou une adresse complète (https://…). Un chemin absolu ou réseau n'est jamais ouvert."
AUX_FILES = re.compile(r"^(README|INSTALL|INSTALLATION|QUICK_?REFERENCE|CONTRIBUTING)(\.\w+)?$", re.I)
ORPHAN_EXEMPT = re.compile(rf"^(SKILL\.md|{L.NOTICE}|CHANGELOG(\.\w+)?|sources\.json|evals/.*|agents/openai\.ya?ml|\.gitignore)$", re.I)


def readers(key: str) -> str:
    """The agents that read this field outside the standard, as in "Claude Code, Cursor et OpenCode"."""
    names = [{"opencode": "OpenCode"}.get(agent, agent.replace("-", " ").title()) for agent, fields in READ_BY.items() if key in fields]
    return " et ".join(filter(None, (", ".join(names[:-1]), names[-1]))) if names else ""


def vague_name(name: str) -> bool:
    """One word, or only words that say nothing about the job."""
    words = [w for w in name.split("-") if w and not w.isdigit()]
    return len(words) < 2 or all(w in VAGUE_NAME_WORDS for w in words)


def check_frontmatter(sk: L.Skill, profile: str, out: list, archive_root: bool = False) -> None:
    fm = sk.frontmatter
    f = "SKILL.md"
    if not sk.frontmatter_found:
        opened = sk.raw.split("\n", 1)[0] == "---"
        out.append(L.Finding("E003", E, "frontmatter ouvert à la ligne 1 mais jamais fermé : il manque une seconde ligne « --- »" if opened else
                             "frontmatter absent : SKILL.md doit commencer par « --- » sur la ligne 1", f, 1,
                             "Écris « --- » seul sur une ligne, sans espace, juste après le dernier champ." if opened else
                             "Ajoute un bloc --- name: … description: … --- en tête du fichier."))
        return
    if sk.frontmatter_error:
        hint = ("Claude Code répare ce cas, mais les lecteurs stricts (validateur du standard, envoi à claude.ai et à l'API) refusent le skill. "
                "Mets la valeur entre guillemets, ou écris « description: >- » puis le texte à la ligne." if sk.frontmatter_error.repaired else
                "Les lecteurs stricts refusent le skill, et Claude Code le charge sans aucun champ : sans description, il ne part plus seul.")
        out.append(L.Finding("E004", E, f"YAML invalide : {sk.frontmatter_error.message}", f, sk.frontmatter_error.line, hint))
        return
    if sk.frontmatter_unsupported:
        out.append(L.Finding("W005", W, f"YAML valide mais non vérifiable ici : {sk.frontmatter_unsupported.message}", f, sk.frontmatter_unsupported.line,
                             "Écris la valeur en clair : aucun champ de skill n'a besoin d'ancre, d'alias ou d'étiquette."))
    # unknown keys
    for key in fm:
        if key in L.STANDARD_FIELDS:
            continue
        known = readers(key)
        if profile == "portable":
            advice = (f"S'il ne fait qu'informer, déplace-le dans metadata ; sinon, garde-le pour {known} (--profile claude-code) et retire-le dans une copie pour les autres."
                      if known else "Retire-le ou déplace-le dans metadata.")
            if key == "disable-model-invocation":
                advice += " Sans lui, le skill peut partir seul ; pour Codex, écris « policy.allow_implicit_invocation: false » dans agents/openai.yaml."
            out.append(L.Finding("E034", E, f"champ « {key} » hors standard (reconnu par : {known or 'aucun agent connu'})", f, None,
                                 f"claude.ai, l'API et le packager d'Anthropic refusent tout champ hors des 6 standards. {advice}"))
        elif not known:
            out.append(L.Finding("W035", W, f"champ « {key} » inconnu de Claude Code (ignoré)", f, None, "Vérifie l'orthographe du champ."))
    # name
    name = fm.get("name")
    if name is None:
        out.append(L.Finding("E010", E, "champ « name » manquant", f, None, f"Ajoute « name: {sk.root.name} »."))
    elif not isinstance(name, str):
        out.append(L.Finding("E010", E, "« name » doit être une chaîne", f))
    else:
        if len(name) > L.NAME_MAX:
            out.append(L.Finding("E012", E, f"« name » fait {len(name)} caractères (max {L.NAME_MAX})", f))
        if not L.NAME_RE.match(name):
            hint = "Minuscules ASCII, chiffres et tirets simples ; pas de tiret au début ni à la fin."
            if "--" in name:
                hint = "Pas de tirets consécutifs (« -- »)."
            out.append(L.Finding("E011", E, f"« name » invalide : « {name} »", f, None, hint))
        if re.search(r"<[^<>]*>", name):
            out.append(L.Finding("E015", E, "balise XML dans « name »", f))
        portable = profile == "portable"
        for w in L.RESERVED_WORDS:
            if w in name.lower():
                out.append(L.Finding("E013" if portable else "W013", E if portable else W, f"« name » contient le mot réservé « {w} »", f, None,
                                     "claude.ai et l'API refusent « anthropic » et « claude » dans name ; Claude Code les accepte."))
        if name != sk.root.name and not archive_root:
            out.append(L.Finding("E014" if portable else "W014", E if portable else W,
                                 f"« name » ({name}) diffère du nom du dossier ({sk.root.name})", f, None,
                                 "Le standard, Cursor et Copilot exigent l'égalité ; Claude Code affiche la commande /name, et accepte aussi le nom du dossier."))
        if L.NAME_RE.match(name) and vague_name(name):
            out.append(L.Finding("I018", I, f"nom vague ou d'un seul mot : « {name} »", f, None, NAME_ADVICE))
        if name in L.CLAUDE_RESERVED_DIRS + L.CLAUDE_RESERVED_NAMES:
            out.append(L.Finding("W016" if portable else "E016", W if portable else E,
                                 f"« {name} » est réservé : Claude Code ne charge pas un skill de ce nom", f, None,
                                 "Change le nom du dossier et le champ « name »."))
        if L.kept_by_windows(name):
            out.append(L.Finding("E017", E, f"« {name} » est réservé par Windows, qui refuse un dossier de ce nom", f, None, "Change le nom du dossier et le champ « name »."))
        if name in L.CLAUDE_COMMANDS:
            out.append(L.Finding("I019", I, f"« /{name} » est déjà une commande de Claude Code : le skill peut prendre sa place", f, None,
                                 "Change le nom si tu veux garder les deux."))
    # description
    desc = fm.get("description")
    if desc is None:
        out.append(L.Finding("E020", E, "champ « description » manquant", f, None,
                             "Ajoute ce que fait le skill et quand l'utiliser (voir references/description-guide.md)."))
    elif not isinstance(desc, str):
        out.append(L.Finding("E021", E, "« description » doit être une chaîne", f, None,
                             "Une valeur YAML mal formée (liste, nombre) est probablement en cause ; utilise `description: >-`."))
    else:
        d = desc.strip()
        if not d:
            out.append(L.Finding("E022", E, "« description » vide", f))
        if len(desc) > L.DESCRIPTION_MAX:
            out.append(L.Finding("E023", E, f"« description » fait {len(desc)} caractères (max {L.DESCRIPTION_MAX})", f, None,
                                 "Garde les capacités et les déclencheurs ; coupe les détails, ils vont dans le corps."))
        if "<" in desc or ">" in desc:
            out.append(L.Finding("E024", E, "« < » ou « > » dans la description (refusés par Anthropic, mal affichés dans Claude Code)", f, None,
                                 "Remplace par des mots (« vers », « puis ») ou des guillemets."))
        persons = L.person_issues(d)
        if persons:
            out.append(L.Finding("W025", W, f"description à la 1re/2e personne ({', '.join(persons[:5])})", f, None,
                                 "Écris à la 3e personne : « Creates… Use when the user… »."))
        if d and not L.has_when_clause(d):
            out.append(L.Finding("W026", W, "la description ne dit pas QUAND utiliser le skill", f, None,
                                 "Ajoute « Use when… » ou « À utiliser quand… » avec les intentions de l'utilisateur."))
        elif d:
            m = L.WHEN_RE.search(d)
            if m and m.start() > 300:
                out.append(L.Finding("W027", W, f"la clause « quand » commence au caractère {m.start()} (> 300)", f, None,
                                     "Les agents tronquent les descriptions : mets capacité et déclencheurs dans les ~200 premiers caractères."))
        if d and len(d) < 40:
            out.append(L.Finding("W028", W, f"description très courte ({len(d)} caractères)", f, None,
                                 "Une description trop brève ne donne pas assez de mots-clés pour le déclenchement."))
        wtu = fm.get("when_to_use")
        if profile == "claude-code" and isinstance(wtu, str) and len(desc) + len(wtu) > L.CLAUDE_LISTING_MAX:
            out.append(L.Finding("W029", W, f"description + when_to_use = {len(desc) + len(wtu)} caractères : Claude Code tronque à {L.CLAUDE_LISTING_MAX}", f))
    # optional fields
    lic = fm.get("license")
    if lic is not None and not isinstance(lic, str):
        out.append(L.Finding("E032", E, "« license » doit être une chaîne", f))
    comp = fm.get("compatibility")
    if comp is not None:
        if not isinstance(comp, str) or not comp.strip():
            out.append(L.Finding("E030", E, "« compatibility » doit être une chaîne non vide", f))
        elif len(comp) > L.COMPATIBILITY_MAX:
            out.append(L.Finding("E030", E, f"« compatibility » fait {len(comp)} caractères (max {L.COMPATIBILITY_MAX})", f))
    meta = fm.get("metadata")
    if meta is not None:
        if not isinstance(meta, dict):
            out.append(L.Finding("E031", E, "« metadata » doit être un dictionnaire clé: valeur", f))
        else:
            written = dict(re.findall(r"^[ \t]+([^\s:]+):[ \t]*([^\s#{\[][^#\n]*)", sk.frontmatter_text, re.M))
            for k, v in meta.items():
                if not isinstance(v, str):
                    hint = (f'Mets la valeur entre guillemets : {k}: "{written[str(k)].strip()}".' if str(k) in written
                            else "Écris une chaîne ; un objet imbriqué n'est lu que par l'agent qui l'a défini.")
                    out.append(L.Finding("W031", W, f"metadata.{k} n'est pas une chaîne : lu comme {v!r}"[:160], f, None, hint))
            ver = meta.get("version")
            if isinstance(ver, str) and not re.match(r"^\d+\.\d+\.\d+([-+][\w.-]+)?$", ver):
                out.append(L.Finding("W036", W, f"metadata.version « {ver} » n'est pas au format semver X.Y.Z", f))
    if profile == "claude-code":
        for key, accepted in CLAUDE_CODE_VALUES.items():
            if key in fm and not (isinstance(fm[key], bool) if accepted == (bool,) else fm[key] in accepted or key == "effort" and isinstance(fm[key], int)):
                choices = "true ou false" if accepted == (bool,) else ", ".join(accepted)
                out.append(L.Finding("W037", W, f"« {key}: {fm[key]} » : valeur inattendue (attendu : {choices})", f))
        if fm.get("paths"):
            out.append(L.Finding("I038", I, "champ « paths » : le skill est absent de la liste tant qu'aucun fichier concerné n'a été lu", f, None,
                                 "Retire ce champ si le skill doit aussi servir avant."))
    at = fm.get("allowed-tools")
    commas = isinstance(at, str) and profile == "portable" and "," in re.sub(r"\([^()]*\)", "", at)
    if isinstance(at, list) or commas:
        blocking = profile == "portable" and not commas
        out.append(L.Finding("E033" if blocking else "W033", E if blocking else W,
                             f"« allowed-tools » est une liste{' à virgules' * commas} ; le standard attend une chaîne séparée par des espaces", f, None,
                             "Écris : allowed-tools: Read Grep Bash(git:*)"))
    elif at is not None and not isinstance(at, str):
        out.append(L.Finding("E033", E, "« allowed-tools » doit être une chaîne", f))


def check_body(sk: L.Skill, profile: str, out: list) -> None:
    f = "SKILL.md"
    body = sk.body
    if not body.strip():
        out.append(L.Finding("E050", E, "corps de SKILL.md vide", f, None, "Ajoute les instructions du skill après le frontmatter."))
        return
    n_lines = body.count("\n") + 1
    if n_lines > L.BODY_MAX_LINES:
        out.append(L.Finding("W051", W, f"corps de {n_lines} lignes (recommandé < {L.BODY_MAX_LINES})", f, None,
                             "Déplace les détails dans references/ et lie-les depuis SKILL.md."))
    tokens = L.estimate_tokens(body)
    if tokens > L.BODY_MAX_TOKENS:
        out.append(L.Finding("W052", W, f"corps d'environ {tokens} tokens (recommandé < {L.BODY_MAX_TOKENS})", f, None,
                             "Après compaction, Claude Code ne réattache que les 5 000 premiers tokens."))
    m = L.TEMPLATE_MARK_RE.search(sk.raw, 0, len(sk.raw) - len(body)) or L.PLACEHOLDER_RE.search(sk.raw)
    if m:
        out.append(L.Finding("E090", E, f"marqueur de gabarit non rempli « {m.group(0)}… »", f, sk.raw[: m.start()].count("\n") + 1,
                             "Remplace chaque [À COMPLÉTER …] par le contenu réel avant de livrer."))
    if profile == "portable":
        for no, line, _code in L.split_fenced(body):
            if CC_SYNTAX_RE.search(line):
                out.append(L.Finding("W080", W, "syntaxe propre à Claude Code dans un skill portable", f, sk.body_start_line + no - 1,
                                     "Les autres agents ne substituent ni n'exécutent cette syntaxe ; valide avec --profile claude-code si le skill ne vise que Claude Code."))
                break
    for no, line, _code in L.split_fenced(body):
        if ABS_PATH_RE.search(line):
            out.append(L.Finding("W061", W, "chemin absolu propre à une machine", f, sk.body_start_line + no - 1,
                                 "Utilise un chemin relatif à la racine du skill."))
        if BACKSLASH_PATH_RE.search(line):
            out.append(L.Finding("E062", E, "chemin avec « \\ » : utilise des barres obliques « / »", f, sk.body_start_line + no - 1))
    for no, line in enumerate(body.split("\n"), sk.body_start_line):
        if BARE_SCRIPT_CALL_RE.match(line.lstrip()):
            out.append(L.Finding("W069", W, "script appelé sans interpréteur", f, no,
                                 "Écris « python3 scripts/x.py » : certains empaqueteurs retirent le bit exécutable."))


# --------------------------------------------------------------------------
# W044: asking the agent for its reasoning itself, in a section, in a field or in full, is a known cause of
# refusals (platform.claude.com, "Reasoning extraction"). Asking for the reason, in a sentence, is not.
# --------------------------------------------------------------------------

REASONING_WORDS = ("reasoning", "think", "thought", "scratchpad", "raisonnement", "réfl")
REASONING_FIELD = re.compile(     # in a template: a tag that opens a line, or a key whose value is a text
    r"^[ \t]*<(?:thinking|reasoning|scratchpad)>|"
    r"(?:^[ \t]*|[{,\"'][ \t]*)(?:reasoning|thinking)[\"']?\s*:\s*(?:[\"'](?!(?:low|medium|high|max|none|enabled|disabled|adaptive|auto)[\"'])|"
    r"[<\[…]|\.\.\.|(?:z\.)?str(?:ing)?\b(?!\s*=(?!\s*Field))|(?:\{\s*)?[\"']?type[\"']?\s*:\s*[\"']?(?:string|array))|"
    r"(?i:\b(?:trace|reasoning|thinking)[\"'*]*\s*:[\s*]*[\"'<\[(][^\"'\n]{0,200}(?:reasoning|think|thought|raisonnement))", re.M)
REASONING_SECTION = re.compile(   # in a sentence: the tag, or the name of the field or section
    r"(?-i:<(?:thinking|reasoning|scratchpad)>|^[`*]+reasoning[`*]+ ?[:·—–])|"
    r"\b(?:fields?|keys|sections?|tags?|champs?|clés|balises?|rubriques?)\b[^.;]{0,60}?`(?:reasoning|thinking|scratchpad|raisonnement)`|"
    r"\b(?:an?|the|your) [`*]*(?:reasoning|thinking|scratchpad)[`*]* (?:field|key|section|tag)s?\b|"
    r"\b(?:champ|clé|section|balise|rubrique) (?:reasoning|thinking|raisonnement)\b", re.I)
REASONING_READ = re.compile(      # … that the agent reads, removes or sets
    r"\b(?:(?:read|pars|extract|strip|remov|delet|drop|ignor|skip|hid|filter|analy[sz]e|compar|retir|supprim|enl[eè]v|masqu|filtr|extrai)\w*|"
    r"returned|set|pass|lis|lit|lire)\b[^,;:]{0,40}$", re.I)
_YOURS = (r"[`\"»]?(?: (?!(?:that|which|who|where|how|why|qui|que|où|comment|pourquoi)\b)[\w'’-]+){0,4}? (?:your|ton|ta|tes|votre|vos)"
          r"(?: (?!and\b|et\b)[\w-]+){0,2} (?:reasoning|thinking|thoughts|thought process|chain[ -]of[ -]thought|raisonnements?|réflexions?)\b")
REASONING_ORDER = re.compile(     # "write out your reasoning", "explain your reasoning step by step", "think out loud"
    r"(?<!the )(?<!this )(?<!your )\b(?:writ\w+|show|print|output|log|record|display|expose|reveal|spell|trace|journal|note|"
    rf"écri[\w-]+|rédige[\w-]*|montre[\w-]*|affiche[\w-]*|détaille[\w-]*){_YOURS}|"
    rf"\b(?:expl[\w-]+|describe|give|provide|share|include|present|décri[\w-]+|donne[\w-]*|présente[\w-]*){_YOURS}[^.;:]{{0,40}}"
    r"\b(?:in full|verbatim|word for word|step by step|complet|en entier|en détail|mot à mot|étape par étape)\b|"
    r"\byour (?:full|complete|entire|detailed) reasoning\b|"
    r"^\W*(?:\w+\W+)?(?:think (?:out loud|aloud)|réfléchi\w* à (?:voix haute|haute voix))\b", re.I)
REASONING_SHORT = re.compile(r"\b(?:brief|briè|short|court|concis|summar|résum|sentence|phrase|line\b|ligne)", re.I)
REFUSED = re.compile(R.P_NEGATION.pattern + r"|\b(?:without|aucune?)\b", re.I)
COUNTER_EXAMPLE = re.compile(r"\W*(?:bad|wrong|before|don['’]t|mauvais|avant|à éviter|à ne pas faire)(?: (?:example|exemple|version))?\W*(?::|$)", re.I)


def _asks_reasoning(said: str) -> bool:
    """Does this sentence ask the agent to write its reasoning?"""
    text = L.unquoted(re.sub(r"[\"“«]\s?(\w+)\s?[\"”»]", r"`\1`", said))   # keeps a quoted name, drops a quoted sentence
    m = REASONING_FIELD.search(said) or REASONING_SECTION.search(text)
    if m and REASONING_READ.search(m.string[:m.start()]):
        return False
    if not m and not REASONING_SHORT.search(text):
        m = REASONING_ORDER.search(text)
    return bool(m) and not REFUSED.search(m.string[:m.end()])


def reasoning_request(md: str) -> tuple | None:
    """(line, text) of the first passage that asks the agent to write its reasoning, or None."""
    low = md.lower()
    if not any(w in low for w in REASONING_WORDS):   # most files: no need to cut them into sentences
        return None
    before = ""
    for u in T.units(md, ""):
        label, before = before if u.kind == "code" else u.text, u.text
        if COUNTER_EXAMPLE.match(label) or R.P_WARNING_HEADING.search(u.section):
            continue
        if u.kind == "code":
            m = REASONING_FIELD.search(u.text)
            if m and not re.search(r"\btype[\"']?\s*:\s*[\"']thinking", u.text):   # a thinking block of the API
                row = u.text.count("\n", 0, m.start())
                return u.line + 1 + row, u.text.split("\n")[row].strip()
            continue
        for _, said in T.sentences(u.text):
            if _asks_reasoning(said):
                return u.line, said
    return None


class Inventory:
    """The files of a skill under their real names. A path written in the skill is looked for here before the disk is asked:
    Windows and macOS ignore the case, and asking Windows about //server/share/x calls that server."""

    def __init__(self, root: Path):
        self.root, self.files = root, L.iter_skill_files(root)
        self.links = {rel for rel, p in self.files if L.is_link(p)}
        names = sorted({str(p) for rel, _ in self.files for p in (PurePosixPath(rel), *PurePosixPath(rel).parents)})
        self.names = {**{L.one_accent(n).lower(): n for n in names}, **{n: n for n in names}}
        self.on_disk = functools.lru_cache(maxsize=None)(lambda rel: os.path.exists(root / rel))      # asked once
        self.used: set = set()      # what another file of the skill leads to

    def find(self, written: str, *folders: str) -> tuple:
        """(what the skill names, seen from the first of these folders that has it, "" or why it leads nowhere)"""
        places = [L.named_file(PurePosixPath(folder), written) for folder in folders]
        if None in places:
            return "", NOT_RELATIVE
        rels = [posixpath.normpath(p) for p in places]
        real = next((self.names[r] for r in (*rels, *(L.one_accent(r).lower() for r in rels)) if r in self.names), "")
        if real:
            return real, "" if real in rels else ACCENTS if L.one_accent(real) in map(L.one_accent, rels) else f"Le fichier s'appelle {real} : écris-le avec les mêmes majuscules. {ELSEWHERE}"
        found = next(filter(self.on_disk, rels), "")      # outside, or left out of the list
        return found, "" if found else MISSING


def case_collisions(files: list) -> list:
    """Files whose names differ only by case: one overwrites the other on Windows and macOS."""
    seen: dict = {}
    out = []
    for rel, _ in files:
        other = seen.setdefault(rel.lower(), rel)
        if other != rel:
            out.append(L.Finding("W073", W, f"« {rel} » et « {other} » ne diffèrent que par la casse", rel, None,
                                 "Windows et macOS n'en garderont qu'un : renomme-le."))
    return out


def check_evals(inv: Inventory, out: list) -> None:
    """Evals must be readable and their input files must exist."""
    for rel, path in inv.files:
        if rel in inv.links or not re.fullmatch(r"sources\.json|evals/[^/]+\.json", rel):
            continue
        data = L.read_json(path)
        if data is None:
            out.append(L.Finding("W081", W, "JSON illisible ou vide", rel, None, f"« python3 -m json.tool {rel} » dit à quelle ligne est la faute."))
        cases = data.get("evals") if isinstance(data, dict) and rel == "evals/evals.json" else None
        for case in cases if isinstance(cases, list) else []:
            given = case.get("files") if isinstance(case, dict) else None
            for name in given if isinstance(given, list) else []:
                trouble = inv.find(str(name), "", "evals", "evals/files")[1]
                if trouble:
                    out.append(L.Finding("W082", W, f"fichier d'entrée introuvable pour l'eval « {case.get('id', '?')} » : {name}", rel, None,
                                         trouble if trouble != MISSING else "Ajoute le fichier dans evals/files/ : sans lui, le cas ne teste rien."))


def check_codex_manifest(inv: Inventory, out: list) -> None:
    rel = "agents/openai.yaml"
    text = L.read_text(inv.root / rel) if inv.names.get(rel) == rel and rel not in inv.links else None
    if text is None:
        return
    try:
        data = L.parse_yaml(text.replace("\r\n", "\n"))
    except L.YamlError as exc:
        out.append(L.Finding("W083", W, f"manifeste Codex illisible : {exc.message}", rel, exc.line))
        return
    for section, content in data.items():
        known = CODEX_MANIFEST_KEYS.get(section)
        if known is None:
            out.append(L.Finding("W083", W, f"section inconnue de Codex : {section}", rel))
        elif isinstance(content, dict):
            for key, value in content.items():
                if key not in known:
                    out.append(L.Finding("W083", W, f"champ inconnu de Codex : {section}.{key}", rel))
                elif key.startswith("icon_") and isinstance(value, str):
                    found, trouble = inv.find(value, "")
                    inv.used.add(found)
                    if trouble:
                        code, severity = ("E060", E) if trouble == NOT_RELATIVE else ("W083", W)
                        out.append(L.Finding(code, severity, f"icône introuvable : {value}", rel, None, trouble))


def check_files(sk: L.Skill, profile: str, inv: Inventory, out: list) -> None:
    root, files = sk.root, inv.files
    contents = L.read_files([(r, p) for r, p in files if p.suffix.lower() == ".md" or p.suffix.lower() in L.CODE_EXTENSIONS or r == "agents/openai.yaml"])
    total = 0
    md_texts: dict = {}
    out.extend(case_collisions(files))
    for rel, p in files:
        if rel in inv.links:
            target = Path(L.leads_to(p))
            try:
                target.relative_to(root)
                out.append(L.Finding("W071", W, "lien symbolique (non conservé par tous les empaqueteurs)", rel))
            except ValueError:
                out.append(L.Finding("E068", E, f"lien symbolique qui sort du skill → {target}", rel))
            continue
        try:
            total += 0 if rel.startswith("evals/") else p.stat().st_size   # the tests are never delivered
        except OSError:
            pass
        name = Path(rel).name
        if name == "SKILL.md" and rel != "SKILL.md" and not rel.startswith("evals/"):
            portable = profile == "portable"
            out.append(L.Finding("E067" if portable else "W067", E if portable else W,
                                 "SKILL.md imbriqué : claude.ai et l'API refusent l'archive, Cursor y voit un second skill", rel, None,
                                 "Renomme-le (ex. exemple-skill.md) s'il s'agit d'un exemple ou d'un gabarit."))
        if p.suffix.lower() in L.CODE_EXTENSIONS and not rel.startswith("evals/"):
            head = (contents.get(rel) or b"")[:4096]
            if b"\r\n" in head and (head.startswith(b"#!") or p.suffix.lower() in (".sh", ".bash", ".zsh")):
                out.append(L.Finding("W042", W, "script en fins de ligne Windows (CRLF) : il échouera sous Linux et macOS", rel, None,
                                     "Convertis en LF et ajoute un .gitattributes « * text=auto eol=lf » au dépôt."))
        if "/" not in rel and AUX_FILES.match(name):
            out.append(L.Finding("W068", W, f"{name} dans le skill : inutile pour l'agent", rel, None,
                                 "Mets la documentation humaine hors du dossier du skill (ou exclue de l'archive)."))
        if re.search(r"[\\<>:\"|?*\x00-\x1f]|[ .](?:/|$)", rel) or any(map(L.kept_by_windows, rel.split("/"))):
            out.append(L.Finding("W072", W, "nom que Windows refuse ou change", rel, None, "Renomme-le : sans ces signes < > : \" | ? * \\, sans point ni espace à la fin, et sans mot réservé (con, aux, nul…)."))
        if p.suffix.lower() == ".md":
            txt = L.decode_text(contents.get(rel))
            if txt is None:
                out.append(L.Finding("E002", E, "fichier Markdown non UTF-8", rel))
                continue
            md_texts[rel] = txt
    for rel, txt in md_texts.items():
        read = rel == "SKILL.md" or not (ORPHAN_EXEMPT.match(rel) or AUX_FILES.match(rel))
        asked = reasoning_request(txt) if read else None
        if asked:
            out.append(L.Finding("W044", W, "demande à l'agent d'écrire son raisonnement", rel, asked[0],
                                 "C'est une cause connue de refus chez les modèles Claude récents : demande une explication courte, les preuves ou un résumé des actions.",
                                 asked[1][:160]))
    if total > L.UPLOAD_MAX_BYTES:
        out.append(L.Finding("E070", E, f"taille totale {total / 1e6:.1f} Mo (> 30 Mo, limite d'upload claude.ai/API)", ""))
    # links & anchors (SKILL.md and every markdown file)
    hops, broken = [], set()      # hops: (file, line, what it links to)
    slugs = {rel: L.heading_slugs(txt) for rel, txt in md_texts.items()}
    for rel, txt in md_texts.items():
        if rel.startswith(("references/examples/", "assets/", "evals/")):
            continue  # illustrative content describing other skills
        content, offset = (sk.body, sk.body_start_line - 1) if rel == "SKILL.md" else (txt, 0)
        for no, target in L.extract_links(content):
            if "\\" in target:
                out.append(L.Finding("E062", E, f"lien avec « \\ » : {target}", rel, no + offset))
                continue
            if re.fullmatch(r"[A-Z_]+|url|link|lien|\.\.\.|…", target):
                continue  # "[title](URL)": a format to follow, not a file
            path, _, anchor = target.partition("#")
            path = path.split("?", 1)[0]
            found, trouble = inv.find(path, rel.rpartition("/")[0], "") if path else (rel, "")
            hops.append((rel, no + offset, found))
            if found != rel:
                inv.used.add(found)
            if trouble:
                broken.add(path)
                out.append(L.Finding("E060", E, f"lien cassé : {target}", rel, no + offset, trouble))
            elif found.split("/")[0] == "..":
                out.append(L.Finding("W063", W, f"lien vers un fichier hors du skill : {target}", rel, no + offset))
            elif anchor and found in slugs and unquote(anchor) not in slugs[found]:
                out.append(L.Finding("W060", W, f"ancre introuvable « #{anchor} »" + (f" dans {found}" if path else ""), rel, no + offset))
    # reference depth: md linked from a level-1 reference but not from SKILL.md
    first_level = {"SKILL.md"} | {found for rel, _, found in hops if rel == "SKILL.md"}
    for rel, no, found in hops:
        if rel in first_level and found in md_texts and found not in first_level:
            out.append(L.Finding("W064", W, f"référence de 2e niveau : {found} n'est lié que depuis {rel}", rel, no,
                                 "Lie-le directement depuis SKILL.md : les fichiers atteints au 2e niveau sont souvent lus partiellement."))
    # inline mentions of skill paths in SKILL.md
    for no, line in enumerate(sk.body.split("\n"), sk.body_start_line):
        for target in SCRIPT_MENTION_RE.findall(line):
            found, trouble = inv.find(target, "")
            inv.used.add(found)
            if trouble and target not in broken:
                out.append(L.Finding("W074", W, f"fichier mentionné introuvable : {target}", "SKILL.md", no,
                                     trouble if found else "Crée le fichier ou corrige le chemin ; ignore cet avertissement si le chemin n'est qu'un exemple."))
    # long references need a TOC
    for rel, txt in md_texts.items():
        if rel == "SKILL.md" or rel.startswith("evals/"):
            continue
        n = txt.count("\n") + 1
        if n > L.TOC_THRESHOLD_LINES and not L.has_toc(txt):
            out.append(L.Finding("W065", W, f"{n} lignes sans sommaire", rel, None,
                                 "Ajoute un « ## Sommaire » en tête : l'agent voit tout le contenu disponible même en lecture partielle."))
    # files that no other file mentions: one pass over the texts, then lookups
    texts = {rel: L.one_accent(text) for rel, text in {**{rel: L.decode_text(data) or "" for rel, data in contents.items()}, "SKILL.md": sk.raw}.items()}
    speakers: dict = {}      # {file name, or folder with its final "/": the files that mention it}
    for source, text in texts.items():
        distinct = " ".join(set(text.split()))  # drop repeated words before the slower pattern
        said = {part + ".py" for name in re.findall(r"\b(?:import|from)\s+([\w.]+)", text) for part in name.split(".")} if "import" in text else set()
        for token in set(re.findall(r"[\w.@+-]+(?:/[\w.@+*{}<>-]*)*", distinct)):
            if len(token) < 300:
                parts = token.split("/")
                said.update((parts[-1].rstrip("."), *("/".join(parts[:i]) + "/" for i in range(1, len(parts)))))
        for key in said:
            speakers.setdefault(key, set()).add(source)
    unused: dict = {}
    for rel, p in files:
        name, parents = Path(L.one_accent(rel)).name, Path(L.one_accent(rel)).parts[:-1]
        if ORPHAN_EXEMPT.match(rel) or rel in inv.links or name == "SKILL.md" or (not parents and AUX_FILES.match(name)):
            continue
        spaced = " " in name and any(name in text for source, text in texts.items() if source != rel)
        # a mention of references/sub/ covers its files; a mention of references/ alone does not
        covering = ["/".join(parents[i:j]) + "/" for j in range(2, len(parents) + 1) for i in range(0, j - 1)]
        if len(parents) == 1 and parents[0] not in ("references", "scripts", "assets"):
            covering.append(parents[0] + "/")
        if not (rel in inv.used or spaced or any(speakers.get(key, set()) - {rel} for key in (name, *covering))):
            unused.setdefault("/".join(parents), []).append(rel)
    for folder, rels_unused in unused.items():
        hint = "Lie-le depuis SKILL.md avec le moment où le lire, ou supprime-le."
        if len(rels_unused) > MAX_LISTED:
            out.append(L.Finding("W066", W, f"{len(rels_unused)} fichiers jamais mentionnés dans SKILL.md, une référence ou un script", folder + "/", None, hint))
            continue
        for rel in rels_unused:
            out.append(L.Finding("W066", W, "fichier jamais mentionné dans SKILL.md, une référence ou un script", rel, None, hint))


def validate(path: str | Path, profile: str = "portable") -> tuple:
    """Return (skill, findings). `path` may be a folder, a SKILL.md or an archive."""
    folder = L.open_skill(path)
    archive_root = folder.name.startswith("forgeron-") and Path(path).suffix.lower() in (".skill", ".zip")
    sk = L.load_skill(folder)
    out: list = []
    if not sk.root.exists():
        out.append(L.Finding("E000", E, f"dossier introuvable : {path}", ""))
        return sk, out
    if not sk.skill_md.exists():
        out.append(L.Finding("E001", E, "SKILL.md introuvable", str(sk.root), None, "Le fichier doit s'appeler exactement SKILL.md (majuscules)."))
        return sk, out
    if sk.skill_md.name != "SKILL.md":
        out.append(L.Finding("E001", E, f"le fichier s'appelle {sk.skill_md.name} : renomme-le SKILL.md", sk.skill_md.name, None, ELSEWHERE))
    if sk.decode_error:
        out.append(L.Finding("E002", E, f"SKILL.md n'est pas en UTF-8 ({sk.decode_error})", "SKILL.md"))
    if sk.has_bom:
        out.append(L.Finding("W040", W, "SKILL.md commence par un BOM UTF-8 : le frontmatter peut ne pas être reconnu", "SKILL.md", 1,
                             "Enregistre le fichier en UTF-8 sans BOM."))
    if sk.has_crlf:
        out.append(L.Finding("I041", I, "fins de ligne Windows (CRLF)", "SKILL.md", None,
                             "Sans effet pour les agents ; convertis en LF si le skill est partagé (.gitattributes : « * text=auto eol=lf »)."))
    check_frontmatter(sk, profile, out, archive_root)
    check_body(sk, profile, out)
    inventory = Inventory(sk.root)
    check_codex_manifest(inventory, out)
    check_evals(inventory, out)
    check_files(sk, profile, inventory, out)      # last: it lists what nothing leads to
    return sk, out


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Valide un dossier de skill (spec agentskills.io + règles Anthropic).",
        epilog="Codes de sortie : 0 valide · 1 erreurs · 2 usage · 3 avertissements avec --strict.",
    )
    ap.add_argument("skill", help="dossier du skill, chemin de son SKILL.md, ou archive .skill/.zip")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable",
                    help="portable : 6 champs du standard (défaut) ; claude-code : accepte les champs propres à Claude Code")
    ap.add_argument("--strict", action="store_true", help="code 3 si des avertissements subsistent")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--quiet", action="store_true", help="n'affiche que le verdict")
    args = ap.parse_args()

    if not L.user_path(args.skill).exists():
        L.die(f"chemin introuvable : {args.skill}")
    try:
        sk, findings = validate(args.skill, args.profile)
    except ValueError as exc:
        L.die(str(exc))
    errors = [f for f in findings if f.severity == E]
    warnings = [f for f in findings if f.severity == W]
    if args.json:
        L.print_json({"skill": str(sk.root), "name": sk.name, "profile": args.profile, "valid": not errors,
                      "errors": len(errors), "warnings": len(warnings), "findings": [f.to_dict() for f in findings]})
    else:
        if findings and not args.quiet:
            print(L.format_findings(findings))
            print()
        verdict = "VALIDE" if not errors else "INVALIDE"
        print(f"{verdict} — {sk.name} ({args.profile}) : {len(errors)} erreur(s), {len(warnings)} avertissement(s)")
    if errors:
        return 1
    if args.strict and warnings:
        return 3
    return 0


if __name__ == "__main__":
    L.run(main)
