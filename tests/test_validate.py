"""validate_skill.py: what blocks a skill, what only deserves a warning, and on which agent."""
from __future__ import annotations

import builtins
import contextlib
import json
import os
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import GOOD_DESCRIPTION, TempCase, make_skill, run_script, write, write_json
import _skilllib as L
import validate_skill as V


@contextlib.contextmanager
def never_asked(word):
    """Fail as soon as the system is asked about a path that holds this word."""
    def guard(owner, name):
        real = getattr(owner, name)

        def call(*args, **kw):
            if any(word in str(a) for a in args):
                raise AssertionError(f"{name}{args}")
            return real(*args, **kw)
        return mock.patch.object(owner, name, call)
    asking = {os: "stat lstat open listdir scandir readlink", os.path: "exists lexists isfile isdir islink realpath",
              Path: "exists is_file is_dir is_symlink stat resolve glob open read_bytes", builtins: "open"}
    with contextlib.ExitStack() as stack:
        for owner, names in asking.items():
            for name in names.split():
                stack.enter_context(guard(owner, name))
        yield


class Base(TempCase):
    def check(self, root, profile="portable"):
        return {f.code: f for f in V.validate(root, profile)[1]}

    def one(self, name="release-notes", profile="portable", **kw):
        return self.check(make_skill(self.tmp, name, **kw), profile)

    def raw(self, text, name="release-notes", profile="portable"):
        write(self.tmp / name / "SKILL.md", text)
        return self.check(self.tmp / name, profile)


class Frontmatter(Base):
    def test_minimal_good_skill_has_no_finding(self):
        self.assertEqual(self.one("write-release-notes"), {})

    def test_french_word_for_tone_speaks_to_nobody(self):
        when = " À utiliser quand l'utilisateur relit un message."
        for text in ("Rédige des textes : ton de la marque, vocabulaire, longueur.", "Donne un ton chaleureux aux courriels.", "Contrôle le ton d'un texte.", "Réécrit dans le même ton que le client.",
                     "Adapte les messages au ton du service.", "Relit les messages : style, ton et longueur.", "Vérifie l'orthographe, puis le ton."):
            with self.subTest(text=text):
                self.assertNotIn("W025", self.one("rediger-textes", description=text + when))
        for text, said in (("Range ton projet.", "ton"), ("Classe le compte rendu et place-le dans ton projet.", "ton"), ("Prépare les réunions de ton équipe.", "ton"), ("Reprend votre ton dans les courriels.", "votre")):
            with self.subTest(text=text):
                self.assertIn(f"({said})", self.one("rediger-textes", description=text + when)["W025"].message)

    def test_blocking_errors(self):
        cases = {
            "E003": "# no frontmatter\n",
            "E004": "---\nname: release-notes\ndescription: Use when: x\n---\nBody\n",
            "E010": "---\ndescription: Does x. Use when the user asks for x.\n---\nBody\n",
            "E011": "---\nname: Release_Notes\ndescription: Does x. Use when the user asks for x.\n---\nBody\n",
            "E020": "---\nname: release-notes\n---\nBody\n",
            "E021": "---\nname: release-notes\ndescription: [a, b]\n---\nBody\n",
            "E022": "---\nname: release-notes\ndescription: ''\n---\nBody\n",
            "E023": f"---\nname: release-notes\ndescription: Use when {'x' * 1100}\n---\nBody\n",
            "E024": "---\nname: release-notes\ndescription: Turns <a> into b. Use when the user asks.\n---\nBody\n",
            "E050": f"---\nname: release-notes\ndescription: {GOOD_DESCRIPTION}\n---\n",
        }
        for code, text in cases.items():
            self.assertIn(code, self.raw(text), code)

    def test_a_header_that_is_never_closed_is_not_called_missing(self):
        for text in (f"---\nname: release-notes\ndescription: {GOOD_DESCRIPTION}\n\n# T\n\nDo this.\n", "---"):
            got = self.raw(text)["E003"].message
            self.assertIn("jamais fermé", got)
            self.assertNotIn("absent", got)
        self.assertIn("absent", self.raw("# T\n\nDo this.\n---\n")["E003"].message)

    def test_invalid_yaml_says_what_claude_code_does_with_it(self):
        """Measured with "claude plugin validate": it adds the missing quotes of a one-line value, and drops the whole header otherwise."""
        repaired = self.raw("---\nname: release-notes\ndescription: Use when: x\n---\nBody\n")["E004"].hint
        self.assertIn("Claude Code répare ce cas", repaired)
        self.assertIn("claude.ai", repaired)
        self.assertIn("description: >-", repaired)
        lost = self.raw("---\nname: release-notes\ndescription: \"Use when x\n---\nBody\n")["E004"].hint
        self.assertIn("sans aucun champ", lost)
        self.assertNotIn("répare", lost)

    def test_valid_yaml_this_parser_does_not_support_is_only_a_warning(self):
        got = self.raw(f"---\nname: release-notes\ndescription: &d {GOOD_DESCRIPTION}\n---\nBody\n")
        self.assertIn("W005", got)
        self.assertNotIn("E004", got)
        self.assertNotIn("E020", got)

    def test_name_different_from_folder_blocks_portable_only(self):
        text = f"---\nname: other-name\ndescription: {GOOD_DESCRIPTION}\n---\nBody\n"
        self.assertEqual(self.raw(text)["E014"].severity, "error")
        got = self.raw(text, profile="claude-code")
        self.assertNotIn("E014", got)
        self.assertEqual(got["W014"].severity, "warning")

    def test_the_tests_do_not_count_in_the_upload_size(self):
        with mock.patch.object(L, "UPLOAD_MAX_BYTES", 5000):
            self.assertNotIn("E070", self.one(files={"evals/files/big.csv": "a;b\n" * 5000}))
            self.assertIn("E070", self.one(files={"assets/big.csv": "a;b\n" * 5000}))

    def test_reserved_words_block_portable_only(self):
        self.assertIn("E013", self.one("claude-notes"))
        got = self.check(self.tmp / "claude-notes", "claude-code")
        self.assertNotIn("E013", got)
        self.assertIn("W013", got)

    def test_name_that_windows_keeps_for_itself(self):
        write(self.tmp / "aux-notes/SKILL.md", "---\nname: aux\ndescription: Writes notes. Use when someone asks for notes.\n---\n\n# Notes\n")
        self.assertIn("E017", self.check(self.tmp / "aux-notes", "claude-code"))
        self.assertNotIn("E017", self.one("auxiliary-notes"))

    def test_agent_specific_field(self):
        self.assertIn("E034", self.one("write-release-notes", extra="argument-hint: tag\n"))
        self.assertEqual(self.check(self.tmp / "write-release-notes", "claude-code"), {})

    def test_the_agents_that_read_a_field_are_named(self):
        for field, readers in (("argument-hint: x", "Claude Code)"), ("paths: src/**", "Claude Code et Cursor)"),
                               ("disable-model-invocation: true", "Claude Code, Cursor et OpenCode)"), ("icon: x", "Cursor)"), ("color: blue", "Cursor)"), ("colour: blue", "aucun agent connu)")):
            self.assertIn(f"reconnu par : {readers}", self.one(extra=field + "\n")["E034"].message)

    def test_a_field_that_protects_is_not_simply_removed(self):
        """disable-model-invocation stops a deployment skill from starting on its own: removing it is not harmless."""
        self.assertIn("allow_implicit_invocation: false", self.one(extra="disable-model-invocation: true\n")["E034"].hint)

    def test_allowed_tools_are_separated_by_spaces_in_the_standard(self):
        self.assertEqual(self.one("write-release-notes", extra="allowed-tools: Read, Grep\n")["W033"].severity, "warning")
        self.assertEqual(self.check(self.tmp / "write-release-notes", "claude-code"), {})        # Claude Code reads both
        self.assertEqual(self.one("write-release-notes", extra="allowed-tools: Read Bash(git log --format=a,b:*)\n"), {})

    def test_paths_field_hides_the_skill_until_a_matching_file_is_read(self):
        self.assertNotIn("I038", self.one(extra="paths: src/**\n"))  # portable: the field is already refused
        got = self.check(self.tmp / "release-notes", "claude-code")
        self.assertEqual(got["I038"].severity, "info")
        self.assertNotIn("I038", self.one(profile="claude-code", extra="paths:\n"))  # an empty list hides nothing

    def test_wrong_value_for_a_claude_code_field(self):
        got = self.one(profile="claude-code", extra="disable-model-invocation: maybe\ncontext: spoon\n")
        self.assertIn("W037", got)

    def test_metadata_number_is_a_warning_that_explains_the_loss(self):
        got = self.one(extra="metadata:\n  version: 1.10\n")
        self.assertNotIn("E031", got)
        self.assertEqual(got["W031"].severity, "warning")
        self.assertIn('"1.10"', got["W031"].hint)

    def test_hooks_and_inline_metadata_are_accepted(self):
        got = self.one("write-release-notes", "claude-code", extra=(
            'metadata: {version: "1.0.0"}\nhooks:\n  PreToolUse:\n    - matcher: Bash\n      hooks:\n        - type: command\n          command: ./x.sh\n'))
        self.assertEqual(got, {})

    def test_vague_or_one_word_name_is_pointed_out_for_agents_that_list_names_only(self):
        for name in ("helper", "my-tools", "release", "release-2"):
            got = self.one(name)["I018"]
            self.assertEqual(got.severity, "info", name)
            self.assertIn("write-release-notes", got.hint)
        self.assertNotIn("I018", self.one("write-release-notes"))

    def test_name_claude_code_does_not_load(self):
        for name in (*L.CLAUDE_RESERVED_NAMES, *L.CLAUDE_RESERVED_DIRS):
            got = self.one(name)
            self.assertEqual(got["W016"].severity, "warning", name)
            self.assertNotIn("E016", got)
            got = self.check(self.tmp / name, "claude-code")
            self.assertEqual(got["E016"].severity, "error", name)
            self.assertNotIn("W016", got)

    def test_name_of_a_claude_code_command_is_only_pointed_out(self):
        for profile in ("portable", "claude-code"):
            self.assertEqual(self.one("security-review", profile)["I019"].severity, "info")
            self.assertNotIn("I019", self.one("write-release-notes", profile))


class WrittenReasoning(Base):
    """W044: asking an agent to write its reasoning is a known cause of refusals."""
    ASKED = (
        "Reason inside <thinking> tags, then answer.",
        "Start with a `<scratchpad>` section.",
        "```\n<reasoning>\n…\n</reasoning>\n<answer>\n…\n</answer>\n```",
        '```json\n{"verdict": "pass", "reasoning": "<why>"}\n```',
        '```json\n{"type": "object", "properties": {"thinking": {"type": "string"}}}\n```',
        '```json\n{"trace": "<your reasoning, step by step>"}\n```',
        '```python\nclass Verdict(BaseModel):\n    reasoning: str = Field(description="why")\n    passed: bool\n```',
        "```\nReasoning: [your reasoning, step by step]\nAnswer: [the answer]\n```",
        'Answer with `{"reasoning": "why it failed", "score": 1}`.',
        "Return JSON with the keys `verdict`, `score` and `reasoning`.",
        "| Field | Content |\n|---|---|\n| `reasoning` | why you chose it |",
        "Always include a reasoning section before the answer.",
        "Add a `trace` field with your reasoning.",
        "Show your full reasoning before the answer.",
        "Explain your reasoning step by step.",
        "Keep a running log of your reasoning in notes.md.",
        "Think out loud before each step.",
        "- Do not skip anything. Write out your chain of thought.",
        "Commence par une balise <thinking>.",
        "Ajoute un champ « reasoning » au résultat.",
        "Écris tout ton raisonnement avant de répondre.",
        "Explique ton raisonnement étape par étape.",
        "Réfléchis à voix haute avant de conclure.",
    )
    NORMAL = (
        "Never ask for a `<thinking>` section.",
        "**Aucune demande de raisonnement écrit** (balise `<thinking>`, champ `reasoning`).",
        "N'écris pas ton raisonnement.",
        "Give the verdict without showing your reasoning.",
        "Au lieu de : « Écris ton raisonnement complet, puis réponds en JSON », demande la raison.",
        '```python\nwhy = data["reasoning"]\ntext = re.sub(r"<thinking>.*?</thinking>", "", text)\n```',
        "Bad example:\n\n```\n<thinking>\n…\n</thinking>\n```",
        "## À éviter\n\n- Une section `<thinking>`.",
        "```\n**Ready:** no\n**Reasoning:** [one sentence]\n```",
        "Remove the `<thinking>` blocks from the transcript.",
        "Read the `reasoning` field of each verdict.",
        "Write your reasoning in one sentence.",
        "Explique ton choix en deux phrases, avec les preuves.",
        "Push back with technical reasoning.",
        "Ask the student to show their reasoning.",
        "Encourage the candidate to think out loud.",
        "Think step by step before answering.",
        "Write down the facts that contradict your thinking.",
        "Keep temporary files in the scratchpad folder.",
        "Attach the stack trace and the `trace` field of the log.",
        '```json\n{"thinking": {"type": "adaptive"}, "reasoning": {"effort": "high"}}\n```',
        '```json\n{"type": "thinking", "thinking": "…", "signature": "…"}\n```',
        "```js\nuse: { trace: 'on-first-retry' }\n```",
    )

    def test_request_is_a_warning(self):
        for text in self.ASKED:
            with self.subTest(text):
                self.assertEqual(self.one(body=f"# T\n\n{text}\n").get("W044", L.Finding("", "", "")).severity, "warning")

    def test_refused_quoted_or_only_read_reasoning_is_not_a_request(self):
        for text in self.NORMAL:
            with self.subTest(text):
                self.assertNotIn("W044", self.one(body=f"# T\n\n{text}\n"))

    def test_reported_once_per_file_the_agent_reads_with_its_line(self):
        ask = "# T\n\nLis `references/a.md`.\n\n```json\n{\n  \"reasoning\": \"<why>\"\n}\n```\n\nThink out loud.\n"
        root = make_skill(self.tmp, body=ask, files={r: ask for r in ("references/a.md", "evals/files/a.md", "CHANGELOG.md", "README.md")})
        found = [(f.file, f.line) for f in V.validate(root)[1] if f.code == "W044"]
        self.assertEqual(found, [("SKILL.md", 13), ("references/a.md", 7)])


class Files(Base):
    def test_the_name_of_skill_md_is_exact(self):
        """Windows and macOS find skill.md under the name SKILL.md: the skill would work here and nowhere else."""
        for folder, name in (("one", "skill.md"), ("two", "Skill.md")):
            root = self.tmp / folder / "release-notes"
            write(root / name, f"---\nname: release-notes\ndescription: {GOOD_DESCRIPTION}\n---\n\n# T\n\nDo this.\n")
            for given in (root, root / name):
                got = self.check(given)["E001"]
                self.assertEqual((got.severity, got.file), ("error", name))
                self.assertIn(f"{name} : renomme-le SKILL.md", got.message)

    def test_broken_link_and_missing_mention(self):
        got = self.one(body="Lis [x](references/x.md) puis lance `python scripts/run.py`.\n")
        self.assertIn("E060", got)
        self.assertIn("W074", got)

    def test_a_script_called_without_interpreter_is_shown_on_its_line(self):
        got = self.one(body="# T\n\nLance :\n\n    scripts/a.py\n", files={"scripts/a.py": "print(1)\n"})
        self.assertEqual(got["W069"].line, 11)

    def test_a_path_in_another_case_leads_nowhere_on_other_systems(self):
        """Windows and macOS find references/format.md under the name references/Format.md, Linux and claude.ai do not."""
        root = make_skill(self.tmp, body="Lis [le format](references/Format.md), puis lance `python scripts/Sort.py`.\n", files={
            "references/format.md": "# Format\n", "scripts/sort.py": "print(1)\n", "assets/icon.svg": "<svg/>", "evals/files/data.csv": "a\n",
            "agents/openai.yaml": 'interface:\n  icon_small: "./assets/Icon.svg"\n'})
        write_json(root / "evals" / "evals.json", {"evals": [{"id": 1, "files": ["evals/files/Data.csv"]}]})
        got = self.check(root)
        self.assertEqual((got["E060"].severity, got["E060"].line), ("error", 7))
        for code, name in (("E060", "references/format.md"), ("W074", "scripts/sort.py"), ("W083", "assets/icon.svg"), ("W082", "evals/files/data.csv")):
            self.assertIn(f"s'appelle {name}", got[code].hint)
        self.assertNotIn("W066", got)        # these files are used: "delete them" would be bad advice

    def test_an_accent_stored_in_two_pieces_is_explained(self):
        """macOS finds the file whichever way the accent of its name is stored. Everywhere else the link is broken, and both names look the same."""
        root = make_skill(self.tmp, body="Lis [le résumé](references/r\u00e9sum\u00e9.md).\n", files={"references/re\u0301sume\u0301.md": "# Résumé\n"})
        got = self.check(root)
        self.assertEqual((got["E060"].severity, got["E060"].line), ("error", 7))
        self.assertIn("accents", got["E060"].hint)
        self.assertNotIn("W066", got)

    def test_a_mention_counts_however_its_accents_are_stored(self):
        for said, stored in (("r\u00e9sum\u00e9.md", "re\u0301sume\u0301.md"), ("re\u0301sume\u0301.md", "r\u00e9sum\u00e9.md"), ("re\u0301sume\u0301.md", "re\u0301sume\u0301.md")):
            with self.subTest(said=ascii(said), stored=ascii(stored)):
                root = make_skill(self.tmp / ascii(said + stored).replace("\\", "").strip("'"), body=f"Lis `references/{said}`.\n", files={f"references/{stored}": "# Résumé\n"})
                self.assertNotIn("W066", self.check(root))

    def test_a_name_that_windows_refuses_or_changes(self):
        """Linux and macOS take any of them, and this skill would then be refused by an installer, or lose a file on its way."""
        root = make_skill(self.tmp, body="Lis `references/a.md`.\n", files={"references/a.md": "# A\n"})
        for name in ("aux.md", "com1", "notes.", "notes ", "a\nb.md", "a\x1b[2J.md", "a:b.md", "a?.md", "nul/a.md", "old./a.md"):
            with self.subTest(name), mock.patch.object(L, "iter_skill_files", lambda *a, **k: [("SKILL.md", root / "SKILL.md"), (f"references/{name}", root / "references/a.md")]):
                self.assertEqual(self.check(root)["W072"].file, f"references/{name}")
        for name in ("a.md", "auxiliary.md", "console.md", ".gitignore", "a..b.md", "étape 1.md"):
            with self.subTest(name), mock.patch.object(L, "iter_skill_files", lambda *a, **k: [("SKILL.md", root / "SKILL.md"), (f"references/{name}", root / "references/a.md")]):
                self.assertNotIn("W072", self.check(root))

    def test_links_to_what_is_in_the_skill(self):
        body = ("[a](references/a.md) [b](./references/) [c](references/my%20guide.md#my-title) [d](references/guide_(v2).md) [e](references/a.md?raw=1) "
                "and the pattern [a-z](?:x).\n")
        self.assertEqual(self.one("write-release-notes", body=body, files={
            "references/a.md": "[top](../SKILL.md) [same folder](my%20guide.md) [from the root](references/a.md)\n",
            "references/my guide.md": "# My title\n", "references/guide_(v2).md": "x\n"}), {})

    def test_a_path_to_another_machine_is_an_error_and_is_never_opened(self):
        """Under Windows, asking whether //server/share/x exists connects to that server, with the user's account."""
        root = make_skill(self.tmp, body="[a](//203.0.113.4/share/a.md)\n[b](%5C%5C203.0.113.4%5Cshare%5Cb.md)\n[c](/203.0.113.4/c.md)\n[d](~/203.0.113.4.md)\n", files={
            "references/a.md": "[a](//203.0.113.4/share/a.md)\n", "agents/openai.yaml": 'interface:\n  icon_small: "//203.0.113.4/share/icon.svg"\n'})
        write_json(root / "evals" / "evals.json", {"evals": [{"id": 1, "files": ["//203.0.113.4/share/data.csv", "\\\\203.0.113.4\\share\\x"]}]})
        with never_asked("203.0.113.4"):
            found = V.validate(root)[1]
        places = [(f.file, f.line, f.severity) for f in found if f.code == "E060"]
        self.assertEqual(places, [("agents/openai.yaml", None, "error"), *(("SKILL.md", n, "error") for n in (7, 8, 9, 10)), ("references/a.md", 1, "error")])
        self.assertEqual(sum(f.code == "W082" for f in found), 2)

    def test_placeholder_link_in_an_example_is_not_a_broken_link(self):
        self.assertNotIn("E060", self.check(make_skill(self.tmp, body="# T\n\nCite each source as [title](URL) or [title](url).\n")))

    def test_the_double_braces_of_a_template_language_are_not_our_markers(self):
        """Vue, Jinja, Handlebars, Mustache: a skill about them must stay valid."""
        got = self.check(make_skill(self.tmp, body="# T\n\nÉcris `{{ title }}` :\n\n```vue\n<h2>{{ title }}</h2>\nname: {{name}}\n```\n"))
        self.assertNotIn("E090", got)

    def test_a_template_copied_by_hand_is_named(self):
        root = self.tmp / "raw"
        write(root / "SKILL.md", "---\nname: {{name}}\ndescription: x\n{{license}}metadata:\n  version: 1.0.0\n---\n\n# T\n\nx\n")
        self.assertIn("E090", self.check(root))

    def test_nested_skill_md_blocks_portable_but_not_in_evals(self):
        root = make_skill(self.tmp, body="Voir `examples/inner/`.\n")
        write(root / "evals" / "files" / "SKILL.md", "---\nname: x\n---\n")
        self.assertNotIn("E067", self.check(root))
        make_skill(root / "examples", "inner")
        self.assertIn("E067", self.check(root))
        self.assertIn("W067", self.check(root, "claude-code"))

    def test_line_endings(self):
        root = make_skill(self.tmp, body="Lance `bash scripts/a.sh`.\n", files={"scripts/a.sh": "#!/bin/sh\necho a\n"})
        for rel in ("SKILL.md", "scripts/a.sh"):
            (root / rel).write_bytes((root / rel).read_bytes().replace(b"\n", b"\r\n"))
        got = self.check(root)
        self.assertEqual(got["I041"].severity, "info")
        self.assertEqual(got["W042"].severity, "warning")
        self.assertEqual(got["W042"].file, "scripts/a.sh")

    def test_a_script_that_only_its_own_help_names_is_unused(self):
        usage = '"""Usage: python3 scripts/{0}.py <folder>. See scripts/{0}/ and import {0}."""\n'
        root = make_skill(self.tmp, body="Lance `python3 scripts/used.py`.\n", files={f"scripts/{n}.py": usage.format(n) for n in ("used", "forgotten")})
        self.assertEqual([f.file for f in V.validate(root)[1] if f.code == "W066"], ["scripts/forgotten.py"])

    def test_a_module_imported_by_another_script_is_used(self):
        root = make_skill(self.tmp, body="Lance `python3 scripts/main.py`.\n", files={
            "scripts/main.py": "import plain\nfrom scripts.dotted import run\nfrom .relative import x\n", **{f"scripts/{n}.py": f'"""{n}.py"""\n' for n in ("plain", "dotted", "relative")}})
        self.assertNotIn("W066", self.check(root))

    def test_a_link_that_leads_to_itself_is_a_finding(self):
        """Up to Python 3.12, Path.resolve() stops on it."""
        loop = make_skill(self.tmp) / "loop"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(loop), str(loop)], check=True, capture_output=True)      # a junction needs no right
        else:
            os.symlink(loop, loop)
        real = Path.resolve

        def resolve(path, strict=False):
            if path.name == "loop":
                raise RuntimeError(f"Symlink loop from {str(path)!r}")
            return real(path, strict)
        with mock.patch.object(Path, "resolve", resolve):
            self.assertEqual(self.check(loop.parent)["W071"].file, "loop")

    def test_licences_and_notices_are_never_called_unused(self):
        """Deleting one breaks the licence of the author. merge_skills.py names them LICENSE-<old skill>."""
        names = ("LICENSE", "LICENSE.txt", "LICENSE-MIT", "LICENCE-Apache.txt", "LICENSE-changelog-writer", "NOTICE", "NOTICE-changelog-writer.md", "COPYING", "COPYING.LESSER")
        root = make_skill(self.tmp, files={**{n: "MIT License\n" for n in names}, "licenses.md": "x\n", "license-models/mit.md": "x\n", "scripts/license-check.py": "print(1)\n"})
        self.assertEqual(sorted(f.file for f in V.validate(root)[1] if f.code == "W066"), ["license-models/mit.md", "licenses.md", "scripts/license-check.py"])

    def test_unused_files_are_grouped_by_folder(self):
        root = make_skill(self.tmp, files={f"assets/icons/{i}.svg": "<svg/>" for i in range(30)})
        write(root / "references" / "alone.md", "texte\n")
        found = [f for f in V.validate(root)[1] if f.code == "W066"]
        self.assertEqual(sorted(f.file for f in found), ["assets/icons/", "references/alone.md"])
        self.assertIn("30", next(f.message for f in found if f.file == "assets/icons/"))

    def test_a_common_word_is_not_the_name_of_a_file(self):
        got = self.one(body="Note la version et la licence.\n", files={"scripts/VERSION": "1.0\n"})
        self.assertEqual(got["W066"].file, "scripts/VERSION")

    def test_folder_mention_covers_its_files(self):
        got = self.one(body="Prends une icône dans `assets/icons/`.\n", files={f"assets/icons/{i}.svg": "<svg/>" for i in range(5)})
        self.assertNotIn("W066", got)

    def test_names_that_collide_on_windows_and_macos(self):
        files = [("references/a.md", None), ("references/A.md", None)]
        self.assertIn("W073", {f.code for f in V.case_collisions(files)})

    def test_eval_files_are_checked(self):
        root = make_skill(self.tmp)
        write(root / "evals" / "trigger_queries.json", "[{]")
        write_json(root / "evals" / "evals.json", {"skill_name": "release-notes", "evals": [
            {"id": "a", "prompt": "p", "expected_output": "e", "files": ["evals/files/none.csv"]}]})
        got = self.check(root)
        self.assertIn("W081", got)
        self.assertIn("W082", got)
        self.assertIn("none.csv", got["W082"].message)

    def test_a_trapped_or_unexpected_json_never_stops_the_check(self):
        root = make_skill(self.tmp)
        for name in ("sources.json", "evals/evals.json"):
            write(root / name, "[" * 100_000)
        self.assertEqual([f.file for f in V.validate(root)[1] if f.code == "W081"], ["evals/evals.json", "sources.json"])
        (root / "sources.json").unlink()
        for odd in ([], 5, {"evals": 5}, {"evals": [5, {"files": 5}, {"files": "a.csv"}, {"files": [5]}]}):
            write_json(root / "evals" / "evals.json", odd)
            self.assertNotIn("W081", self.check(root), odd)

    def test_codex_manifest_is_checked(self):
        root = make_skill(self.tmp)
        write(root / "agents" / "openai.yaml", "interface:\n  display_name: \"X\"\n  icon_small: \"./assets/none.svg\"\npolicy:\n  allow: true\n")
        self.assertIn("W083", self.check(root))
        write(root / "agents" / "openai.yaml", "interface:\n  display_name: \"X\"\npolicy:\n  allow_implicit_invocation: true\n")
        self.assertNotIn("W083", self.check(root))

    def test_icon_named_only_in_the_codex_manifest_is_used(self):
        root = make_skill(self.tmp, "write-release-notes", files={
            "agents/openai.yaml": 'interface:\n  icon_small: "./assets/icon.svg"\n', "assets/icon.svg": "<svg/>"})
        self.assertEqual(self.check(root), {})

    def test_large_skill_is_checked_quickly(self):
        # Version 1 searched the whole text once per file: four times more files took sixteen times longer.
        def seconds(files):
            root = make_skill(self.tmp / str(files), body="Voir `data/`.\n")
            for i in range(files):
                write(root / "data" / f"d{i % 40}" / f"f{i}.md", f"# T{i}\n\n" + "mot " * 8000)
            start = time.perf_counter()
            V.validate(root)
            return time.perf_counter() - start
        small = seconds(50)
        self.assertLess(seconds(200), 9 * small + 0.5)


    def test_a_hostile_text_is_checked_in_a_moment(self):
        """100 KB of one repeated piece: one slow pattern is enough to make the check impossible to finish."""
        for piece in ("\n", " ", "../", "[a](", "a/", "scripts/", "<", "- \n", "\n ", "a, "):
            for start in ("", "scripts/a"):
                write(self.tmp / "hostile" / "SKILL.md", f"---\nname: hostile\ndescription: {GOOD_DESCRIPTION}\n---\n\n{start}{piece * (100_000 // len(piece))}x\n")
                begin = time.process_time()
                V.validate(self.tmp / "hostile")
                self.assertLess(time.process_time() - begin, 6, (start, piece))


class CommandLine(Base):
    def test_exit_codes(self):
        good = make_skill(self.tmp / "a")
        self.assertEqual(run_script("validate_skill.py", good, "--strict").returncode, 0)
        warn = make_skill(self.tmp / "b", description="Formats release notes from merged pull requests for the team.")
        self.assertEqual(run_script("validate_skill.py", warn).returncode, 0)
        self.assertEqual(run_script("validate_skill.py", warn, "--strict").returncode, 3)
        bad = make_skill(self.tmp / "c", body="")
        self.assertEqual(run_script("validate_skill.py", bad).returncode, 1)
        self.assertEqual(run_script("validate_skill.py", self.tmp / "none").returncode, 2)

    def test_json_output(self):
        out = run_script("validate_skill.py", make_skill(self.tmp), "--json")
        self.assertTrue(json.loads(out.stdout)["valid"])

    @unittest.skipIf(os.name == "nt", "symlinks need a privilege on Windows")
    def test_link_leaving_the_skill(self):
        root = make_skill(self.tmp)
        os.symlink("/etc/hosts", root / "hosts")
        self.assertIn("E068", self.check(root))


if __name__ == "__main__":
    unittest.main()
