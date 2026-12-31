"""import_rules.py: existing rules, commands and prompts, and which of them deserve a skill."""
from __future__ import annotations

import json
import re
import time
import unittest
from unittest import mock

from helpers import TempCase, run_script, write
import _skilllib as L
import import_rules
import validate_skill as V

FILES = {
    "AGENTS.md": """# Projet

- Réponds en français.
- Lance `npm test` avant de proposer un commit.

## Publier une version

1. Mets à jour `CHANGELOG.md` à partir des pull requests fusionnées depuis le dernier tag.
2. Change `version` dans `package.json`, jamais dans `package-lock.json`.
3. Crée le tag `vX.Y.Z` sur `main`, puis lance `npm run release`.
4. Vérifie que la page des versions montre les bons fichiers.
5. Préviens le canal `#sorties` avec les trois nouveautés les plus visibles.

## Style

Phrases courtes.
""",
    "CLAUDE.md": "@AGENTS.md\n",
    ".cursor/rules/always.mdc": "---\ndescription:\nglobs:\nalwaysApply: true\n---\n\n- Pas de `console.log` dans le code livré.\n",
    ".cursor/rules/react.mdc": "---\ndescription:\nglobs: src/**/*.tsx, src/**/*.jsx\nalwaysApply: false\n---\n\n# Composants\n\n- Un composant par fichier.\n- Les props ont un type `XxxProps`.\n",
    ".cursor/rules/release-notes.mdc": "---\ndescription: How we write release notes from merged pull requests\nalwaysApply: false\n---\n\nGroup the changes by type. Cite the pull request number.\n",
    ".claude/commands/deploy.md": "---\ndescription: Deploy the site to production\nargument-hint: \"[version]\"\nallowed-tools: Bash(npm:*)\n---\n\nDeploy version $ARGUMENTS.\n\nState: !`git status --short`\n\n1. Run `npm run build`.\n2. Run `npm run deploy`.\n",
    ".github/copilot-instructions.md": "Use tabs.\n",
    ".github/instructions/sql.instructions.md": "---\napplyTo: \"**/*.sql\"\n---\n\nMots-clés SQL en majuscules et une colonne par ligne.\n",
    ".github/prompts/review.prompt.md": "---\ndescription: Review a pull request against our checklist\nmode: agent\n---\n\nCheck the tests, the names and the error messages.\n",
    ".gemini/commands/plan.toml": 'description = "Plan a change before coding"\nprompt = """\nWrite a plan with the files to change.\nRequest: {{args}}\n"""\n',
    "node_modules/x/AGENTS.md": "# Pas à nous\n",
    "README.md": "# Projet\n",
}


class ImportCase(TempCase):
    def setUp(self):
        super().setUp()
        self.project = self.tmp / "project"
        for rel, text in FILES.items():
            write(self.project / rel, text)

    def run_it(self, *args, code=0):
        out = run_script("import_rules.py", *args, "--json")
        self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return json.loads(out.stdout) if out.stdout.startswith("{") else out

    def draft(self, rel, *args, code=0):
        return self.run_it("draft", self.project / rel, "--out", self.tmp / "skills", *args, code=code)

    def text(self, name):
        return (self.tmp / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


class Scan(ImportCase):
    def test_each_file_gets_the_right_advice(self):
        res = self.run_it("scan", self.project)
        self.assertEqual({f["path"]: f["advice"] for f in res["files"]}, {
            "AGENTS.md": "garder", "CLAUDE.md": "garder", ".cursor/rules/always.mdc": "garder", ".github/copilot-instructions.md": "garder",
            ".cursor/rules/react.mdc": "skill", ".cursor/rules/release-notes.mdc": "skill", ".github/instructions/sql.instructions.md": "skill",
            ".claude/commands/deploy.md": "skill", ".github/prompts/review.prompt.md": "skill", ".gemini/commands/plan.toml": "skill"})

    def test_procedure_inside_permanent_instructions_is_pointed_out(self):
        agents = next(f for f in self.run_it("scan", self.project)["files"] if f["path"] == "AGENTS.md")
        self.assertEqual([(s["title"], s["line"]) for s in agents["sections"]], [("Publier une version", 6)])

    def candidates(self, body):
        """(sections proposed as a skill, sections left because they describe the project) of an AGENTS.md."""
        write(self.project / "AGENTS.md", body)
        row = next(f for f in self.run_it("scan", self.project)["files"] if f["path"] == "AGENTS.md")
        return [s["title"] for s in row["sections"]], [s["title"] for s in row["descriptive"]]

    STEPS = "\n\n1. Un.\n2. Deux.\n3. Trois.\n\n"

    def test_section_that_describes_the_project_is_not_proposed(self):
        for title in ("Overview", "Project structure", "Repository Layout", "Tech stack", "Architecture Boundaries", "About this project", "Vue d'ensemble", "Organisation du dépôt", "Structure", "Monorepo structure", "Repository Map"):
            with self.subTest(title=title):
                self.assertEqual(self.candidates(f"# P\n\n## {title}{self.STEPS}"), ([], [title]))
        for title in ("Architecture Decision Records", "Release overview", "Structure d'un commit", "What to know about data", "Tests"):
            with self.subTest(title=title):
                self.assertEqual(self.candidates(f"# P\n\n## {title}{self.STEPS}"), ([title], []))

    def test_what_is_under_a_description_is_part_of_it(self):
        body = f"# Overview\n\n## Architecture\n\nTexte.\n\n### Flux{self.STEPS}### Publier{self.STEPS}## Tests{self.STEPS}"
        self.assertEqual(self.candidates(body), (["Publier", "Tests"], ["Flux"]))

    def test_short_or_plain_description_needs_no_explanation(self):
        self.assertEqual(self.candidates("# P\n\n## Architecture\n\n" + "Un serveur et une base de données. " * 40), ([], []))

    def test_public_is_not_a_word_of_procedure(self):
        text = "Garde les noms et les arguments des fonctions exportées. " * 20
        self.assertEqual(self.candidates(f"# P\n\n## Stable public interfaces\n\n{text}\n\n## Interfaces publiques\n\n{text}\n\n## Publication\n\n{text}")[0], ["Publication"])

    def test_reason_is_given_in_one_line(self):
        write(self.project / "AGENTS.md", f"# P\n\n## Architecture{self.STEPS}## Stack{self.STEPS}")
        lines = [line for line in run_script("import_rules.py", "scan", self.project).stdout.splitlines() if "« Architecture »" in line or "« Stack »" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("description du projet", lines[0])

    def test_permanent_cost_is_measured(self):
        self.assertGreater(self.run_it("scan", self.project)["permanent_tokens"], 100)

    def test_command_with_side_effects_is_called_by_hand(self):
        files = {f["path"]: f for f in self.run_it("scan", self.project)["files"]}
        self.assertIn("disable-model-invocation", files[".claude/commands/deploy.md"]["why"])
        self.assertNotIn("disable-model-invocation", files[".github/prompts/review.prompt.md"]["why"])

    def test_nothing_to_import(self):
        (self.tmp / "empty").mkdir()
        self.assertEqual(self.run_it("scan", self.tmp / "empty")["files"], [])
        self.run_it("scan", self.tmp / "absent", code=2)

    def test_file_that_cannot_be_read_is_named_and_hides_no_other(self):
        before = self.run_it("scan", self.project)["files"]
        for encoding in ("cp1252", "utf-16"):
            with self.subTest(encoding=encoding):
                (self.project / ".windsurfrules").write_bytes("Demande l'accord de l'équipe.\n".encode(encoding))
                res = self.run_it("scan", self.project)
                self.assertEqual((res["files"], res["unread"]), (before, [".windsurfrules"]))
                self.assertIn("Pas lu, donc pas compté : .windsurfrules. ", run_script("import_rules.py", "scan", self.project).stdout)
        alone = self.tmp / "alone"
        alone.mkdir()
        (alone / "CLAUDE.md").write_bytes("Réponds en français.\n".encode("cp1252"))
        self.assertRegex(run_script("import_rules.py", "scan", alone).stdout, r"^Pas lu, donc pas compté : CLAUDE\.md\. .*\n$")

    def test_a_crafted_file_takes_no_time(self):
        start = time.process_time()
        for name, text in (("x.md", "\n" * 50000), ("x.md", "!{" * 25000), ("x.md", "!{ {{a}} " * 10000), ("x.md", "!{" + "{{a}}" * 10000), ("x.md", "!{{{" * 15000), ("x.md", "${input:" * 10000), ("x.md", f"---\nglobs: a{' ' * 50000}b\n---\n"), ("x.md", f"---\nglobs: a{',' * 50000}\n---\n"),
                           ("x.md", "---\nglobs:\n" + "- a\n" * 50000 + "---\n"), ("x.toml", 'prompt = "x\n' * 5000), ("x.toml", 'prompt = """x\n' * 5000)):
            settings, body = import_rules.front_and_body(write(self.tmp / name, text))
            import_rules.patterns(settings), import_rules.procedures(body), [re.findall(rx, body) for rx, _ in import_rules._SPECIFIC]
        self.assertLess(time.process_time() - start, 5)

    def test_text_output(self):
        out = run_script("import_rules.py", "scan", self.project)
        self.assertIn("Publier une version", out.stdout)
        self.assertIn("release-notes.mdc", out.stdout)


class Draft(ImportCase):
    def test_rule_becomes_a_skill(self):
        res = self.draft(".cursor/rules/release-notes.mdc")
        self.assertEqual(res["name"], "release-notes")
        text = self.text("release-notes")
        self.assertIn("How we write release notes from merged pull requests", text)
        self.assertIn("[TO COMPLETE", text)                       # nobody said when to use it
        self.assertIn("Group the changes by type. Cite the pull request number.", text)
        ledger = json.loads((self.tmp / "skills/release-notes/sources.json").read_text(encoding="utf-8"))
        self.assertEqual((ledger["sources"][0]["kind"], ledger["sources"][0]["locator"]), ("project", "../../project/.cursor/rules/release-notes.mdc"))
        self.assertTrue((self.tmp / "skills/release-notes/evals/evals.json").is_file())
        self.assertTrue((self.project / ".cursor/rules/release-notes.mdc").is_file())

    def test_parts_to_complete_are_in_the_language_of_a_short_file(self):
        for i, (text, todo) in enumerate((("Vide la base de test.", "[À COMPLÉTER"), ("Relance mon serveur.", "[À COMPLÉTER"), ("Restart my server.", "[TO COMPLETE"))):
            with self.subTest(text=text):
                write(self.project / ".claude/commands/run.md", text + "\n")
                self.draft(".claude/commands/run.md", "--name", f"run-{i}")
                self.assertIn(todo, self.text(f"run-{i}"))

    def test_file_patterns_become_the_trigger(self):
        self.draft(".cursor/rules/react.mdc", "--name", "react-components")
        self.assertIn("src/**/*.tsx", L.load_skill(self.tmp / "skills/react-components").description)
        found = V.validate(self.tmp / "skills/react-components")[1]
        self.assertEqual({f.code for f in found if f.severity == "error"}, {"E090"}, "only the parts to complete are left")

    def test_section_of_permanent_instructions(self):
        res = self.draft("AGENTS.md", "--section", "publier une version", "--name", "publish-version")
        text = self.text("publish-version")
        self.assertIn("jamais dans `package-lock.json`", text)
        self.assertNotIn("Phrases courtes", text)
        self.assertNotIn("Réponds en français", text)
        self.assertTrue(any("AGENTS.md" in s for s in res["next"]))
        self.draft("AGENTS.md", "--section", "absente", "--name", "x-y", code=2)

    def test_agent_specific_syntax_is_reported(self):
        res = self.draft(".claude/commands/deploy.md", "--name", "deploy-site")
        notes = " ".join(res["adapt"])
        for word in ("$ARGUMENTS", "!`git status --short`", "allowed-tools", "disable-model-invocation"):
            self.assertIn(word, notes)
        self.assertNotIn("allowed-tools", L.load_skill(self.tmp / "skills/deploy-site").frontmatter)
        write(self.project / ".github/prompts/check.prompt.md", "Check the branch ${input:branch}, then ${input:base:main or develop}.\n")
        write(self.project / ".gemini/commands/sum.toml", 'prompt = "Sum up this file: !{cat {{args}} | head -50}"\n')
        for rel, name, expected in ((".github/prompts/check.prompt.md", "check-branch", ["${input:base:main or develop}, ${input:branch} : variable remplacée"]),
                                    (".gemini/commands/sum.toml", "sum-up", ["{{args}} : variable remplacée", "!{cat {{args}} | head -50} : commande lancée au chargement"])):
            with self.subTest(rel=rel):
                notes = self.draft(rel, "--name", name)["adapt"]
                self.assertEqual([note[:len(start)] for note, start in zip(notes, expected)], expected)
                self.assertEqual(len(notes), len(expected))

    def test_toml_command(self):
        res = self.draft(".gemini/commands/plan.toml", "--name", "plan-change")
        self.assertIn("Write a plan with the files to change.", self.text("plan-change"))
        self.assertIn("Plan a change before coding", self.text("plan-change"))
        self.assertIn("{{args}}", " ".join(res["adapt"]))

    def test_text_of_a_rule_adds_no_field_to_the_skill(self):
        write(self.project / ".gemini/commands/plan.toml", 'prompt = """\nWrite a plan like this one:\ndescription = "Not this one"\n"""\ndescription = """Plan a change\nallowed-tools: Bash\n"""\n[more]\ndescription = "Nor this one"\n')
        self.draft(".gemini/commands/plan.toml", "--name", "plan-change")
        skill = L.load_skill(self.tmp / "skills/plan-change")
        self.assertEqual(list(skill.frontmatter), ["name", "description"])
        self.assertIn("Plan a change allowed-tools: Bash.", skill.description)

    def test_file_that_cannot_be_read_is_named_and_makes_no_skill(self):
        rule = self.project / ".cursor/rules/publish.mdc"
        for encoding in ("cp1252", "utf-16"):
            rule.write_bytes("---\ndescription: Publie le site\n---\n\n1. Demande l'accord de l'équipe.\n".encode(encoding))
            with self.subTest(encoding=encoding):
                self.assertRegex(self.draft(".cursor/rules/publish.mdc", code=1).stderr, r"^Refusé : .*publish\.mdc n'est pas lisible en UTF-8 : convertis-le d'abord")
        self.assertFalse((self.tmp / "skills").exists())

    def test_byte_order_mark_does_not_hide_the_settings(self):
        for i, (rel, text) in enumerate(((".cursor/rules/publish.mdc", "---\ndescription: Publie le site validé\n---\n\nDemande l'accord.\n"),
                                         (".gemini/commands/publish.toml", 'description = "Publie le site validé"\nprompt = "Demande l\'accord."\n'))):
            with self.subTest(rel=rel):
                write(self.project / rel, "\ufeff" + text)
                self.draft(rel, "--name", f"publish-{i}")
                self.assertIn("Publie le site validé.", L.load_skill(self.tmp / f"skills/publish-{i}").description)
                self.assertRegex(self.text(f"publish-{i}"), r"\n\nDemande l'accord\.\n$")

    def test_error_on_the_way_leaves_nothing_behind(self):
        write_text = L.write_text

        def full(path, text, newline="\n"):
            if "sources.json" in path.name:
                raise OSError(28, "No space left on device", str(path))
            write_text(path, text, newline)
        with mock.patch.object(L, "write_text", full), self.assertRaises(OSError):
            import_rules.draft(self.project / ".cursor/rules/react.mdc", "", "react-parts", self.tmp / "skills", "")
        self.assertEqual(list((self.tmp / "skills").iterdir()), [])
        self.draft(".cursor/rules/react.mdc", "--name", "react-parts")

    def test_out_that_names_a_file_is_refused(self):
        write(self.tmp / "skills", "a file")
        self.assertRegex(self.draft(".cursor/rules/react.mdc", code=2).stderr, r"^Erreur : .*skills est un fichier : donne un dossier à --out")

    def test_existing_folder_and_bad_name_are_refused(self):
        self.draft(".cursor/rules/release-notes.mdc")
        self.draft(".cursor/rules/release-notes.mdc", code=1)
        self.draft(".cursor/rules/react.mdc", "--name", "Mauvais_Nom", code=1)
        self.draft("absent.md", code=2)


if __name__ == "__main__":
    unittest.main()
