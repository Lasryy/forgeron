"""benchmark.py: standard output, paired comparison, honest verdicts."""
from __future__ import annotations

import itertools
import json
import os
import unittest

from helpers import TempCase, make_skill, run_script, write, write_json
import _evidence
import _skilllib as L
import _stats
import benchmark


class Stats(unittest.TestCase):
    def test_interval_of_a_rate(self):
        self.assertEqual(_stats.wilson(0, 0), (0.0, 1.0))
        low, high = _stats.wilson(10, 10)
        self.assertTrue(0.7 < low < 0.75 and high == 1.0)

    def test_one_value_has_no_spread(self):
        self.assertEqual(_stats.describe([0.5]), {"mean": 0.5, "stddev": None, "min": 0.5, "max": 0.5, "n": 1})
        self.assertIsNone(_stats.describe([])["mean"])

    def test_interval_of_a_mean_is_wide_when_values_are_few(self):
        self.assertIsNone(_stats.mean_interval([1.0, 0.0]))
        self.assertEqual(_stats.mean_interval([0.5, 0.5, 0.5]), (0.5, 0.5))
        self.assertEqual(_stats.mean_interval([0.2, 0.5, 0.8]), (-0.2453, 1.0))   # 0.5 ± 4.303 × 0.3 / √3, cut at 1
        low, high = _stats.mean_interval([0.1, 0.3] * 25)
        self.assertTrue(0.16 < low < 0.18 and 0.22 < high < 0.24, (low, high))

    def test_gains_are_compared_with_gains_of_random_sign(self):
        self.assertEqual(_stats.sign_flip([]), 1.0)
        self.assertEqual(_stats.sign_flip([0, 0, 0]), 1.0)
        self.assertEqual(_stats.sign_flip([0.5, -0.5]), 1.0)
        self.assertAlmostEqual(_stats.sign_flip([0.5] * 5), 2 / 32)
        self.assertAlmostEqual(_stats.sign_flip([0.5] * 6), 2 / 64)
        self.assertAlmostEqual(_stats.sign_flip([-0.5] * 6), 2 / 64)
        self.assertAlmostEqual(_stats.sign_flip([0.5, 0.5, 0.5, 0.5, 0, 0]), 2 / 16)   # a tie proves nothing
        many = [0.3, 0.2, 0.4, -0.1] * 5
        self.assertLess(_stats.sign_flip(many), 0.01)
        self.assertEqual(_stats.sign_flip(many), _stats.sign_flip(many))

    def test_votes_are_compared_with_a_coin_toss(self):
        self.assertEqual(_stats.sign_test(0, 0), 1.0)
        self.assertEqual(_stats.sign_test(3, 3), 1.0)
        self.assertAlmostEqual(_stats.sign_test(6, 0), 0.03125)
        self.assertAlmostEqual(_stats.sign_test(0, 5), 0.0625)


# Six requests that have nothing in common.
ASKED = ("Rédige les notes", "Traduis l'annonce", "Résume les correctifs", "Prépare le courriel", "Liste les retraits", "Compare deux étiquettes")


class Benchmark(TempCase):
    def setUp(self):
        super().setUp()
        self.it = self.tmp / "release-notes-workspace" / "iteration-1"

    def grade(self, case, config, results, run=None, tokens=1000, ms=5000, key="expectations"):
        folder = self.it / case / config / (f"run-{run}" if run else "")
        write_json(folder / "grading.json", {key: [{"text": t, "passed": p, "evidence": "vu"} for t, p in results.items()]})
        write_json(folder / "timing.json", {"total_tokens": tokens, "duration_ms": ms})

    def run_it(self, *args, code=0):
        out = run_script("benchmark.py", self.it, *args, "--json")
        self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return json.loads(out.stdout) if code == 0 else out

    def fill(self, cases, runs, with_skill, without_skill):
        for c in range(cases):
            for r in range(1, runs + 1):
                self.grade(f"cas-{c}", "with_skill", {f"a{i}": p for i, p in enumerate(with_skill)}, r, tokens=2700, ms=18000)
                self.grade(f"cas-{c}", "without_skill", {f"a{i}": p for i, p in enumerate(without_skill)}, r)

    def plan(self, **known):
        """What "eval_kit.py prepare" wrote about these runs."""
        write_json(self.it / "runs.json", {"runs": [], **known})

    def test_file_follows_the_standard_format(self):
        self.fill(2, 1, [True, True], [True, False])
        self.run_it("--model", "sonnet")
        b = json.loads((self.it / "benchmark.json").read_text(encoding="utf-8"))
        self.assertEqual(b["metadata"]["skill_name"], "release-notes")
        self.assertEqual((b["metadata"]["executor_model"], b["metadata"]["runs_per_configuration"]), ("sonnet", 1))
        self.assertEqual(b["run_summary"]["with_skill"]["pass_rate"]["mean"], 1.0)
        self.assertEqual(b["run_summary"]["delta"], {"pass_rate": "+0.50", "time_seconds": "+13.0", "tokens": "+1700"})
        run = b["runs"][0]
        self.assertEqual({"eval_id", "eval_name", "configuration", "run_number", "result", "expectations", "notes"} - set(run), set())
        self.assertEqual((run["result"]["passed"], run["result"]["total"], run["result"]["time_seconds"]), (2, 2, 18.0))
        self.assertTrue(all(isinstance(n, str) for n in b["notes"]))

    def test_clear_gain(self):
        self.fill(6, 1, [True, True, True], [True, False, False])
        self.plan(final=True)
        f = self.run_it()["forgeron"]
        self.assertEqual(f["verdict"], "gain")
        self.assertEqual({k: f["paired"][k] for k in ("cases", "wins", "losses", "ties", "chance")}, {"cases": 6, "wins": 6, "losses": 0, "ties": 0, "chance": 0.031})
        self.assertEqual((f["paired"]["target_rate"], f["paired"]["baseline_rate"]), (1.0, 0.3333))

    def test_a_gain_is_only_probable_on_cases_used_to_write_the_skill(self):
        for baseline in ("without_skill", "old_skill"):
            self.it = self.it.parent / baseline
            for cases, final, word in ((4, False, "gain probable"), (6, False, "gain probable"), (6, True, "gain")):
                for c, prompt in enumerate(ASKED[:cases]):
                    self.grade(f"cas-{c}", "with_skill", {"x": True})
                    self.grade(f"cas-{c}", baseline, {"x": False})
                    write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": prompt})
                with self.subTest(baseline=baseline, cases=cases, final=final):
                    self.plan(final=final)
                    f = self.run_it()["forgeron"]
                    self.assertEqual((f["verdict"], "6 cas gardés pour la fin" in f["advice"], f["warnings"]), (word, not final, []))

    def test_a_gain_is_only_probable_when_nothing_proves_that_its_cases_were_kept(self):
        self.fill(6, 1, [True], [False])
        for prepared in (False, True):      # by hand, then by an older eval_kit.py
            if prepared:
                self.plan()
            res = self.run_it()
            self.assertEqual((res["forgeron"]["verdict"], res["metadata"]["final"]), ("gain probable", None))
            for said in ("rien ne dit que ces cas étaient gardés pour la fin", "« holdout »", "--skill", "eval_kit.py prepare --final"):
                self.assertIn(said, res["forgeron"]["advice"])
        self.fill(6, 1, [False], [True])
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], [w for w in f["warnings"] if "gardés" in w]), ("régression", []), "bad news needs no such proof")

    def test_too_few_cases_that_nobody_knows_to_be_kept_is_said_too(self):
        self.fill(4, 1, [True], [False])
        f = self.run_it()["forgeron"]
        self.assertIn("2 cas où le skill l'emporte", f["advice"])
        self.assertTrue(any("rien ne dit que ces cas étaient gardés" in w for w in f["warnings"]), f["warnings"])

    def test_the_tests_of_the_skill_tell_which_cases_were_kept(self):
        def skill(*kept):
            return make_skill(self.tmp, files={"evals/evals.json": json.dumps({"evals": [{"id": f"cas-{c}", "prompt": p, "holdout": k} for c, (p, k) in enumerate(zip((*ASKED, "Autre"), kept))]})})
        self.fill(6, 1, [True], [False])
        for kept, final, word in (((True,) * 5, None, "gain probable"), ((True,) * 7, True, "gain"), ((True,) * 5 + (False,), None, "gain probable"), ((True,) * 6, True, "gain")):
            with self.subTest(kept=kept):
                res = self.run_it("--skill", skill(*kept))
                self.assertEqual((res["metadata"]["final"], res["forgeron"]["verdict"]), (final, word))
        self.assertEqual(self.run_it()["forgeron"]["verdict"], "gain", "what was known about these results stays known")
        self.plan(final=False)
        res = self.run_it("--skill", self.tmp / "release-notes")
        self.assertEqual((res["metadata"]["final"], res["forgeron"]["verdict"]), (False, "gain probable"), "what was really run wins over the marks")

    def test_copies_of_one_request_are_not_different_cases(self):
        asked = ["Traduis l'annonce", "Prépare le courriel aux partenaires", *(f"Rédige les notes de la version 2.{c}" for c in range(6))]
        self.fill(8, 1, [True], [False])
        for c, prompt in enumerate(asked):
            write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": prompt})
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["cases"], len(f["paired"]["by_case"])), ("gain probable", 3, 8))
        self.assertIn("3 cas où le skill l'emporte", f["advice"])
        self.assertTrue(any(w.startswith("5 cas presque identique(s)") and "cas-3 (comme cas-2)" in w for w in f["warnings"]), f["warnings"])

    def test_one_request_written_six_times_is_one_case(self):
        self.fill(6, 1, [True], [False])
        for c in range(6):
            write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": f"Rédige les notes de la version 2.{c}"})
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["cases"]), ("non concluant", 1))
        self.assertIn("il en faut 3 pour un premier avis", f["advice"])

    def test_requests_that_look_alike_but_expect_other_results_are_different_cases(self):
        self.fill(6, 1, [True], [False])
        self.plan(final=True)
        for c in range(6):
            write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": f"Relance le client, retard de {5 * c + 3} jours", "assertions": [f"le ton est celui du palier {c}"]})
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["cases"]), ("gain", 6))

    def test_without_a_list_of_statements_the_graded_ones_tell_what_was_expected(self):
        for expected, cases in (("le ton est celui du palier {}", 6), ("le ton est ferme", 1)):
            with self.subTest(expected=expected):
                for c in range(6):
                    for config in ("with_skill", "without_skill"):
                        self.grade(f"cas-{c}", config, {expected.format(c): config == "with_skill"})
                    write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": f"Relance le client, retard de {5 * c + 3} jours"})
                self.assertEqual(self.run_it()["forgeron"]["paired"]["cases"], cases)

    def test_cases_whose_request_is_unknown_may_repeat_each_other(self):
        for cases in (1, 6):
            self.fill(cases, 1, [True], [False])
            self.assertEqual(any("cas identiques" in w for w in self.run_it()["forgeron"]["warnings"]), cases > 1)
        skill = make_skill(self.tmp, files={"evals/evals.json": json.dumps({"evals": [{"id": f"cas-{c}", "prompt": "Rédige les notes"} for c in range(6)]})})
        f = self.run_it("--skill", skill)["forgeron"]
        self.assertEqual((f["paired"]["cases"], any("cas identiques" in w for w in f["warnings"])), (1, False), "the tests of the skill know the requests")

    def test_one_request_on_six_files_is_six_cases(self):
        self.fill(6, 1, [True], [False])
        self.plan(final=True)
        for c in range(6):
            write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": "Résume ce contrat en dix lignes", "files_mark": f"{c:016x}"})
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["cases"]), ("gain", 6))

    def test_twin_cases_share_one_vote(self):
        """Four copies of a win would drown the case that was lost."""
        asked = ["Rédige les notes de la version"] * 4 + ["Traduis l'annonce", "Résume les correctifs du trimestre", "Prépare le courriel aux partenaires",
                                                         "Liste les changements incompatibles", "Compare deux étiquettes", "Explique le retrait de l'export"]
        for c in range(len(asked)):
            self.grade(f"cas-{c}", "with_skill", {"x": c != 9})
            self.grade(f"cas-{c}", "without_skill", {"x": c == 9})
        self.plan(final=True)
        self.assertEqual(self.run_it()["forgeron"]["verdict"], "gain")
        for c, prompt in enumerate(asked):
            write_json(self.it / f"cas-{c}/eval_metadata.json", {"prompt": prompt})
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], *(f["paired"][k] for k in ("cases", "wins", "losses", "chance"))), ("gain probable", 7, 6, 1, 0.125))

    def test_repeating_the_same_few_cases_does_not_prove_a_gain(self):
        self.fill(3, 5, [True, True], [True, False])
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["cases"], f["paired"]["runs_per_configuration"]), ("gain probable", 3, 15))
        self.assertIn("3 cas où le skill l'emporte", f["advice"])

    def test_the_cases_still_to_win_are_counted(self):
        """A tie proves nothing: six cases are not enough when one of them is equal."""
        for won, lost, tied, needed in ((3, 0, 0, 3), (3, 0, 2, 3), (4, 0, 2, 2), (5, 0, 1, 1), (6, 1, 0, 2)):
            with self.subTest(won=won, lost=lost, tied=tied):
                self.it = self.tmp / f"{won}-{lost}-{tied}-workspace/iteration-1"
                self.plan(final=True)
                said = []
                for more in range(needed + 1):
                    for c, (with_it, without) in enumerate([(True, False)] * (won + more) + [(False, True)] * lost + [(True, True)] * tied):
                        self.grade(f"cas-{c}", "with_skill", {"x": with_it})
                        self.grade(f"cas-{c}", "without_skill", {"x": without})
                    said.append(self.run_it()["forgeron"])
                self.assertEqual([f["verdict"] for f in said], ["gain probable"] * needed + ["gain"])
                self.assertIn(f"il faut encore au moins {needed} cas où le skill l'emporte", said[0]["advice"])

    def test_what_a_probable_regression_lacks_is_counted_too(self):
        for baseline, winner in (("without_skill", "l'agent seul"), ("old_skill", "l'ancienne version")):
            with self.subTest(baseline=baseline):
                self.it = self.tmp / f"{baseline}-workspace/iteration-1"
                for c in range(4):
                    self.grade(f"cas-{c}", "with_skill", {"x": False})
                    self.grade(f"cas-{c}", baseline, {"x": True})
                f = self.run_it()["forgeron"]
                self.assertEqual(f["verdict"], "régression probable")
                self.assertIn(f"il faut encore au moins 2 cas où {winner} l'emporte", f["advice"])

    def test_contradictory_cases_prove_nothing(self):
        for c, (a, b) in enumerate([(True, False), (False, True), (True, False), (False, True)]):
            self.grade(f"cas-{c}", "with_skill", {"x": a})
            self.grade(f"cas-{c}", "without_skill", {"x": b})
        self.assertEqual(self.run_it()["forgeron"]["verdict"], "non concluant")

    def test_no_gain_has_three_very_different_meanings(self):
        """Near zero, a gain says nothing by itself: known task, task nobody manages, or skill without effect."""
        for both, word, advice in (([True, True], "déjà acquis", "sans le skill"), ([False, False], "échec des deux côtés", "ne le retire pas"), ([True, False], "aucun gain", "marge"),
                                   ([True, True, False, False, False], "échec des deux côtés", "40 % de réussite avec le skill, 40 % sans")):
            with self.subTest(word=word):
                self.fill(6, 1, both, both)
                f = self.run_it()["forgeron"]
                self.assertEqual(f["verdict"], word)
                self.assertIn(advice, f["advice"])

    def test_saying_that_nothing_changed_takes_six_cases_too(self):
        """With a true gain of 20 points, three cases show no gap at all 22 times out of 100."""
        for both, trend in (([True, True], "100 % de réussite sans le skill : essaie des cas plus durs"), ([False, False], "0 % de réussite sans le skill : corrige"), ([True, False], "50 % de réussite sans le skill")):
            with self.subTest(both=both):
                self.fill(3, 1, both, both)
                f = self.run_it()["forgeron"]
                self.assertEqual(f["verdict"], "non concluant")
                for part in ("aucun écart sur 3 cas", trend, "il en faut 6 pour conclure"):
                    self.assertIn(part, f["advice"])

    def test_regression_is_judged_as_strictly_as_a_gain(self):
        self.fill(4, 1, [False, True], [True, True])
        self.assertEqual(self.run_it()["forgeron"]["verdict"], "régression probable")
        self.fill(6, 1, [False, True], [True, True])
        self.assertEqual(self.run_it()["forgeron"]["verdict"], "régression")

    def test_what_nobody_could_check_is_left_out(self):
        self.fill(3, 1, [True] * 4, [False] * 4)
        self.grade("cas-0", "with_skill", {**{f"a{i}": True for i in range(4)}, "invérifiable": None}, run=1)
        res = self.run_it()
        self.assertEqual({(r["result"]["total"], r["result"]["unverifiable"]) for r in res["runs"] if r["eval_name"] == "cas-0"}, {(4, 0), (4, 1)})
        self.assertEqual((res["forgeron"]["verdict"], res["forgeron"]["paired"]["gain"]), ("gain probable", 1.0))
        self.assertTrue(any("1 affirmation(s) invérifiable(s)" in w for w in res["forgeron"]["warnings"]), res["forgeron"])
        self.assertEqual(res["forgeron"]["assertions"]["always_failing"], [])

    def test_too_much_left_unchecked_forbids_any_verdict(self):
        self.fill(3, 1, [True, True, None], [False, False, None])
        f = self.run_it()["forgeron"]
        self.assertEqual(f["verdict"], "non concluant")
        self.assertIn("6 affirmation(s) sur 18", f["advice"])

    def test_a_case_that_nobody_could_check_counts_among_what_was_left_unchecked(self):
        """Seven wins out of seven, but the grader had no opinion on three cases out of ten: these may be the ones where the skill fails."""
        self.fill(10, 1, [True, True], [False, False])
        for case, config in itertools.product(("cas-0", "cas-1", "cas-2"), ("with_skill", "without_skill")):
            self.grade(case, config, {"a0": None, "a1": None}, run=1)
        f = self.run_it()["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["wins"]), ("non concluant", 7))
        self.assertIn("12 affirmation(s) sur 40", f["advice"])

    def test_a_statement_counts_only_when_both_sides_judged_it(self):
        """A careful grader who writes null on one side and false on the other must not make a gain."""
        self.fill(6, 1, [True] * 4 + [None], [True] * 4 + [False])
        res = self.run_it()
        p = res["forgeron"]["paired"]
        self.assertEqual((res["forgeron"]["verdict"], p["gain"], p["ties"], p["baseline_rate"]), ("déjà acquis", 0, 6, 1))
        self.assertEqual(res["run_summary"]["delta"]["pass_rate"], "+0.00")
        self.assertTrue(any("6 affirmation(s) jugée(s) dans une partie des essais seulement" in w for w in res["forgeron"]["warnings"]), res["forgeron"]["warnings"])

    def test_a_statement_judged_on_one_side_only_is_not_called_always_false(self):
        self.fill(6, 1, [True, None], [True, False])
        f = self.run_it()["forgeron"]["assertions"]
        self.assertEqual((len(f["non_discriminating"]), f["always_failing"]), (6, []))

    def test_a_statement_that_one_of_several_runs_could_not_judge_is_not_compared(self):
        self.fill(6, 2, [True, True], [True, False])
        for c in range(6):
            self.grade(f"cas-{c}", "without_skill", {"a0": True}, run=2)
        self.assertEqual(self.run_it()["forgeron"]["paired"]["gain"], 0)

    def test_a_case_with_no_common_statement_is_named_not_compared(self):
        self.fill(3, 1, [True], [False])
        self.grade("cas-0", "without_skill", {"autre": False}, run=1)
        f = self.run_it()["forgeron"]
        self.assertEqual(sorted(f["paired"]["by_case"]), ["cas-1", "cas-2"])
        self.assertTrue(any("non comparé" in w and "cas-0" in w for w in f["warnings"]), f["warnings"])
        for c in (1, 2):
            self.grade(f"cas-{c}", "without_skill", {"autre": False}, run=1)
        self.assertIn("mêmes affirmations", self.run_it()["forgeron"]["advice"])

    def test_a_grading_with_a_rate_only_keeps_its_rate(self):
        for case in ("a", "b", "c"):
            write_json(self.it / case / "with_skill/grading.json", {"summary": {"pass_rate": 0.67, "passed": 2, "total": 3}})
            write_json(self.it / case / "without_skill/grading.json", {"summary": {"pass_rate": 0.5}})
        self.assertEqual(self.run_it()["forgeron"]["paired"]["gain"], 0.1667)
        write_json(self.it / "a/with_skill/grading.json", {"summary": {"pass_rate": 90}})
        self.assertEqual([r["eval_name"] for r in self.run_it()["runs"] if r["configuration"] == "with_skill"], ["b", "c"], "a rate goes from 0 to 1")

    def test_only_true_and_false_are_opinions(self):
        for written, passed in ((True, True), ("true", True), (" FALSE ", False), (None, None), ("non", None), ("N/A", None), (1, None), ({"v": False}, None)):
            with self.subTest(written=written):
                write_json(self.it / "grading.json", {"expectations": [{"text": "a", "passed": written}, {"text": "b", "passed": True}]})
                self.assertIs(benchmark.load_run(self.it)["expectations"][0]["passed"], passed)

    def test_a_null_evidence_is_no_evidence(self):
        write_json(self.it / "grading.json", {"expectations": [{"text": "a", "passed": True, "evidence": None}]})
        self.assertEqual(benchmark.load_run(self.it)["expectations"][0]["evidence"], "")

    def test_an_opinion_nobody_can_read_is_reported_with_its_place(self):
        for wrong in ({"assertion": "a4", "passed": False}, {"text": "a4", "passed": "non"}, "a4"):
            with self.subTest(wrong=wrong):
                self.fill(3, 1, [True] * 4, [False] * 4)
                write_json(self.it / "cas-0/with_skill/run-1/grading.json", {"expectations": [*({"text": f"a{i}", "passed": True} for i in range(4)), wrong]})
                res = self.run_it()
                self.assertTrue(any("cas-0/with_skill/run-1" in w and "1 affirmation(s) mal notée(s)" in w for w in res["forgeron"]["warnings"]), res["forgeron"]["warnings"])
                self.assertEqual(res["runs"][0]["result"]["unverifiable"], 1)

    def test_a_run_without_a_usable_grading_is_named(self):
        self.fill(3, 2, [True], [False])
        write(self.it / "cas-0/with_skill/run-2/grading.json", '{"expectations": [{"text": "a0", "passed": false, "evidence": "il écrit "non""}]}')
        (self.it / "cas-1/without_skill/run-2/grading.json").unlink()
        self.plan(runs=[{"case": "cas-2", "configuration": "with_skill", "run": n, "folder": f"cas-2/with_skill/run-{n}"} for n in (2, 3)])
        f = self.run_it()["forgeron"]
        said, = (w for w in f["warnings"] if "sans note utilisable" in w)
        for part in ("3 essai(s)", "cas-0/with_skill/run-2", "cas-1/without_skill/run-2", "cas-2/with_skill/run-3"):
            self.assertIn(part, said)
        self.assertEqual(f["verdict"], "gain probable", "each case still has a grade on both sides")

    def test_a_case_graded_on_one_side_only_forbids_any_verdict(self):
        """The gradings that are missing are often those of the cases that went wrong."""
        self.fill(7, 1, [True], [False])
        grading = self.it / "cas-6/with_skill/run-1/grading.json"
        for content in ("{oops", '{"invalid": "panne"}'):
            write(grading, content)
            f = self.run_it()["forgeron"]
            self.assertEqual(f["verdict"], "non concluant")
            self.assertIn("1 cas noté(s) d'un seul côté (cas-6)", f["advice"])
        write_json(self.it / "cas-6/without_skill/run-1/grading.json", {"invalid": "panne"})
        self.plan(final=True)
        self.assertEqual(self.run_it()["forgeron"]["verdict"], "gain", "set aside on both sides")
        self.it = self.it.parent / "iteration-2"
        self.fill(2, 1, [], [False])
        self.assertIn("2 cas noté(s) d'un seul côté (cas-0, cas-1)", self.run_it()["forgeron"]["advice"], "all of them")

    def test_nothing_is_rounded_before_the_exact_test(self):
        """8 chances in 128 are 6.25 %, 103 in 2048 are 5.03 %: neither is under 5 %."""
        for total, with_it, without, chance in ((3, (0, 2, 2, 2, 2, 3, 3, 2), (0, 0, 0, 1, 1, 1, 1, 3), 0.062), (4, (4, 4, 3, 3, 3, 3, 3, 2, 1, 0, 0, 0), (0,) * 9 + (1, 2, 3), 0.05)):
            with self.subTest(total=total):
                for c, passed in enumerate(zip(with_it, without)):
                    for config, n in zip(("with_skill", "without_skill"), passed):
                        self.grade(f"cas-{c}", config, {f"a{i}": i < n for i in range(total)})
                f = self.run_it()["forgeron"]
                self.assertEqual((f["verdict"], f["paired"]["chance"]), ("gain probable", chance))

    def test_run_spoiled_by_an_outage_is_left_out_and_reported(self):
        self.fill(3, 1, [True], [False])
        write_json(self.it / "cas-0/with_skill/run-2/grading.json", {"invalid": "limite de débit atteinte"})
        res = self.run_it()
        self.assertEqual(res["run_summary"]["with_skill"]["pass_rate"]["n"], 3)
        self.assertTrue(any("cas-0" in w and "limite de débit atteinte" in w for w in res["forgeron"]["warnings"]), res["forgeron"]["warnings"])

    def test_two_models_are_not_comparable(self):
        self.fill(6, 1, [True], [False])
        for c in range(6):
            for config, model in (("with_skill", "claude-opus-5-6"), ("without_skill", "claude-haiku-5-5")):
                write_json(self.it / f"cas-{c}/{config}/run-1/timing.json", {"total_tokens": 1, "duration_ms": 1, "model": model})
        f = self.run_it()["forgeron"]
        self.assertEqual(f["verdict"], "non concluant")
        self.assertIn("claude-haiku-5-5", f["advice"])

    def test_models_and_agents_are_compared_case_by_case(self):
        """Both sides may name the same two models, and never oppose the same one to itself."""
        def ran(case, config, **who):
            write_json(self.it / f"cas-{case}/{config}/run-1/timing.json", who)
        self.fill(8, 1, [True], [False])
        self.plan(final=True)
        for key in ("model", "agent"):
            for mixed, word in ((1, "gain"), (4, "non concluant")):
                with self.subTest(key=key, mixed=mixed):
                    for c in range(8):
                        ran(c, "with_skill", **{key: "large" if c else "small"})
                        ran(c, "without_skill", **{key: "small" if c < mixed + 1 else "large"} if c < 7 else {})       # nobody noted the last one
                    f = self.run_it()["forgeron"]
                    self.assertEqual((f["verdict"], sorted(f["paired"]["by_case"])), (word, [f"cas-{c}" for c in range(8) if not 0 < c <= mixed]))
                    self.assertTrue(any("cas-1 (large et small)" in said for said in (f["advice"], *f["warnings"])), f)

    def test_model_noted_by_the_runs_is_kept(self):
        self.fill(1, 1, [True], [False])
        for config in ("with_skill", "without_skill"):
            write_json(self.it / f"cas-0/{config}/run-1/timing.json", {"total_tokens": 1, "duration_ms": 1, "model": "claude-sonnet-5-6"})
        self.assertEqual(self.run_it()["metadata"]["executor_model"], "claude-sonnet-5-6")

    def test_cases_measured_again_and_again_are_worn_out(self):
        """Every new attempt on the same cases is one more chance to be lucky."""
        for number in (1, 2, 3):
            self.it = self.it.parent / f"iteration-{number}"
            self.fill(6, 1, [True, True], [True, False])
            warned = any("jamais utilisés" in w for w in self.run_it()["forgeron"]["warnings"])
            self.assertEqual(warned, number == 3, number)
        self.it = self.it.parent / "iteration-4"
        self.grade("cas-neuf", "with_skill", {"x": True})
        self.assertFalse(any("jamais utilisés" in w for w in self.run_it()["forgeron"]["warnings"]))

    def test_a_worn_case_is_known_by_its_folder(self):
        """Its name comes from a file, and may be anything, even the address of another machine."""
        for number in (1, 2, 3):
            self.it = self.it.parent / f"iteration-{number}"
            self.fill(1, 1, [True], [False])
            write_json(self.it / "cas-0/eval_metadata.json", {"eval_name": "//server/share"})
        self.assertTrue(any("jamais utilisés" in w for w in self.run_it()["forgeron"]["warnings"]))

    def test_the_success_column_is_the_one_of_the_gap(self):
        """A hard case run more often than the others lowers the average of the runs, not the one of the cases."""
        for c in range(6):
            for run in range(1, 8 if c == 0 else 2):
                self.grade(f"cas-{c}", "with_skill", {"x": c > 0, "y": True}, run)
            self.grade(f"cas-{c}", "without_skill", {"x": False, "y": True}, 1)
        out = run_script("benchmark.py", self.it).stdout
        self.assertIn("| with_skill | 92 % |", out)
        self.assertIn("| without_skill (référence) | 50 % |", out)
        self.assertIn("+42 points", out)

    def test_no_gap_has_no_sign(self):
        for c in range(6):
            self.grade(f"cas-{c}", "with_skill", {f"a{i}": True for i in range(300)})
            self.grade(f"cas-{c}", "without_skill", {f"a{i}": True for i in range(300)})
        self.grade("cas-0", "with_skill", {f"a{i}": i > 0 for i in range(300)})      # a gap of -0.06 points
        res = self.run_it()
        self.assertEqual(res["run_summary"]["delta"]["pass_rate"], "+0.00")
        out = run_script("benchmark.py", self.it).stdout
        self.assertIn("comparé(s) : 0 points, intervalle à 95 % : 0 à 0.", out)

    def test_single_run_is_shown_without_a_fake_spread(self):
        self.grade("cas-0", "with_skill", {"x": True})
        self.grade("cas-0", "without_skill", {"x": False})
        out = run_script("benchmark.py", self.it)
        self.assertNotIn("± 0", out.stdout)
        self.assertIn("non concluant", out.stdout)

    def test_assertion_diagnosis(self):
        self.grade("cas-0", "with_skill", {"partout": True, "jamais": False, "apport": True, "recul": False})
        self.grade("cas-0", "without_skill", {"partout": True, "jamais": False, "apport": False, "recul": True})
        f = self.run_it()["forgeron"]["assertions"]
        self.assertEqual({k: [i["text"] for i in v] for k, v in f.items()},
                         {"non_discriminating": ["partout"], "always_failing": ["jamais"], "skill_specific": ["apport"], "regressions": ["recul"]})

    def test_old_version_as_baseline_and_other_key(self):
        self.grade("cas-0", "with_skill", {"x": True}, key="assertion_results")
        self.grade("cas-0", "old_skill", {"x": False}, key="assertion_results")
        res = self.run_it()
        self.assertEqual(res["forgeron"]["baseline"], "old_skill")

    def test_against_the_old_version_the_advice_is_about_versions(self):
        """The old version is not "without the skill": two good versions that do as well are no reason to remove the skill."""
        for new, old, word, advice in (([True, True], [True, True], "aucun gain", "la plus courte"), ([False, False], [False, False], "échec des deux côtés", "ne le retire pas"),
                                       ([True, True], [True, False], "gain", "nouvelle version"), ([True, False], [True, True], "régression", "l'ancienne")):
            with self.subTest(new=new, old=old):
                for c in range(6):
                    self.grade(f"cas-{c}", "with_skill", {f"a{i}": p for i, p in enumerate(new)})
                    self.grade(f"cas-{c}", "old_skill", {f"a{i}": p for i, p in enumerate(old)})
                self.plan(final=True)
                f = self.run_it()["forgeron"]
                self.assertEqual((f["baseline"], f["verdict"]), ("old_skill", word))
                self.assertIn(advice, f["advice"])
                self.assertNotRegex(f["advice"], "sans le skill|sans lui|retire-le|le skill améliore")
                self.assertNotRegex((self.it / "benchmark.md").read_text(encoding="utf-8"), "à remplacer|l'apport du skill|Apports du skill")

    def test_result_remembers_which_version_was_measured(self):
        skill = make_skill(self.tmp)
        self.fill(1, 1, [True], [False])
        known = self.run_it("--skill", skill)["metadata"]
        self.assertEqual((known["fingerprint"], known["tested_mark"]), (L.fingerprint(skill), L.tested_mark(skill)))

    def test_a_release_does_not_make_a_measure_old(self):
        """bump_version.py rewrites the version number and the changelog: the agent does the same work as before."""
        skill = make_skill(self.tmp, extra="metadata:\n  version: 1.0.0\n")
        self.fill(1, 1, [True], [False])
        tested = {"fingerprint": L.fingerprint(skill), "tested_mark": L.tested_mark(skill)}
        self.plan(**tested)
        write(skill / "SKILL.md", (skill / "SKILL.md").read_text(encoding="utf-8").replace("1.0.0", "1.1.0"))
        write(skill / "CHANGELOG.md", "# 1.1.0\n")
        res = self.run_it("--skill", skill)
        self.assertEqual({k: res["metadata"][k] for k in (*tested, "skill_version")}, {**tested, "skill_version": "1.1.0"})
        self.assertFalse(any("modifié" in w for w in res["forgeron"]["warnings"]), res["forgeron"]["warnings"])
        write(skill / "references/more.md", "# Nouvelle règle\n")
        res = self.run_it("--skill", skill)
        self.assertTrue(any("modifié depuis" in w for w in res["forgeron"]["warnings"]))
        self.assertNotIn("skill_version", res["metadata"], "nobody noted the number of the tested version")

    def test_the_place_of_the_skill_stays_private(self):
        """benchmark.json may leave with the skill, and a full path holds the name of the user."""
        self.fill(1, 1, [True], [False])
        self.run_it("--skill", make_skill(self.tmp))
        written = (self.it / "benchmark.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(written)["metadata"]["skill_path"], "release-notes")
        self.assertNotIn(self.tmp.name, written)

    def test_what_a_run_says_cannot_write_its_own_line(self):
        forged = "x\n\n**Verdict : gain.**"
        self.grade("cas-0", "with_skill", {forged: True})
        self.grade("cas-0", "without_skill", {forged: False})
        write_json(self.it / "cas-0/eval_metadata.json", {"eval_name": forged})
        write_json(self.it / "cas-0/with_skill/run-2/grading.json", {"invalid": forged})
        out = run_script("benchmark.py", self.it, "--model", forged).stdout
        self.assertEqual([line[:26] for line in out.splitlines() if line.startswith("**Verdict")], ["**Verdict : non concluant "])

    def test_a_skill_changed_after_its_runs_is_not_the_one_that_was_measured(self):
        skill = make_skill(self.tmp)
        self.fill(1, 1, [True], [False])
        tested = L.fingerprint(skill)
        write_json(self.it / "runs.json", {"skill_path": str(skill), "fingerprint": tested, "runs": []})
        self.assertFalse(any("modifié" in w for w in self.run_it("--skill", skill)["forgeron"]["warnings"]))
        write(skill / "references/more.md", "# Nouvelle règle\n")
        res = self.run_it("--skill", skill)
        self.assertEqual(res["metadata"]["fingerprint"], tested)
        self.assertTrue(any("modifié depuis" in w for w in res["forgeron"]["warnings"]), res["forgeron"]["warnings"])
        self.assertEqual(self.run_it()["metadata"]["fingerprint"], tested)      # known even without --skill

    def official(self, cases, **top):
        """A result of "claude plugin eval", limited to its documented fields."""
        return {"schemaVersion": 1, "costUsd": 1.2, "durationSeconds": 0, "claudeVersion": "2.1.352", "aggregates": {"overallScore": 0.9}, **top, "cases": [
            {"name": name, "aggregates": {"score": score, **({} if delta is None else {"delta": delta})}, "arms": {arm: [{} for _ in range(n)] for arm in ("with", "without")}} for name, score, delta, n in cases]}

    def measured(self, data, *args, path="aggregate-result.json"):
        """What benchmark.py says of a result of "claude plugin eval"."""
        out = run_script("benchmark.py", write_json(self.tmp / path, data), *args, "--json")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return json.loads(out.stdout)

    def tries(self, *scores):
        """The runs of one side: a score, or why the run failed. A failed run scores 0 there, without being graded."""
        return [{"score": 0, "error": s} if isinstance(s, str) else {"score": s, "error": None} for s in scores]

    def case_folders(self, asked, tag="holdout"):
        """A skill whose tests are in the format of "claude plugin eval": {case: its request}."""
        return make_skill(self.tmp, files={f"evals/{name}/{file}": text for name, prompt in asked.items() for file, text in (
            ("prompt.md", f"---\ntags: [{tag}]\n---\n\n{prompt}\n"), ("graders/01.md", "---\ntype: llm\n---\n\nLe prix est cité\n"))})

    def test_result_of_claude_plugin_eval_is_accepted(self):
        skill = self.case_folders(dict(zip("abcdef", ASKED)))
        for day, cases, word, gain, runs, grade in ((30, [("a", 1.0, 0.5, 3), ("b", 0.9, 0.4, 3), ("c", 1.0, 0.6, 3)], "gain probable", 0.5, 9, "B"), (31, [(name, 1.0, 0.5, 1) for name in "abcdef"], "gain", 0.5, 6, "A")):
            with self.subTest(day=day):
                res = self.measured(self.official(cases), "--skill", skill, path=f"release-notes/evals/results/2026-12-{day}/aggregate-result.json")
                self.assertEqual((res["forgeron"]["verdict"], res["forgeron"]["paired"]["gain"], res["forgeron"]["paired"]["runs_per_configuration"]), (word, gain, runs))
                self.assertEqual((res["metadata"]["final"], res["forgeron"]["warnings"]), (True, []))
                self.assertEqual(res["run_summary"]["without_skill"]["pass_rate"]["mean"], round(sum(s - d for _, s, d, _ in cases) / len(cases), 4))
                self.assertEqual(_evidence.collect(skill).grade, grade)

    def test_official_cases_made_by_convert_are_found_in_the_tests_of_the_skill(self):
        skill = make_skill(self.tmp, files={"evals/evals.json": json.dumps({"evals": [{"id": c, "prompt": p, "holdout": True} for c, p in enumerate(ASKED)]})})
        run_script("eval_kit.py", "convert", skill)
        res = self.measured(self.official([(p.parent.name, 1.0, 0.5, 1) for p in skill.glob("evals/*/prompt.md")]), "--skill", skill)
        self.assertEqual((res["forgeron"]["paired"]["cases"], res["metadata"]["final"], res["forgeron"]["warnings"]), (6, True, []))

    def test_an_official_gain_on_cases_nobody_kept_is_only_probable(self):
        data = self.official([(name, 1.0, 0.5, 1) for name in "abcdef"])
        for tests, tag in ((), ""), ("abcdef", "release-notes"), ((*"abcde", "fr/f"), "holdout"):       # in the end, two cases bear the name "f": one was kept
            with self.subTest(tests=tests):
                skill = self.case_folders(dict(zip(tests, ASKED)), tag)
                res = self.measured(data, *("--skill", skill) if tests else ())
                self.assertEqual((res["forgeron"]["verdict"], res["metadata"]["final"]), ("gain probable", None))
                self.assertIn("rien ne dit que ces cas étaient gardés pour la fin", res["forgeron"]["advice"])

    def test_an_official_run_in_error_is_not_a_grade(self):
        """An outage without the skill would look like a gain, and one with it like a loss."""
        down = "API Error: 529 overloaded"
        data = {"cases": [{"name": name, "aggregates": {"score": 0.3333}, "arms": {"with": self.tries(1.0, down, down), "without": self.tries(down if name < "d" else 1.0, 1.0, 1.0)}} for name in "abcdef"]}
        f = self.measured(data)["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["gain"], f["paired"]["runs_per_configuration"]), ("déjà acquis", 0, 6))
        said, = (w for w in f["warnings"] if down in w)
        self.assertEqual((said.startswith("15 essai(s) écarté(s)"), said.count("a sans le skill"), said.count("f avec le skill")), (True, 1, 1), said)

    def test_an_official_case_graded_on_one_side_only_forbids_any_verdict(self):
        """The grades that are missing are often those of the cases that went wrong."""
        data, late = self.official([(name, 1.0, 1.0, 1) for name in "abcdef"]), "timed out after 300s"
        for case in ({"aggregates": {"score": 0.0}},                                                                                       # it only ran with the skill
                     {"aggregates": {"score": 1.0, "delta": 1.0}, "arms": {"with": self.tries(1.0), "without": self.tries(late)}},
                     {"aggregates": {"score": 0.0}, "arms": {"with": self.tries(late), "without": [{}]}}):                                  # its grade cannot be read
            with self.subTest(case=case):
                f = self.measured({**data, "cases": [*data["cases"], {"name": "seul", **case}]})["forgeron"]
                self.assertEqual(f["verdict"], "non concluant")
                self.assertIn("1 cas noté(s) d'un seul côté (seul) : relance la mesure", f["advice"])

    def test_an_official_case_with_no_grade_at_all_is_named_and_blocks_nothing(self):
        data = self.official([(name, 1.0, 0.5, 1) for name in "abc"])
        data["cases"] += [{"name": "d", "aggregates": {"score": 0.0, "delta": 0.0}, "arms": {"with": self.tries("refusé"), "without": self.tries("refusé")}}, {"name": "e"}]
        f = self.measured(data)["forgeron"]
        self.assertEqual((f["verdict"], sorted(f["paired"]["by_case"])), ("gain probable", ["a", "b", "c"]))
        for said in ("refusé : d avec le skill, d sans le skill", "sans aucune note : d, e"):
            self.assertTrue(any(said in w for w in f["warnings"]), f["warnings"])
        out = run_script("benchmark.py", write_json(self.tmp / "aggregate-result.json", {"cases": data["cases"][3:]}))
        self.assertEqual((out.returncode, "refusé" in out.stderr), (3, True), "nothing ran: no verdict, and the reason")

    def test_official_cases_that_ask_the_same_thing_count_as_one(self):
        data = self.official([(name, 1.0, 1.0, 1) for name in "abcdef"])
        self.assertTrue(any("cas identiques" in w and "--skill" in w for w in self.measured(data)["forgeron"]["warnings"]))
        skill = self.case_folders(dict.fromkeys("abcdef", "Fais la fiche du savon"))
        f = self.measured(data, "--skill", skill)["forgeron"]
        self.assertEqual((f["verdict"], f["paired"]["cases"], any("b (comme a)" in w for w in f["warnings"])), ("non concluant", 1, True))
        skill = self.case_folders({name: f"Relance le client, retard de {number} jours" for number, name in enumerate("abcdef")})
        self.assertEqual(self.measured(data, "--skill", skill)["forgeron"]["paired"]["cases"], 1)
        for number, name in enumerate("abcdef"):
            write(skill / f"evals/{name}/graders/01.md", f"---\ntype: llm\n---\n\nLe ton est celui du palier {number}\n")
        self.assertEqual(self.measured(data, "--skill", skill)["forgeron"]["paired"]["cases"], 6, "nearly the same words, but another result")
        skill = self.case_folders(dict.fromkeys("abcdef", "Fais la fiche du savon"))
        for number, name in enumerate("abcdef"):
            write(skill / f"evals/{name}/files/prix.csv", f"savon;{number}\n")
        self.assertEqual(self.measured(data, "--skill", skill)["forgeron"]["paired"]["cases"], 6, "the same request on another file is another case")

    def test_runs_older_than_the_skill_do_not_get_its_mark(self):
        """Nothing tells which text they used: computing again must not turn them into a proof."""
        skill, at = make_skill(self.tmp, files={"references/more.md": "# Plus\n", "evals/evals.json": "{}"}), 1_700_000_000
        self.fill(1, 1, [True], [False])
        results = [*self.it.glob("*/*/run-1/*.json"), write_json(self.tmp / "aggregate-result.json", self.official([("a", 1.0, 0.5, 1)]))]

        def saved(when, *paths):
            for path in paths:
                os.utime(path, (when, when))
        saved(at, *results), saved(at + 9, *self.it.glob("*/*/run-1/grading.json"))      # graded later
        saved(at - 99, *self.it.glob("*/without_skill/run-1/*.json"))       # the skill was written after the runs without it
        saved(at + 99, skill / "evals/evals.json", write(skill / "CHANGELOG.md", "# 1.1.0\n"))
        for changed, known in ((), True), (("references/more.md",), False):
            saved(at, *(p for p in skill.rglob("*.md") if p.name != "CHANGELOG.md")), saved(at + 1, *(skill / rel for rel in changed))
            for source in (self.it, results[-1]):
                with self.subTest(changed=changed, source=source.name):
                    res = json.loads(run_script("benchmark.py", source, "--skill", skill, "--json", "--dry-run").stdout)
                    self.assertEqual([res["metadata"].get(k) for k in ("fingerprint", "tested_mark")], [L.fingerprint(skill), L.tested_mark(skill)] if known else [None, None])
                    self.assertEqual(("skill_version" in res["metadata"], any("references/more.md est plus récent que ces essais" in w for w in res["forgeron"]["warnings"])), (known, not known))
        saved(at - 30, *skill.rglob("*.md")), saved(at, write_json(results[-1], self.official([("a", 1.0, 0.5, 1)], durationSeconds=60)))
        self.assertNotIn("tested_mark", json.loads(run_script("benchmark.py", results[-1], "--skill", skill, "--json", "--dry-run").stdout)["metadata"], "changed while the cases were running")

    def test_runs_without_the_skill_say_nothing_of_its_version(self):
        self.fill(1, 1, [], [False])
        res = json.loads(run_script("benchmark.py", self.it, "--skill", make_skill(self.tmp), "--json").stdout)
        self.assertNotIn("tested_mark", res["metadata"], "no version was tested")
        self.assertFalse([w for w in res["forgeron"]["warnings"] if "plus récent" in w], "older than what?")

    def test_computing_again_does_not_make_an_old_measure_current(self):
        """Nothing but the first benchmark.json tells which version "claude plugin eval" ran."""
        skill = make_skill(self.tmp)
        path = write_json(self.tmp / "aggregate-result.json", self.official([(name, 1.0, 0.5, 1) for name in "abcdef"]))
        tested = json.loads(run_script("benchmark.py", path, "--skill", skill, "--json").stdout)["metadata"]["tested_mark"]
        write(skill / "references/more.md", "# Nouvelle règle\n")
        for case, mark in (("f", tested), ("g", L.tested_mark(skill))):     # the same results, then new ones
            res = json.loads(run_script("benchmark.py", write_json(path, self.official([(name, 1.0, 0.5, 1) for name in f"abcde{case}"])), "--skill", skill, "--json").stdout)
            self.assertEqual((res["metadata"]["tested_mark"], any("modifié depuis" in w for w in res["forgeron"]["warnings"])), (mark, mark == tested))

    def test_computing_again_does_not_make_an_old_measure_the_latest(self):
        """The latest measure is the one that counts: an old gain must not hide a regression found since."""
        skill = make_skill(self.tmp)
        for day, better in ((1, True), (2, False)):
            self.it = self.tmp / f"release-notes-workspace/iteration-{day}"
            self.fill(6, 1, [better], [not better])
            self.plan(created=f"2026-12-0{day}T10:00:00Z", final=True)
            self.run_it("--skill", skill)
        self.assertEqual(_evidence.collect(skill).verdict, "régression")
        run_script("benchmark.py", self.it.parent / "iteration-1", "--skill", skill)
        self.assertEqual(_evidence.collect(skill).verdict, "régression")

    def test_the_same_results_keep_their_date(self):
        self.fill(1, 1, [True], [False])
        first = self.run_it()
        first["metadata"]["timestamp"] = "2026-12-01T10:00:00Z"
        write_json(self.it / "benchmark.json", first)
        self.assertEqual(self.run_it()["metadata"]["timestamp"], "2026-12-01T10:00:00Z")
        self.fill(1, 1, [True], [True])
        self.assertNotEqual(self.run_it()["metadata"]["timestamp"], "2026-12-01T10:00:00Z")

    def test_case_whose_graders_were_skipped_is_not_compared(self):
        data = self.official([("a", 1.0, 0.5, 1), ("b", 0.9, 0.4, 1), ("c", 1.0, 0.6, 1)])
        data["cases"][0]["arms"]["without"][0]["skippedPaidGraders"] = True
        f = self.measured(data)["forgeron"]
        self.assertEqual(sorted(f["paired"]["by_case"]), ["b", "c"])
        self.assertTrue(any("« a » écarté" in w for w in f["warnings"]), f["warnings"])

    def test_official_cases_of_the_same_name_stay_apart(self):
        """Cases may be sorted in folders: fr/base and en/base both give "base"."""
        data = self.official([("base", 0.0, -1.0, 1), *((name, 1.0, 0.5, 1) for name in "abcde"), ("base", 1.0, 0.5, 1)])
        res = self.measured(data)
        self.assertEqual(res["forgeron"]["paired"]["by_case"], {"base": -1, **dict.fromkeys("abcde", 0.5), "base (2)": 0.5})
        self.assertEqual(len({r["eval_name"] for r in res["runs"]}), 7)

    def test_interrupted_result_of_claude_plugin_eval_proves_nothing(self):
        f = self.measured(self.official([("a", 1.0, 0.5, 3), ("b", 0.9, 0.4, 3), ("c", 1.0, 0.6, 3)], partial=True, partialReason="cost_ceiling"))["forgeron"]
        self.assertEqual(f["verdict"], "non concluant")
        self.assertIn("cost_ceiling", f["advice"])
        self.assertEqual(run_script("benchmark.py", write_json(self.tmp / "other.json", {"x": 1})).returncode, 3)

    def test_nothing_to_read(self):
        self.it.mkdir(parents=True)
        self.assertEqual(run_script("benchmark.py", self.it).returncode, 3)
        write(self.it / "cas-0/with_skill/run-1/grading.json", "{oops")
        self.assertIn("cas-0/with_skill/run-1", self.run_it(code=3).stderr)
        self.assertEqual(run_script("benchmark.py", self.tmp / "absent").returncode, 2)


if __name__ == "__main__":
    unittest.main()
