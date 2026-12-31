"""The frontmatter parser must accept every valid YAML a real SKILL.md uses,
refuse invalid YAML, and tell "invalid" from "valid but not supported here"."""
from __future__ import annotations

import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from _yaml import YamlError, YamlUnsupported, parse_yaml


class Scalars(unittest.TestCase):
    def test_plain_values(self):
        self.assertEqual(parse_yaml("name: my-skill\nversion: 3\nratio: 1.5\nempty:\n"),
                         {"name": "my-skill", "version": 3, "ratio": 1.5, "empty": None})

    def test_booleans_yaml_1_1(self):
        self.assertEqual(parse_yaml("a: true\nb: No\nc: on\nd: OFF\n"), {"a": True, "b": False, "c": True, "d": False})

    def test_comment_after_value(self):
        self.assertEqual(parse_yaml("a: b # note\nurl: http://x.y/#frag\n"), {"a": "b", "url": "http://x.y/#frag"})

    def test_quoted_values_keep_colons_and_hashes(self):
        self.assertEqual(parse_yaml('a: "Use when: # x"\nb: \'it\'\'s: ok\'\n'), {"a": "Use when: # x", "b": "it's: ok"})

    def test_double_quoted_escapes(self):
        self.assertEqual(parse_yaml(r'a: "\x41\u00e9\t\"\\"'), {"a": 'Aé\t"\\'})

    def test_double_quoted_over_several_lines(self):
        self.assertEqual(parse_yaml('a: "first line\n  second line\n\n  new paragraph"\nb: 1\n'),
                         {"a": "first line second line\nnew paragraph", "b": 1})

    def test_single_quoted_over_several_lines(self):
        self.assertEqual(parse_yaml("a: 'one\n  two'\n"), {"a": "one two"})

    def test_plain_over_several_lines(self):
        self.assertEqual(parse_yaml("a: one\n  two\n  three\nb: x\n"), {"a": "one two three", "b": "x"})

    def test_folded_and_literal_blocks(self):
        self.assertEqual(parse_yaml("a: >-\n  one\n  two\n\n  three\nb: |\n  x\n   y\nc: |+\n  z\n\n"),
                         {"a": "one two\nthree", "b": "x\n y\n", "c": "z\n\n"})

    def test_folded_block_containing_colon_and_quotes(self):
        self.assertEqual(parse_yaml('d: >-\n  Use when: the user says "go".\n'), {"d": 'Use when: the user says "go".'})


class Collections(unittest.TestCase):
    def test_nested_mapping(self):
        self.assertEqual(parse_yaml('metadata:\n  version: "1.0"\n  author: x\n'),
                         {"metadata": {"version": "1.0", "author": "x"}})

    def test_inline_mapping(self):
        self.assertEqual(parse_yaml('metadata: {version: "1.0", author: acme}\n'),
                         {"metadata": {"version": "1.0", "author": "acme"}})

    def test_json_metadata_over_several_lines(self):
        text = 'metadata:\n  {\n    "openclaw": {"emoji": "x", "requires": {"bins": ["a", "b"]}},\n  }\nname: y\n'
        self.assertEqual(parse_yaml(text), {"metadata": {"openclaw": {"emoji": "x", "requires": {"bins": ["a", "b"]}}}, "name": "y"})

    def test_block_list(self):
        self.assertEqual(parse_yaml("tools:\n  - Read\n  - Bash(git:*)\n"), {"tools": ["Read", "Bash(git:*)"]})

    def test_block_list_at_parent_indent(self):
        self.assertEqual(parse_yaml("tools:\n- a\n- b\nx: 1\n"), {"tools": ["a", "b"], "x": 1})

    def test_inline_list_with_quoted_comma(self):
        self.assertEqual(parse_yaml('a: ["x, y", z]\n'), {"a": ["x, y", "z"]})

    def test_inline_list_over_several_lines(self):
        self.assertEqual(parse_yaml("a: [\n  one,\n  two,\n]\nb: 1\n"), {"a": ["one", "two"], "b": 1})

    def test_hooks_list_of_mappings(self):
        text = ('hooks:\n  PreToolUse:\n    - matcher: "Bash"\n      hooks:\n        - type: command\n'
                '          command: "./check.sh"\nname: z\n')
        self.assertEqual(parse_yaml(text), {
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "./check.sh"}]}]},
            "name": "z"})

    def test_list_of_lists(self):
        self.assertEqual(parse_yaml("a:\n  - - 1\n    - 2\n  - [3]\n"), {"a": [[1, 2], [3]]})


class Refusals(unittest.TestCase):
    def assertInvalid(self, text, line=None):
        with self.assertRaises(YamlError) as ctx:
            parse_yaml(text)
        self.assertNotIsInstance(ctx.exception, YamlUnsupported)
        if line:
            self.assertEqual(ctx.exception.line, line)

    def test_unquoted_colon_space(self):
        self.assertInvalid("name: x\ndescription: Use when: the user asks\n", 2)

    def test_tab_indentation(self):
        self.assertInvalid("a:\n\tb: 1\n", 2)

    def test_duplicate_key(self):
        self.assertInvalid("a: 1\na: 2\n", 2)

    def test_unclosed_quote(self):
        self.assertInvalid('a: "open\nb: 1\n')

    def test_unclosed_flow(self):
        self.assertInvalid("a: [1, 2\nb: 1\n")

    def test_text_after_closing_quote(self):
        self.assertInvalid('a: "x" y\n', 1)

    def test_bad_indentation(self):
        self.assertInvalid("a: 1\n  b: 2\n", 2)

    def test_line_without_colon(self):
        self.assertInvalid("a: 1\njust text\n", 2)

    def test_value_starting_with_reserved_character(self):
        self.assertInvalid("a: @home\n", 1)
        self.assertInvalid("a: `x`\n", 1)
        self.assertInvalid("a: **Important** text\n", 1)   # Markdown emphasis, which YAML reads as an alias
        self.assertInvalid("a: *Reviews* code\n", 1)

    def test_what_claude_code_repairs(self):
        """Seen with "claude plugin validate", version 2.1.352: it repairs a badly protected value when it holds on one line of the first level."""
        repaired = ("description: Helper for code quality: finds bugs.", "description: Use when: release, or: hotfix", "license: MIT: see file",
                    'description: "Helper for code quality": finds bugs.', "description: [beta] Reviews code.", "description: {beta} Reviews code.",
                    "description: `git` helper.", "description: @team helper.", "description: *Reviews* code.", "description: **Important** Reviews.",
                    "description: Relit le code: l'équipe l'utilise.", 'description: Reviews code: say "review my PR".')
        broken = ('description: "Helper for code quality, finds bugs.', "description: 'L'outil relit le code.'", "description:Reviews code when asked.",
                  "description: Reviews code.\n metadata:\n  version: x", "description: Reviews code when asked.\n  Also: checks tests.",
                  "description: Use when: the user asks\n  for a weekly report.", "description: Reviews code.\nmetadata:\n  note: see docs: page 3")
        for text in repaired + broken:
            with self.subTest(text=text), self.assertRaises(YamlError) as ctx:
                parse_yaml("name: x\n" + text + "\n")
            self.assertEqual(ctx.exception.repaired, text in repaired, text)

    def test_a_header_made_to_crash_its_reader_is_refused(self):
        for text in ("a: [[b]: 1]\n", "a: {[b]: 1}\n", "a: {{b: 1}: 1}\n", "a: " + "[" * 3000 + "\n", "a: " + "{b: " * 3000 + "\n", "a:\n" + "- " * 3000 + "x\n",
                     "a:\n" + "".join(" " * n + "b:\n" for n in range(1, 1500))):
            with self.subTest(text=text[:12]):
                self.assertInvalid("name: x\n" + text)

    def test_a_character_that_does_not_exist_is_an_error_on_its_line(self):
        with self.assertRaises(YamlError) as ctx:
            parse_yaml('name: x\nb: "\\UFFFFFFFF"\n')
        self.assertEqual(ctx.exception.line, 2)

    def test_a_number_that_no_program_can_hold_stays_a_text(self):
        self.assertEqual(parse_yaml(f"a: {'7' * 5000}\nb: 12\n"), {"a": "7" * 5000, "b": 12})

    def test_a_character_written_in_two_halves(self):
        """As JSON does; a half alone cannot be written in a file."""
        self.assertEqual(parse_yaml('a: "\\uD83D\\uDE00 b"\nc: "x\\uD83D"\n'), {"a": "\U0001F600 b", "c": "x\ufffd"})

    def test_valid_but_unsupported_yaml_is_told_apart(self):
        for text in ("a: &anchor x\nb: *anchor\n", "a: !!str 1\n", "? complex\n: value\n"):
            with self.assertRaises(YamlUnsupported):
                parse_yaml(text)


if __name__ == "__main__":
    unittest.main()
