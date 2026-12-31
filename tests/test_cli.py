"""Every script starts on its own, explains itself and leaves nothing behind."""
from __future__ import annotations

import ast
import io
import os
import sys
import tokenize
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from helpers import SCRIPTS, run_process, run_script

PUBLIC = sorted(p.name for p in SCRIPTS.glob("*.py") if not p.name.startswith("_"))


def newer_fstrings(source: str) -> list:
    """Lines of the f-strings that Python refuses before 3.12: their own quotes, a backslash, a comment or a line break inside the braces."""
    lines, opened = [], []   # opened: the quotes of the f-strings around the current token
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        if t.type == tokenize.FSTRING_END:
            opened.pop()
        around = opened[:-1] if t.type == tokenize.FSTRING_MIDDLE else opened
        if around and ("\\" in t.string or any(q in t.string for q in around) or t.type == tokenize.COMMENT or t.type == tokenize.NL and len(around[-1]) == 1):
            lines.append(t.start[0])
        if t.type == tokenize.FSTRING_START:
            opened.append(t.string.lstrip("rRfF"))
    return lines


class CommandLines(unittest.TestCase):
    def test_help_and_wrong_usage(self):
        with ThreadPoolExecutor(6) as pool:
            helps = list(pool.map(lambda n: run_process(n, "--help"), PUBLIC))
            wrong = list(pool.map(lambda n: run_process(n, "--no-such-option"), PUBLIC))
        for name, h, w in zip(PUBLIC, helps, wrong):
            with self.subTest(script=name):
                self.assertEqual((h.returncode, h.stderr), (0, ""))
                self.assertIn("usage:", h.stdout.lower())
                self.assertEqual(w.returncode, 2)
                self.assertNotIn("Traceback", w.stderr)

    def test_a_home_folder_that_does_not_exist(self):
        """Linux and macOS know who "~somebody" is, or answer that nobody has this name: that is a wrong path, not a crash."""
        ways = [("security_audit.py", 1), ("validate_skill.py", 1), ("lint_quality.py", 1), ("package_skill.py", 1), ("relevance.py", 1), ("bump_version.py", 1, "1.2.3"), ("merge_skills.py", "compare", 1, 1),
                ("eval_kit.py", "check", 1), ("eval_kit.py", "status", 1), ("benchmark.py", 1), ("report_html.py", 1), ("import_rules.py", "scan", "--project", 1), ("import_rules.py", "draft", 1, "--out", "x"),
                ("sources.py", "check", 1), ("sources.py", "scan", 1), ("find_conflicts.py", "--skill", 1), ("trigger_eval.py", 1), ("install_skill.py", "add", 1)]
        real = os.path.expanduser
        with mock.patch.object(os.path, "expanduser", lambda path: os.fspath(path) if "nobody" in str(path) else real(path)):           # what they answer
            for name, *args in ways:
                with self.subTest(script=name, args=args):
                    out = run_script(name, *("~nobody-here/skill" if a == 1 else a for a in args))
                    self.assertEqual((out.returncode, "Traceback" in out.stderr), (2, False), out.stderr)

    def test_documentation_says_how_to_use_each_script(self):
        for name in PUBLIC:
            with self.subTest(script=name):
                doc = ast.get_docstring(ast.parse((SCRIPTS / name).read_text(encoding="utf-8")))
                self.assertIn("Exit codes:", doc)
                self.assertRegex(doc, r"Examples?:")

    def test_syntax_works_from_python_3_9(self):
        for p in SCRIPTS.glob("*.py"):
            with self.subTest(script=p.name):
                ast.parse(p.read_text(encoding="utf-8"), feature_version=(3, 9))

    @unittest.skipIf(sys.version_info < (3, 12), "an older Python refuses these f-strings by itself")
    def test_no_fstring_needs_python_3_12(self):
        refused = ('f"{a["b"]}"', """f'{a['b']}'""", 'f"{chr(10).join(a) + "x"}"', """f"{a.replace('\\n', '')}\"""", 'f"{a  # why\n}"', 'f"{\na}"', """f"{f'{b}"'}\"""")
        accepted = ("""f"{a['b']}\"""", """f'{a["b"]}\\n'""", 'f"""{a["b"]}\n{\na}"""', """f"{a:>{b}} {{'c'}} {f'{d}'}\"""")
        self.assertEqual([s for s in refused if not newer_fstrings(s)], [])
        self.assertEqual([s for s in accepted if newer_fstrings(s)], [])
        for p in [*SCRIPTS.glob("*.py"), *Path(__file__).parent.rglob("*.py")]:
            with self.subTest(file=p.name):
                self.assertEqual(newer_fstrings(p.read_text(encoding="utf-8")), [])

    def test_no_cache_is_left_in_the_skill(self):
        self.assertFalse((SCRIPTS / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main()
