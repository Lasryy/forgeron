#!/usr/bin/env python3
"""Score an Agent Skill out of 100 on 10 criteria (see references/quality-rubric.md).

Criteria: triggering, clarity, concision, structure, examples, robustness,
security, portability, testability, maintainability (10 points each).
Checks are deterministic heuristics; a human judgment review is still required.

Exit codes: 0 score >= --min, 1 below --min (or validation errors), 2 usage.

Examples:
  python3 lint_quality.py path/to/skill
  python3 lint_quality.py path/to/skill --min 90 --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402
import security_audit  # noqa: E402
import validate_skill  # noqa: E402

VAGUE = re.compile(
    r"de (?:manière|façon) (?:appropriée|adéquate|adaptée)|comme il se doit|les bonnes pratiques|best practices|"
    r"\bas (?:appropriate|needed)\b|\bappropriately\b|\bproperly\b|in a suitable way|selon les besoins",
    re.I,
)
FILLER = re.compile(
    r"comme (?:vous le savez|tu le sais)|il est (?:important|essentiel) de noter|il convient de noter|"
    r"as you (?:may )?know|it is (?:important|worth) (?:to note|noting)|needless to say|in today's",
    re.I,
)
LOOP = re.compile(r"revalide|relance|re-?vérifie|jusqu'à (?:ce que|0|zéro)|\buntil\b|\brepeat\b|\bre-?run\b|à nouveau|again\b|puis revalide|boucle", re.I)
PITFALL_HEAD = re.compile(r"^#{2,4}\s*(pièges|gotchas|pitfalls|cas limites|edge cases|erreurs (?:fréquentes|courantes)|common mistakes|attention)", re.I | re.M)
FAILURE = re.compile(r"\bsi\b[^.\n]{0,60}(échoue|erreur|manque|introuvable|invalide|absent)|en cas d'(?:erreur|échec)|\bif\b[^.\n]{0,60}(fails?|errors?|missing|invalid)|on failure|sinon\b|otherwise", re.I)
EXAMPLE_HEAD = re.compile(r"^#{2,4}\s*(exemples?|examples?)\b", re.I | re.M)
INPUT_MARK = re.compile(r"\*\*(entrée|input|demande|question|avant)\*\*|^(entrée|input)\s*:", re.I | re.M)
WHEN_CTX = re.compile(r"quand|lorsque|\bsi\b|when|\bif\b|avant|before|pour |lis |read |à lire|au moment|dès que", re.I)
BAD_NAMES = re.compile(r"^(doc\d*|file\d*|untitled.*|new.*|temp.*|tmp.*|test\d*|misc|stuff|notes?\d+)\.\w+$", re.I)


class Criterion:
    def __init__(self, key: str, label: str):
        self.key, self.label, self.score, self.max, self.lost = key, label, 0.0, 10, []

    def award(self, pts: float, ok: bool, reason: str, partial: float = 0.0, partial_ok: bool = False) -> None:
        if ok:
            self.score += pts
        elif partial_ok:
            self.score += partial
            self.lost.append(f"-{pts - partial:g} {reason}")
        else:
            self.lost.append(f"-{pts:g} {reason}")


def _content_words(text: str) -> list:
    return [w for w in L.tokenize(text) if len(w) > 2]


def _first_sentence(desc: str) -> str:
    m = re.search(r"(?<=[.!?])\s", desc)
    return desc[: m.start()] if m else desc


def _prose_paragraphs(body: str) -> list:
    paras, cur = [], 0
    for _, line, code in L.split_fenced(body):
        s = line.strip()
        is_prose = (not code and s and not s.startswith(("#", "-", "*", "|", ">", "1", "2", "3", "4", "5", "6", "7", "8", "9"))
                    and not re.match(r"^\d+\.", s))
        if is_prose:
            cur += 1
        else:
            if cur:
                paras.append(cur)
            cur = 0
    if cur:
        paras.append(cur)
    return paras


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def score(skill_path: str, profile: str = "portable") -> dict:
    sk, vfind = validate_skill.validate(skill_path, profile)
    codes = {f.code for f in vfind}
    errors = [f for f in vfind if f.severity == "error"]
    fm = sk.frontmatter or {}
    desc = sk.description.strip()
    body = sk.body or ""
    prose = L.strip_code(body)
    crits = []

    # 1. Triggering
    c = Criterion("triggering", "Déclenchement")
    n = len(desc)
    c.award(2, 100 <= n <= L.DESCRIPTION_MAX, f"longueur de description {n} (visé : 100–1024)", 1, 50 <= n < 100)
    c.award(2, bool(desc) and not L.person_issues(desc), "description à la 1re/2e personne")
    c.award(3, L.has_when_clause(desc), "pas de clause « quand » (Use when / À utiliser quand)")
    fs = _first_sentence(desc)
    c.award(1, len(fs) <= 250 and len(_content_words(fs)) >= 5, "première phrase trop longue ou trop pauvre")
    c.award(1, len(set(_content_words(desc))) >= 15, "vocabulaire de déclenchement pauvre (< 15 mots de contenu distincts)")
    c.award(1, bool(L.THIRD_PERSON_START.match(desc)), "ne commence pas par un verbe à la 3e personne")
    crits.append(c)

    # 2. Clarity
    c = Criterion("clarity", "Clarté")
    h2 = len(re.findall(r"^##\s+\S", prose, re.M))
    c.award(3, h2 >= 3, f"{h2} section(s) ## (visé : ≥ 3)", min(h2, 2), h2 > 0)
    c.award(2, "E090" not in codes and not re.search(r"\b(TODO|TBD|FIXME)\b", body), "marqueurs à compléter ou TODO restants")
    c.award(2, bool(re.search(r"^\s*(\d+\.|- \[ \])\s", body, re.M)), "aucune liste numérotée ni checklist")
    vague = len(VAGUE.findall(prose))
    c.award(3, vague == 0, f"{vague} formule(s) vague(s) (« de manière appropriée », « best practices »…)", 1, vague <= 2)
    crits.append(c)

    # 3. Concision
    c = Criterion("concision", "Concision")
    lines = body.count("\n") + 1
    c.award(4, lines <= L.BODY_TARGET_LINES, f"corps de {lines} lignes (visé ≤ {L.BODY_TARGET_LINES})", 2, lines <= L.BODY_MAX_LINES)
    tok = L.estimate_tokens(body)
    c.award(3, tok <= 3000, f"≈ {tok} tokens (visé ≤ 3 000)", 1, tok <= L.BODY_MAX_TOKENS)
    long_paras = sum(1 for p in _prose_paragraphs(body) if p > 6)
    c.award(2, long_paras == 0, f"{long_paras} paragraphe(s) de prose de plus de 6 lignes", 1, long_paras == 1)
    c.award(1, not FILLER.search(prose), "formules de remplissage")
    crits.append(c)

    # 4. Structure
    c = Criterion("structure", "Structure")
    c.award(2, not ({"E060", "W074"} & codes), "liens cassés ou fichiers mentionnés introuvables")
    c.award(2, "W064" not in codes, "références imbriquées (2e niveau)")
    c.award(2, "W065" not in codes, "référence de plus de 100 lignes sans sommaire")
    c.award(2, "W066" not in codes, "fichiers orphelins")
    ref_total = ref_ok = 0
    header_ctx, prev_table = False, False
    for ln in body.split("\n"):
        is_table = ln.lstrip().startswith("|")
        if is_table and not prev_table:
            header_ctx = bool(WHEN_CTX.search(ln))  # e.g. "| Fichier | À lire quand… |"
        prev_table = is_table
        if re.search(r"\]\((references|assets|scripts)/", ln):
            ref_total += 1
            if WHEN_CTX.search(re.sub(r"\[[^\]]*\]\([^)]*\)", "", ln)) or (is_table and header_ctx):
                ref_ok += 1
    if ref_total:
        ratio = ref_ok / ref_total
        c.award(2, ratio >= 0.6, f"{ratio:.0%} des liens disent quand lire le fichier (visé ≥ 60 %)", 1, ratio >= 0.3)
    else:
        c.award(2, True, "")
    crits.append(c)

    # 5. Examples
    c = Criterion("examples", "Exemples")
    n_ex = max(len(EXAMPLE_HEAD.findall(body)), len(INPUT_MARK.findall(body)))
    c.award(4, n_ex >= 1, "aucun exemple identifiable (section Exemple ou paire Entrée/Sortie)")
    c.award(3, n_ex >= 2, "un seul exemple")
    c.award(3, "```" in body or "~~~" in body, "aucun bloc de code ou de gabarit")
    crits.append(c)

    # 6. Robustness
    c = Criterion("robustness", "Robustesse")
    c.award(3, bool(LOOP.search(body)), "pas de boucle valider → corriger → revalider")
    c.award(3, bool(PITFALL_HEAD.search(body)), "pas de section Pièges / Gotchas")
    numbered = len(re.findall(r"^\s*\d+\.\s", body, re.M))
    c.award(2, "- [ ]" in body or numbered >= 3, "ni checklist ni liste d'au moins 3 étapes")
    c.award(2, bool(FAILURE.search(body)), "aucun traitement des échecs (« si … échoue »)")
    crits.append(c)

    # 7. Security
    c = Criterion("security", "Sécurité")
    try:
        aud = security_audit.audit(sk.root, honor_suppressions=True)
        sev = [f.severity for f in aud.findings]
        crit_n, high_n, med_n = sev.count("critical"), sev.count("high"), sev.count("medium")
    except Exception as exc:  # unreadable skill: no security credit
        crit_n, high_n, med_n = 1, 0, 0
        c.lost.append(f"audit impossible : {exc}")
    pts = max(0, 10 - 10 * crit_n - 5 * high_n - med_n)
    c.score = pts
    if pts < 10:
        c.lost.append(f"-{10 - pts} {crit_n} critique(s), {high_n} élevé(s), {med_n} moyen(s) (security_audit.py)")
    crits.append(c)

    # 8. Portability
    c = Criterion("portability", "Portabilité")
    nonstd = [k for k in fm if k not in L.STANDARD_FIELDS]
    c.award(3, not nonstd, f"champs hors standard : {', '.join(nonstd)}", 1, profile == "claude-code" and all(k in L.CLAUDE_CODE_FIELDS or k in L.OTHER_AGENT_FIELDS for k in nonstd))
    c.award(2, "E062" not in codes, "chemins avec « \\ »")
    c.award(2, "W061" not in codes, "chemins absolus propres à une machine")
    c.award(2, profile == "claude-code" or "W080" not in codes, "syntaxe propre à Claude Code dans un skill portable")
    c.award(1, "W069" not in codes, "scripts appelés sans interpréteur")
    crits.append(c)

    # 9. Testability
    c = Criterion("testability", "Testabilité")
    ev = _load_json(sk.root / "evals" / "evals.json")
    cases = []
    if isinstance(ev, dict):
        cases = [e for e in ev.get("evals", []) if isinstance(e, dict) and e.get("prompt") and "À COMPLÉTER" not in str(e.get("prompt"))]
    c.award(4, len(cases) >= 3, f"{len(cases)} eval(s) réelle(s) dans evals/evals.json (visé ≥ 3)", 2, len(cases) >= 1)
    c.award(2, any(e.get("assertions") or e.get("expectations") for e in cases), "aucune assertion dans les evals")
    tq_path = next((p for p in [sk.root / "evals" / "trigger_queries.json", sk.root / "evals" / "trigger_eval_set.json"] if p.exists()), None)
    tq = _load_json(tq_path) if tq_path else None
    pos = neg = 0
    if isinstance(tq, list):
        real = [q for q in tq if isinstance(q, dict) and "À COMPLÉTER" not in str(q.get("query", ""))]
        pos = sum(1 for q in real if q.get("should_trigger") is True)
        neg = sum(1 for q in real if q.get("should_trigger") is False)
    c.award(3, pos >= 5 and neg >= 5, f"requêtes de déclenchement : {pos} positives / {neg} négatives (visé ≥ 5/5)", 1, tq_path is not None)
    avg = sum(len(str(e["prompt"])) for e in cases) / len(cases) if cases else 0
    c.award(1, avg >= 60, f"prompts d'eval courts (moyenne {avg:.0f} caractères)")
    crits.append(c)

    # 10. Maintainability
    c = Criterion("maintainability", "Maintenabilité")
    meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    ver = meta.get("version", "")
    c.award(3, isinstance(ver, str) and bool(re.match(r"^\d+\.\d+\.\d+", ver)), "pas de metadata.version semver")
    c.award(2, any((sk.root / n).exists() for n in ("CHANGELOG.md", "CHANGELOG")), "pas de CHANGELOG.md")
    c.award(1, isinstance(fm.get("license"), str), "pas de licence")
    files = L.iter_skill_files(sk.root)
    bad = [r for r, _ in files if BAD_NAMES.match(Path(r).name)]
    c.award(2, not bad, f"noms de fichiers peu descriptifs : {', '.join(bad[:3])}")
    scripts = [(r, p) for r, p in files if r.startswith("scripts/") and r.endswith(".py") and not Path(r).name.startswith("_")]
    if scripts:
        ok = 0
        for r, p in scripts:
            t = L.read_text(p) or ""
            if re.match(r'^(#![^\n]*\n)?(#[^\n]*\n)*\s*("""|\'\'\')', t) and ("argparse" in t or "--help" in t):
                ok += 1
        c.award(2, ok == len(scripts), f"{len(scripts) - ok} script(s) sans docstring ou sans --help", 1, ok >= len(scripts) / 2)
    else:
        c.award(2, True, "")
    crits.append(c)

    total = round(sum(c.score for c in crits))
    return {
        "skill": str(sk.root), "name": sk.name, "profile": profile, "score": total,
        "validation_errors": len(errors),
        "criteria": [{"key": c.key, "label": c.label, "score": round(c.score, 1), "max": c.max, "lost": c.lost} for c in crits],
    }


def verdict(total: int, validation_errors: int) -> str:
    if validation_errors:
        return "BLOQUÉ : erreurs de validation"
    if total >= 90:
        return "Référence (≥ 90)"
    if total >= 80:
        return "Livrable (≥ 80)"
    if total >= 70:
        return "À corriger (70–79)"
    return "À reprendre (< 70)"


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Note un skill sur 100 (10 critères, voir references/quality-rubric.md).",
        epilog="Codes : 0 note ≥ --min · 1 note < --min ou erreurs de validation · 2 usage.",
    )
    ap.add_argument("skill", help="dossier du skill")
    ap.add_argument("--min", type=int, default=80, help="seuil de réussite (défaut 80 ; 90 pour un skill partagé)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    if not Path(args.skill).expanduser().exists():
        L.die(f"chemin introuvable : {args.skill}")
    res = score(args.skill, args.profile)
    res["verdict"] = verdict(res["score"], res["validation_errors"])
    res["passed"] = res["score"] >= args.min and not res["validation_errors"]
    if args.json:
        L.print_json(res)
    else:
        print(f"Qualité de « {res['name']} » ({res['profile']})\n")
        for c in res["criteria"]:
            bar = "█" * int(c["score"]) + "·" * (10 - int(c["score"]))
            print(f"  {c['label']:<15} {c['score']:>4g}/10  {bar}")
            for lost in c["lost"]:
                print(f"      {lost}")
        print(f"\nNote : {res['score']}/100 — {res['verdict']} (seuil demandé : {args.min})")
        if res["validation_errors"]:
            print(f"{res['validation_errors']} erreur(s) de validation : lance validate_skill.py pour le détail.")
        print("Rappel : complète par la revue de jugement (references/quality-rubric.md §3).")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
