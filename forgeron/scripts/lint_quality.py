#!/usr/bin/env python3
"""Score the writing of an Agent Skill out of 100, and grade its evidence apart.

Score (references/quality-rubric.md): triggering 20, clarity 15, concision 15,
structure 15, examples 10, robustness 10, portability 10, maintainability 5.
Each lost point comes with what to change, the most costly ones first. A
validation error, or a critical or high security risk, blocks the skill
whatever its score.

Evidence (A to D) says whether anything proves that the skill works: test
cases, trigger requests, measured gain, sources. A well written skill can
still be useless: the score never replaces a measure (benchmark.py).

Exit codes: 0 score >= --min and not blocked, 1 otherwise, 2 usage.

Examples:
  python3 lint_quality.py path/to/skill
  python3 lint_quality.py path/to/skill --min 90 --json
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _evidence  # noqa: E402
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402
import security_audit  # noqa: E402
import validate_skill  # noqa: E402

VAGUE = re.compile(
    r"de (?:manière|façon) (?:appropriée|adéquate|adaptée|correcte)|comme il se doit|(?<!d'anthropic )\bles bonnes pratiques\b(?! (?:de|d'|du|des)\b)|"
    r"\b(?:follow|use|apply) (?:the )?best practices\b|\bappropriately\b|in (?:a|an) (?:suitable|appropriate) (?:way|manner)|selon les besoins|\bhandle (?:it )?properly\b", re.I)
FILLER = re.compile(
    r"comme (?:vous le savez|tu le sais)|il est (?:important|essentiel) de noter|il convient de noter|as you (?:may )?know|"
    r"it is (?:important|worth) (?:to note|noting)|needless to say|in today's", re.I)
UNFINISHED = re.compile(r"^[^\S\n]*(?:[-*+]\s+)?(?:TODO|TBD|FIXME)\b|\b(?:TODO|TBD|FIXME)\s*:|[\[(](?:TODO|TBD|FIXME)[\])]", re.M)
CHECK = re.compile(
    r"\b(?:v[ée]rifi\w+|valid\w+|contr[ôo]l\w+|relis\w*|teste\w*|check\w*|verif\w+|confirm\w*|test(?:s|ed|ing)?|review\w*|assert\w*|double-?check|inspect\w*|make sure|ensure\w*)\b", re.I)
PITFALL = re.compile(
    r"^#{1,4}.*\b(?:pièges?|gotchas?|pitfalls?|cas limites|edge cases?|erreurs?|mistakes?|errors?|attention|warnings?|caveats?|limit\w*|never|don['’]t|avoid|red flags?|troubleshooting|rules?|règles?)\b|"
    r"\b(?:never|do not|don['’]t|avoid|jamais|évite[rz]?|ne\s+\w+\s+pas|n['’]\w+\s+pas)\b", re.I | re.M)
FAILURE = re.compile(
    r"\b(?:corrig\w+|fix)\b[^.\n|]{0,40}\b(?:revérifi\w+|relanc\w+|again|repeat|until|jusqu['’]à ce)\b|"   # a loop: fix, then check again
    r"\b(?:si|s['’]ils?|if|when|quand|lorsque)\b[^.\n|]{0,90}\b(?:échou\w*|erreurs?|manqu\w+|introuvables?|invalides?|absents?|vides?|refus\w*|ambigu\w*|fail\w*|errors?|missing|invalid|empty|"
    r"unavailable|not (?:found|available|installed|exist)|doesn['’]t|cannot|can['’]t|n['’]existe|n['’]est pas|unclear|unsure)\b|en cas d['’](?:erreur|échec)|\bon failure\b|\bsinon\b|\botherwise\b|\bfall ?back\b|"
    r"\bsans réponse\b", re.I)
EXAMPLE = re.compile(
    r"^#{1,5}.*\b(?:exemples?|examples?|avant|before|sample|modèle|template|gabarit|output|sortie)\b|\*\*\s*(?:exemples?|examples?|entrée|input|demande|question|avant|before|bon|good|mauvais|bad)\b|"
    r"<example|^[^\S\n]*(?:exemples?|examples?|e\.g\.|p\. ex\.)\s*[: ]|\bpar exemple\b|\bfor example\b|[❌✅]", re.I | re.M)
WHEN_CTX = re.compile(r"quand|lorsque|\bsi\b|when|\bif\b|avant|before|pour |lis |read |see |voir |à lire|au moment|dès que|\bfor\b|détails?|details?", re.I)
BOUNDARY = re.compile(T.EXCLUSION + r"|\binstead\b", re.I)
BAD_NAMES = re.compile(r"^(?:doc\d*|file\d*|untitled.*|new.*|temp.*|tmp.*|test\d*|misc|stuff|notes?\d+)\.\w+$", re.I)


class Criterion:
    def __init__(self, key: str, label: str, maximum: int):
        self.key, self.label, self.max, self.score, self.lost = key, label, maximum, float(maximum), []

    def lose(self, points: float, reason: str, fix: str) -> None:
        if points > 0:
            self.score = max(0.0, self.score - points)
            self.lost.append({"points": round(points, 1), "reason": L.plain(reason), "fix": fix})

    def to_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "score": round(self.score, 1), "max": self.max, "lost": self.lost}


def steps(value: float, *levels: tuple) -> float:
    """Points lost: levels are (limit, points), the first limit that holds wins; the last points apply beyond."""
    for limit, points in levels[:-1]:
        if value <= limit:
            return points
    return levels[-1][1]


def _paragraph_words(body: str) -> list:
    """Word counts of the prose paragraphs, code, lists, tables and headings left out."""
    counts, words = [], 0
    for _, line, code in L.split_fenced(body):
        s = line.strip()
        if code or not s or re.match(r"[#|>*+-]|\d+[.)]\s", s):
            counts.append(words)
            words = 0
        else:
            words += len(s.split())
    return [c for c in [*counts, words] if c]


def triggering(sk: L.Skill) -> Criterion:
    c = Criterion("triggering", "Déclenchement", 20)
    desc = sk.description.strip()
    if sk.frontmatter.get("disable-model-invocation") is True:
        if len(desc) < 20:
            c.lose(6, "description presque vide", "dis en une phrase ce que fait le skill : l'utilisateur la voit dans le menu")
        return c
    n = len(desc)
    if n < 100:
        c.lose(5 if n < 50 else 3, f"description de {n} caractères", "nomme l'action, les objets et les formats, puis les demandes types (100 à 1 024 caractères)")
    elif n > L.DESCRIPTION_MAX:
        c.lose(5, f"description de {n} caractères", f"ramène-la sous {L.DESCRIPTION_MAX} caractères, l'essentiel en tête")
    if not L.has_when_clause(desc):
        c.lose(6, "la description ne dit pas quand utiliser le skill", "ajoute « Use when… » avec les mots réels de l'utilisateur")
    if L.person_issues(desc):
        c.lose(3, "description à la 1re ou 2e personne", "écris-la à la 3e personne : « Extracts… », « Rédige… »")
    distinct = len({w for w in T.tokenize(desc) if len(w) > 2})
    c.lose(steps(-distinct, (-15, 0), (-10, 2), (0, 4)), f"{distinct} mots utiles seulement dans la description", "ajoute synonymes, types de fichiers et noms d'outils que l'utilisateur dirait")
    if n > 60 and not BOUNDARY.search(desc):
        boundary = "« Pas pour … (voir <voisin>) »" if T.language(desc) == "fr" else "« Not for … (see <neighbour>) »"
        c.lose(2, "aucune frontière avec les besoins voisins", f"termine par {boundary} si un autre skill ou outil est proche")
    return c


def clarity(sk: L.Skill, codes: set, prose: str) -> Criterion:
    c = Criterion("clarity", "Clarté", 15)
    body = sk.body
    headings = sum(s.level > 0 for s in L.sections(body))
    if headings < 2 and body.count("\n") > 40:
        c.lose(4, f"{headings} titre(s) pour {body.count(chr(10)) + 1} lignes", "découpe en sections courtes aux titres parlants")
    unfinished = UNFINISHED.search(L.unquoted(prose))
    if "E090" in codes or unfinished:
        c.lose(4, "texte à compléter ou TODO restant", "remplis ou supprime chaque marqueur")
    vague = [m.group(0) for m in VAGUE.finditer(prose)]
    c.lose(steps(len(vague), (0, 0), (2, 2), (99, 4)), f"formules vagues : {', '.join(sorted(set(vague))[:3])}", "remplace par un critère vérifiable ou un exemple")
    actions = len(re.findall(r"^[^\S\n]*(?:\d+[.)]|[-*+]|\|)\s", body, re.M)) + len(re.findall(r"^[^\S\n]*(?:```|~~~)", body, re.M)) // 2
    if actions < 2 and len(body.split()) > 120:
        c.lose(3, "texte continu, sans étapes, listes ni commandes", "écris les consignes en étapes ou en règles courtes")
    return c


def concision(sk: L.Skill, prose: str) -> Criterion:
    c = Criterion("concision", "Concision", 15)
    lines, tokens = sk.body.count("\n") + 1, L.estimate_tokens(sk.body)
    move = "déplace le détail dans references/, lu seulement au besoin"
    c.lose(steps(lines, (L.BODY_TARGET_LINES, 0), (L.BODY_MAX_LINES, 2), (800, 4), (9**9, 5)), f"{lines} lignes (vise {L.BODY_TARGET_LINES} au plus)", move)
    c.lose(steps(tokens, (L.BODY_MAX_TOKENS, 0), (7200, 1.5), (11500, 3.5), (9**9, 5)), f"environ {tokens} tokens chargés à chaque usage", move)
    long_ones = sum(w > 120 for w in _paragraph_words(sk.body))
    c.lose(steps(long_ones, (0, 0), (2, 1), (99, 3)), f"{long_ones} paragraphe(s) de plus de 120 mots", "coupe-les en étapes ou en listes")
    if FILLER.search(prose):
        c.lose(2, "formules de remplissage", "supprime-les : la phrase dit la même chose sans elles")
    return c


def structure(sk: L.Skill, findings: list) -> Criterion:
    c = Criterion("structure", "Structure", 15)
    count = {code: sum(f.code == code for f in findings) for code in ("E060", "W074", "W064", "W065", "W066")}
    broken = count["E060"] + count["W074"]
    c.lose(steps(broken, (0, 0), (1, 2), (99, 4)), f"{broken} lien(s) ou fichier(s) introuvable(s)", "corrige les chemins (détail : validate_skill.py)")
    c.lose(steps(count["W064"], (0, 0), (2, 1.5), (99, 3)), f"{count['W064']} référence(s) atteinte(s) seulement par une autre référence", "lie-les directement depuis SKILL.md")
    c.lose(steps(count["W065"], (0, 0), (2, 1), (99, 2)), f"{count['W065']} référence(s) longue(s) sans sommaire", "ajoute un sommaire en tête")
    c.lose(steps(count["W066"], (0, 0), (2, 1.5), (99, 3)), f"{count['W066']} fichier(s) ou dossier(s) jamais mentionné(s)", "dis dans SKILL.md quand les lire, ou supprime-les")
    links = clear = 0
    header_ctx = previous_table = False
    for line in sk.body.split("\n"):
        table = line.lstrip().startswith("|")
        if table and not previous_table:
            header_ctx = bool(WHEN_CTX.search(line))
        previous_table = table
        if re.search(r"\]\((?!https?:|#|mailto:)[^()]+\.\w+", line):
            links += 1
            clear += bool(WHEN_CTX.search(re.sub(r"\[[^\[\]]*\]\((?:[^()]|\([^()]*\))*\)", "", line)) or table and header_ctx)
    if links and clear / links < 0.6:
        c.lose(3 if clear / links < 0.3 else 1.5, f"{links - clear} lien(s) sur {links} ne disent pas quand lire le fichier", "écris « lis X quand… » à côté du lien")
    return c


def examples(sk: L.Skill) -> Criterion:
    c = Criterion("examples", "Exemples", 10)
    exact = re.search(r"^[^\S\n]*(?:`{3,}|~{3,})|`[^`\n]{12,}`", sk.body, re.M)   # a code block, a command, a format
    if not EXAMPLE.search(sk.body):
        c.lose(3 if exact else 7, "du code, mais aucun exemple entrée → sortie" if exact else "aucun exemple",
               "montre une demande et son résultat pour fixer un format ou un ton ; aucun exemple pour ce que l'agent fait déjà bien")
    if not exact:
        c.lose(1.5, "aucun modèle de sortie ni commande exacte", "montre le format attendu dans un bloc de code")
    return c


def robustness(sk: L.Skill) -> Criterion:
    c = Criterion("robustness", "Robustesse", 10)
    if not CHECK.search(sk.body):
        c.lose(4, "aucune vérification du résultat", "ajoute un contrôle, puis « corriger et revérifier, jusqu'à ce que tout passe »")
    if not PITFALL.search(sk.body):
        c.lose(3, "aucun piège signalé", "note les erreurs vues en essayant sans le skill, avec la bonne pratique")
    if not FAILURE.search(sk.body):
        c.lose(3, "rien sur les échecs", "dis quoi faire si une entrée manque ou si une commande échoue")
    return c


def portability(sk: L.Skill, codes: set, profile: str) -> Criterion:
    c = Criterion("portability", "Portabilité", 10)
    known = set(L.STANDARD_FIELDS) | (set(L.CLAUDE_CODE_FIELDS) | set(L.OTHER_AGENT_FIELDS) if profile == "claude-code" else set())
    odd = [k for k in sk.frontmatter if k not in known]
    if odd:
        c.lose(4, f"champs hors standard : {', '.join(odd)}", "déplace-les dans metadata, ou assume un skill réservé à Claude Code et Cursor (--profile claude-code)")
    if "E062" in codes:
        c.lose(2, "chemins avec « \\ »", "écris les chemins avec « / »")
    if "W061" in codes:
        c.lose(2, "chemins propres à une machine", "utilise des chemins relatifs au skill ou au projet")
    if profile == "portable" and "W080" in codes:
        c.lose(2, "syntaxe que seul Claude Code comprend", "remplace-la par une consigne en clair, ou passe au profil claude-code")
    return c


def maintainability(sk: L.Skill) -> Criterion:
    c = Criterion("maintainability", "Maintenabilité", 5)
    meta = sk.frontmatter.get("metadata")
    version = str(meta.get("version", "")) if isinstance(meta, dict) else ""
    if not re.match(r"^\d+\.\d+", version or str(sk.frontmatter.get("version", ""))):
        c.lose(2, "pas de version", "bump_version.py l'ajoute dans metadata.version")
    files = L.iter_skill_files(sk.root)
    bad = [Path(r).name for r, _ in files if BAD_NAMES.match(Path(r).name)]
    if bad:
        c.lose(1, f"noms de fichiers peu parlants : {', '.join(bad[:3])}", "nomme chaque fichier d'après son contenu")
    scripts = [p for r, p in files if r.startswith("scripts/") and r.endswith((".py", ".sh", ".js", ".mjs")) and not Path(r).name.startswith(("_", "."))]
    texts = [(L.read_text(p) or "")[:600] for p in scripts]
    silent = sum(not re.search(r'^[^\S\n]*(?:"""|\'\'\'|/\*|//|#(?!!))', t, re.M) for t in texts)
    if silent:
        c.lose(2 * silent / len(scripts), f"{silent} script(s) sans explication en tête", "commence chaque script par son rôle, son usage et un exemple")
    return c


def score(path: str | Path, profile: str = "portable") -> dict:
    """Full quality report. Raises ValueError on an unusable input."""
    sk, findings = validate_skill.validate(path, profile)
    codes = {f.code for f in findings}
    errors = [f for f in findings if f.severity == "error"]
    if not sk.skill_md.exists():
        raise ValueError(f"SKILL.md introuvable dans {path}")
    prose = L.strip_code(sk.body)
    criteria = [triggering(sk), clarity(sk, codes, prose), concision(sk, prose), structure(sk, findings), examples(sk), robustness(sk), portability(sk, codes, profile), maintainability(sk)]
    words = len(sk.body.split())
    if words < 25:   # an empty page has no flaw to find: it must not collect the points
        for c in criteria[1:4]:
            c.lose(10, f"corps de {words} mots, rien à juger", "écris ce que l'agent ignore, ou n'en fais pas un skill")
    risks = [f for f in security_audit.audit(sk.root).findings if f.severity in ("critical", "high")]
    total = round(sum(c.score for c in criteria))
    lost: dict = {}
    for c in criteria:
        for x in c.lost:        # one remedy may give points back to several criteria
            lost.setdefault(x["reason"], {"criterion": c.label, **x, "points": 0})["points"] += x["points"]
    if risks:
        verdict = f"BLOQUÉ : {len(risks)} risque(s) élevé(s) ou critique(s), voir security_audit.py"
    elif errors:
        verdict = f"BLOQUÉ : {len(errors)} erreur(s) de validation, voir validate_skill.py"
    else:
        verdict = "Prêt à partager" if total >= 90 else "Bon, à polir" if total >= 80 else "Correct, à améliorer" if total >= 65 else "À reprendre"
    return {"skill": str(sk.root), "name": sk.name, "profile": profile, "score": total, "verdict": verdict, "blocked": bool(risks or errors),
            "validation_errors": len(errors), "security_risks": [f.to_dict() for f in risks], "criteria": [c.to_dict() for c in criteria],
            "priorities": sorted(lost.values(), key=lambda x: -x["points"])[:5], "evidence": _evidence.collect(sk.root).to_dict()}


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Note la rédaction d'un skill sur 100 et évalue à part les preuves de son utilité (A à D).",
        epilog="Codes : 0 note suffisante et rien de bloquant · 1 sinon · 2 usage. Barème : references/quality-rubric.md.")
    ap.add_argument("skill", help="dossier du skill ou archive")
    ap.add_argument("--min", type=int, default=80, help="note exigée (défaut 80 ; 90 pour un skill partagé)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    if not L.user_path(args.skill).exists():
        L.die(f"chemin introuvable : {args.skill}")
    try:
        res = score(args.skill, args.profile)
    except ValueError as exc:
        L.die(str(exc))
    passed = res["score"] >= args.min and not res["blocked"]
    if args.json:
        L.print_json({**res, "passed": passed})
        return 0 if passed else 1
    print(f"Qualité de « {res['name']} » (profil {res['profile']})\n")
    if res["priorities"]:
        print("À corriger d'abord :")
        for x in res["priorities"]:
            print(f"  +{x['points']:g} {x['reason']} → {x['fix']}")
        print()
    for c in res["criteria"]:
        filled = round(10 * c["score"] / c["max"])
        print(f"  {c['label']:<15} {c['score']:>4g}/{c['max']:<3} {'█' * filled}{'·' * (10 - filled)}")
        for x in c["lost"]:
            print(f"      -{x['points']:g} {x['reason']} → {x['fix']}")
    e = res["evidence"]
    print(f"\nRédaction : {res['score']}/100 (demandé : {args.min}). {res['verdict']}")
    print(f"Preuves : {e['grade']} ({e['meaning']})")
    for m in e["missing"]:
        print(f"      · {m}")
    print("\nLa note juge l'écriture, pas l'utilité : complète avec la relecture guidée (references/quality-rubric.md) et une mesure (benchmark.py).")
    return 0 if passed else 1


if __name__ == "__main__":
    L.run(main)
