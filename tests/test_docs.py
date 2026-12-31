"""The guides only mention scripts, options, codes and links that exist, and say what the scripts really do."""
from __future__ import annotations

import argparse
import importlib
import re
import unittest
from unittest import mock
from urllib.parse import urlsplit

from helpers import REPO, SCRIPTS, SKILL, TempCase, make_skill, run_script, write, write_json
import _agents
import _skilllib as L
import relevance
import sources

GUIDES = [SKILL / "SKILL.md", *sorted((SKILL / "references").rglob("*.md"))]
PAGES = [*GUIDES, *sorted(REPO.glob("README*.md"))]
PUBLIC = {p.name for p in SCRIPTS.glob("*.py") if not p.name.startswith("_")}


def parser_of(script: str) -> argparse.ArgumentParser:
    """The argparse parser of a script, caught just before it reads the command line."""
    caught = []

    def catch(self, *args, **kwargs):
        caught.append(self)
        raise SystemExit(0)
    with mock.patch.object(argparse.ArgumentParser, "parse_args", catch):
        try:
            importlib.import_module(script[:-3]).main()
        except SystemExit:
            pass
    return caught[0]


def options_of(parser: argparse.ArgumentParser) -> tuple:
    """(options of the script itself, {subcommand: its options})."""
    own, commands = set(), {}
    for action in parser._actions:
        own.update(action.option_strings)
        if isinstance(action, argparse._SubParsersAction):
            commands = {name: options_of(sub)[0] for name, sub in action.choices.items()}
    return own, commands


def commands_in(text: str):
    """(line number, script, arguments) of every command written in a guide, in a block or between backquotes."""
    for n, line in enumerate(text.split("\n"), 1):
        spans = re.findall(r"`([^`]+)`", line) if "`" in line else [line]
        for span in spans:
            for m in re.finditer(r"(?:(?:\$FORGERON|forgeron)/scripts/|(?<![\w/.]))([a-z_]+\.py)\"?((?:\s+[^|#`]*)?)", span):
                if m.group(1) in PUBLIC:
                    yield n, m.group(1), m.group(2).split()


def slug(title: str) -> str:
    """Anchor GitHub gives to a heading."""
    return re.sub(r"[^\w\- ]", "", re.sub(r"`|\*", "", title).strip().lower()).replace(" ", "-")


def anchors_of(text: str) -> set:
    return {slug(m.group(1)) for m in re.finditer(r"(?m)^#{1,6}\s+(.+?)\s*$", re.sub(r"(?ms)^```.*?^```", "", text))}


def unknown_options(text: str) -> list:
    """(line number, script, option) of every option written in a text that the script does not accept."""
    bad = []
    for n, script, args in commands_in(text):
        own, commands = options_of(parser_of(script))
        sub = next((a for a in args if a in commands), None)
        allowed = own | (commands[sub] if sub else set().union(*commands.values()) if commands else set())
        for a in args:
            option = re.match(r"--[a-z][a-z-]*", a.strip("[]()«».,;:"))
            if option and option.group() not in allowed:
                bad.append((n, script, option.group()))
    return bad


def unknown_codes(text: str) -> set:
    source = "\n".join(L.read_text(p) or "" for p in SCRIPTS.glob("*.py"))
    return {code for code in re.findall(r"\b[EWISMRT]\d{3}\b", text) if code not in source}


class Guides(unittest.TestCase):
    def test_commands_and_options_exist(self):
        for page in PAGES:
            with self.subTest(page=page.name):
                self.assertEqual(unknown_options(L.read_text(page) or ""), [])

    def test_scripts_named_after_forgeron_exist(self):
        for page in PAGES:
            for name in re.findall(r"\$FORGERON/scripts/([\w.]+)", L.read_text(page) or ""):
                with self.subTest(page=page.name):
                    self.assertTrue(name == "x.py" or (SCRIPTS / name).is_file(), name)

    def test_codes_exist(self):
        for page in PAGES:
            with self.subTest(page=page.name):
                self.assertEqual(unknown_codes(L.read_text(page) or ""), set())

    def test_links_and_anchors_lead_somewhere(self):
        for page in PAGES:
            text = re.sub(r"(?ms)^```.*?^```", "", L.read_text(page) or "")
            for target in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`]*`", "", text)):
                if re.match(r"[a-z]+:", target):
                    continue
                path, _, anchor = target.partition("#")
                file = (page.parent / path).resolve() if path else page
                with self.subTest(page=page.name, link=target):
                    self.assertTrue(file.exists(), "missing file")
                    if anchor and file.suffix == ".md":
                        self.assertIn(anchor, anchors_of(L.read_text(file) or ""))

    def test_every_guide_is_linked_from_the_skill(self):
        body = L.read_text(SKILL / "SKILL.md") or ""
        for guide in GUIDES[1:]:
            with self.subTest(guide=guide.name):
                folder, name = guide.relative_to(SKILL).as_posix().rsplit("/", 1)
                self.assertTrue(f"{folder}/{name}" in body or f"`{folder}/`" in body, "neither the guide nor its folder is named")


class Advice(TempCase):
    """What the guides tell to write, measured by what the scripts and the agents do with it."""

    def said(self, guide: str, words: str) -> str:
        """The line of a guide that holds these words."""
        return next(line for line in (L.read_text(SKILL / guide) or "").split("\n") if words in line)

    def test_a_frontier_to_fill_in_names_the_neighbour(self):
        """Without the name, find_conflicts.py has to guess who is meant."""
        for page in [*PAGES, *sorted((SKILL / "assets/templates").rglob("*.md"))]:
            for formula, after in re.findall(r"((?:Pas pour|Not for) \[[^\]]+\])(.{0,8})", L.read_text(page) or ""):
                with self.subTest(page=page.name, formula=formula):
                    self.assertRegex(after, r"^ \((?:voir|see) \[")

    def test_a_script_of_a_skill_runs_from_the_project_by_its_full_path(self):
        """In the folder of the skill, "git diff" sees no repository; from the project, a relative path finds no script."""
        for page in PAGES:
            with self.subTest(page=page.name):
                self.assertNotRegex(L.read_text(page) or "", r"python3? scripts/|[Ll]ance.{0,40}depuis le dossier du skill")

    def test_the_start_of_a_description_has_one_length(self):
        self.assertEqual({n for page in PAGES for n in re.findall(r"(\d+) premiers(?! tokens)", L.read_text(page) or "")}, {"100"})

    def test_the_examples_of_requests_follow_the_rule_they_illustrate(self):
        """A request on another subject always passes: eval_kit.py asks for a neighbour (T022)."""
        root = make_skill(self.tmp, "edit-spreadsheets", "Modifie des classeurs Excel (.xlsx) : ajoute des colonnes, des formules et des totaux, calcule des marges en %. "
                          "À utiliser quand l'utilisateur envoie un tableau .xlsx, demande une colonne, une marge ou un total.")
        write(root / "evals/trigger_queries.json", re.search(r"```json\n(.+?)```", L.read_text(SKILL / "references/description-guide.md") or "", re.S)[1])
        self.assertNotIn("T022", run_script("eval_kit.py", "check", root).stdout)

    def test_the_table_of_folders_says_what_the_code_reads(self):
        """`.agents` stands for this folder of the project and of the home directory, or of the project alone when the cell says so."""
        known = [*_agents._folders(user=True), *_agents._folders(user=False)]
        for key, agent in _agents.AGENTS.items():
            row = next(cells for cells in (line.split("|") for line in (L.read_text(SKILL / "references/platforms.md") or "").split("\n") if line.startswith("|"))
                       if agent.label.split(" / ")[0] in cells[1] and ("terminal" in agent.label) == ("terminal" in cells[1]))
            told = {folder.rstrip("/") for folder in re.findall(r"`(\S+/skills/?)`", "|".join(row))}
            for folder, project_only in re.findall(r"`(\.\w+)`( dans un projet)?", row[4]):
                told |= {f"{folder}/skills"} | (set() if project_only else {f"~/{folder}/skills"})
            with self.subTest(agent=key):
                self.assertEqual(told, {folder for folder in known if key in _agents.readers(folder)} | {folder for k, folder in _agents.ADMIN_DIRS if k == key == "codex"})

    def test_the_guide_names_every_site_that_gets_a_package_name(self):
        """Who has private names must know where they go before using --online."""
        root = make_skill(self.tmp)
        write_json(root / "sources.json", {"schema": 1, "sources": [
            {"id": key, "title": key, "kind": "registry", "locator": "essai", "consulted": "2026-12-31", "version": "1.0", "package": f"{key}:{'groupe:' * (key == 'maven')}outil"} for key in sources.REGISTRIES]})
        asked = []

        def fetcher(url, **_):
            asked.append(urlsplit(url).netloc)
            raise sources.FetchError("coupé")
        sources.check_online(root, fetcher)
        names = {"pypi.org": "PyPI", "registry.npmjs.org": "npm", "crates.io": "crates.io", "rubygems.org": "RubyGems", "proxy.golang.org": "Go", "api.deps.dev": "deps.dev", "api.github.com": "GitHub"}
        self.assertEqual({names.get(site, site) for site in asked}, set(names.values()))
        for name in [*names.values(), "`package`"]:
            self.assertIn(name, self.said("references/sourcing.md", "**Ce qui part sur le réseau**"))

    def test_the_table_of_audit_codes_is_the_one_of_the_tool(self):
        self.assertIn(run_script("security_audit.py", "--rules").stdout.strip(), L.read_text(SKILL / "references/security.md") or "")

    def test_the_skill_names_every_answer_of_compare_and_relevance(self):
        compare = re.findall(r'return "([A-ZÀÉ ]+)", ', L.read_text(SCRIPTS / "merge_skills.py") or "")
        self.assertIn("À DÉCIDER", compare)
        for answers, line in ((compare, "merge_skills.py compare A B"), (relevance.ORDER, "L'avis est")):
            for answer in set(answers):
                with self.subTest(answer=answer):
                    self.assertIn(answer.split()[-1].lower(), self.said("SKILL.md", line).lower())


class Sources(unittest.TestCase):
    """Forgeron keeps for itself the rule it teaches in sourcing.md."""

    def test_every_statement_has_a_source(self):
        found = [f for f in sources.check(SKILL)[0] if f.code != "R008"]   # the calendar alone makes a source old
        self.assertEqual([f"{f.code} {f.location()} {f.message}" for f in found], [])

    def test_an_anchor_only_covers_what_the_tests_of_the_scripts_prove(self):
        """An anchor stops the check of the values one by one: a page read once does not deserve it."""
        ledger = sources.load_ledger(SKILL)
        proven = {s["id"] for s in ledger["sources"] if s["locator"].startswith("tests/")}
        self.assertEqual([f["where"] for f in ledger["facts"] if "#" in f["where"] and not {*f["sources"]} <= proven], [])


if __name__ == "__main__":
    unittest.main()
