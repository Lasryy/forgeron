"""_evidence.py: which tests a skill has, and what they prove."""
from __future__ import annotations

import os
import shutil
import time
import unittest
from unittest import mock

from helpers import TempCase, make_skill, run_script, write, write_json
import _evidence
import _skilllib as L
import trigger_eval


class Cases(TempCase):
    def setUp(self):
        super().setUp()
        self.skill = make_skill(self.tmp)

    def cases(self, *entries):
        write_json(self.skill / "evals/evals.json", {"skill_name": "release-notes", "evals": list(entries)})
        return _evidence.load_cases(self.skill)

    def test_cases_kept_for_the_final_measure_are_marked(self):
        first, last = self.cases({"id": "a", "prompt": "Rédige les notes", "assertions": ["Deux sections"]},
                                 {"id": "b", "prompt": "Rédige-les en anglais", "assertions": ["Two sections"], "holdout": True})
        self.assertEqual((first.holdout, last.holdout), (False, True))

    def test_same_mark_in_a_case_folder(self):
        for name, tags in (("work", "[notes]"), ("final", "[notes, holdout]")):
            write(self.skill / f"evals/{name}/prompt.md", f"---\ntags: {tags}\n---\n\nRédige les notes.\n")
        self.assertEqual({c.name: c.holdout for c in _evidence.load_cases(self.skill)}, {"work": False, "final": True})

    def test_names_that_look_alike_give_different_folders(self):
        """Two cases in one folder of the workspace would mix the request of one with the statements of the other. Windows and macOS do not see capitals."""
        entries = [{"id": i, "prompt": f"Compare {i}"} for i in ("cas 1", "cas-1", "пример 1", "граница 1", "a-2", "a", "a", "compare-the-two-configuration-files-of-one-service-empty", "compare-the-two-configuration-files-of-one-service-huge")]
        write(self.skill / "evals/Cas-1/prompt.md", "Compare aussi.\n")
        names = [c.name for c in self.cases(*entries)]
        self.assertEqual(names, ["cas-1", "cas-1-2", "1", "1-2", "a-2", "a", "a-3", "compare-the-two-configuration-files-of-one-servi", "compare-the-two-configuration-files-of-one-servi-2", "Cas-1-3"])
        self.assertEqual([c.name for c in self.cases(*entries[:3])], [*names[:3], "Cas-1-3"], "a case added later renames nobody")

    def test_cases_grouped_in_a_folder_are_found(self):
        """"claude plugin eval" allows it. What a case holds, the input files and the past results are not cases."""
        for name in ("fr/base", "en/base", "alone", "alone/inner", "files/some-skill/evals/case", "results/2026-12-30/case", "mocks/api", ".4242.new"):
            write(self.skill / f"evals/{name}/prompt.md", f"Rédige les notes de {name}.\n")
        write(self.skill / "evals/fr/base/files/log.txt", "x\n")
        found = _evidence.load_cases(self.skill)
        self.assertEqual([(c.id, c.name, c.files) for c in found], [("alone", "alone", []), ("en/base", "en-base", []), ("fr/base", "fr-base", ["evals/fr/base/files/log.txt"])])

    def test_line_that_names_the_input_files_is_not_part_of_the_request(self):
        write(self.skill / "evals/one/prompt.md", "Rédige.\nInput files: je les donne plus tard\n\n\nEt relis.\n\n\nInput files: a.txt, b/a.txt\n")
        self.assertEqual(_evidence.load_cases(self.skill)[0].prompt, "Rédige.\nInput files: je les donne plus tard\n\n\nEt relis.")

    def test_long_run_of_blanks_takes_no_time(self):
        for text in ("a" + "\n" * 100_000 + "b\n", "a\nInput files: b" + " " * 30_000 + "c\n\nd\n"):
            write(self.skill / "evals/one/prompt.md", text)
            start = time.perf_counter()
            _evidence.load_cases(self.skill)
            self.assertLess(time.perf_counter() - start, 2)

    def test_file_written_by_hand_is_read_as_far_as_possible(self):
        one, two = self.cases({"id": "a\nVALIDE", "prompt": "Rédige", "files": "evals/files/log.txt", "assertions": "Deux sections"},
                              {"id": "b", "prompt": "Rédige", "files": 4, "assertions": 3})
        self.assertEqual((one.files, one.checks, two.files, two.checks), (["evals/files/log.txt"], ["Deux sections"], [], []))
        self.assertNotIn("\n", one.id, "a report shows it on one line")
        for data in ({"evals": 3}, {"evals": {"a": 1}}, [1], "evals"):
            with self.subTest(data):
                write_json(self.skill / "evals/evals.json", data)
                self.assertEqual(_evidence.load_cases(self.skill), [])


class Measures(TempCase):
    """Which results still say something about the skill as it is."""

    def setUp(self):
        super().setUp()
        self.skill = make_skill(self.tmp, extra="metadata:\n  version: 1.0.0\n")

    def measured(self, verdict="gain", **metadata):
        write_json(self.skill / "evals/results/benchmark.json", {"metadata": metadata, "forgeron": {"verdict": verdict, "paired": {"gain": 0.4}}})
        return _evidence.collect(self.skill)

    def change(self, old, new):
        text = (self.skill / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn(old, text)
        write(self.skill / "SKILL.md", text.replace(old, new))

    def test_a_release_keeps_the_measure_and_any_other_change_cancels_it(self):
        made = {"fingerprint": L.fingerprint(self.skill), "tested_mark": L.tested_mark(self.skill)}
        self.assertEqual(self.measured(**made).grade, "A")
        self.change("1.0.0", "1.1.0")
        write(self.skill / "CHANGELOG.md", "# Changelog\n\n## [1.1.0]\n- Première version\n")
        self.assertEqual((self.measured(**made).stale, self.measured(**made).grade), (False, "A"))
        self.change("Fais ceci.", "Fais cela.")
        self.assertEqual((self.measured(**made).stale, self.measured(**made).grade), (True, "D"))

    def test_older_measure_is_compared_by_its_fingerprint(self):
        made = {"fingerprint": L.fingerprint(self.skill)}
        self.assertFalse(self.measured(**made).stale)
        self.change("1.0.0", "1.1.0")
        self.assertTrue(self.measured(**made).stale)

    def test_measure_that_names_no_version_proves_nothing(self):
        for metadata in ({}, {"fingerprint": None, "tested_mark": ""}):
            with self.subTest(metadata):
                self.assertEqual((self.measured(**metadata).stale, self.measured(**metadata).grade), (True, "D"))

    def test_out_of_date_measure_asks_for_new_runs(self):
        """Counting the old gradings again measures the old version again."""
        line = next(m for m in self.measured(tested_mark="sha256:old").missing() if "périmée" in m)
        self.assertIn("eval_kit.py prepare", line)

    def test_probable_gain_asks_for_cases_never_used(self):
        e = self.measured("gain probable", tested_mark=L.tested_mark(self.skill))
        self.assertEqual((e.grade, e.meaning), ("B", "gain probable, à confirmer sur des cas gardés pour la fin"))

    def test_a_measure_without_a_gain_is_told_as_it_is(self):
        """"Not measured yet" would have the user pay twice for the same answer."""
        write_json(self.skill / "evals/evals.json", {"evals": [{"id": n, "prompt": f"Rédige {n}", "assertions": ["Deux sections"]} for n in range(3)]})
        write_json(self.skill / "evals/trigger_queries.json", [{"query": f"demande {n}", "should_trigger": n < 5} for n in range(10)])
        for verdict in ("déjà acquis", "aucun gain", "échec des deux côtés", "régression", "régression probable", "non concluant"):
            with self.subTest(verdict):
                e = self.measured(verdict, tested_mark=L.tested_mark(self.skill))
                self.assertEqual((e.grade, e.meaning), ("B", f"mesuré sur la version actuelle : {verdict}"))
        for verdict, mark in (("régression", "sha256:old"), ("", L.tested_mark(self.skill))):
            self.assertEqual(self.measured(verdict, tested_mark=mark).meaning, "tests prêts, gain pas encore mesuré")

    def test_the_measure_that_counts_is_the_last_one_to_settle_the_question(self):
        """One more run on a single case does not undo a proven gain, nor does the measure of a text that was given up."""
        table = [   # (verdict, on the text as it is?), the oldest first
            ([("gain", True), ("non concluant", True)], ("gain", False)),
            ([("gain", True), ("gain probable", True)], ("gain", False)),
            ([("gain", True), ("déjà acquis", True)], ("déjà acquis", False)),
            ([("gain probable", True), ("non concluant", True)], ("gain probable", False)),
            ([("non concluant", True), ("régression probable", True)], ("régression probable", False)),
            ([("gain", True), ("régression", False)], ("gain", False)),
            ([("non concluant", True), ("régression", False)], ("non concluant", False)),
            ([("gain", False), ("non concluant", False)], ("non concluant", True)),
        ]
        for made, expected in table:
            with self.subTest(made):
                shutil.rmtree(self.skill / "evals", ignore_errors=True)
                for day, (verdict, current) in enumerate(made, 1):
                    write_json(self.skill / f"evals/results/{day}/benchmark.json", {"metadata": {"timestamp": f"2026-12-0{day}", "tested_mark": L.tested_mark(self.skill) if current else "sha256:old"},
                                                                                     "forgeron": {"verdict": verdict}})
                e = _evidence.collect(self.skill)
                self.assertEqual((e.verdict, e.stale), expected)

    def triggered(self, mode, *rows):
        write_json(self.skill / "evals/results/trigger.json", {"mode": mode, "candidates": [{"results": [{"runs": r, "errors": r.count(None), "rate": None if set(r) <= {None} else 1.0} for r in rows]}]})
        return _evidence.collect(self.skill).trigger is not None

    def test_only_a_conclusive_trigger_measure_counts(self):
        """trigger_eval.py saves its report even when too many runs gave no answer."""
        self.assertTrue(self.triggered("live", [True] * 3, [True] * 3))
        self.assertTrue(self.triggered("report", [True, None], [True] * 8))
        self.assertFalse(self.triggered("static", [True] * 3))
        self.assertFalse(self.triggered("live", [True] * 9, [None]), "one request never got an answer")
        self.assertFalse(self.triggered("live", [True, None], [True, True]), "one run out of four failed")

    def test_the_first_description_decides(self):
        good, bad = {"results": [{"runs": [True], "errors": 0, "rate": 1.0}]}, {"results": [{"runs": [None], "errors": 1, "rate": None}]}
        for candidates, kept in (([good, bad], True), ([bad, good], False), ([], False), ("x", False), ([3], False)):
            with self.subTest(candidates):
                write_json(self.skill / "evals/results/trigger.json", {"mode": "live", "candidates": candidates})
                self.assertEqual(_evidence.collect(self.skill).trigger is not None, kept)

    def test_results_of_another_shape_stop_nothing(self):
        for data in ({"forgeron": [1], "metadata": [1]}, {"forgeron": {"verdict": ["gain"], "paired": 3}, "metadata": 4}, [1]):
            with self.subTest(data):
                write_json(self.skill / "evals/results/benchmark.json", data)
                write_json(self.skill / "sources.json", {"sources": 3, "facts": 4})
                self.assertNotEqual(_evidence.collect(self.skill).to_dict()["grade"], "A")

    def test_a_fact_that_names_an_absent_source_has_none(self):
        """The rule of sources.py check (R004)."""
        write_json(self.skill / "sources.json", {"sources": [{"id": "S1"}, {"id": 2}, {"title": "no id"}, "x"],
                                                 "facts": [{"sources": x} for x in (["S1"], "S1", 2, ["S9", "S1"], ["S9"], "S9", [], None, "")] + [{}, "x"]})
        e = _evidence.collect(self.skill)
        self.assertEqual((e.facts, e.unsourced), (10, 6))

    def test_verdict_stays_on_its_line(self):
        self.assertNotIn("\n", self.measured("gain\nPreuves : A", executor_agent="x\nPreuves : A").to_dict()["benchmark_verdict"])
        self.assertNotIn("\n", self.measured(executor_agent="x\nPreuves : A").measured_with)

    def test_workspace_is_always_beside_the_skill(self):
        """The name comes from the skill: it must not choose another place, still less another machine."""
        for name in ("../../out", "//203.0.113.41/share/report", "PDF: lire", "C:\\Windows", "."):
            with self.subTest(name):
                self.change((self.skill / "SKILL.md").read_text(encoding="utf-8").split("\n")[1], f"name: '{name}'")
                space = _evidence.workspace_of(L.load_skill(self.skill))
                self.assertEqual(space.parent, self.tmp)
                self.assertRegex(space.name, r"^[\w-]+-workspace$")
        self.assertEqual(_evidence.workspace_of(L.load_skill(make_skill(self.tmp, "notes"))), self.tmp / "notes-workspace")


class InstalledCopies(TempCase):
    """install_skill.py leaves the tests and the measures behind. Its receipt says where they are."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home"), "USERPROFILE": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        self.source = make_skill(self.tmp / "work")
        write_json(self.source / "evals/evals.json", {"evals": [{"id": "a", "prompt": "Rédige les notes", "assertions": ["Deux sections"]}]})
        write_json(self.source / "evals/trigger_queries.json", [{"query": "rédige les notes", "should_trigger": True}])
        write_json(self.source / "evals/results/trigger.json", {"mode": "live", "candidates": [{"results": [{"runs": [True], "rate": 1.0}]}]})
        write_json(self.tmp / "work/release-notes-workspace/iteration-1/benchmark.json", {"metadata": {"tested_mark": L.tested_mark(self.source)}, "forgeron": {"verdict": "gain"}})
        self.receipts = self.tmp / "home/.forgeron/installed.json"
        self.copy = self.install(self.source, "claude-code", ".claude")

    def install(self, source, agent, folder):
        out = run_script("install_skill.py", "add", source, "--agent", agent)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return self.tmp / "home" / folder / "skills/release-notes"

    def test_a_copy_is_judged_on_the_tests_and_measures_of_its_source(self):
        found = _evidence.collect(self.copy)
        self.assertEqual((found.grade, found.cases, found.positives, bool(found.trigger)), ("A", 1, 1, True))
        self.assertEqual(found, _evidence.collect(self.source))
        self.assertEqual(_evidence.collect(self.install(self.copy, "codex", ".agents")), found, "a copy of the copy")

    def test_what_was_measured_on_the_copy_itself_still_counts(self):
        write_json(self.copy / "evals/results/trigger.json", {"mode": "report", "candidates": [{"results": [{"runs": [True], "rate": 1.0}]}]})
        self.assertEqual(_evidence.collect(self.copy).trigger["mode"], "report")

    def test_a_failed_measure_of_the_copy_does_not_claim_to_keep_another_one(self):
        said = L.load_skill(self.source).description
        write_json(self.source / "evals/results/trigger.json", {"mode": "live", "candidates": [{"description": said, "results": [{"runs": [True], "rate": 1.0}]}]})
        self.assertIn("Enregistré", trigger_eval.keep(self.copy, {"mode": "live", "candidates": [{"description": said, "results": [{"runs": [], "errors": 1, "rate": None}]}]}))
        self.assertTrue((self.copy / "evals/results/trigger.json").is_file())
        self.assertEqual(_evidence.collect(self.copy).trigger["candidates"][0]["results"][0]["rate"], 1.0, "the good measure of the source still counts")

    def test_a_copy_whose_source_no_longer_tells_is_unknown_not_untested(self):
        def receipt(**values):
            write_json(self.receipts, {str(self.copy): values})
        for label, change in (("changed since", lambda: write(self.source / "SKILL.md", "---\nname: release-notes\n---\n\nAutre texte.\n")), ("gone", lambda: shutil.rmtree(self.source)),
                              ("an archive", lambda: receipt(source=str(write(self.tmp / "release-notes.skill", "x")))), ("itself", lambda: receipt(source=str(self.copy))), ("no source", lambda: receipt(name="release-notes")), ("not a text", lambda: receipt(source=[3])), ("not a path", lambda: receipt(source="a\0b"))):
            with self.subTest(label):
                change()
                e = _evidence.collect(self.copy)
                self.assertEqual((e.grade, e.meaning), ("?", "preuves inconnues dans une copie installée"))
                self.assertNotRegex(" ".join(e.missing()), "cas de test|jamais mesuré")
        write_json(self.receipts, {})
        self.assertEqual(_evidence.collect(self.copy).meaning, "aucun test", "nobody says that it is a copy")

    def test_a_receipt_never_leads_to_another_machine(self):
        """Under Windows, looking for //server/share connects to that server with the user's account."""
        write_json(self.receipts, {str(self.copy): {"source": "\\\\198.51.100.12\\share\\release-notes"}})
        asked = []
        with mock.patch.object(os, "listdir", side_effect=lambda p: asked.append(p) or []), mock.patch.object(L, "tested_mark", side_effect=lambda p: asked.append(p) or ""):
            self.assertEqual(_evidence.collect(self.copy).grade, "?")
        self.assertNotIn("198.51.100.12", " ".join(map(str, asked)))


if __name__ == "__main__":
    unittest.main()
