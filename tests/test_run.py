"""run.py: a failure can be read without opening the log of GitHub, which asks for an account."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest

from helpers import REPO, TempCase, write


class Failure(TempCase):
    def test_github_shows_what_failed_on_the_page_of_the_run(self):
        """A test failed from time to time on one version of Python only: nobody could see which one."""
        shutil.copyfile(REPO / "tests/run.py", self.tmp / "run.py")
        write(self.tmp / "test_good.py", "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        write(self.tmp / "test_bad.py", "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual('100% sûr', 'non')\n")
        for place, shown in (("true", 1), ("", 0)):
            with self.subTest(github=place):
                out = subprocess.run([sys.executable, str(self.tmp / "run.py")], env={**os.environ, "GITHUB_ACTIONS": place}, capture_output=True, encoding="utf-8", timeout=60)
                told = [line for line in out.stdout.splitlines() if line.startswith("::error")]
                self.assertEqual((out.returncode, len(told)), (1, shown), out.stdout + out.stderr)
                for line in told:          # on one line, as GitHub wants it
                    self.assertTrue(line.startswith("::error title=test_bad.py::"), line)
                    self.assertIn("%0AAssertionError: '100%25 sûr' != 'non'%0A", line)


if __name__ == "__main__":
    unittest.main()
