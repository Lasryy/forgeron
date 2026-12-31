#!/usr/bin/env python3
"""Is this skill worth having? For one skill, an idea, or everything installed.

Six criteria out of 100: need 25, gain 30, triggering 20, uniqueness 10,
cost 10, freshness 5. Each one says how it is known: measured, declared,
estimated or unknown. Unknown criteria do not count in the score.

Verdicts: GARDER (keep), AMÉLIORER (improve), FUSIONNER (merge into another
skill), MESURER D'ABORD (measure first), RETIRER (retire). A measure decides
before the score: an agent that does as well without the skill does not need
it, but a task that fails with and without it calls for a better skill.

Until benchmark.py has measured it, the gain is only a hint: the values, formats,
file names and corrections found in the text. An agent may know them already, and
a house rule in plain words escapes it. So the score is shown with the range the
real gain could give, and the text alone never leads to RETIRER.
Real usage comes from ~/.claude.json, an undocumented file that only counts
Claude Code: for a skill it does not see, the need stays unknown.

Exit codes: 0 done, 2 usage.

Examples:
  python3 relevance.py path/to/skill
  python3 relevance.py path/to/skill --need weekly --knows no
  python3 relevance.py --installed
  python3 relevance.py --idea "write our meeting reports in the team format"
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
import os
import re
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _agents as A  # noqa: E402
import _evidence  # noqa: E402
import _skilllib as L  # noqa: E402
import _text as T  # noqa: E402
import benchmark  # noqa: E402
import find_conflicts  # noqa: E402
import lint_quality  # noqa: E402
import merge_skills  # noqa: E402
import sources  # noqa: E402
import trigger_eval  # noqa: E402

NEEDS = {"daily": (25, "tous les jours"), "weekly": (22, "chaque semaine"), "monthly": (15, "chaque mois"), "rare": (6, "rarement"), "once": (0, "une seule fois")}
KNOWS = {"no": (18, "l'agent échoue ou improvise sans le skill"), "partly": (10, "l'agent y arrive en partie sans le skill"), "yes": (0, "l'agent sait déjà le faire")}
ESTIMATE_MAX = 18          # without a measure, the gain never gets more than this out of 30
UNUSED_DAYS = 90           # never used for that long: a reason to retire
NEVER = 4                  # points of need of a skill never used since a month or more
ORDER = ("RETIRER", "FUSIONNER", "MESURER D'ABORD", "AMÉLIORER", "GARDER")

# What a measure says when the skill brings nothing, but should not be thrown away for it.
BROKEN = {"échec des deux côtés": "la plupart des vérifications échouent, avec et sans lui{} : ses consignes, ou les cas de test, sont à revoir",
          "aucun gain": "il ne change pas le résultat alors qu'il reste de la marge : vérifie qu'il est lu et suivi",
          "régression probable": "il semble gêner l'agent : regarde les cas en recul",
          "régression": "il gêne l'agent alors qu'il sert souvent : désactive-le le temps de corriger les cas en recul"}
# Points of a measured gain; the size of a proven one is added. Any other verdict ("non concluant") measures nothing.
MEASURED = {"gain": 24, "gain probable": 20, "aucun gain": 4, "échec des deux côtés": 4, "régression probable": 2, "régression": 0, "déjà acquis": 0}
_KNOWN_COMMAND = re.compile(rf"^(?:{sources._EVERYDAY})(?:\s+\S+){{0,2}}$|^[a-z][\w-]*$")
_CONTRAST = re.compile(r"\b(?:instead of|rather than|plutôt que|au lieu de|unlike|contrairement)\b", re.I)


def criterion(key: str, label: str, maximum: int, points: float | None, basis: str, why: str) -> dict:
    return {"key": key, "label": label, "max": maximum, "points": None if points is None else round(min(points, maximum), 1), "basis": basis, "why": why}


# --------------------------------------------------------------------------
# criteria
# --------------------------------------------------------------------------

def unseen(e: A.Installed | None) -> str:
    """Why Claude Code does not see a skill, "" when it does. Only its uses are known: a skill it never saw is not an unused one."""
    return "pas installé pour lui" if e is None or "claude-code" not in e.agents else e.unseen.get("claude-code", "")


def need(sk: L.Skill, usage: dict, plugin: str, declared: str, hidden: str) -> dict:
    def result(points, basis, why):
        return criterion("need", "Besoin", 25, points, basis, why)
    if declared:
        return result(NEEDS[declared][0], "déclaré", f"utilisé {NEEDS[declared][1]}")
    if not usage:
        return result(None, "inconnu", "aucune donnée d'usage : à quelle fréquence la tâche revient-elle ?")
    used = A.uses(sk.name, plugin, usage)
    count = used["count"]
    if count:
        try:
            idle = (dt.date.today() - dt.date.fromisoformat(used["last"])).days
        except ValueError:
            idle = 0
        points = 25 if count >= 10 else 22 if count >= 5 else 17 if count >= 2 else 12
        return result(points / 2 if idle > 90 else points, "mesuré", f"{count} usage(s) dans Claude Code" + (f", le dernier il y a {idle} jours" if idle > 0 else ""))
    if hidden:
        return result(None, "inconnu", f"Claude Code ne le voit pas ({hidden}), et les usages connus ne viennent que de Claude Code")
    if sk.frontmatter.get("disable-model-invocation") is True:
        return result(None, "inconnu", "appelé par son nom, et Claude Code ne compte pas ces appels : à quelle fréquence sert-il ?")
    dates = sk.skill_md.stat()
    age = int((time.time() - max(dates.st_mtime, dates.st_ctime)) / 86400)   # an archive keeps the old dates of its files
    if age < 30:
        return result(None, "inconnu", "pas encore utilisé dans Claude Code, mais écrit ou installé depuis moins d'un mois")
    return result(0 if age >= UNUSED_DAYS else NEVER, "mesuré", f"jamais utilisé dans Claude Code en {age} jours")


def _specific(sk: L.Skill) -> tuple:
    """(statements with a value, a format, a file name or the correction of a habit, statements, prohibitions)."""
    found = total = prohibitions = 0
    for rel, text, first in merge_skills._instructions(sk.root):
        for u in T.units(text, rel, first):
            total += 1
            prohibitions += bool(merge_skills.PROHIBITION.search(u.text))
            if any(not _KNOWN_COMMAND.match(f) for f in T.hard_facts(u.text)) or u.kind == "code" and "\n" in u.text.strip():
                found += 1
            elif len(T.content_set(u.text)) >= 4 and (T._NEGATION_RE.search(u.text) or _CONTRAST.search(u.text)):
                found += 1
    return found, total, prohibitions


def gain(sk: L.Skill, ev: _evidence.Evidence, knows: str) -> dict:
    def result(points, basis, why):
        return criterion("gain", "Gain", 30, points, basis, why)
    if ev.verdict in MEASURED and not ev.stale:
        size = ev.gain if isinstance(ev.gain, (int, float)) else 0
        points = MEASURED[ev.verdict] + (min(6, max(0, size) * 20) if ev.verdict == "gain" else 0)
        return result(points, "mesuré", f"benchmark{f' avec {ev.measured_with}' if ev.measured_with else ''} : {ev.verdict} ({benchmark.points(size)} points de réussite)")
    old = "" if not ev.verdict else f" ; une mesure périmée : {ev.verdict}" if ev.verdict in MEASURED else " ; un essai non concluant"
    if knows:
        return result(KNOWS[knows][0], "déclaré", KNOWS[knows][1] + old)
    found, total, _ = _specific(sk)
    points = ESTIMATE_MAX * (found / total) ** 0.5 * min(1, found / 5) if total else 0
    return result(points, "estimé", f"{found} consigne(s) sur {total} donnent une valeur, un format ou une correction, que l'agent connaît peut-être déjà" + old)


def _started(results: list) -> tuple:
    """(mean of the two success rates, what was seen, is it enough to be a measure?). A skill that never starts is right about
    every request to leave alone: these must not make up for the ones it misses."""
    m = trigger_eval.metrics(results)
    wanted, others = m["tp"] + m["fn"], m["tn"] + m["fp"]
    return ((m["tp"] / wanted if wanted else 1) + (m["tn"] / others if others else 1)) / 2, \
        f"part pour {m['tp']} des {wanted} demandes qui le concernent, se tait pour {m['tn']} des {others} autres", min(wanted, others) >= _evidence.MIN_QUERIES


def triggering(sk: L.Skill, ev: _evidence.Evidence, entries: list) -> dict:
    def result(points, basis, why):
        return criterion("triggering", "Déclenchement", 20, points, basis, why)
    if sk.frontmatter.get("disable-model-invocation") is True:
        return result(20, "mesuré", "appelé par son nom, il ne dépend pas de sa description")
    most, few = 20, ""      # too few requests are no measure, but they can lower the estimate
    if ev.trigger and " ".join(str(ev.trigger["candidates"][0].get("description")).split()) == " ".join(sk.description.split()):
        try:
            rate, seen, enough = _started(ev.trigger["candidates"][0]["results"])
            most = 20 * max(0, 2 * rate - 1)
            if enough:
                return result(most, "mesuré", seen)
            few = f" ; essai trop court, il faut {_evidence.MIN_QUERIES} demandes de chaque sorte : {seen}"
        except (KeyError, TypeError):       # written by something else
            pass
    if ev.positives and ev.negatives:
        try:
            queries = trigger_eval.read_queries(ev.folder / "evals" / "trigger_queries.json")
            rate, seen, _ = _started(trigger_eval.static_eval(sk.description, queries, [e for e in entries if e["name"] != sk.name and e["description"]]))
            return result(min(most, 16 * rate), "estimé", f"selon les mots de la description, {seen}{few}")
        except (ValueError, TypeError):
            pass
    form = lint_quality.triggering(sk)
    lost = f" ; à revoir : {form.lost[0]['reason']}" if form.lost else ""
    return result(min(most, 14 * form.score / form.max), "estimé", f"forme de la description, {form.score:g}/{form.max}{lost}{few}")


def uniqueness(rival: dict | None, compared: int) -> dict:
    def result(points, basis, why):
        return criterion("uniqueness", "Unicité", 10, points, basis, why)
    if rival is None:
        return result(10, "estimé", f"aucun skill proche parmi {compared}") if compared else result(None, "inconnu", "aucun autre skill à comparer")
    # a strong rival already weighs on the verdict (merge): do not count it twice
    return result(8 if rival["boundary"] else 4 if rival["level"] == "fort" else 7, "estimé",
                  f"proche de « {rival['name']} » à {rival['similarity']:.0%}" + (", avec une frontière déclarée" if rival["boundary"] else ""))


def cost(sk: L.Skill) -> dict:
    body, listed = L.estimate_tokens(sk.body), L.estimate_tokens(sk.description)
    silent = sk.frontmatter.get("disable-model-invocation") is True
    points = next((p for limit, p in ((2000, 6), (4000, 5), (7000, 4), (11500, 2)) if body <= limit), 0)
    points += 4 if silent or listed <= 220 else 3 if listed <= 380 else 1 if listed <= 580 else 0
    return criterion("cost", "Coût", 10, points, "mesuré", f"environ {body} tokens par usage" + ("" if silent else f", {listed} en permanence pour la description"))


def freshness(root: Path) -> dict:
    def result(points, basis, why):
        return criterion("freshness", "Fraîcheur", 5, points, basis, why)
    found, counts = sources.check(root)
    old = [f for f in found if f.code in ("R008", "R009") and f.severity == "warning"]        # an "info" only says that the file is not within reach
    if old:
        return result(1, "mesuré", f"{len(old)} source(s) à relire")
    if not counts["statements"]:
        return result(5, "estimé", "rien qui puisse se périmer vite")
    if any(f.code == "R001" for f in found):
        return result(2, "estimé", f"{counts['statements']} affirmation(s) peuvent vieillir, sans source consignée")
    return result(5 * counts["sourced"] / counts["statements"], "mesuré", f"{counts['sourced']} affirmation(s) sur {counts['statements']} ont une source récente")


# --------------------------------------------------------------------------
# verdict
# --------------------------------------------------------------------------

def rank(card: dict) -> tuple:
    """Order between two rivals: measured gain, then usage, then estimated gain."""
    by = {c["key"]: c for c in card["criteria"]}
    used = by["need"]["points"] or 0
    return by["gain"]["points"] if by["gain"]["basis"] == "mesuré" else 0, used if used > NEVER else 0, by["gain"]["points"] or 0


def assess(sk: L.Skill, entries: list, rival: dict | None, usage: dict, plugin: str = "", declared_need: str = "", knows: str = "", hidden: str = "") -> dict:
    ev, spoken = _evidence.collect(sk.root), T.language(find_conflicts.profile_text(sk))
    others = len({e["name"] for e in entries if not find_conflicts.apart(e["language"], spoken)} - {sk.name})
    criteria = [need(sk, usage, plugin, declared_need, hidden), gain(sk, ev, knows), triggering(sk, ev, entries), uniqueness(rival, others), cost(sk), freshness(sk.root)]
    known = [c for c in criteria if c["points"] is not None]

    def score(gained: float | None = None) -> int:
        """Out of 100, with the real gain replaced by `gained` points when given."""
        return round(100 * sum(c["points"] if gained is None or c["key"] != "gain" else gained for c in known) / sum(c["max"] for c in known))
    measured, (_, statements, prohibitions) = criteria[1]["basis"] == "mesuré", _specific(sk)
    paired = _evidence._table(_evidence._table(ev.benchmark, "forgeron"), "paired")
    form, why = mechanism(T.promised(sk.description))
    return {"name": sk.name, "path": str(sk.root), "score": score(), "range": [score(), score()] if measured else [score(0), score(criteria[1]["max"])], "criteria": criteria,
            "evidence": ev.to_dict(), "best_rate": max((r for r in (paired.get("target_rate"), paired.get("baseline_rate")) if isinstance(r, (int, float))), default=None),
            "other_form": f"{form} ({why})" if form in ("hook", "instructions permanentes") else "",
            "rival": rival, "statements": statements, "prohibitions": prohibitions, "scope": "", "plugin": plugin}


def conclude(card: dict, better_rival: str | None) -> dict:
    """Add verdict, reason, target and next steps to an assessment."""
    by = {c["key"]: c for c in card["criteria"]}
    g, n, name = by["gain"], by["need"], card["name"]
    measured = card["evidence"]["benchmark_verdict"] if g["basis"] == "mesuré" else None
    who = f" avec {card['evidence']['measured_with']}" if card["evidence"]["measured_with"] else ""
    target = None
    flaws = [c["why"] for c in card["criteria"] if c["points"] is not None and c["points"] < {"triggering": 7, "cost": 5, "freshness": 1.5}.get(c["key"], 0)]
    if measured == "déjà acquis":
        verdict, reason = "RETIRER", f"mesuré{who} : l'agent réussit aussi bien sans lui"
    elif measured == "régression" and (n["points"] or 0) < 15:
        verdict, reason = "RETIRER", f"mesuré{who} : il gêne l'agent"
    elif n["basis"] == "déclaré" and n["points"] == 0:
        verdict, reason = "RETIRER", "besoin ponctuel : une consigne dans la conversation suffit"
    elif n["basis"] == "mesuré" and n["points"] == 0:
        verdict, reason = "RETIRER", n["why"]
    elif measured in BROKEN:
        verdict, reason = "AMÉLIORER", BROKEN[measured].format("" if card["best_rate"] is None else f" ({card['best_rate']:.0%} de réussite au mieux)")
    elif better_rival:
        verdict, target = "FUSIONNER", better_rival
        reason = f"il répond aux mêmes demandes que « {better_rival} », plus complet ou plus utilisé"
    elif g["basis"] == "déclaré" and g["points"] == 0:
        verdict, reason = "RETIRER", "déclaré : l'agent sait déjà le faire sans lui"
    elif g["basis"] == "estimé" and g["points"] <= 6:
        verdict, reason = "MESURER D'ABORD", ("l'outil trouve peu de valeurs, de formats, de noms de fichiers ou de corrections d'habitude dans ce texte, mais "
                                              "une règle maison écrite en mots simples lui échappe : seul un essai avec et sans le skill peut trancher")
    elif flaws:
        verdict, reason = "AMÉLIORER", " ; ".join(flaws)
    else:
        verdict = "GARDER"
        reason = {"gain": f"gain mesuré{who}", "gain probable": f"gain probable{who}, à confirmer"}.get(measured or "", "pas de gros défaut dans le texte ; seule une mesure dira s'il sert")
    steps = []
    if verdict in ("FUSIONNER", "RETIRER") and card["prohibitions"]:
        steps.append(f"il contient {card['prohibitions']} interdit(s) : vérifie qu'ils existent ailleurs avant de t'en séparer")
    if verdict == "FUSIONNER":
        steps.insert(0, "simple candidat à la fusion : même demande ? même résultat attendu ? l'un remplacerait-il l'autre ? Un seul « non » : précise plutôt leur frontière")
        steps.append(f'merge_skills.py compare "{card["rival"]["path"]}" "{card["path"]}" : vérifie ce que « {name} » a de plus, reprends-le, puis retire-le')
    elif verdict == "RETIRER":
        if measured == "déjà acquis":
            steps.append("vérifie que les cas testent bien ses règles propres, pas seulement la tâche en général")
        ours = f"relis-le pour confirmer, puis install_skill.py remove {name} --all (une copie est gardée)"
        steps.append(f"il vient du plugin « {card['plugin']} » : /plugin désactive le plugin entier, pas un seul de ses skills" if card["plugin"] else
                     {"synchronisé": "il est synchronisé depuis claude.ai : désactive-le dans les réglages de claude.ai", "projet": ours, "utilisateur": ours,
                      "administrateur": "demande à l'administrateur de le retirer : c'est lui qui l'a installé"}.get(card["scope"], f"relis-le pour confirmer, puis supprime son dossier : {card['path']}"))
    else:
        if n["points"] is None:
            steps.append("demande à l'utilisateur la fréquence du besoin, puis relance avec --need")
        if by["triggering"]["points"] is not None and by["triggering"]["points"] < 12:
            steps.append("description à revoir : trigger_eval.py, puis references/description-guide.md")
        if by["freshness"]["points"] is not None and by["freshness"]["points"] < 4:
            steps.append("sources.py check : retrouve la source des affirmations qui peuvent vieillir")
        if g["basis"] != "mesuré":
            steps.append("mesure le gain : au moins 6 cas différents, avec et sans le skill, puis benchmark.py --skill")
        elif measured == "gain probable":
            steps.append("confirme le gain sur 6 cas gardés pour la fin (eval_kit.py prepare --final), puis benchmark.py --skill")
        if by["cost"]["points"] < 5:
            steps.append("déplace le détail de SKILL.md dans references/, lu seulement au besoin")
        if card["rival"] and not card["rival"]["boundary"]:
            steps.append(f"précise la frontière avec « {card['rival']['name']} » dans la description")
    return {**card, "verdict": verdict, "reason": reason, "target": target, "next": steps}


def rivals(pairs: list) -> dict:
    """{path: closest other skill} among the pairs that share a purpose."""
    out: dict = {}
    for p in sorted(pairs, key=lambda p: (p["level"] != "fort", -p["similarity"])):   # a real rival before a declared neighbour
        for me, other in (("a", "b"), ("b", "a")):
            out.setdefault(p[f"{me}_path"], {"name": p[other], "path": p[f"{other}_path"], **{k: p[k] for k in ("similarity", "level", "boundary")}})
    return out


def portfolio(installed: list, usage: dict, counts: dict | None = None) -> dict:
    """Every installed skill, the ones that need a decision first. `counts`: the uses as Claude Code counts them, with those of the tests."""
    entries, unreadable = find_conflicts.load_entries(installed)
    twins = find_conflicts.find_duplicates(entries)
    unique = list({e["name"]: e for e in reversed(entries)}.values())[::-1]
    close = find_conflicts.compare(unique)
    nearest, found, cards = rivals(close["overlaps"]), {str(e.path): e for e in installed}, {}
    for e in unique:
        try:
            card = assess(L.load_skill(e["path"]), unique, nearest.get(e["path"]), usage, e["plugin"], hidden=unseen(found[e["path"]]))
        except OSError as exc:
            unreadable.append(f"{e['name']} ({L.trouble(exc)})")
            continue
        cards[e["path"]] = {**card, "scope": e["scope"]}
    out = []
    for path, card in cards.items():
        rival = card["rival"]
        other = cards.get(rival["path"]) if rival else None
        # two skills of the same plugin are meant to work together, and the user cannot edit them
        better = (other and rival["level"] == "fort" and not (card["plugin"] and card["plugin"] == other["plugin"])
                  and (rank(other), rival["path"]) > (rank(card), path))
        out.append(conclude(card, rival["name"] if better else None))
    out.sort(key=lambda c: (ORDER.index(c["verdict"]), c["score"], c["name"]))
    return {"skills": out, "duplicates": twins, "other_language": close["other_language"], "not_compared": close["not_compared"], "unreadable": unreadable,
            "listing": {"characters": A.listing_size(installed), "hidden": {str(w): A.hidden_descriptions(installed, counts or usage, w) for w in (A.OLD_WINDOW, A.WINDOW)}}}


# --------------------------------------------------------------------------
# idea
# --------------------------------------------------------------------------

# Words are looked for in lower case, without accents.
_AGENT = r"(?:agents?|claude|codex)\b"
_FEW = r"\W+(?:\w+\W+){0,3}"
# A hook stops what the agent or git does: "block a slot in my calendar" is not for it.
_ACT = rf"(?:{_AGENT}|(?:commande|command|fichier|file|dossier|folder|secret|password|mots? de passe|env)s?\b|(?:commit|push|pouss|merg|suppr|delet|ecri|writ|modif|edit|envo|send)\w*|prod(?:uction)?\b|main\b)"
# A text can forbid words too: "forbid network access" is for a hook, "forbid jargon in our articles" for a skill.
_BANNED = (rf"\W+(?:\w+\W+){{0,4}}(?:{_AGENT}|(?:commande|command|fichier|file|dossier|folder|secret|password|mots? de passe|env|base|database|reseau|network)s?\b"
           r"|(?:commit|push|pouss|merg|suppr|delet|modif|envo|send|acces|install|deplo[iy]|download|telecharg|lancer|execut)\w*|(?:edit(?:er|ing)|run(?:ning)?|publi(?:er|sh|shing)|prod(?:uction)?|main)\b)")
# What only a command does: naming it in a few words is enough ("no force push").
_COMMAND = r"(?:push(?!\W+notif)\w*|pouss\w+|rm -|--no-verify|git (?:reset|clean|rebase|checkout)\b|npm (?:publish|install)\b|terraform (?:apply|destroy)\b|kubectl (?:apply|delete)\b)"
_RUN = r"(?:lance[rz]?|run|execute[rz]?|formate[rz]?|format|lint)\b"
_HOOK = "|".join((
    # prevented
    rf"(?<!ce qui )\b(?:bloque[rz]?|empeche[rz]?){_FEW}{_ACT}|(?:^\W*|\b(?:to|that|and|must|should) )(?:block|prevent)s?{_FEW}{_ACT}",
    rf"(?<!est )\b(?:interdi(?:re|s|t|sez)|forbids?){_BANNED}|\b(?:refuse[rzs]?|rejects?){_FEW}(?:commit|push|merg)",
    rf"\bne jamais\b|^\W*(?:never|n(?:e |['’])\w+ jamais)\b|\b{_AGENT}{_FEW}(?:jamais|never|arrete de)\b|\b(?:stop|don.t (?:let|want)|veux (?:pas|plus) que){_FEW}{_AGENT}",
    # the same, in the few words one types
    r"(?:^\W*(?:stop|no|deny|ban|avoid|block|prevent|disallow|bloque[rz]?|empeche[rz]?|interdi(?:re|s|t)|evite[rz]?|(?:ne )?(?:jamais|pas|plus)(?: de)?)|\b(?:do not|don.t) allow|\bne veux (?:pas|plus)(?: de| qu.\w+)?)"
    rf"\W+(?:[\w'’]+\W+){{0,3}}?{_COMMAND}",
    rf"\b{_AGENT}\W+(?:ne (?:doi|peu)\w+ (?:pas|plus)|(?:must|should|can)(?: ?not|n?.t)\b){_BANNED}|\b(?:nobody|no one|personne){_FEW}(?:push|pouss|merg)|\bkeep\W+(?:the )?{_AGENT}\W+from\b",
    r"^\W*prote(?:ct|ge[rz]?)\W+(?:(?:the|our|la|notre) )?(?:branche?\W+)?(?:main|master)\b",
    # imposed
    rf"\b(?:oblige[rz]?|force[rz]?){_FEW}{_AGENT}",
    # after an event, or before it
    rf"\b{_RUN}.{{0,40}}\b(?:avant|before)\W(?:de |un |le |a |the |i )?(?:commit|push|pouss)|\b(?:avant|before)\W(?:de |un |i )?(?:commit|push|pouss)\w*\W+(?:\w+\W+){{0,3}}{_RUN}",
    rf"\b(?:after|apres que|(?:every|each|chaque) (?:file|fichier)(?: que)?)\W+(?:the |l.)?{_AGENT}\W+(?:edit|writ|chang|modif|ecri|touch)\w*",
    r"\bon save\b|\b(?:(?:every|each) time|whenever|(?:chaque fois|des) que?)\W+(?:i|je?)\W+(?:save|enregistre|sauvegarde)\s*(?:,|$)",
    r"\b(?:a|apres|avant|debut de|fin de) chaque (?:commit|push|modification|ecriture|enregistrement|edition|session(?! de))\b",
    r"\b(?:after|before|on|start of|end of) (?:each|every|any) (?:file |code )?(?:commit|push|edit|change|write|save|session)\b",
    rf"\b(?:(?:every|each) time|whenever|(?:chaque fois|des) que?)\W(?:the |l.)?{_AGENT}|\b(?:quand|when)\W(?:the |l.)?{_AGENT} (?:a fini|a termine|(?:has )?finish(?:ed|es)|is done|stops)\b",
    r"\b(?:(?:every|each) time|when|whenever|quand|(?:chaque fois|des) que?)\b.{0,15}\b(?:file|fichier)\b.{0,20}\b(?:changes?|(?:is|est) (?:saved|edited|changed|modified|enregistre|modifie))\b",
    r"\b(?:(?:every|each) time|whenever|(?:chaque fois|des) que?)\W+(?:i|we|you|je?|on|tu|nous)\W+(?:edit|save|change|modif|enregistr|sauvegard|touch)\w*\W+(?:\w+\W+){0,3}(?:files?|fichiers?)\b"))
# An idea that names an access to one of these, and nothing to do with it.
_SERVICES = "bdd|database|postgres\\w*|mysql|mongodb|bigquery|snowflake|api(?! doc)|slack|jira|notion|confluence|gmail|outlook|sharepoint|airtable|trello|figma|salesforce|hubspot|sentry|stripe|gitlab|crm"
_ACCESS = (r"^\W*(?:(?:un|a) skill (?:pour|qui|to|that) )?(?:(?:permettre|laisser|autoriser|let|allow)\W+(?:\w+\W+){1,3}?)?"
           r"(?:(?:lire|lit|reads?|consulter?|interroger?|quer(?:y|ies)|search(?:es)?|chercher?|recuperer?|fetch(?:es)?|brancher|relier)(?: (?:et|and) \w+)?|(?:avoir|have|ouvrir|open|donner|give)\W(?:\w+\W+){0,3}acces+)"
           rf"\W+(?:\w+\W+){{0,4}}?(?:{_SERVICES}|(?:notre|la|ma|mon|une|google|our|my) (?:base|drive|agenda|calendar|calendrier|serveur|server))\b(?:\W+\w+){{0,3}}\W*$")
_SAME = rf"(?!{_FEW}(?:memes?|same)\b)"   # "always in the same format" describes a skill
_RULE = "une règle valable à chaque message va dans AGENTS.md ou CLAUDE.md, lus en permanence"
MECHANISMS = (
    ("rien de permanent", r"\bune seule fois\b|\bjuste cette fois\b|\bponctuel|\bone[- ]off\b|\bjust (?:this )?once\b", "besoin ponctuel : demande-le dans la conversation"),
    ("instructions permanentes", r"\b(?:reponds?|repondre|answer|reply|respond) (?:toujours|always)\b|\b(?:toujours|always) (?:repondre|answer|reply|respond)\b"
     r"|(?:^\W*|\b(?:a|dans|de|que|in|of|to|keep|limit(?:er)?) )(?:chaque|(?:toutes )?(?:les|tes)|every|each|all|your) (?:reponses?|repl(?:y|ies)|answers?)\b(?! (?:d|des|du|aux?|from|to(?! \w+ (?:line|word|sentence)))\b)"
     r"|^\W*(?:remember that|(?:souviens.toi|rappelle.toi|retiens) que?)\b", _RULE),
    ("hook", _HOOK, "ce qui doit arriver ou être empêché à coup sûr se programme (hook, CI) : un skill peut être oublié"),
    ("connecteur MCP", r"\ben direct\b|\btemps reel\b|\blive data\b|\breal[- ]time\b"
     rf"|(?<!comment )(?<!comment se )(?<!how to )\b(?:acceder|connecter|access|connect)\b[^.]{{0,60}}\b(?:{_SERVICES}|base|service|serveur|server|compte)\b|{_ACCESS}",
     "l'accès à un système extérieur passe par un connecteur ; un skill peut ensuite expliquer comment s'en servir"),
    ("sous-agent", r"\bsous-agents?\b|\bsubagents?\b|\ben parallele\b|\bin parallel\b|\bcontexte separe\b|\bseparate context\b", "un travail isolé ou en parallèle se confie à un sous-agent"),
    ("instructions permanentes", rf"^\W*(?:toujours|always)\b{_SAME}|\b(?:{_AGENT}|tu|you|il faut){_FEW}(?:toujours|always)\b{_SAME}|\bdans tous les projets\b|\bin (?:all|every) projects?\b", _RULE),
)


# Words that only insist: they would stand between the verb and what it stops.
_INSISTING = r"\b(?:a coup sur|a tout prix|sans exception|absolument|vraiment|systematiquement|totalement|completement|really|absolutely|completely|reliably|for sure|for good)\b\s*"


def mechanism(text: str) -> tuple:
    """(form, why) for an idea: a skill, unless its words ask for what a skill cannot give."""
    said = re.sub(_INSISTING, "", T.strip_accents(text.lower()))
    return next(((form, why) for form, rx, why in MECHANISMS if re.search(rx, said)), ("skill", "savoir-faire à rappeler quand la tâche se présente"))


# A hook written from memory often stops nothing: wrong tool, or an interpreter this computer does not have.
_ROOT = Path(__file__).resolve().parent.parent
_HOOK_QUESTIONS = ["Qu'est-ce qui doit être refusé, ou lancé, exactement ? Qu'est-ce qui reste permis ?", "Pour toi seul, ou pour toute l'équipe ?",
                   "Qui peut régler le serveur (protection de branche, droits) ? Lui seul arrête tout le monde, administrateurs compris si leur case est cochée."]


def hook_help() -> dict:
    """Where to start for a hook: the guide, the models to copy, and a Python that works here."""
    return {"guide": str(_ROOT / "references" / "hooks.md"), "models": sorted(str(p) for p in (_ROOT / "assets" / "hooks").glob("*")), "python": sys.executable}


# Words of any request for a skill: they say nothing about the subject.
_ASKING = set(T.tokenize("skill compétence outil agent créer faire permettre aider gérer create make build help tool want"))


def idea(text: str, installed: list) -> dict:
    """What already exists close to an idea, and whether a skill is the right form for it."""
    entries, unreadable = find_conflicts.load_entries(installed)
    index = T.TfIdf([e["text"] for e in entries])
    words = set(T.tokenize(text)) - _ASKING
    weight = {w: index.idf.get(w, index.idf and max(index.idf.values()) or 1) for w in words}
    total = math.fsum(weight.values()) or 1
    found = sorted(({"name": e["name"], "path": e["path"], "scope": e["scope"], "similarity": round(math.fsum(weight[w] for w in words & set(doc)) / total, 2)} for e, doc in zip(entries, index.docs)),
                   key=lambda c: (-c["similarity"], c["name"]))
    close = [c for c in found if c["similarity"] >= 0.2][:3]
    asked, spoken = T.request_language(text), {e["path"]: e["language"] for e in entries}
    left = [{**c, "language": spoken[c["path"]]} for c in found if c["similarity"] < 0.2 and find_conflicts.apart(spoken[c["path"]], asked)]
    form, why = mechanism(text)
    best = close[0]["similarity"] if close else 0
    advice = "AMÉLIORER L'EXISTANT" if best >= 0.6 else "AUTRE FORME" if form != "skill" else "COMPARER D'ABORD" if best >= 0.35 else "CRÉER"
    return {"idea": text, "language": asked, "advice": advice, "mechanism": form, "why": why, **({"hook": hook_help()} if form == "hook" else {}), "closest": close, "unreadable": unreadable,
            "other_language": [c["name"] for c in left], "not_compared": find_conflicts.left_out(left, dict.fromkeys(find_conflicts.SPOKEN, f"à l'idée, écrite {find_conflicts.SPOKEN[asked]}")),
            "questions": _HOOK_QUESTIONS if form == "hook" else ["Combien de fois par mois la tâche revient-elle ?", "Qu'est-ce que l'agent fait mal aujourd'hui sans aide ? Montre un exemple réel.",
                                                                 "Quelles règles, valeurs ou formats ne peut-il pas deviner ?", "Où se trouve la source de ces règles, et qui les met à jour ?"]}


# --------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------

def print_card(c: dict) -> None:
    low, high = c["range"]
    print(f"Pertinence de « {c['name']} » : {c['score']}/100{f' (entre {low} et {high} selon le gain réel, pas encore mesuré)' if low < high else ''}, avis {c['verdict']}" + (f" avec « {c['target']} »" if c["target"] else ""))
    print(f"  {c['reason'][:1].upper() + c['reason'][1:]}." + (f"\n  Autre forme à envisager, d'après sa description : {c['other_form']}." if c["other_form"] else "") + "\n")
    for x in c["criteria"]:
        value = "  ?" if x["points"] is None else f"{x['points']:>3g}"
        print(f"  {x['label']:<14}{value}/{x['max']:<3} {x['basis']:<9} {x['why']}")
    print(f"\n  Preuves : {c['evidence']['grade']} ({c['evidence']['meaning']}). Les critères inconnus ne comptent pas dans la note.")
    if c["next"]:
        print("\nPour aller plus loin :")
        for s in c["next"]:
            print(f"  · {L.plain(s)}")
    find_conflicts.print_left_out(c)


def print_portfolio(res: dict) -> None:
    listing = res["listing"]
    print(f"{len(res['skills']) + len(res['unreadable'])} skill(s) installé(s). Claude Code relit leurs noms et descriptions à chaque message : environ {listing['characters']} caractères.")
    now, older = (listing["hidden"][str(w)] for w in (A.WINDOW, A.OLD_WINDOW))
    if older:
        hidden, order = now or older, "Dans l'ordre" if now else "Si tu en utilises un, dans l'ordre"
        names = ", ".join(hidden[:8]) + (f" et {len(hidden) - 8} autres" if len(hidden) > 8 else "")
        print((f"\nPlace dépassée (estimation) : Claude Code ne montrerait plus que le nom de {names}.\n" if now else
               f"\nTout tient avec un modèle récent. Avec un modèle plus ancien, limité à 200 000 tokens (Opus 4.6, Sonnet 4.6, Haiku 4.5…), Claude Code ne montrerait plus que le nom de {names} (estimation).\n")
              + f"  Un skill sans description visible ne se déclenche presque plus. {order} : retire ceux qui ne servent pas ; passe les moins utiles en « name-only »\n"
              "  (réglage skillOverrides de ~/.claude/settings.json, sans effet sur les skills de plugins) ; raccourcis les descriptions ; en dernier, augmente skillListingBudgetFraction. À vérifier avec /skill-doctor.")
    verdict = None
    for c in res["skills"]:
        if c["verdict"] != verdict:
            verdict = c["verdict"]
            print(f"\n{verdict} ({sum(x['verdict'] == verdict for x in res['skills'])})")
        by = {x["key"]: x for x in c["criteria"]}
        used = by["need"]["why"].split(",")[0] if by["need"]["points"] is not None else "usage inconnu"
        grade = {"?": "inconnues"}.get(c["evidence"]["grade"], c["evidence"]["grade"])
        low, high = c["range"]
        print(f"  {c['score']:>3} {c['name']:<34} preuves {grade} · {used}" + (f" · entre {low} et {high}" if low != high else "") + (f" · {L.plain(c['plugin'] or c['scope'])}" if c["scope"] != "utilisateur" else ""))
        if verdict != "GARDER":
            print(f"        {c['reason']}")
        if c["other_form"]:
            print(f"        autre forme à envisager, d'après sa description : {c['other_form']}")
    find_conflicts.print_duplicates(res["duplicates"], "Installés plusieurs fois")
    find_conflicts.print_left_out(res)
    print("\nSans mesure du gain, la note n'est qu'un indice : ouvre le skill avant de le retirer ou de le fusionner.")


def print_idea(res: dict) -> None:
    print(f"Idée : {res['idea']}\n\nAvis : {res['advice']}\nForme conseillée : {res['mechanism']} ({res['why']})")
    if "hook" in res:
        start = res["hook"]
        print(f"\nPour le faire, sans créer de skill en plus :\n  · lis {L.plain(start['guide'])} : où le placer, comment le déclarer, comment prouver qu'il bloque\n"
              f"  · pars d'un modèle déjà essayé : {', '.join(L.plain(m) for m in start['models'])}\n"
              f"  · Python qui marche ici : {L.plain(start['python'])}. Un hook lancé par un programme absent n'arrête rien, sans le dire.")
    if res["closest"]:
        print("\nDéjà installé, proche de l'idée :")
        for c in res["closest"]:
            print(f"  {c['similarity']:.0%} {c['name']} · {L.plain(c['path'])}")
    find_conflicts.print_left_out(res, "Pour comparer, relance avec l'idée traduite dans cette langue.")
    print("\nÀ demander avant de décider :")
    for q in res["questions"]:
        print(f"  · {q}")


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Dit si un skill vaut la peine d'être gardé, si une idée mérite un skill, ou trie tout ce qui est installé.",
                                 epilog="Codes : 0 fait · 2 usage. Méthode et barème : references/relevance.md.")
    ap.add_argument("skill", nargs="?", help="dossier du skill à évaluer")
    ap.add_argument("--installed", action="store_true", help="trie tous les skills installés")
    ap.add_argument("--idea", help="évalue une idée avant de créer le skill")
    ap.add_argument("--need", choices=tuple(NEEDS), default="", help="fréquence du besoin, dite par l'utilisateur")
    ap.add_argument("--knows", choices=tuple(KNOWS), default="", help="l'agent sait-il déjà le faire sans le skill ? (constaté en l'essayant)")
    ap.add_argument("--roots", nargs="+", help="dossiers de skills à comparer, au lieu des skills installés")
    ap.add_argument("--usage", help="fichier d'usage de Claude Code (défaut : ~/.claude.json)")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args()
    if sum(map(bool, (args.skill, args.installed, args.idea))) != 1:
        L.die("donne un skill, ou --installed, ou --idea")
    for folder in args.roots or []:
        if not L.user_path(folder).is_dir():
            L.die(f"dossier introuvable : {folder}")
    known = {os.path.realpath(e.path): e for e in A.installed_skills()}   # the same folder reached by its path is the same skill
    installed = [known.get(os.path.realpath(e.path), e) for e in A.discover(A.custom_roots(args.roots))] if args.roots else list(known.values())
    if args.idea:
        res = idea(args.idea, installed)
        L.print_json(res) if args.json else print_idea(res)
        return 0
    counts = A.skill_usage(file=L.user_path(args.usage) if args.usage else None)
    usage = counts if args.usage else A.real_usage(counts)
    if args.installed:
        if not installed:
            L.die("aucun skill installé trouvé (essaie --roots)")
        res = portfolio(installed, usage, counts)
        L.print_json(res) if args.json else print_portfolio(res)
        return 0
    if L.find_skill_md(L.user_path(args.skill)) is None:
        L.die(f"SKILL.md introuvable dans {args.skill}")
    sk = find_conflicts.load(args.skill)
    here = known.get(os.path.realpath(sk.root))
    own = find_conflicts.chosen(sk, here.plugin if here else "")
    entries, unreadable = find_conflicts.load_entries(installed)
    entries = [e for e in entries if os.path.realpath(e["path"]) != os.path.realpath(sk.root) and e["name"] != sk.name]
    close = find_conflicts.compare([own, *entries], own["path"])
    rival = rivals(close["overlaps"]).get(own["path"])
    card = {**assess(sk, entries, rival, usage, own["plugin"], args.need, args.knows, unseen(here)), "scope": here.scope if here else "",
            "other_language": close["other_language"], "not_compared": close["not_compared"], "unreadable": unreadable}
    better = None
    if rival and rival["level"] == "fort":
        try:
            better = rival["name"] if rank(assess(L.load_skill(rival["path"]), [own, *entries], None, usage)) > rank(card) else None
        except OSError as exc:
            unreadable.append(f"{rival['name']} ({L.trouble(exc)})")
    res = conclude(card, better)
    L.print_json(res) if args.json else print_card(res)
    return 0


if __name__ == "__main__":
    L.run(main)
