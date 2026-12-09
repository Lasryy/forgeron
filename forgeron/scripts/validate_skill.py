#!/usr/bin/env python3
"""Validate an Agent Skill folder against the agentskills.io spec and Anthropic rules.

Checks the frontmatter (fields, name, description, compatibility, metadata),
the body (length, tokens, placeholders, agent-specific syntax), files
(links, anchors, orphans, nested SKILL.md, paths, encoding, size, symlinks).

Exit codes: 0 valid, 1 errors found, 2 usage error, 3 warnings with --strict.

Examples:
  python3 validate_skill.py path/to/my-skill
  python3 validate_skill.py path/to/my-skill --profile claude-code --strict
  python3 validate_skill.py path/to/my-skill --json
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _skilllib as L  # noqa: E402

E, W, I = "error", "warning", "info"

CC_SYNTAX_RE = re.compile(r"\$ARGUMENTS\b|\$\{CLAUDE_[A-Z_]+\}|(?:^|\s)!`[^`\n]+`|^```!", re.M)
ABS_PATH_RE = re.compile(r"(?<![\w.~])(/Users/[^\s`)'\"]+|/home/[^\s`)'\"]+|[A-Z]:\\\\?[^\s`)'\"]+)")
BACKSLASH_PATH_RE = re.compile(r"\b(?:scripts|references|assets)\\[\w.\\-]+")
SCRIPT_MENTION_RE = re.compile(r"(?:(?<![\w$/.-])|(?<=\$FORGERON/)|(?<=_DIR\}/))((?:scripts|references|assets)/[\w./-]*[\w-]\.\w+)")
BARE_SCRIPT_CALL_RE = re.compile(r"^\s*(?:\./)?scripts/[\w.-]+\.(py|js|ts|rb)\b", re.M)
AUX_FILES = re.compile(r"^(README|INSTALL|INSTALLATION|QUICK_?REFERENCE|CONTRIBUTING)(\.\w+)?$", re.I)
ORPHAN_EXEMPT = re.compile(r"^(SKILL\.md|LICEN[CS]E(\.\w+)?|CHANGELOG(\.\w+)?|NOTICE(\.\w+)?|evals/.*|agents/openai\.ya?ml|\.gitignore)$", re.I)


def check_frontmatter(sk: L.Skill, profile: str, out: list) -> None:
    fm = sk.frontmatter
    f = "SKILL.md"
    if not sk.frontmatter_found:
        out.append(L.Finding("E003", E, "frontmatter absent : SKILL.md doit commencer par « --- » sur la ligne 1", f, 1,
                             "Ajoute un bloc --- name: … description: … --- en tête du fichier."))
        return
    if sk.frontmatter_error:
        out.append(L.Finding("E004", E, f"YAML invalide : {sk.frontmatter_error.message}", f, sk.frontmatter_error.line,
                             "Dans Claude Code, un skill au YAML invalide se charge sans description et ne se déclenche plus seul."))
        return
    # unknown keys
    allowed = set(L.STANDARD_FIELDS)
    for key in fm:
        if key in allowed:
            continue
        if profile == "portable":
            where = "Claude Code" if key in L.CLAUDE_CODE_FIELDS else ("Cursor" if key in L.OTHER_AGENT_FIELDS else "aucun agent connu")
            out.append(L.Finding("E034", E, f"champ « {key} » hors standard (reconnu par : {where})", f, None,
                                 "claude.ai, l'API et le packager d'Anthropic refusent tout champ hors des 6 standards. "
                                 "Retire-le, déplace-le dans metadata, ou valide avec --profile claude-code."))
        elif key not in L.CLAUDE_CODE_FIELDS and key not in L.OTHER_AGENT_FIELDS:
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
        if re.search(r"<[^>]*>", name):
            out.append(L.Finding("E015", E, "balise XML dans « name »", f))
        for w in L.RESERVED_WORDS:
            if w in name.lower():
                out.append(L.Finding("E013", E, f"« name » contient le mot réservé « {w} »", f, None,
                                     "Anthropic refuse « anthropic » et « claude » dans name."))
        if name != sk.root.name:
            out.append(L.Finding("E014", E, f"« name » ({name}) diffère du nom du dossier ({sk.root.name})", f, None,
                                 "Le standard et Cursor exigent l'égalité ; renomme l'un ou l'autre."))
        if profile == "claude-code" and name in L.CLAUDE_RESERVED_DIRS:
            out.append(L.Finding("E016", E, f"« {name} » est un nom de dossier réservé par Claude Code (le skill ne se chargera pas)", f))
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
            for k, v in meta.items():
                if not isinstance(v, str):
                    out.append(L.Finding("E031", E, f"metadata.{k} doit être une chaîne (valeur actuelle : {v!r})", f, None,
                                         f"Mets la valeur entre guillemets : {k}: \"{v}\"."))
            ver = meta.get("version")
            if isinstance(ver, str) and not re.match(r"^\d+\.\d+\.\d+([-+][\w.-]+)?$", ver):
                out.append(L.Finding("W036", W, f"metadata.version « {ver} » n'est pas au format semver X.Y.Z", f))
    at = fm.get("allowed-tools")
    if at is not None:
        if isinstance(at, list):
            sev = E if profile == "portable" else W
            out.append(L.Finding("E033" if sev == E else "W033", sev, "« allowed-tools » est une liste ; le standard attend une chaîne séparée par des espaces", f, None,
                                 "Écris : allowed-tools: Read Grep Bash(git:*)"))
        elif not isinstance(at, str):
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
    for m in L.PLACEHOLDER_RE.finditer(sk.raw):
        line = sk.raw[: m.start()].count("\n") + 1
        out.append(L.Finding("E090", E, f"marqueur de gabarit non rempli « {m.group(0)}… »", f, line,
                             "Remplace chaque [À COMPLÉTER …] par le contenu réel avant de livrer."))
        break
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
    for m in BARE_SCRIPT_CALL_RE.finditer(body):
        line = body[: m.start()].count("\n") + sk.body_start_line
        out.append(L.Finding("W069", W, "script appelé sans interpréteur", f, line,
                             "Écris « python3 scripts/x.py » : certains empaqueteurs retirent le bit exécutable."))


def _resolve(root: Path, base_dir: Path, target: str) -> Path:
    t = target.split("#", 1)[0].split("?", 1)[0]
    from urllib.parse import unquote
    t = unquote(t)
    cand = (base_dir / t)
    if not cand.exists():
        alt = root / t
        if alt.exists():
            return alt
    return cand


def check_files(sk: L.Skill, profile: str, out: list) -> None:
    root = sk.root
    files = L.iter_skill_files(root)
    rels = {r for r, _ in files}
    total = 0
    md_texts: dict = {}
    for rel, p in files:
        if p.is_symlink():
            target = p.resolve()
            try:
                target.relative_to(root)
                out.append(L.Finding("W071", W, "lien symbolique (non conservé par tous les empaqueteurs)", rel))
            except ValueError:
                out.append(L.Finding("E068", E, f"lien symbolique qui sort du skill → {target}", rel))
            continue
        try:
            total += p.stat().st_size
        except OSError:
            pass
        name = Path(rel).name
        if name == "SKILL.md" and rel != "SKILL.md":
            out.append(L.Finding("W067", W, "SKILL.md imbriqué : Cursor (et d'autres) le chargeront comme un skill séparé", rel, None,
                                 "Renomme-le (ex. exemple-skill.md) s'il s'agit d'un exemple ou d'un gabarit."))
        if "/" not in rel and AUX_FILES.match(name):
            out.append(L.Finding("W068", W, f"{name} dans le skill : inutile pour l'agent", rel, None,
                                 "Mets la documentation humaine hors du dossier du skill (ou exclue de l'archive)."))
        if "\\" in rel or re.search(r"[<>:\"|?*]", rel):
            out.append(L.Finding("W072", W, "nom de fichier non portable (Windows)", rel))
        if p.suffix.lower() == ".md":
            txt = L.read_text(p)
            if txt is None:
                out.append(L.Finding("E002", E, "fichier Markdown non UTF-8", rel))
                continue
            md_texts[rel] = txt
    if total > L.UPLOAD_MAX_BYTES:
        out.append(L.Finding("E070", E, f"taille totale {total / 1e6:.1f} Mo (> 30 Mo, limite d'upload claude.ai/API)", ""))
    # links & anchors (SKILL.md and every markdown file)
    linked_from_skill = set()
    broken: set = set()
    slugs_cache: dict = {}
    for rel, txt in md_texts.items():
        base_dir = (root / rel).parent
        content = sk.body if rel == "SKILL.md" else txt
        offset = sk.body_start_line - 1 if rel == "SKILL.md" else 0
        if rel.startswith("references/examples/") or rel.startswith("assets/"):
            continue  # illustrative content describing other skills
        for no, target in L.extract_links(content):
            if target.startswith("#"):
                anchor = target[1:]
                if anchor and anchor not in slugs_cache.setdefault(rel, L.heading_slugs(txt)):
                    out.append(L.Finding("W060", W, f"ancre introuvable « {target} »", rel, no + offset))
                continue
            if "\\" in target:
                out.append(L.Finding("E062", E, f"lien avec « \\ » : {target}", rel, no + offset))
                continue
            if target.startswith("/"):
                out.append(L.Finding("W061", W, f"lien absolu : {target}", rel, no + offset))
                continue
            resolved = _resolve(root, base_dir, target)
            if not resolved.exists():
                broken.add(target.split("#", 1)[0])
                out.append(L.Finding("E060", E, f"lien cassé : {target}", rel, no + offset, "Corrige le chemin (relatif à la racine du skill) ou crée le fichier."))
                continue
            try:
                rel_target = resolved.resolve().relative_to(root).as_posix()
            except ValueError:
                out.append(L.Finding("W063", W, f"lien vers un fichier hors du skill : {target}", rel, no + offset))
                continue
            if rel == "SKILL.md":
                linked_from_skill.add(rel_target)
            if "#" in target and resolved.suffix == ".md":
                anchor = target.split("#", 1)[1]
                from urllib.parse import unquote
                anchor = unquote(anchor)
                tgt_txt = md_texts.get(rel_target) or L.read_text(resolved) or ""
                if anchor and anchor not in slugs_cache.setdefault(rel_target, L.heading_slugs(tgt_txt)):
                    out.append(L.Finding("W060", W, f"ancre introuvable « #{anchor} » dans {rel_target}", rel, no + offset))
    # inline mentions of skill paths in SKILL.md
    for m in SCRIPT_MENTION_RE.finditer(sk.body):
        target = m.group(1)
        if any(c in target for c in "<>{}*[]") or target.endswith("/") or target in broken:
            continue
        if not (root / target).exists():
            line = sk.body[: m.start()].count("\n") + sk.body_start_line
            out.append(L.Finding("W074", W, f"fichier mentionné introuvable : {target}", "SKILL.md", line,
                                 "Crée le fichier ou corrige le chemin ; ignore cet avertissement si le chemin n'est qu'un exemple."))
    # reference depth: md linked from a level-1 reference but not from SKILL.md
    for rel in sorted(linked_from_skill):
        txt = md_texts.get(rel)
        if txt is None or rel.startswith("references/examples/"):
            continue
        for no, target in L.extract_links(txt):
            if target.startswith("#"):
                continue
            resolved = _resolve(root, (root / rel).parent, target)
            try:
                rt = resolved.resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                continue
            if rt.endswith(".md") and rt != "SKILL.md" and rt not in linked_from_skill and resolved.exists():
                out.append(L.Finding("W064", W, f"référence de 2e niveau : {rt} n'est lié que depuis {rel}", rel, no,
                                     "Lie-le directement depuis SKILL.md : les fichiers atteints au 2e niveau sont souvent lus partiellement."))
    # long references need a TOC
    for rel, txt in md_texts.items():
        if rel == "SKILL.md":
            continue
        n = txt.count("\n") + 1
        if n > L.TOC_THRESHOLD_LINES and not L.has_toc(txt):
            out.append(L.Finding("W065", W, f"{n} lignes sans sommaire", rel, None,
                                 "Ajoute un « ## Sommaire » en tête : l'agent voit tout le contenu disponible même en lecture partielle."))
    # orphans
    corpus = [sk.raw] + [t for r, t in md_texts.items() if r != "SKILL.md"]
    for rel, p in files:
        if p.suffix.lower() in L.CODE_EXTENSIONS:
            t = L.read_text(p)
            if t:
                corpus.append(t)
    blob = "\n".join(corpus)
    for rel, p in files:
        if ORPHAN_EXEMPT.match(rel) or p.is_symlink() or Path(rel).name == "SKILL.md" or ("/" not in rel and AUX_FILES.match(Path(rel).name)):
            continue
        name = Path(rel).name
        stem = Path(rel).stem
        parents = [Path(rel).parents[i].as_posix() for i in range(len(Path(rel).parents) - 1)]
        deep_parents = [d for d in parents if d.count("/") >= 1]
        referenced = (rel in blob or name in blob
                      or any((d + "/") in blob for d in deep_parents)
                      or (p.suffix == ".py" and re.search(rf"\bimport\s+{re.escape(stem)}\b|\bfrom\s+{re.escape(stem)}\s+import\b", blob)))
        if not referenced:
            out.append(L.Finding("W066", W, "fichier orphelin : jamais mentionné dans SKILL.md, une référence ou un script", rel, None,
                                 "Lie-le depuis SKILL.md avec le moment où le lire, ou supprime-le."))


def validate(path: str | Path, profile: str = "portable") -> tuple:
    """Return (skill, findings)."""
    sk = L.load_skill(path)
    out: list = []
    if not sk.root.exists():
        out.append(L.Finding("E000", E, f"dossier introuvable : {path}", ""))
        return sk, out
    if not sk.skill_md.exists():
        out.append(L.Finding("E001", E, "SKILL.md introuvable", str(sk.root), None, "Le fichier doit s'appeler exactement SKILL.md (majuscules)."))
        return sk, out
    if sk.skill_md.name != "SKILL.md":
        out.append(L.Finding("E001", E, f"le fichier s'appelle {sk.skill_md.name} : il doit s'appeler exactement SKILL.md", sk.skill_md.name))
    if sk.decode_error:
        out.append(L.Finding("E002", E, f"SKILL.md n'est pas en UTF-8 ({sk.decode_error})", "SKILL.md"))
    if sk.has_bom:
        out.append(L.Finding("W040", W, "SKILL.md commence par un BOM UTF-8 : le frontmatter peut ne pas être reconnu", "SKILL.md", 1,
                             "Enregistre le fichier en UTF-8 sans BOM."))
    if sk.has_crlf:
        out.append(L.Finding("W041", W, "fins de ligne Windows (CRLF)", "SKILL.md", None, "Convertis en LF."))
    check_frontmatter(sk, profile, out)
    check_body(sk, profile, out)
    check_files(sk, profile, out)
    return sk, out


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Valide un dossier de skill (spec agentskills.io + règles Anthropic).",
        epilog="Codes de sortie : 0 valide · 1 erreurs · 2 usage · 3 avertissements avec --strict.",
    )
    ap.add_argument("skill", help="dossier du skill (ou chemin de son SKILL.md)")
    ap.add_argument("--profile", choices=("portable", "claude-code"), default="portable",
                    help="portable : 6 champs du standard (défaut) ; claude-code : accepte les champs propres à Claude Code")
    ap.add_argument("--strict", action="store_true", help="code 3 si des avertissements subsistent")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--quiet", action="store_true", help="n'affiche que le verdict")
    args = ap.parse_args()

    if not Path(args.skill).expanduser().exists():
        L.die(f"chemin introuvable : {args.skill}")
    sk, findings = validate(args.skill, args.profile)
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
    sys.exit(main())
