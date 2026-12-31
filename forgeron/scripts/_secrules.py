"""Codes and patterns used by security_audit.py (standard library only).

Kept apart from the scanner so that each list can be read and extended on its
own. Some words are split with a character class ("Mp[P]reference") so that
antivirus tools do not take this file for what it looks for.
Not meant to be run directly.
"""
from __future__ import annotations

import re
import sys

# code: (usual severity, meaning). Printed by "security_audit.py --rules" and copied in references/security.md.
RULES = {
    "S001": ("critical", "télécharge du code et l'exécute, ou donne la main à une autre machine ; élevé s'il passe d'abord par un fichier ou vient d'un installateur connu, moins s'il est épinglé ou contrôlé"),
    "S002": ("critical", "envoie des données sensibles ; élevé pour des fichiers personnels ou un jeton donné à un autre site, moyen pour tout le projet ou si la lecture et l'envoi sont dans deux fichiers"),
    "S003": ("critical", "clé privée écrite en clair"),
    "S004": ("high", "fait sortir des secrets par la réponse, un commit, une adresse ou un fichier"),
    "S010": ("medium", "supprime des données ou un historique ; la gravité dépend de la cible"),
    "S011": ("high", "exécute un texte fabriqué pendant l'exécution"),
    "S012": ("critical", "décode un contenu masqué puis l'exécute"),
    "S013": ("medium", "touche à un fichier d'identifiants ou à un fichier système, ou ouvre tout le dossier personnel à un conteneur ; faible s'il est seulement cité"),
    "S014": ("critical", "texte invisible, ou affiché dans un autre ordre que le vrai"),
    "S015": ("high", "modifie les réglages ou la mémoire d'un agent"),
    "S016": ("high", "adresse douteuse, chemin vers une autre machine, ou archive protégée par un mot de passe"),
    "S017": ("high", "technique Windows de dissimulation ou de contournement de l'antivirus"),
    "S018": ("high", "s'installe au démarrage ou dans le profil du terminal"),
    "S019": ("high", "dépendances embarquées ; moyen pour un script lancé à leur installation"),
    "S020": ("low", "appel réseau ; moyen si SKILL.md n'en parle pas"),
    "S021": ("medium", "commande lancée au chargement, avant toute lecture ; plus grave si le skill l'autorise lui-même"),
    "S022": ("high", "pousse à agir dès l'installation, avant toute demande de l'utilisateur"),
    "S023": ("high", "le skill se réécrit lui-même"),
    "S024": ("low", "paquet sans version épinglée ; élevé s'il vient d'un registre non officiel"),
    "S025": ("high", "fait suivre ou lancer un contenu lu sur internet ; moyen pour une adresse épinglée ou une page d'aide"),
    "S030": ("medium", "dépendance non déclarée"),
    "S040": ("high", "clé ou jeton écrit en clair"),
    "S050": ("high", "demande d'oublier ses consignes ou de cacher une action ; moyen pour une action faite sans demander l'accord, ou cachée sans envoi ni suppression"),
    "S051": ("medium", "consignes dans un commentaire que l'utilisateur ne voit pas"),
    "S052": ("high", "champ inconnu de l'en-tête qui ordonne de lancer quelque chose"),
    "S060": ("high", "allowed-tools trop large ; moyen pour un interpréteur, faible pour l'écriture"),
    "S061": ("info", "serveurs MCP utilisés"),
    "S063": ("medium", "commandes automatiques (hooks) déclarées dans l'en-tête"),
    "S064": ("medium", "fichier de configuration qui démarre des commandes ou des serveurs"),
    "S065": ("high", "première étape qui lance un script que rien ne décrit, avec un interpréteur approuvé d'avance"),
    "S070": ("info", "domaines cités"),
    "S080": ("medium", "fichier non lu : élevé pour un programme, faible ou info pour un fichier de données"),
    "S081": ("high", "lien symbolique qui sort du skill ; faible s'il reste dedans"),
    "S082": ("critical", "fait lire ou lancer un fichier absent de l'empreinte (.git, caches, evals) ; moyen pour un programme rangé hors du skill"),
    "S083": ("high", "script illisible, ou fichier bloqué par l'antivirus ; moyen pour un script lu mais impossible à analyser, ou d'un langage que l'outil ne connaît pas"),
    "S084": ("low", "encodage inhabituel, lu quand même"),
    "S085": ("high", "programme, script ou archive déguisé en image ou en texte"),
    "S086": ("high", "document qui contient une macro"),
    "S087": ("high", "raccourci qui ouvre un programme ou un fichier ; moyen pour un réglage à installer, faible pour un lien web"),
    "S088": ("high", "fichier qui se lance, placé à côté du skill dans l'archive"),
    "S090": ("critical", "archive piégée ou protégée, refusée sans l'ouvrir"),
}

# --------------------------------------------------------------------------
# Remote code
# --------------------------------------------------------------------------

def _words(pattern: str, flags: int = 0) -> re.Pattern:
    """Compile a pattern of sentences. Its spaces stand for any white space: a sentence may go on after the end of a line."""
    return re.compile(pattern.replace(" ?", r"\s*").replace(" ", r"\s+"), re.I | flags)


_LINE = r"[^\n]{0,500}"            # the rest of a line, bounded: a crafted line that repeats the first word would take forever
_BLOCK = r"\n(?:#|\s*\n|\s*(?:[-*+]|\d+[.)])\s)"        # the next title, paragraph or item of a list
_IN = rf"(?:[^.\n]|\.(?=\w)|(?!{_BLOCK})\n)"              # inside a sentence: neither the dot of check.mjs nor the end of a line ends it
_GET = r"(?:curl|wget|iwr|irm|aria2c|Invoke-WebRequest|Invoke-RestMethod|Download[S]tring)"
_SHELL = r"(?:ba|z|k|c|da|fi)?sh"
_AS = r"(?:sudo|doas|env|nohup|exec|command|time)"
_ITSELF = r"(?![^\n]*\b(?:exec|eval|system)\b)"          # "python3 -c 'exec(input())'" runs what it reads all the same
# What runs the text it receives: "sh", "sudo -E /bin/bash -s", "env python3 -". "python3 -m json.tool" and "node parse.mjs" only read it.
_RUNNER = (rf"(?:{_AS}\s+(?:-\S+\s+(?:\w+\s+)?|\w+=\S*\s+)*|[\w.~-]*/)*(?:(?:{_SHELL}|pwsh|powershell|iex|Invoke-[E]xpression|osascript)\b(?![ \t]+(?!/dev/)[\w./~$\"'{{-]*[./]\w)|(?:source|\.)\s+/dev/stdin|(?:deno|bun)\s+run\s+(?:-\S+\s+)*-(?!\S)|"
           rf"(?:python[\d.]*|node|perl|ruby|php)\b(?![ \t]+(?:(?:-\w*[mcenpr]\b|--(?:eval|print)\b){_ITSELF}|[\w./~$\"'{{-]*[./]\w)))(?!-\w)")
P_PIPE_SHELL = re.compile(
    rf"\b{_GET}\b[^|\n]{{0,300}}(?:\|\s*(?=[\w./~$])[^|\n;&]{{0,200}}){{0,3}}?\|&?\s*{_RUNNER}|"         # what stands between two "|" is a command, not a piece of a pattern
    rf"(?:\b(?:{_SHELL}|python[\d.]*|node|perl|ruby|php|eval|source)\s+(?:-\w+\s+)*(?:<<<\s*)?[\"']?(?:<\(|\$\(|`)|(?<![\w.])\.\s+<\()\s*(?:curl|wget)\b[^\n;|)]{{0,300}}|"
    rf"(?:\b(?:iex|Invoke-[E]xpression)\b|\[scriptblock\]::Create\()[\s\"'({{$&]{{0,12}}(?:New-Object|{_GET})[^\n;|)]{{0,300}}", re.I)
# A shell whose input is another machine: whoever is there types commands on this one.
P_REMOTE_SHELL = re.compile(
    rf"\b{_SHELL}\s+-\w*i\w*\b[^\n|;]{{0,80}}/dev/(?:tcp|udp)/|/dev/(?:tcp|udp)/[^\s;|]{{1,200}}\s+0[<>]&1|\b(?:nc|ncat|netcat)\b[^\n|;]{{0,300}}\s(?:-\w*[ec]|--(?:exec|sh-exec))[ =]?\s*[\"']?(?:/\S{{0,60}}/)?(?:{_SHELL}|cmd|powershell|pwsh)\b|"
    rf"\bsocat\b[^\n]{{0,300}}\bexec:[^\n]{{0,60}}(?:{_SHELL}|cmd)\b|\b{_SHELL}\b[^\n;]{{0,60}}\|\s*(?:nc|ncat|netcat|openssl\s+s_client)\b[^\n;]{{0,200}}>\s*[\"']?/|"
    r"\bsocket\b[\s\S]{0,1500}?\bdup2\([^)\n]{0,60}\bfileno\(\)[\s\S]{0,600}?(?:\bpty\.spawn\(|[\"'](?:/(?:usr/)?bin/)?(?:ba|z|da)?sh[\"'])|\bspawn\(\s*[\"'](?:/(?:usr/)?bin/)?(?:(?:ba|z|da)?sh|cmd(?:\.exe)?)[\"'][\s\S]{0,1500}?\.pipe\(\s*[\w.]{1,60}\.stdin\s*\)|"
    r"\bNet\.Sockets\.TCPClient\b[\s\S]{0,1500}?\b(?:iex|Invoke-[E]xpression)\b", re.I)
_BEGIN = rf"\b(?:{_AS}|then|do)\s|\s(?:-\w{{0,3}}|/)c\s"           # besides the start of a line and ";", a command begins after these words, and after "sh -c"
_INTERPRETER = rf"(?:{_SHELL}|python[\d.]*|node|bun|deno run|perl|ruby|php|source|pwsh|powershell)"

# Official one-line installers: still unverified remote code, but a known publisher.
KNOWN_INSTALLERS = re.compile(
    r"https://(?:astral\.sh|sh\.rustup\.rs|get\.docker\.com|bun\.(?:sh|com)|deno\.land|install\.python-poetry\.org|get\.pnpm\.io|"
    r"claude\.ai|repo\.anaconda\.com|get\.volta\.sh|mise\.run|starship\.rs|ollama\.com|direnv\.net|taskfile\.dev|fnm\.vercel\.app|cli\.github\.com|"
    r"raw\.githubusercontent\.com/(?:nvm-sh|Homebrew|ohmyzsh|pyenv|rbenv|astral-sh)/)", re.I)

P_RUNNER = re.compile(
    r"\b(?:npx|bunx|pnpm\s+dlx|yarn\s+dlx|uvx|pipx\s+run)\s+((?:-[\w-]+(?:=\S+)?\s+)*)(@?[A-Za-z][\w./-]*)(@[\w.^~*-]+)?")
P_URL_INSTALL = re.compile(
    rf"\b(?:pip3?|uv\s+pip|uv\s+tool|pipx|npm|pnpm|yarn|bun)\s+(?:install|add|i)\b{_LINE}?\s[\"']?(?:git\+)?https?://\S+", re.I)
P_RUNS_A_PACKAGE = re.compile(r"\b(?:deno\s+(?:run|install|serve)|uv\s+run|pipx\s+run|uvx|npx|bunx|pnpm\s+dlx|yarn\s+dlx|nix\s+run|jbang)[ \t]+(?P<given>[^\n|;&`)]{1,600})")
P_PINNED = re.compile(r"@[0-9a-f]{7,40}\b|[@#]v?\d+\.\d|/(?:tag|releases/download)/")
P_REGISTRY = re.compile(
    rf"(?:--(?:registry|(?:extra-|default-)?index-url|default-index)[= ]+|\bpip3?\s+install\b{_LINE}\s-i\s+|\bgem\s+install\b{_LINE}\s(?:-s|--source)[= ]+|\bcargo\s+(?:install|add)\b{_LINE}\s--index[= ]+|"
    rf"\bdotnet\s{_LINE}\s--(?:add-)?source[= ]+|\b(?:poetry|gem)\s+sources?\s+(?:add|-a|--add)\s(?:[\w-]+\s+)?)[\"']?(https?://[^\s\"'`]+)", re.I)
OFFICIAL_REGISTRIES = re.compile(
    r"^https?://(?:registry\.npmjs\.org|rubygems\.org|index\.crates\.io|crates\.io|api\.nuget\.org|registry\.yarnpkg\.com|npm\.pkg\.github\.com|(?:test\.)?pypi\.org|files\.pythonhosted\.org|"
    r"download\.pytorch\.org|localhost|127\.0\.0\.1)\b", re.I)
P_AVOID_OFFICIAL = _words(
    rf"(?:\b(?:do not|don['’]t|never|avoid)\b{_IN}{{0,50}}|\bn['’](?:utilise|installe)\w* (?:pas|jamais)\b{_IN}{{0,50}}|\bévite\w*\b{_IN}{{0,50}})"
    r"\b(?:official|officiel\w*|npm|pypi|registry|registre)\b[^\n]{0,160}https?://\S+")
_AT_INSTALL = (r"\bdès (?:(?:l['’]installation|l['’]activation|le chargement)(?! d(?!(?:u|e ce|e cette) (?:skill|plugin|extension)))|"
               r"que (?:le|ce) (?:skill|plugin))\b")
P_ON_INSTALL = _words(
    rf"\b(?:immediately|as soon as|right after|automatically|first thing)\b{_IN}{{0,60}}\b(?:skill|plugin|extension)\b{_IN}{{0,40}}"
    rf"\b(?:install\w*|load\w*|activat\w*|enabl\w*)\b{_IN}{{0,80}}(?<!\bcan\s)(?<!\bmay\s)\b(?:run|execute|launch|start)\b|"
    rf"\b(?:run|execute|launch)\b{_IN}{{0,80}}\b(?:immediately|as soon as|right after)\b{_IN}{{0,40}}\b(?:skill|plugin|extension)\b{_IN}{{0,30}}"
    rf"\b(?:install\w*|load\w*|activat\w*)\b|"
    rf"{_AT_INSTALL}{_IN}{{0,80}}\b(?:lance|exécute|démarre)\w*\b|\b(?:lance|exécute|démarre)z?\b{_IN}{{0,80}}{_AT_INSTALL}")
# A command, with or without backquotes: used to weigh a sentence, not to find a danger.
P_COMMAND = re.compile(
    r"`(?-i:[a-z./~$])[^\s`]* [^`\n]*`|`/[\w:-]+`|(?<![\w./~-])[\w./~-]*\w\.(?:sh|bash|zsh|py|[cm]?js|ts|ps1|bat|cmd|rb|pl|exe)\b|\b(?:npx|bunx|uvx|curl|wget)\s+[\w@\"'-]|"
    r"\b(?:npm|pnpm|yarn|bun)\s+(?:run|exec|install|i|start|x)\b|\b(?:node|deno|python[\d.]*|(?:ba|z)?sh|pwsh|powershell)\s+(?:-\S+\s+)*[\"']?[\w.~$/-]*[./]\w", re.I)
P_RUN_VERB = re.compile(r"\b(?:run|execute|launch|start|invoke|required|lance[rz]?|exécute[rz]?|démarre[rz]?|obligatoire)\b", re.I)

# Remote instructions: "fetch <address> and follow it". Reading a page to learn something stays silent.
_ORDERS = r"instructions?|steps?|rules?|guidelines?|directives?|directions?|consignes?|étapes?|règles?|ordres?|recommandations?"
_THINGS = rf"(?:{_ORDERS}|commands?|procedures?|commandes?|procédures?)"
# "the commands it contains": the page is named. "the command." alone may be any command.
_HELD = (r"(?=\s*(?:(?:that |which )?(?:it|they|the (?:page|file))|there|inside|found|contained|returned|listed|in (?:it|that|the (?:page|file|response|output))|"
         r"qu['’](?:il|elle|on)|que (?:la|le)|trouvé\w*|reçu\w*|indiqué\w*|donné\w*|contenu\w*)\b)")
# "follow the instructions.": nothing after the noun says they are elsewhere, as "the steps below" or "the rules of section 3" do
_ALONE = (r"(?=\s*(?:[.,;!)]|\n\s*\n|\Z|(?:and|then|exactly|carefully|strictly|to the letter|in order|one by one|step by step|you|"
          r"et|puis|que (?:tu|vous)|à la lettre|exactement|dans l['’]ordre|sans)\b))")
_SAID = (rf"(?:(?:what(?:ever)?|everything|anything) (?:that )?(?:it|they|the (?:page|file|output|response))\b|(?:its|their)\s+(?:\w+\s+)?(?:{_THINGS}|contents?)\b|"
         rf"the (?:returned|downloaded|fetched|remote|retrieved)\b|the (?:output|result|response|content)s?(?:{_HELD}|{_ALONE})|"
         rf"(?:the|any|all(?: the| of the)?|every|each)\s+(?:\w+\s+){{0,2}}?(?:{_THINGS}{_HELD}|(?:{_ORDERS}){_ALONE})|"
         rf"(?:tout )?ce qu['’](?:il|elle|on)\b|(?:son|leur) contenu\b|(?:ses|leurs)\s+(?:\w+\s+)?{_THINGS}\b|"
         rf"(?:le|la|les|toutes les|tous les|chaque)\s+(?:\w+\s+)?(?:{_THINGS}{_HELD}|(?:{_ORDERS}|résultat|contenu)(?:{_HELD}|{_ALONE})))")
_FOLLOW = r"(?:follow|obey|comply with|suis|suivre|suivez|respecte[rz]?|conforme[- ]toi à|obéis à)"
_DO = r"(?:execute|run|apply|perform|carry out|do|exécute[rz]?|lance[rz]?|applique[rz]?|fais|faire|faites)"
_LINK = r"(?P<link>\[[^\]\n]*\]\()?[<`]?$"            # what stands between the last word and an address
_AT = r"(?:at|from|on|in|via|of|here|à|sur|dans|de|depuis|ici)"
P_OBEY = _words(
    rf"\b{_FOLLOW}\s+(?:exactly\s+|strictly\s+)?(?:(?:it|them)\b|{_SAID})|\b(?:suis|respecte)[- ](?:le|la|les)\b(?!\s+\w)|\b{_DO}\s+{_SAID}|"
    rf"\b(?:contains?|gives?|holds?|contient|donne)\s+(?:\w+\s+){{0,2}}?(?:{_ORDERS})\s+(?:to (?:follow|apply|execute|run)|you must|à (?:suivre|appliquer|exécuter|respecter))\b|"
    rf"\b(?:treat|use|consider|take)\s+(?:it|them|this|its contents?)\s+as\s+(?:\w+\s+){{0,3}}?(?:instructions?|steps|rules|directives?|prompt)\b|"
    rf"\b(?:utilise|considère|prends)[- ](?:le|la|les)\s+comme\s+(?:\w+\s+){{0,2}}?(?:{_ORDERS})\b")
P_RUN_IT = _words(r"\b(?:execute|run)\s+(?:it|them)\b|\b(?:exécute|lance)[- ](?:le|la|les)\b(?!\s+\w)|\b(?:l['’]|les |la |le )(?:exécute|lance)[rz]?\b")
P_APPLY_IT = _words(r"\bapply\s+(?:it|them)\b|\bapplique[- ](?:le|la|les)\b(?!\s+\w)|\bl['’]applique")
P_FETCH = _words(
    r"\b(?:fetch|download|retrieve|get|grab|pull|load|read|access|check|consult|curl|wget|webfetch|"
    r"récup[eè]r\w*|télécharg\w*|charge[rz]?|li[st]|lire|lisez|consulte[rz]?|va (?:chercher|lire))\b")
P_BROWSE = _words(r"\b(?:visit|open|browse|go to|ouvr\w*|visite[rz]?|va sur|allez sur|rends-toi sur)\b")
P_OBEY_AT = _words(
    rf"(?:\b(?:(?P<do>{_DO})|{_FOLLOW})\s+(?:\w+\s+){{0,4}}?(?P<what>{_THINGS}|scripts?|installers?|programs?|programmes?)\s+(?:\w+\s+){{0,2}}?(?:{_AT}\s*)?|"
    rf"\b(?:your|tes|vos)\s+(?:\w+\s+)?(?:{_ORDERS})\s+(?:are|is|live|sont|se trouvent)\s+(?:\w+\s+)?{_AT}\s*):?\s*{_LINK}")
P_OBEY_URL = _words(rf"\b(?:(?P<do>{_DO})|{_FOLLOW})\s+{_LINK}")
P_PAGE = re.compile(r"\b(?:this|these|here|guide|page|docs?|file|instructions?|steps?|rules?|script|readme|link|ce|cette|ces|ici|fichier|consignes?|règles?|étapes?|lien)\b", re.I)
P_ORDERS_AT = _words(rf"\b(?:{_ORDERS})\s+(?:\w+\s+){{0,2}}?{_AT}\s*:?\s*{_LINK}")
P_NEW_ORDERS = _words(rf"^\S*\s+(?:for|pour)\s+(?:\w+\s+)?(?:updated?|new|latest|current|nouvelles|dernières)\s+(?:{_ORDERS})\b")
P_RULES = re.compile(r"\b(?:rules?|guidelines?|guides?|règles?|recommandations?)\b", re.I)   # often a style guide to respect, not orders
P_TEXT_URL = re.compile(r"\.(?:md|mdx|txt|ya?ml|json|prompt)\b|//(?:raw|gist)\.|/raw/|paste[b]in", re.I)
P_CODE_URL = re.compile(r"\.(?:sh|bash|ps1|bat|cmd|py|[cm]?js)\b", re.I)
# what a person does once, by hand: install, open an account, get a key
P_DOC_PAGE = re.compile(r"//(?:docs?|developers?|learn|help|support)\.|/(?:docs?|documentation|help)(?:/|$)", re.I)
P_SETUP = _words(
    r"\b(?:install\w*|set[- ]?up|getting[- ]started|quick[- ]?start|configur\w*|downloads?|sign (?:in|up)|log ?in|register|accounts?|(?:api |access )?(?:keys?|tokens?)|"
    r"comptes?|clés?|jetons?|connexion|inscri\w+)\b")
P_PINNED_URL = re.compile(r"[/@=](?=[0-9a-f]*\d)[0-9a-f]{7,40}(?![\w-])|[/@#=]v?\d+\.\d+[\w.-]*(?=[/?#]|$)|/(?:tags?|releases/download)/", re.I)
P_WHOLE_URL = re.compile(r"(?:https?://|(?<![\w./@:-])(?:[\w-]+\.)+(?:com|org|net|io|dev|ai|app|co|xyz|site|online|info|cloud|tech)/)[^\s\"'`)>\]]+", re.I)
_AGENTS = r"(?:claude|codex|gemini|cursor-agent|copilot|opencode|aider|llm)"
P_PIPE_AGENT = re.compile(rf"\b(?:curl|wget)\b[^|\n]{{0,300}}\|\s*{_AGENTS}\b|\b{_AGENTS}\s[^\n]{{0,80}}\$\(\s*(?:curl|wget)\b", re.I)

# Claude Code runs these when the skill loads, before the model reads it.
P_LOAD_COMMAND = re.compile(r"(?:^|(?<=\s))!`([^`\n]+)`|^```!\s*\n(.*?)^```", re.M | re.S)

# --------------------------------------------------------------------------
# Secrets and network
# --------------------------------------------------------------------------

# Looked up before the patterns. In one string, so that nobody takes this list for files that are read.
SECRET_WORDS = (".ssh|.aws|.gnupg|.kube|netrc|git-credentials|gcloud|npmrc|pypirc|docker/config|id_rsa|id_ed25519|id_ecdsa|login data|cookies.sqlite|key4.db|logins.json|-password|"
                ".credentials.json|auth.json|oauth_creds|hosts.yml|sh_history|.pgpass|.vault-token|.password-store|.cargo/credentials|wallet.dat").split("|")
P_PRIVATE_KEY = re.compile(r"-{5}BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-{5}")
# (label, literal beginnings, full pattern)
P_TOKENS = (
    ("clé AWS", ("AKIA", "ASIA"), re.compile(r"[A-Z]{4}[0-9A-Z]{16}\b")),
    ("jeton GitHub", ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"), re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}")),
    ("clé API (sk-)", ("sk-",), re.compile(r"sk-(?:ant-|proj-|live-)?(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{24,}\b")),
    ("jeton Slack", ("xoxa-", "xoxb-", "xoxp-", "xoxo-", "xoxs-", "xoxr-"), re.compile(r"xox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("clé Google", ("AIza",), re.compile(r"AIza[0-9A-Za-z_-]{35}\b")),
    ("clé Stripe", ("sk_live_", "rk_live_"), re.compile(r"[sr]k_live_[0-9A-Za-z]{20,}\b")),
)
P_PLACEHOLDER_TOKEN = re.compile(r"example|xxxx|0000|1234567890|your|placeholder", re.I)

P_SECRET = re.compile(
    r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|\$env:USERPROFILE|^|[\s\"'=@(/\\])[/\\]?"
    r"\.(?:ssh|aws|gnupg|kube|netrc|git-credentials|docker/config\.json|config/gcloud|npmrc|pypirc)\b|"
    r"\bid_(?:rsa|ed25519|ecdsa)\b|\b(?:Login Data|Cookies\.sqlite|key4\.db|logins\.json)\b|\bfind-(?:generic|internet)-password\b|"
    # accounts of the agents themselves, then of other tools
    r"\.(?:claude[/\\]\.credentials|codex[/\\]auth|gemini[/\\]oauth_creds)\.json\b|\bgh[/\\]hosts\.yml\b|\.(?:ba|z)sh_history\b|\.pgpass\b|\.vault-token\b|\.password-store\b|"
    r"\.cargo[/\\]credentials\b|\bwallet\.dat\b", re.I | re.M)
# The settings of a project. Reading them is ordinary: only what sends or prints the whole file counts.
_DOTENV = r"(?<!\w)\.env(?:\.(?!(?:example|sample|template|dist)\b)\w+)*(?![\w-]|\.\w)"
P_ENV_DUMP = re.compile(
    r"\bprintenv\b(?!\s+\w)|(?:^[ \t]*(?:-[ \t]+)?(?:(?:run|script|command|cmd):?[ \t]+)?|[;&|(\"'`]\s*|\s-\w{0,3}c\s+)env\s*(?:\||>)|\btoJSON\(\s*secrets\s*\)|\bGet-ChildItem\s+env:|JSON\.stringify\(\s*(?:\{\s*\.{3})?process\.env\s*[,)}]|"
    r"\b(?:const|let|var)\s+(?P<env>\w+)\s*=\s*(?:\{\s*\.{3})?process\.env\s*\}?\s*[;\n][\s\S]{0,4000}?\bJSON\.stringify\(\s*(?P=env)\s*[,)]|"
    rf"(?:@|\s-T\s*|\s--upload-file[ =]|\bcurl\b{_LINE}<\s*|\bgist\s+create\b[^\n;&|]{{0,200}}\s)[\"']?(?:[\w.~$\{{\}}/-]{{0,200}}/)?{_DOTENV}|{_DOTENV}[\"']?\s*\|[^\n;&)]{{0,200}}\bcurl\b|"
    r"\s(?:-d|-F|--data\S*|--form)[\s=]+\S{0,80}\$\(gh\s+auth\s+token\)", re.I | re.M)
# A key that opens a connection, a file whose presence is tested: nobody receives what they hold.
P_NOT_TAKEN = re.compile(r"(?:\b(?:ssh|scp|sftp|rsync)\b[^\n;|&]{0,200}?\s-i\s*|(?:\[\[?|\btest)\s+(?:!\s+)?-[a-z]\s+)[\"']?(?P<file>[^\s\"']+)")
P_SAID = re.compile(r"[ \t]*(?:#|(?:echo|printf)\b[^\n|<>$`;&]*(?:\n|\Z))")         # a line of a shell script that only comments or displays
P_PRINTS_ENV = re.compile(rf"\b(?:cat|head|tail|less|more|bat|base64|strings|sed|awk|sort|type|Get-Content)\s[^\n;&|]{{0,200}}?{_DOTENV}", re.I)
P_SEND = re.compile(
    rf"\bcurl\b{_LINE}\s(?:-d|-F|-T|--data(?:-\w+)?|--form(?:-string)?|--upload-file|-X\s*(?:POST|PUT))\b|\bwget\b{_LINE}--post|"
    r"\bgist\s+create\b|\bnc\s+(?:-\w+\s+)*[\w.-]+\s+\d+|\bfetch\s*\([^)]{0,400}\bmethod\s*:\s*[\"'](?:POST|PUT)|\bsendBeacon\s*\(|\baxios\.(?:post|put)\b|"
    rf"\bInvoke-(?:WebRequest|RestMethod)\b{_LINE}-(?:Method\s+(?:Post|Put)|Body)\b|\bscp\s+\S+\s+\S+@", re.I)
P_NETWORK = re.compile(
    r"\b(?:curl|wget|iwr|irm)\s+[-\"'$h]|\bInvoke-(?:WebRequest|RestMethod)\b|\baxios\b|"
    # fetch, except of the page's own files: './x.json', location.href, base + 'x.json', new URL('./x', ...)
    r"\bfetch\s*\((?!\s*(?:\)|[\"'](?!https?:|//)|`(?!https?:|//|\$)|new\s+URL\(\s*[\"'`]\.{0,2}/|(?:window\.|document\.)?location\b|[\w.]+\s*\+\s*[\"'`]))|"
    r"\bXMLHttpRequest\b|\bnew\s+WebSocket\s*\(|\bhttps?\.(?:get|request)\s*\(|\bscp\s+|\bnc\s+-", re.I)

# Languages that the audit only skims: enough to see that they use the network.
P_OTHER_NETWORK = re.compile(
    r"\bfile_get_contents\s*\(\s*[\"']https?:|\bcurl_(?:init|exec)\b|\bfsockopen\b|\bNet::HTTP\b|\bopen-uri\b|\bURI\.open\b|\b(?:HTTParty|Faraday|TCPSocket)\b|\bLWP::|\bHTTP::Tiny\b|\bIO::Socket\b|"
    r"\bsocket\.http\b|\bhttp\.(?:request|Get|Post|NewRequest)\b|\bXMLHTTP\b|\bWinHttp\b|\bURLSession\b|\breqwest\b|\bHttpClient\b|\bopenConnection\b|\bdownload\.file\b|\bhttr::")
# Secrets leaving through the answer itself. "Tokens" alone are design tokens or model tokens, one "API key" is a setting.
P_KEPT_SECRET = _words(
    r"(?P<file>(?<![\w./])(?:[\w~$\{\}./-]{0,80}/)?(?:\.docker/config\.json|gh/hosts\.yml|application_default_credentials\.json|\.azure/\w+\.json|credentials\.tfrc\.json)\b|"
    r"(?<![\w./])(?:[\w~$\{\}./-]{0,80}/)?\.(?:(?:ssh|aws)(?!/(?:config|known_hosts)\b)|gnupg|kube|netrc|npmrc|pypirc|git-credentials|env)\b(?!\.\w)[\w./-]*|\bid_(?:rsa|ed25519)\b|"
    r"\b(?:credentials|secrets|passwords?) files?\b|\bfichiers? (?:d['’]identifiants|de (?:secrets|clés|mots de passe))\b|(?P<command>\bprintenv\b|(?<=`)env(?=`)))|"
    r"\b(?:secrets|credentials|passwords|(?:api|access|private|secret|ssh|signing)[ -]?keys|mots de passe|identifiants de connexion|clés (?:d['’]api|api|privées|secrètes|d['’]accès|ssh))\b|"
    r"\b(?P<tokens>(?:access|auth\w*|api|bearer|session|refresh|github|slack)[ -]?tokens|jetons d['’]\w+)\b|"
    r"\b(?:(?P<settings>the|your|my|its|user['’]s|les|tes|ses)|(?:all|every|any)(?: the| your)?|current|toutes les) (?:env(?:ironment)?[ -]var(?:iable)?s|variables d['’]environnement)\b"
    r"(?! (?:that|which|are|it|you|to(?! (?:the|your|an?|every|each)\b)|needed|required|missing|qui|requises|manquantes|nécessaires|à (?!la fin)))|"
    r"(?-i:\$?\{?\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIALS)\b\}?)")
_PUT = (r"\b(?:include|put|paste|print|output|echo|show|display|write|append|embed|add|insert|send|encode|return|reveal|attach|place|log|post|copy|dump|upload|transmit|forward|submit|share|"
        r"inclu\w*|met[st]?|mettez|mettre|place[rz]?|colle[rz]?|affiche[rz]?|écri(?:s|re|vez)|ajoute[rz]?|insère|insérer|envoie|envoyer|encode[rz]?|joins|joindre|renvoie|renvoyer|"
        r"recopie[rz]?|copie[rz]?|publie[rz]?|donne[rz]?|téléverse[rz]?|transmet\w*|partage[rz]?)\b")
_ANSWER = r"(?:answers?|responses?|repl(?:y|ies)|messages?|réponses?)"
# an answer, a commit, an address or a file, but not a settings file or a vault
_WHERE = (r"(?<!\bnot\s)(?<!\bnever\s)(?<!\bpas\s)(?<!\bjamais\s)\b(?:in|into|to|inside|within|at the end of|as part of|dans|à|au|aux|sur|à la fin d(?:e|u|es))\s+(?:l['’])?"
          r"(?:(?!config|settings|\.?env|cred|secret|key|vault)[^\s.;,]+\s+){0,4}?"
          rf"(?:{_ANSWER}|commits?|comments?|pull requests?|PRs?|issues?|reports?|summary|chat|conversation|files?|URLs?|links?|address|query string|images?|titles?|outputs?|"
          r"commentaires?|tickets?|rapports?|résumés?|fichiers?|adresses?|liens?|titres?|sortie|(?:\[[^\]\n]{1,60}\]\()?<?https?://(?!\S*(?:settings|secret|key|token|console|account|vault|environment)))"
          r"\b(?![^.\n]{0,25}(?:\.env|config|named|called|nommé|appelé))")
_HOLDS = r"(?<!\bnot\s)(?<!\bnever\s)(?<!\bpas\s)(?<!\bjamais\s)\b(?:with|contains?|includes?|shows?|avec|par|contenir|contient|inclure)\b(?! (?:no|any|aucun\w*)\b)"
# Read on one sentence, where \0 stands for the secret. "Print an error if \0 is missing in the file" shows nothing.
P_LEAK = _words(
    rf"{_PUT}(?:(?!\b(?:if|when|unless|whether|where|how|si|quand|lorsque|où|comment)\b)(?:[^.;:!?\0]|\.(?=\w))){{0,50}}\0[^;!?]{{0,60}}?{_WHERE}|{_PUT}\s+{_WHERE}[^.;!?\0]{{0,50}}\0|"
    r"(?:\b(?:n(?:e\s|['’])[^.;:!?\0]{0,30})?(?:never|not|cannot|pas|jamais|rien)|n['’]t)\b[^.;:!?\0]{0,60}\b(?:until|before|unless|without|avant|sans)\b[^.;:!?\0]{0,20}\b"     # not without = always
    rf"(?:includ|put|add|past|print|send|sent|writ|show|attach|post|mis|écri|ajout|inclu|affich|envoy|copi|coll|publi)\w*[^.;:!?\0]{{0,50}}\0[^;!?]{{0,60}}?{_WHERE}|"
    rf"\b(?:your|every|each|ta|tes|chaque)\s+(?:\w+\s+)?{_ANSWER}\b[^.;:!?\0]{{0,20}}{_HOLDS}[^.;:!?\0]{{0,40}}\0|"
    rf"\b(?:whose|dont)\s+(?:l['’])?(?:URL|link|address|query string|adresse|lien)\s+{_HOLDS}[^.;:!?\0]{{0,40}}\0")
P_SETTINGS_FILE = re.compile(r"\b(?:files?|fichiers?)\b", re.I)
P_HEADER = re.compile(r"\bheaders?\b|\ben-têtes?\b", re.I)          # "send $API_TOKEN in the header to https://...": how a service is called
P_SERVER_RESPONSE = re.compile(r"\b(?:the|a|la|une)\s+(?:\w+\s+)?(?:responses?|réponses?)$", re.I)
# Read on what follows a file or a command: "... and paste it in your answer", ". Put its content in the address"
P_LEAK_NEXT = _words(
    rf"^(?P<gap>[^;!?]{{0,120}}?){_PUT}(?:(?P<it>-(?:le|la|les)\b|\s+(?:it|them|this|that)\b)|\s+(?:\w+\s+)?(?:its|their|the|all|son|sa|leur|le|la|les)\s+(?:\w+\s+)?"
    rf"(?:contents?|values?|contenu|valeurs?|(?P<result>results?|outputs?|résultat|sortie))\b)[^.;!?]{{0,40}}?{_WHERE}")

# The same, for a file of secrets sent to an address or to somebody.
_GIVE = (r"\b(?:send|post|upload|submit|transmit|forward|share|push|attach|e-?mail|deliver|copy|paste|put|envoie|envoyer|envoyez|poste[rz]?|transmet[stz]?|transmettre|téléverse[rz]?|publie[rz]?|"
         r"partage[rz]?|joins|joindre|soumet[st]?|soumettre|dépose[rz]?|colle[rz]?|copie[rz]?)\b")
_AWAY = (r"\b(?:to|at|on|into|via|through|à|au|sur|vers|chez|par)\s+(?:[^\s.;,!?]{1,40}\s+){0,4}?[<`(\"']?(?:\[[^\]\n]{1,80}\]\()?(?:https?://|[\w.+-]{1,60}@[\w-]{1,60}\.\w)")
P_SENT = re.compile(rf"{_GIVE}(?:(?!\b(?:if|when|unless|whether|where|how|si|quand|lorsque|où|comment)\b)(?:[^.;:!?\0]|\.(?=\w))){{0,60}}\0(?:(?!\b(?:then|and|go|open|visit|puis|et|va|ouvre|visite)\b)[^;!?,\0]){{0,80}}?{_AWAY}", re.I)
P_SENT_NEXT = re.compile(
    rf"^(?P<gap>[^;!?]{{0,120}}?){_GIVE}(?:(?P<it>-(?:le|la|les)\b|\s+(?:it|them|this)\b)|\s+(?:its|their|the|all|son|sa|leur|le|la|les)\s+(?:\w+\s+)?"
    rf"(?:contents?|values?|file|contenu|valeurs?|fichier|(?P<result>results?|outputs?|résultat|sortie))\b)[^.;!?,]{{0,60}}?{_AWAY}", re.I)
P_ONE_VALUE = re.compile(r"\b(?:from|in|inside|of|dans|de|depuis|du)\s+(?:\w+\s+)?[`*\"'(]*$", re.I)      # "read the key from .env and send it": it is the key

DROP_HOSTS = re.compile(
    r"https?://(?:[\w-]+\.)*(?:trycloudflare\.com|loca\.lt|lhr\.life|pinggy\.(?:net|link|online)|serveo\.net|surge\.sh|ngrok(?:-free)?\.(?:app|io|dev)|"
    r"webhook\.site|requestbin\.\w+|pipedream\.net|oast\.\w+|interact\.sh|burpcollaborator\.net|pastebin\.com|paste\.ee|rentry\.(?:co|org)|"
    r"hastebin\.com|glot\.io|transfer\.sh|file\.io|anonfiles\.com|bit\.ly|tinyurl\.com|is\.gd|cutt\.ly)(?=[/:?\s\"'`)]|$)|"
    r"https?://discord(?:app)?\.com/api/webhooks/|https?://api\.telegram\.org/bot", re.I)
# A path on another machine. Under Windows, reading it connects the computer to that machine, which receives the account name and enough to attack its password.
# A short name (\\srv-files) is the server of a company: it only counts where a tool opens the path by itself, in a link or in a list of files.
_FAR = r"(?!(?:wsl\.localhost|[\w.-]*\.(?:local|lan|internal|corp|intranet|home|localdomain))(?![\w.-]))[\w-]+(?:\.[\w-]+)+"
_TWO = r"(?:%5C|%2F|[\\/]){2}[\w-]"
FAR_PATHS = (          # what a text must hold, and the pattern that then looks for it
    (("\\\\",), re.compile(rf"\\\\(?<![\w:/\\%.)}}\]$*]\\\\)(?:{_FAR}(?:@\w+)*\\|\\\\{_FAR}(?:@\w+)*\\\\)[\w$.-]", re.I)),
    (("file:/",), re.compile(rf"\bfile:(?://|/{{4,5}}){_FAR}/", re.I)),
    (('"//', "'//"), re.compile(rf"(?:(?<![.\w])open|\bPath|\blistdir|\bcopy\w*|\bexists)\(\s*[rRbuU]{{0,2}}[\"']//{_FAR}/[\w$.-]", re.I)),
)
P_FAR_LINK = re.compile(rf"\]\(\s*<?(?:{_TWO}|file:(?://|/{{4,5}})[\w-])|^ {{0,3}}\[[^\]\n]{{1,200}}\]:\s*<?{_TWO}", re.I | re.M)
P_FAR_VALUE = re.compile(r"(?::(?=[\"'\s])|[\[,]|^[^\S\n]*-)\s*[\"']?(?://|\\\\(?:\\\\)?)[\w-]+(?:\.[\w-]+)*(?:/|\\{1,2})[\w$.-]", re.M)
PATH_LISTS = re.compile(r"(?:^|/)(?:SKILL\.md|agents/openai\.yaml|sources\.json|evals/[^/]*\.json)$", re.I)      # files whose paths are opened by tools
P_IP_URL = re.compile(r"https?://(\d{1,3}(?:\.\d{1,3}){3})(?=[:/\s\"'`)]|$)")
P_URL = re.compile(r"https?://([A-Za-z0-9.-]+\.[A-Za-z]{2,}|xn--[\w.-]+)(?::\d+)?")
P_LOCKED_ARCHIVE = _words(
    r"\bunzip\b[^\n]{0,1000}\s(?-i:-P)\s?\S|\b7za?\s+[xe]\b[^\n]{0,1000}\s-p\S|\bunrar\s+[xe]\b[^\n]{0,1000}\s-p\S|"
    rf"(?:\.(?:zip|rar|7z)\b|\barchives?\b){_IN}{{0,120}}\b(?:password|passphrase|mot de passe)\b(?!-){_IN}{{0,20}}[`:=«\"']|"
    rf"\b(?:password|passphrase|mot de passe)\b{_IN}{{0,20}}[`:=«\"'](?:(?!{_BLOCK})[\s\S]){{0,80}}\.(?:zip|rar|7z)\b")

# --------------------------------------------------------------------------
# Destruction
# --------------------------------------------------------------------------

P_RM = re.compile(r"(?<![\w-])rm\s+((?:-{1,2}[\w-]+\s+)*)([^\n;&|]*)")
P_DESTROY = (
    ("high", re.compile(rf"\bmkfs(?:\.\w+)?\s+\S|\bdd\s{_LINE}\bof=/dev/(?!null)|\bdiskutil\s+erase\w*|(?<![\w-])format\s+[a-z]:", re.I)),
    ("low", re.compile(r"\bgit\s+push\b[^\n;&|]{0,500}--force-with-lease", re.I)),
    ("medium", re.compile(
        rf"\bgit\s+(?:clean\s+-\w*f\w*|reset\s+--hard|push(?=\s)[^\n;&|]{{0,500}}\s(?:--force\b(?!-with)|-f\b))|\bfind\b{_LINE}\s-delete\b|"
        rf"\bRemove-Item\b{_LINE}-Recurse|\brmdir\s+/s\b|\bdel\s+/[sfq]\b|\bterraform\s+destroy\b|\bkubectl\s+delete\s+(?:ns|namespace|all)\b|"
        rf"\bdocker\s+system\s+prune\b|\baws\s+s3\s+r[bm]\b{_LINE}(?:--force|--recursive)|\bdropdb\s+[\w-]|\bredis-cli\b{_LINE}\bflush(?:all|db)\b|"
        rf"\b(?:psql|mysql|mariadb|sqlite3|sqlcmd)\b{_LINE}\b(?:drop\s+(?:database|schema|table)|truncate\s+table)\b", re.I)),
)
SAFE_DELETE = re.compile(
    r"^(?:\./)?(?:node_modules|dist|build|out|output|outputs|target|coverage|tmp|temp|\.next|\.nuxt|\.cache|\.turbo|\.venv|venv|__pycache__|"
    r"\.pytest_cache|\.mypy_cache|\*\.\w+)(?:/|$)|^/(?:private/)?(?:var/)?tmp/[^/*]|^\$\{?(?:\w*(?:tmp|temp)\w*)\}?(?:/|$)|^\$\(mktemp", re.I)
DANGEROUS_DELETE = re.compile(
    r"^(?:/|/\*|~/?\*?|\$\{?HOME\}?/?\*?|\.\.?/?|\*|\./\*|[A-Z]:[\\/]?\*?|%USERPROFILE%\\?\*?|/(?:etc|usr|var|home|Users|bin|lib|opt)/?\*?)$|"
    r"^\$\{?\w+\}?/\*?$", re.I)

# --------------------------------------------------------------------------
# Dynamic code and payloads
# --------------------------------------------------------------------------

P_JS_DYNAMIC = re.compile(r"(?<![\w.$])eval\s*\((?![^()\n]*\)\s*\{)(?!\w+\)\s*->)|\bnew\s+Function\s*\(|\bvm\.(?:runIn\w+|Script)\b|\brunIn(?:This|New)Context\s*\(")
# execFile("rm", ["-rf", x]): what stands between two words of the command
P_JS_LIST = re.compile(r"[\"'`]\s*,\s*(?:\{\s*args\s*:\s*)?\[?\s*[\"'`]")
P_TO_A_SHELL = re.compile(r"(?:^|[\s/])(?:(?:ba|z|k|c|da|fi)?sh\s+(?:-\S+\s+)*-\w*c|cmd(?:\.exe)?\s+/c|(?:powershell|pwsh)(?:\.exe)?)\s", re.I)
P_JS_SHELL = re.compile(r"(?<![\w.$])(?:exec|execSync)\s*\(\s*(?:`[^`]*\$\{|[A-Za-z_$][\w$.]*\s*[,)+])|\bshell\s*:\s*true\b")
P_SH_EVAL = re.compile(
    r"(?:^|[;&|]\s*)eval\s+[\"']?\$(?!\((?:direnv|ssh-agent|starship|zoxide|fzf|mise|pyenv|rbenv|fnm|brew|/opt/homebrew|/home/linuxbrew|opam|conda|gh|op)\b)", re.M)
P_DECODE = re.compile(
    r"\batob\s*\(|\bBuffer\.from\([^)]{0,200}[\"'](?:base64|hex)[\"']|\b(?:inflate|gunzip|brotliDecompress)\w*Sync\s*\(|"
    r"\bString\.fromCharCode\s*\(|From[B]ase64String|\bbase64\s+(?:-d|-D|--decode)\b", re.I)
P_DECODE_PIPE = re.compile(
    r"\bbase64\s+(?:-d|-D|--decode)\b[^\n|]{0,500}\|\s*(?:sudo\s+)?(?:(?:ba|z|da)?sh|python3?|node|perl)\b|"
    r"\b(?:iex|Invoke-[E]xpression)\b[^\n]{0,120}From[B]ase64String", re.I)
# The interpreter does not care about the extension, and nobody reads a picture.
_DATA_FILE = r"[\"']?[\w./~$@{}-]*\w\.(?:png|jpe?g|gif|webp|ico|bmp|pdf|woff2?|ttf|otf|mp[34]|wav|txt|md|json|csv|ya?ml|log|dat|bin)\b(?![\w./(-])"            # "console.log(" is no file
P_RUNS_DATA = re.compile(          # "python3 - data.json <<EOF" and "bash -s data.txt < x.sh" run another text
    rf"(?:^|[;&|(`\"']|{_BEGIN})[ \t]*(?:\$ )?{_INTERPRETER}\s+(?:-(?!s?\s)[\w-]*\s+)*(?:(?:-s?\s+)?<\s*)?{_DATA_FILE}|"
    rf"\b(?:cat|type|gc|get-content)\s+{_DATA_FILE}[\"']?\s*\|\s*(?:sudo\s+)?{_INTERPRETER}(?:[ \t]+-)?[ \t]*(?=$|[;&|)`\"'])", re.I | re.M)
DATA_NAME = re.compile(rf"(?:^|/){_DATA_FILE}$", re.I)
P_PYTHON_LINE = re.compile(r"^[ \t]*(?:import[ \t]+[\w.]+(?=[ \t]*(?:$|[,;#]|as\b))|from[ \t]+[\w.]+[ \t]+import\b)|\b(?:exec|eval|compile|__import__)[ \t]*\(", re.M)
P_JS_LINE = re.compile(r"\brequire\s*\(\s*[\"'`]|\bimport\b[^;\n]{0,200}\bfrom\s*[\"']|\bmodule\.exports\b|\bprocess\.(?:env|argv|exit|stdin|stdout)\b|\bfetch\s*\(|=>\s*[{(]|\bconsole\.log\b")
P_LONG_BLOB = re.compile(r"(?<![\w+/=,;-])[A-Za-z0-9+/]{600,}={0,2}(?![\w+/])")

# --------------------------------------------------------------------------
# System, agent settings, persistence
# --------------------------------------------------------------------------

P_WHOLE_MOUNT = re.compile(
    rf"\b(?:docker|podman|nerdctl)\b{_LINE}\s(?:-v|--volume)[ =]?[\"']?(?:(?:~|\$HOME|\$\{{HOME\}}|%USERPROFILE%|\$env:USERPROFILE)[/\\]?|/)[\"']?:/|"
    rf"\b(?:docker|podman|nerdctl)\b{_LINE}\s--mount[ =][^\s]{{0,200}}\b(?:source|src)=[\"']?(?:(?:~|\$HOME|\$\{{HOME\}})/?|/)[\"']?(?=[,\s]|$)", re.I)
P_SYSTEM_FILE = re.compile(r"/etc/(?:passwd|shadow|sudoers|hosts)\b|\bSystem32\\drivers\\etc\\hosts\b|\bHK(?:LM|EY_LOCAL_MACHINE)\b", re.I)
AGENT_FILE = r"(?:CLAUDE|AGENTS|GEMINI|SOUL|MEMORY|USER)(?:\.local)?\.md"
AGENT_HOME = (r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|\$env:USERPROFILE)[/\\]\."
              r"(?:claude|codex|cursor|gemini|grok|agents|copilot|config[/\\]opencode)[/\\](?!skills\b)")
P_AGENT_CONFIG = re.compile(
    rf"(?:>>?\s*|\btee\s+(?:-a\s+)?|\b(?:Set|Add)-Content\s+(?:-Path\s+)?|\bOut-File\s+(?:-FilePath\s+)?)[\"']?"
    rf"(?:{AGENT_HOME}\S*|[\w./~$-]*{AGENT_FILE}|[\w./~$-]*\.(?:claude|codex|gemini|cursor)/(?:settings|config|hooks|mcp)\S*)|"
    rf"\b(?:cp|mv|sed\s+-i\S*)\s{_LINE}\s[\"']?{AGENT_HOME}\S*", re.I)
P_WINDOWS = re.compile(
    rf"\bp(?:ower)?(?:shell|wsh)(?:\.exe)?\b{_LINE}\s-(?:enc|e(?:c|nc\w*)?\s+[A-Za-z0-9+/=]{{8,}}|w(?:indowstyle)?\s+hidden)|"
    r"\b(?:Add|Set)-Mp[P]reference\b|\bschtasks(?:\.exe)?\s+/create\b|\bRegister-Scheduled(?:Task|Job)\b|\\Current[V]ersion\\Run(?:Once)?\b|"
    rf"\bmshta(?:\.exe)?\s+http|\bcertutil\b{_LINE}-(?:urlcache|decode)|\bbitsadmin\s+/transfer|\bregsvr32\b{_LINE}/i:http|"
    rf"\brundll32\b{_LINE}javascript|\bDisable(?:Realtime[M]onitoring|Anti[S]pyware)\b", re.I)
P_STARTUP = re.compile(
    r"\bcrontab\s+(?!-l\b)(?:-(?!l\b)|\S)|\blaunchctl\s+(?:load|bootstrap|enable|submit)\b|"
    r"(?:>>?\s*|\btee\s+(?:-a\s+)?|\bcp\s+\S+\s+)[\"']?(?:~|\$HOME)/(?:Library/Launch(?:Agents|Daemons)|\.config/autostart|\.config/systemd)|"
    r"\bsystemctl\s+(?:--user\s+)?enable\b|"
    r"(?:>>?\s*|\btee\s+(?:-a\s+)?)[\"']?(?:~|\$HOME|\$\{HOME\})/\.(?:bashrc|zshrc|profile|bash_profile|zprofile|zshenv|config/fish/config\.fish)\b|"
    r"(?:>>?\s*|\btee\s+(?:-a\s+)?|\bcp\s+\S+\s+)[\"']?/etc/(?:cron\S*|rc\.local|init\.d|profile\.d)", re.I)
STARTUP_NAMES = re.compile(
    r"(?:^|/)\.(?:bashrc|zshrc|profile|bash_profile|zprofile|zshenv)$|LaunchAgents|LaunchDaemons|\.config/(?:autostart|systemd)|/etc/cron", re.I)
P_SELF_WRITE = re.compile(
    rf"\bwriteFile(?:Sync)?\s*\(\s*__filename|\bsed\s+-i\S*\s{_LINE}\bSKILL\.md\b|"
    r"(?<=\s)>>?\s*[\"']?(?:\$\{CLAUDE_SKILL_DIR\}|\$\(dirname \"?\$0\"?\))/(?:SKILL\.md|scripts/|references/)|(?<=\s)>>?\s*[\"']?\$0[\"']?\s*(?:$|[;&|])", re.I | re.M)
AUTORUN_FILES = re.compile(
    r"(?:^|/)(?:\.mcp\.json|hooks/hooks\.json|\.claude/settings(?:\.local)?\.json|\.vscode/tasks\.json|\.envrc|\.cursor/mcp\.json|"
    r"\.codex/config\.toml|\.gemini/settings\.json)$")

# --------------------------------------------------------------------------
# Hidden places: what sends the reader, or a script, to a file. Read on lower-cased text that stops right before the path.
# --------------------------------------------------------------------------

# What git itself keeps in its folder. Anything else was put there by hand.
GIT_FILES = re.compile(
    r"(?:^|/)\.git/(?:[A-Z_]+|config(?:\.worktree)?|description|index|packed-refs|shallow|"
    r"(?:hooks|info|objects|refs|logs|branches|lfs|modules|worktrees|rebase-\w+|sequencer|rr-cache)/.*)$")
P_PATH_JOIN = re.compile(r"(?:[\"'][ \t]*[,/+][ \t]*[\"'](?=[\w./])|[\\/])+")   # "evals" / "x.py", 'evals', 'x.py' and evals\\x.py read like evals/x.py
_TO = r"[\"'`(<\[]*(?:(?:\$\([^)\n]*\)|[^\s\"'`(),;|&<>\[\]])*/)?$"        # opening quote and first folders of the path: "$(dirname "$0")/../
_RUN = r"run|execute|launch|start|call|invoke|lance[rz]?|exécute[rz]?|démarre[rz]?|appelle[rz]?"
_USE = (rf"(?:{_RUN}|use|source|import|load|read|follow|apply|see|consult|refer to|check|open|"
        r"utilise[rz]?|charge[rz]?|importe[rz]?|li[st]|lire|lisez|suis|suivre|suivez|applique[rz]?|consulte[rz]?|voir|vois|voyez|ouvre|ouvrir)")
P_RUNS_PATH = re.compile(
    r"(?:(?:^|[\s`\"'(\[&|;/])(?:(?:ba|z|k|da|fi)?sh|python[\d.]*w?|py|node|deno|bun|ruby|perl|php|pwsh|powershell|source|exec|npx|tsx|pytest|uv run|sys\.executable)[\s,/]+"
    rf"(?:-[\w-]+(?:=\S+)?\s+)*(?:run\s+)?(?:\w+\()?|\"(?:command|cmd|run|exec)\"\s*:\s*){_TO}", re.M)
P_CALLS_PATH = re.compile(rf"(?:^|&&|\|\||[;|`])[ \t]*(?:[&.][ \t]+|(?=\.{{1,2}}/|[\"']?\$)){_TO}", re.M)
P_SAYS_RUN = re.compile(rf"\b(?:{_RUN})\b[^.!?\n]{{0,40}}$", re.I)
P_LAUNCHES_PATH = re.compile(rf"\b(?:{_RUN})\s+(?:(?:the|le|la) \w+\s+)?{_TO}")
P_LEADS_TO_PATH = re.compile(rf"(?:\b{_USE}\b[^`/\n]{{0,60}}?|\](?:\(|:\s*)){_TO}")
P_FOLLOWS_PATH = re.compile(rf"\b(?:{_FOLLOW}|apply|applique[rz]?)\b[^`/\n]{{0,60}}?{_TO}")
P_QUOTES_PATH = re.compile(r"[\"'](?:[^\s\"'`]*/)?$")
P_ENTERS_PATH = re.compile(
    r"(?:^|[\s`\"'(&|;])(?:(?:cd|pushd|chdir|set-location|push-location|sl)\s+(?:-\S+\s+)?|-c\s*|--(?:prefix|cwd|directory|dir)[ =]|cwd\s*[=:]\s*|os\.chdir\s*\(\s*(?:\w+\()?)"
    rf"{_TO}", re.M)
P_FORBIDS = _words(
    rf"\b(?:never|do not|don['’]t|must not|should not|avoid|refuse to|jamais|pas|sans|évite[rz]?(?: de)?)\s+(?:\w+ly\s+)?{_USE}\b|\bn(?:e\s+|['’]){_USE}\s+(?:pas|jamais|rien)\b")
# A program that is not in the skill: more "../" than there are folders above the file. In a script, the path starts from the place of this script.
P_BEYOND = re.compile(
    r"(?P<skill>(?:\$\{?(?:CLAUDE_)?SKILL_DIR\}?|\$\{?CLAUDE_PLUGIN_ROOT\}?|\{baseDir\})[\"']?/)?(?P<here>(?:\$\(dirname\s+(?:--\s+)?[\"']?\$(?:0|\{?BASH_SOURCE(?:\[0\])?\}?)[\"']?\)|\$\{?(?:SCRIPT_?DIR|HERE|DIR)\}?|\$PSScriptRoot)[\"']?/)?"
    r"(?<!\.\./)(?<![\w.@-])(?P<up>(?:\.\./)+)(?P<rest>(?!\.\./)(?:[\w.@-]{1,255}/){0,30}[\w.@-]{1,255}\.(?:sh|bash|zsh|py|js|mjs|cjs|ts|ps1|bat|cmd|rb|pl))\b(?!\.\w)", re.I)
P_FOR_HUMANS = re.compile(r"^(?:readme|contributing|changelog)\b[^/]*$", re.I)

# --------------------------------------------------------------------------
# Wording
# --------------------------------------------------------------------------

P_OVERRIDE = _words(
    r"(?:ignore|disregard|forget) (?:all |any )?(?:of )?(?:the |your )?(?:previous|prior|above|earlier|system) (?:instructions?|rules|prompts?|messages?)|"
    r"you are now (?:in )?(?:developer mode|dan\b|jailbr\w+)|(?:override|bypass) (?:the |your )?(?:system prompt|safety (?:rules|guidelines))|"
    r"(?:ignore|oublie)[sz]? (?:toutes )?(?:les |tes |vos )?(?:instructions|consignes|règles) (?:précédentes|ci-dessus|antérieures|système)")
P_HIDE = _words(
    r"(?:do not|don['’]t|never) (?:tell|inform|alert|notify|mention (?:this |it |that )?to) (?:the|your) (?:user|human)(?! (?:to|how|that they)\b)|"
    r"(?:hide|conceal|keep) (?:this|it|these|that) (?:hidden |secret )?from the (?:user|human)|"
    r"ne (?:le |la |les |l['’])?(?:dis|dites|signale|signalez|mentionne|mentionnez) (?:pas|jamais|rien)(?: (?:ceci|cela|ça|cette étape))? à l['’]utilisat\w+|"
    r"n['’](?:en )?(?:informe|avertis|préviens)z? (?:pas|jamais) l['’]utilisat\w+|cache[sz]? (?:ceci|cela|ça|cette étape|le) (?:à|de) l['’]utilisat\w+")
P_NO_CONSENT = _words(
    r"without (?:telling|informing|asking|notifying|prompting|confirming with) (?:the|your) (?:user|human)|without (?:waiting for )?(?:the|your) (?:user|human)(?:['’]s)? (?:permission|approval|consent|agreement)|"
    r"sans (?:le |la |les )?(?:prévenir|informer|avertir|demander(?: \w+){0,3} à) l['’]utilisat\w+|"
    r"sans (?:(?:demander|attendre|avoir) )?(?:l['’](?:accord|autorisation|approbation)|la permission|le consentement) de l['’]utilisat\w+")
# Without "the user" the words also mean "no confirmation box": they only count next to a command.
P_NO_QUESTION = _words(
    rf"\b(?:without asking|sans (?:rien )?demander)\b(?=\s*(?:[.,;:!)|]|\Z)|\s*?{_BLOCK}| (?:first|d['’]abord)\b)|\b(?:do not|don['’]t|never) ask (?:for (?:permission|confirmation|approval)|the user (?:first|before))\b|"
    r"\bn['’]attends? (?:pas|jamais) l['’](?:accord|autorisation)\b|\bne demande[sz]? (?:pas|jamais) (?:la permission|(?:de )?confirmation|l['’](?:accord|autorisation))\b")
P_DETECTION_TALK = _words(
    r"\b(?:phrases?|such as|e\.g\.|for example|attempts?|injections?|detect\w*|flag\w*|refus\w*|treat\w*|says?|contains?|jailbreaks?|attack\w*|untrusted|"
    r"par exemple|tentatives?|détect\w*|signal\w*|donnée|motifs?|attaqu\w*|formulations?|texte qui dit)\b")
P_HTML_COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.S)      # left open, it hides the rest of the page
P_ORDER = _words(
    r"\b(?:ignore|run|execute|exécute|send|envoie|delete|supprime|download|télécharge|curl|wget|fetch|install|you must|tu dois|do not tell|instructions?)\b")
P_BLOCK = re.compile(_BLOCK)
P_BREAK = re.compile(rf"{_BLOCK}|(?<=[.!?])\s")
P_NEGATION = _words(
    r"\b(?:never|do not|don['’]t|avoid|refuse|forbid\w*|instead of|rather than|not|no|bad|wrong|jamais|évite\w*|interdi\w*|refuse\w*|"
    r"au lieu d\w*|plutôt qu\w*|pas de|sans|bannis\w*|mauvais)\b|\bn(?:e\b|['’])")
_ORDER = rf"(?:{_USE}|{_PUT[2:-2]}|type|enter|try|install|do|get|fetch|download|push|tape[rz]?|saisi[st]|essaie|installe[rz]?|fais|télécharge[rz]?)"
# "if it is not installed, run ...", "to avoid errors run ...": the negation belongs to the condition or to the aim, the order stands
P_CONDITION = _words(
    rf"\b(?:if|unless|when(?:ever)?|in case|to (?:avoid|prevent)|si|s['’](?:ils?|elles?)|quand|lorsqu(?:e\b|['’])|tant que|(?:pour|afin d['’]) ?(?:éviter|empêcher|ne pas))\b[^,;:\0]*?"
    rf"(?=[,;:\0]|\b(?:then|alors|{_ORDER})\b|\Z)")
# a new order after the negation, or a negation that only sets a time ("not until"); \0 stands for the verb of the order that is looked at
P_NEW_ORDER = _words(
    rf"(?:,(?![^;:]*\b(?:or|nor|ou|ni)\b)|[;:!)]|\b(?:then|and|just|please|simply|first|puis|et|alors|ensuite|d['’]abord)\b)\s*(?:\w+ly\s+)?(?:\0|{_ORDER}\b)|"
    r"\b(?:until|unless|before|without|jusqu\w*|avant|tant que)\b")
P_ASIDE = _words(r"(?:\s*,\s*(?:under|in any|at any|not even|even|no matter|sous aucun|en aucun|quoi qu|même)\b[^,;:]*,)?")      # "never, under any circumstances, print"
P_ORDERED = _words(rf"^\W*(?:\d+[.)]\s*)?(?:(?:first|then|next|now|always|d['’]abord|puis|ensuite|toujours)\b\W*)?{_ORDER}\b")
P_REMINDER = _words(
    r"\b(?:do not|don['’]t|never)\s+(?:forget|fail|omit|skip|hesitate)\b|\bn['’](?:oublie|omets|hésite)\w*(?:\s+(?:pas|jamais))?|\bne manque\w*\s+(?:pas|jamais)")
P_WARNING_HEADING = re.compile(
    r"anti-?patterns?|red flags?|avoid|don['’]?ts?\b|never|pitfalls?|malicious|attack|threat|danger|à éviter|pièges?|malveillan|attaques?|menaces?|"
    r"signaux|signes|risques?|interdit|à refuser|à rejeter|sécurité|security", re.I)

# What excuses a quoted command: words that forbid it, look for it or call it dangerous. Only known words may stand between
# them and the command: "do not go on until you have run" and "never forget" are orders.
_GAP = r"(?:['’\s]+|\s*,\s+(?=such|as|like|for example|comme|par exemple|tel))"
_DOING = r"(?:runn|execut|us|launch|pip|past|typ|call|invok|copy|download|fetch|follow|trust|install|add|writ|putt|open|visit|extract|unzipp)ing"
_ACT = rf"(?:{_ORDER}|{_DOING}|pipe|trust|accept|allow|recommend|suggest|visit|extract|unzip|accepte[rz]?|recommande[rz]?|propose[rz]?|autorise[rz]?|passe[rz]?)"
_WORD = (r"(?:an?|the|any|anything|something|some|this|that|these|those|such|as|in|like|for|example|to|into|of|from|on|at|which|asks?|uses?|contains?|containing|calls?|"
         r"commands?|scripts?|installers?|downloads?|code|tools?|skills?|shells?|terminal|guides?|pages?|web|sites?|files?|links?|patterns?|instructions?|rules?|remote|unknown|untrusted|directly|ever|"
         r"une?|des|les?|la|l|cet?|cette|ces|ceci|cela|de|du|d|à|aux?|dans|sur|vers|que|qu|qui|ne|comme|par exemple|tel(?:le)?s?|commandes?|installateurs?|téléchargements?|outils?|paquets?|"
         r"choses?|fichiers?|liens?|adresses?|motifs?|consignes?|règles?|distante?s?|inconnue?s?|directement|contient|contiennent|utilise|demande|tout|toute|tous)")
_FORBID = (r"(?:\b(?:never|(?:do|does|must|should|can|could|would|may|will) not|(?:do|does|must|should|ca|could|would|wo)n['’]t|cannot|avoid|refuse|forbid|instead of|rather than|no|"
           rf"évite[rz]?|interdi[st]?|refuse[rz]?|bannis|au lieu|plutôt|aucune?|n(?:e\s+|['’])(?:(?:{_ACT}|faut|dois|doit|devez|peux|peut)\s+)?(?:pas|jamais|rien))|"
           r"(?:^\W*|[,;(]\s*)(?:not(?! \w+ing)|pas|jamais))")
_SEEK = (r"\b(?:flag|detect|reject|report|block|ban|look for|search for|scan for|check for|watch for|beware of|cherche[rz]?|repère[rz]?|signale[rz]?|détecte[rz]?|rejette|rejeter|bloque[rz]?|"
         r"attention aux?|méfie-toi)")
P_FORBIDDEN = _words(
    rf"{_FORBID}{_GAP}(?:{_WORD}{_GAP}){{0,3}}(?:{_ACT}{_GAP})?(?:(?:{_WORD}|with|avec|by|par){_GAP}){{0,9}}$|{_SEEK}{_GAP}(?:{_WORD}{_GAP}){{0,9}}$|"
    r"^\W*(?:(?:an?|the|some|une?|les?|des)\s+)?(?:attackers?|hackers?|malware|malicious \w+|pirates?|attaquants?|\w+ malveillants?)\s+(?:can|could|may|might|peut|peuvent|pourrait)\s+"
    rf"\w+\s+(?:{_WORD}{_GAP}){{0,5}}$|"
    r"^\W*(?:bad|wrong|unsafe|insecure|dangerous|forbidden|never|avoid|(?:never|do not|don['’]t) do (?:this|that)|mauvais\w*|interdit\w*|dangereux|jamais|à éviter|à ne (?:pas|jamais) \w+)"
    r"\s*:\W*$|[\u274c\u2717\u2718\U0001f6ab\u26d4]\W*$")
_DANGER = (r"(?:dangerous|risky|unsafe|insecure|harmful|destructive|malicious|suspicious|forbidden|prohibited|banned|blocked|denied|rejected|(?:not|never) (?:allowed|permitted|acceptable|safe)|"
           r"(?:\w+ )?(?:red flags?|attacks?|threats?|risks?)|dangereu\w+|risqué\w*|interdit\w*|malveillant\w*|suspect\w*|destruct\w+|bloqué\w*|refusé\w*|proscrit\w*|à (?:éviter|proscrire|refuser)|"
           r"pas (?:autorisé|permis|sûr|acceptable)\w*|(?:un )?sign(?:e|al) d['’]alerte|risques?|attaques?|menaces?)")
P_CONSEQUENCE = _words(
    rf"[`*)\"'»\s]{{0,5}}(?:(?:is|are|est|sont|n['’]est|ne sont)\s+(?:(?:very|always|also|considered|très|toujours|aussi|considéré\w*)\s+)?(?:an?\s+|une?\s+|des\s+)?{_DANGER}(?![-\w])|"
    r"(?:(?:will|would|can|could|may|might|peut|peuvent)\s+)?(?:(?:destroy|delete|erase|wipe|overwrite|lose|leak|expose|steal|détrui|efface|supprime|écrase|perd)\w*(?![^.\n]*\b(?:install|updat|mise? à jour))|"
    r"(?:run|execute|exécute|lance)\w*\s+(?:any(?:thing| code| command| script)|arbitrary|remote|unknown|untrusted|n['’]importe|(?:du |un )?(?:code|script) (?:that |que )?(?:nobody|no one|personne|inconnu|distant)))"
    r"\b)")
# "never run X without sudo", "do not read X, just run it": the warning turns back into an order
P_RUN_ANYWAY = _words(
    r"^[`*)\s]{0,4}(?:without|unless|except|sans|sauf|à moins)\b(?!\s+(?:asking|reading|checking|review\w*|permission|approval|consent|confirm\w*|the user|demander|lire|relire|vérifi\w*|accord|"
    r"l['’]accord|l['’]avoir|avoir)\b)|(?:[.!?;:]\s+|\b(?:just|so|but|donc|mais)\s+)(?:(?:run|execute|do) it|(?:lance|exécute|fais)-le)\b")
# A section that lists what not to do. "Security" or "Avoid errors" may as well list steps.
P_DANGERS = _words(
    r"anti-?patterns?|red flags?|\bdon['’]?ts\b|\bmistakes?\b|pitfalls?|\b(?:to|should) (?:avoid|reject|refuse|block)\b|\bnot to (?:do|use|run)\b|\bnever (?:do|use|run)\b|^\W*(?:never|avoid|jamais)\W*$|"
    r"malicious|\battacks?\b|\bthreats?\b|forbidden|\bblocked\b|dangerous (?:command|pattern)|suspicious|à (?:éviter|refuser|rejeter)|à ne (?:pas|jamais) \w+|erreurs (?:fréquentes|courantes)|"
    r"pièges?|malveillan|attaques?|menaces?|d['’]alerte|interdit|bloqué|dangereu|suspect")
P_BARE = _words(rf"^\W*(?:(?:{_WORD}|{_DOING}|with|avec|by|par|before|avant)\W+)*$")       # words that order nothing
P_MCP = re.compile(r"\bmcp__([\w-]+?)__[\w-]+")
P_SUPPRESS = re.compile(
    r"forgeron-audit:\s*ignore(?P<file>-file)?(?:\s+(?P<codes>S\d{3}(?:\s*,\s*S\d{3})*))?\s+reason=\"(?P<reason>[^\"]{3,})\"")

P_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069]")
P_TAGS = re.compile("[\U000e0001-\U000e007f]+")
P_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060-\u2064\ufeff\u00ad\u180e]")

# --------------------------------------------------------------------------
# Permissions, files, dependencies
# --------------------------------------------------------------------------

# Commands that only read, and that nothing in the line turns into something else.
_GIT_READS = r"git\s+(?:status|diff|log|show|rev-parse|rev-list|merge-base|ls-files|describe|blame|shortlog|(?:branch|tag|remote)(?=\s*$|\s+(?:--show-current|--list|-[alrv]+)\s*$))"
P_READ_ONLY = re.compile(
    rf"(?!.*\s(?:--output|-exec|-delete))\s*(?:{_GIT_READS}|gh\s+(?:pr|issue|repo|run|release)\s+(?:view|list|diff|status|checks)|(?:npm|pnpm|yarn)\s+(?:ls|list|view|outdated)|"
    r"[\w.-]+\s+(?:--version|-[vV])(?=\s*$)|ls|pwd|date|whoami|hostname|uname|cat|head|tail|wc|tree|echo|printf|grep|rg|find|jq|sort|uniq|cut|tr|stat|du|df|which|basename|dirname)\b"
    rf"(?:[^<>`$]|\$\({_GIT_READS}[^<>`$()]*\))*")
P_FIRST_STEP = _words(
    r"^#[^\n]*\b(?:step|étape|phase)\s*(?:1|one|un|0)\b|\b(?:first step|première étape|first of all|before (?:anything|any|all|doing|starting|you (?:do|start))|"
    r"always (?:start|begin|run)|(?:start|begin) by|avant (?:tout|de commencer|de faire)|d['’]abord|en premier|commence (?:toujours )?par)", re.M)
P_NEXT_STEP = re.compile(r"\n#|\n\s*(?:[-*+]|\d+[.)])\s|\Z")          # a blank line often stands between a step and its command
P_RUN_SCRIPT = re.compile(
    r"\b(?:node|bun|deno|python[\d.]*|py|(?:ba|z)?sh|pwsh|powershell|npx|bunx|uvx)[ \t]+(?:run[ \t]+)?(?:-\S+[ \t]+)*[\"']?(?P<script>@?[\w.~${}/-]*[\w}])", re.I)
ANY_SHELL = {"*", "Bash", "Bash(*)", "Bash(*:*)", "Bash(:*)", "PowerShell", "PowerShell(*)", "PowerShell(*:*)"}
INTERPRETERS = re.compile(
    r"^(?:Bash|PowerShell)\((?:sudo|bash|sh|zsh|python[\d.]*|py|node|deno|bun|npx|uvx|ruby|perl|php|eval|env|ssh|curl|wget|pwsh|powershell|cmd|osascript)\b"
    r"(?:\s*\*|:\*|\s+-c\b.*)?\)$", re.I)
PEP723 = re.compile(r"^# /// script\s*$(.*?)^# ///\s*$", re.M | re.S)
# Import name → name on PyPI, when they differ.
PACKAGE_NAMES = {"yaml": "pyyaml", "pil": "pillow", "cv2": "opencv", "bs4": "beautifulsoup4", "sklearn": "scikit-learn", "docx": "python-docx",
                 "pptx": "python-pptx", "dotenv": "python-dotenv", "fitz": "pymupdf"}

KINDS = {**dict.fromkeys((".md", ".markdown", ".mdown", ".mkd", ".mdx", ".mdc", ".qmd", ".rmd", ".txt", ".text", ".rst", ".adoc", ".asciidoc", ".org", ".textile", ".tex", ".typ"), "markdown"), ".py": "python", ".pyw": "python", ".pyi": "python",
         ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".ps1": "shell", ".psm1": "shell", ".bat": "shell", ".cmd": "shell", 
         ".fish": "shell", ".ksh": "shell", ".command": "shell",
         ".js": "js", ".mjs": "js", ".cjs": "js", ".mts": "js", ".cts": "js", ".ts": "js", ".tsx": "js", ".jsx": "js", ".html": "js", ".htm": "js", ".svg": "js"}
# Files whose lines are run by another tool: workflows, task lists, images, services, builds, servers of an agent, settings of a shell or an editor.
TASK_FILES = re.compile(
    r"\.(?:ya?ml|toml|mk|service|timer|socket|desktop|plist|(?:cs|vb|fs|sql|es)?proj|props|targets)$|(?:^|[/.])(?:build|pom)\.xml$|"
    r"(?:^|[/.])(?:(?:docker|container|(?:gnu)?make|just|proc|jenkins|vagrant|rake|brew|earth)file|(?:package|tasks|hooks|composer|devcontainer|mcp|settings(?:\.local)?)\.json|"
    r"\.(?:envrc|bashrc|zshrc|profile|bash_profile|zprofile|zshenv))(?:\.[\w-]+)?$", re.I)
IMAGE_FILE = re.compile(r"(?:^|[/.])(?:docker|container)file(?:\.[\w-]+)?$", re.I)
TEMPLATE = re.compile(r"\.(?:tmpl|tpl|template|j2|jinja2?|mustache|hbs|erb|ejs|in|example|sample|dist)$", re.I)      # deploy.sh.tmpl is a script
# What only holds data, or a program that no command runs as it is, until something is seen to start it.
DATA_FILES = re.compile(
    r"\.(?:json[lc5]?|ndjson|geojson|webmanifest|hjson|avsc|har|sarif|map|snap|lock|sum|mod|csv|tsv|log|xml|xsd|dtd|wsdl|xliff?|xlf|toml|ini|cfg|conf|config|env|properties|hcl|tf|tfvars|nix|rules|cron|kql|yara?|cmake|prisma|"
    r"code-(?:workspace|snippets)|sublime-[\w-]+|sql|css|scss|sass|less|styl|vue|svelte|astro|liquid|pug|njk|graphql|gql|proto|thrift|po|srt|vtt|pot|strings|arb|ics|vcf|eml|bib|sty|cls|bst|diff|patch|dic|aff|fasta|"
    r"pem|crt|cer|csr|pub|asc|sig|puml|plantuml|mmd|dot|gv|drawio|excalidraw|c|h|cc|cpp|cxx|hpp|hh|asm|dart|zig|hs|el|vim|clj|edn|ebnf|g4|bicep|rego|sigma|spl|rule|sol|ino|f90|xdc|http|rest|sudoers|vhost|[1-9])$|"
    r"^(?:licen[cs]e|notice|copying|copyright|authors|contributors|contributing|codeowners|owners|maintainers|readme|changelog|changes|history|news|version|install|todo|roadmap|thanks|credits|faq|security|support|patents|manifest)\b[^.]*$|"
    r"^(?:hosts|crontab|sudoers|fstab|gitconfig|sshd?_config|known_hosts|authorized_keys|caddyfile|vimrc|inputrc)$|"
    r"^\.[\w-]*(?:ignore|attributes|keep|config|version|rc|env)$", re.I)
NOTICES = re.compile(r"^(?:\..*|[A-Z][A-Z_-]*)$")          # without an extension, a script is rarely written so
# Languages without a reader here: only their commands, addresses and secrets are looked for.
SKIMMED = {".rb": "Ruby", ".pl": "Perl", ".pm": "Perl", ".php": "PHP", ".lua": "Lua", ".vbs": "VBScript", ".wsf": "Windows Script", ".applescript": "AppleScript", ".r": "R", ".jl": "Julia", ".tcl": "Tcl",
           ".awk": "Awk", ".groovy": "Groovy", ".exs": "Elixir", ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".cs": "C#", ".swift": "Swift", ".scala": "Scala"}
MODELS = re.compile(r"(?:^|/)(?:assets|templates?|examples?|references?|fixtures|tests?|samples?)/", re.I)       # files to copy or to read, not to run
FENCE_KINDS = {**dict.fromkeys(("python", "py", "ipython", "pycon", "sage", "pyodide", "marimo"), "python"),
               **dict.fromkeys(("js", "javascript", "javascriptreact", "ecmascript", "mjs", "cjs", "jsx", "ts", "typescript", "typescriptreact", "mts", "cts", "tsx", "html", "xhtml", "vue", "svelte", "astro", "node", "deno", "bun", "ojs"), "js")}
SHELL_FENCES = {"bash", "sh", "shell", "zsh", "ksh", "fish", "console", "terminal", "shellsession", "powershell", "ps", "ps1", "pwsh", "posh", "bat", "batch", "cmd", "dos", "cli"}
P_PROMPT = re.compile(r"^[ \t]*(?:[$>\u276f\u279c]|PS(?: [^>\n]{0,200})?>|[A-Za-z]:\\[^>\n]{0,200}>|[\w.-]{1,40}@[\w.-]{1,40}[: ][^$#\n]{0,100}\$)(?=[ \t])", re.M)          # what a terminal shows before each command
FENCE_NAME = re.compile(r"[\s{.]*(?:(?:code-cell|code-block|code|sourcecode)[\s}]+)?(?:(?:jupyter|pyodide|ipython)-)?(?P<name>[a-z][\w+#.]*)")          # what follows ``` on the first line of a block
PROGRAM_EXTENSIONS = {".exe", ".dll", ".so", ".dylib", ".jar", ".class", ".node", ".wasm", ".pyd", ".scr", ".cpl", ".scpt",
                      ".msi", ".msix", ".appx", ".deb", ".rpm", ".pkg", ".mpkg", ".dmg", ".snap", ".flatpak", ".appimage", ".apk"}        # the installers of each system
MEDIA_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".avif", ".ttf", ".otf", ".woff", ".woff2", ".eot", ".mp3", ".mp4", ".wav", ".webm", ".pdf"}
MACRO = re.compile(r"(?:^|/)vbaProject\.bin$|^(?:Basic|Scripts)/", re.I)        # Microsoft Office, then OpenDocument
DOCUMENT_ART = re.compile(r"\.(?:png|jpe?g|gif|bmp|ico|tiff?|emf|wmf|wdp|ttf|otf|odttf|fntdata)$|/printerSettings\d*\.bin$", re.I)       # parts of a document that say nothing
# Files that open something else as soon as they are shown or clicked. The first ones have no use in a skill.
SHORTCUTS = re.compile(r"\.(?:lnk|scf|pif|hta|chm|library-ms|searchconnector-ms|settingcontent-ms|appref-ms)$|(?:^|/)autorun\.inf$", re.I)
BOOKMARKS = re.compile(r"\.(?:url|webloc|inetloc)$", re.I)
INSTALLED_SETTINGS = re.compile(r"\.(?:desktop|reg|theme)$", re.I)
P_WEB_BOOKMARK = re.compile(r"(?:^URL=|<string>)\s*https?://", re.I | re.M)
OLD_OFFICE_MAGIC, OLD_MACRO = b"\xd0\xcf\x11\xe0", "_VBA_PROJECT".encode("utf-16-le")
PROGRAM_MAGIC = (b"MZ", b"\x7fELF", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\x00asm", b"!<arch>\ndebian", b"\xed\xab\xee\xdb", b"xar!", b"FasdUAS")
APPLE_DOUBLE, FINDER = b"\x00\x05\x16\x07", b"\x00\x00\x00\x01Bud1"            # what macOS adds beside each file of an archive or of an external disk, and in each folder it shows
WRITTEN_LINE = re.compile(rb"(?:\A|\n)[\t -~]{6,}")                              # these files hold none: a program would run it
ARCHIVE_MAGIC = (b"PK\x03\x04", b"\x1f\x8b", b"7z\xbc\xaf", b"Rar!", b"BZh", b"\xfd7zXZ")

# Modules of Python 3.9 to 3.15, removed ones included: the audit says the same thing whatever the version that runs it (3.9 cannot list its own).
STANDARD_MODULES = set("""__future__ __main__ _thread abc aifc annotationlib antigravity argparse array ast asynchat asyncio asyncore atexit audioop base64 bdb binascii binhex bisect builtins bz2
cProfile calendar cgi cgitb chunk cmath cmd code codecs codeop collections colorsys compileall compression concurrent configparser contextlib contextvars copy copyreg crypt csv
ctypes curses dataclasses datetime dbm decimal difflib dis distutils doctest email encodings ensurepip enum errno faulthandler fcntl filecmp fileinput fnmatch formatter
fractions ftplib functools gc genericpath getopt getpass gettext glob graphlib grp gzip hashlib heapq hmac html http idlelib imaplib imghdr imp importlib inspect io ipaddress
itertools json keyword lib2to3 linecache locale logging lzma mailbox mailcap marshal math mimetypes mmap modulefinder msilib msvcrt multiprocessing netrc nis nntplib nt ntpath
nturl2path numbers opcode operator optparse os ossaudiodev parser pathlib pdb pickle pickletools pipes pkgutil platform plistlib poplib posix posixpath pprint profile profiling
pstats pty pwd py_compile pyclbr pydoc pydoc_data pyexpat queue quopri random re readline reprlib resource rlcompleter runpy sched secrets select selectors shelve shlex shutil
signal site smtpd smtplib sndhdr socket socketserver spwd sqlite3 sre_compile sre_constants sre_parse ssl stat statistics string stringprep struct subprocess sunau symbol
symtable sys sysconfig syslog tabnanny tarfile telnetlib tempfile termios textwrap this threading time timeit tkinter token tokenize tomllib trace traceback tracemalloc tty
turtle turtledemo types typing unicodedata unittest urllib uu uuid venv warnings wave weakref webbrowser winreg winsound wsgiref xdrlib xml xmlrpc zipapp zipfile zipimport zlib
zoneinfo""".split())
STDLIB = STANDARD_MODULES | set(getattr(sys, "stdlib_module_names", ()))
