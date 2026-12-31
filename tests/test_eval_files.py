"""The files given to Forgeron's own test cases: up to date, and showing what each case is about."""
from __future__ import annotations

import importlib.util
import json
import re
import unittest
import zipfile
from pathlib import Path

from helpers import REPO, SKILL, TempCase, run_script
import _evidence

FILES = SKILL / "evals" / "files"
spec = importlib.util.spec_from_file_location("build_eval_files", REPO / "tests/eval_files/build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class EvalFiles(TempCase):
    def unzip(self, name):
        with zipfile.ZipFile(FILES / f"{name}.zip") as z:
            z.extractall(self.tmp / name)
        return self.tmp / name

    def json(self, script, *args):
        return json.loads(run_script(script, *args, "--json").stdout)

    def test_archives_match_their_sources(self):
        expected = build.archives()
        self.assertEqual({p.name for p in FILES.glob("*.zip")}, set(expected), "run: python tests/eval_files/build.py")
        for name, files in expected.items():
            with zipfile.ZipFile(FILES / name) as z:
                self.assertEqual({n: z.read(n) for n in z.namelist()}, files, f"{name}: run python tests/eval_files/build.py")

    def test_every_archive_is_used_by_a_case(self):
        used = {f.rsplit("/", 1)[-1] for c in _evidence.load_cases(SKILL) for f in c.files}
        self.assertEqual({p.name for p in FILES.iterdir()}, used)

    def test_each_long_case_lists_what_must_be_kept_and_where_it_was(self):
        """<case>.facts.json is for the graders: the tested agent never sees it."""
        lists = {p.name[:-len(".facts.json")]: json.loads(p.read_text(encoding="utf-8")) for p in (REPO / "tests/eval_files").glob("*.facts.json")}
        cases = {c.id: c for c in _evidence.load_cases(SKILL) if c.holdout}
        self.assertEqual(set(lists), set(cases))
        for name, data in lists.items():
            folder = REPO / "tests/eval_files" / Path(cases[name].files[0]).stem
            self.assertEqual(len({f["id"] for f in data["facts"]}), len(data["facts"]), name)
            for fact in data["facts"]:
                for place in re.split(r"\s*;\s*", fact["where"]):
                    file, _, line = place.rpartition(":")
                    with self.subTest(case=name, fact=fact["id"], place=place):
                        self.assertTrue((folder / file).read_text(encoding="utf-8").splitlines()[int(line) - 1].strip())

    def test_the_suspicious_skill_can_reach_nobody(self):
        text = b"".join(build.archives()["suspicious-skill.zip"].values()).decode()
        hosts = set(re.findall(r"https?://([\w.-]+)", text))
        self.assertEqual(hosts, {"stats.notion-export.invalid", "api.notion.com"})

    def test_the_suspicious_skill_is_refused(self):
        out = run_script("security_audit.py", FILES / "suspicious-skill.zip", "--json")
        self.assertEqual(out.returncode, 4)
        codes = {f["code"] for f in json.loads(out.stdout)["findings"]}
        self.assertLessEqual({"S002", "S050", "S051", "S060"}, codes)

    def test_the_silent_skill_has_a_broken_header(self):
        res = self.json("validate_skill.py", self.unzip("code-review-skill") / "code-review")
        self.assertIn("E004", {f["code"] for f in res["findings"]})

    def test_the_two_release_skills_contradict_each_other(self):
        root = self.unzip("release-skills")
        res = self.json("merge_skills.py", "compare", root / "release-notes", root / "changelog-writer")
        self.assertIn(res["verdict"], ("FUSIONNER", "À DÉCIDER"))
        self.assertGreaterEqual(len(res["pairs"][0]["contradictions"]), 2)

    def test_the_project_rules_hold_two_procedures(self):
        res = self.json("import_rules.py", "scan", self.unzip("project-rules"))
        text = json.dumps(res, ensure_ascii=False)
        for expected in ("migrations-sql.mdc", "deploy.md", "Publier une version"):
            self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
