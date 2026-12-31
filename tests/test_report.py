"""report_html.py: one self-contained page to compare runs and write remarks. Outputs are never trusted."""
from __future__ import annotations

import base64
import contextlib
import io
import os
import re
import sys
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from helpers import TempCase, make_skill, run_script, write, write_json
import _evidence
import _skilllib as L
import report_html

PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
ATTACK = "<script>alert('x')</script><img src=x onerror=alert(1)>"


class Page(HTMLParser):
    """Tags, attributes and visible text of a page. A tag left open or closed in the wrong order is an error."""

    def __init__(self, source: str):
        super().__init__()
        self.tags, self.text, self._open = [], "", []
        self.feed(source)
        self.close()
        ids = [a["id"] for _, a in self.tags if "id" in a]
        if self._open or len(ids) != len(set(ids)):
            raise AssertionError(f"left open: {self._open}, ids: {ids}")

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in ("meta", "img"):
            self._open.append(tag)

    def handle_endtag(self, tag):
        if not self._open or self._open.pop() != tag:
            raise AssertionError(f"</{tag}> closes another tag, line {self.getpos()[0]}")

    @property
    def _skip(self):
        return "script" in self._open or "style" in self._open

    def handle_data(self, data):
        if not self._skip:
            self.text += data.replace("\u00a0", " ")

    def all(self, tag):
        return [a for t, a in self.tags if t == tag]


class Report(TempCase):
    def setUp(self):
        super().setUp()
        self.space = self.tmp / "release-notes-workspace"
        self.it = self.space / "iteration-2"
        self.run_of("two-types", "with_skill", {"Deux sections": True, "Numéros cités": True}, answer="Voici les notes.\n")
        self.run_of("two-types", "without_skill", {"Deux sections": True, "Numéros cités": False}, answer="Voici une liste.\n")
        write_json(self.it / "two-types/eval_metadata.json", {"eval_id": "two-types", "eval_name": "two-types", "prompt": "Rédige les notes de la 1.4", "assertions": ["Deux sections", "Numéros cités"]})

    def verdict(self, word, advice="ajoute des cas", **more):
        """A benchmark.json with this verdict."""
        write_json(self.it / "benchmark.json", {"metadata": {"skill_name": "release-notes"}, "run_summary": {}, "forgeron": {"verdict": word, "advice": advice, "paired": {"gain": None}, **more}})

    def run_of(self, case, config, results=None, answer="", run="run-1", files=None):
        folder = self.it / case / config / run
        write(folder / "outputs/notes.md", "# Notes\n\n- Export CSV (#214)\n")
        for name, data in (files or {}).items():
            (folder / "outputs" / name).write_bytes(data)
        if answer:
            write(folder / "response.md", answer)
        if results is not None:
            write_json(folder / "grading.json", {"expectations": [{"text": t, "passed": p, "evidence": f"notes.md, {t}"} for t, p in results.items()]})
            write_json(folder / "timing.json", {"total_tokens": 1234, "duration_ms": 5600})
        return folder

    def page(self, *args):
        out = run_script("report_html.py", self.it, *args)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.source = (self.it / "report.html").read_text(encoding="utf-8")
        return Page(self.source)

    def test_everything_needed_to_compare_is_there(self):
        text = self.page().text
        for expected in ("two-types", "Rédige les notes de la 1.4", "Voici les notes.", "Voici une liste.", "Export CSV (#214)", "Deux sections", "notes.md, Numéros cités", "2/2", "1/2", "1 234", "5,6 s"):
            self.assertIn(expected, text)

    def test_page_works_alone(self):
        page = self.page()
        policy = next(a["content"] for a in page.all("meta") if a.get("http-equiv") == "Content-Security-Policy")
        self.assertIn("default-src 'none'", policy)
        self.assertEqual(page.all("link"), [])
        for tag, attrs in page.tags:
            for key in ("src", "href", "action"):
                self.assertFalse(re.match(r"(?:https?:)?//", attrs.get(key) or ""), (tag, attrs))

    def test_outputs_are_shown_never_run(self):
        folder = self.run_of("attack", "with_skill", {ATTACK: True}, answer=ATTACK, files={"page.html": f"<h1>Titre</h1>{ATTACK}".encode()})
        write_json(self.it / "attack/eval_metadata.json", {"eval_name": ATTACK, "prompt": ATTACK})
        write_json(folder / "grading.json", {"expectations": [{"text": ATTACK, "passed": True, "evidence": ATTACK + "</script>"}]})
        page = self.page()
        self.assertEqual(len(page.all("script")), 1)
        self.assertFalse([a for _, a in page.tags if any(k.startswith("on") for k in a)])
        frame, = page.all("iframe")
        self.assertEqual(frame["sandbox"] or "", "")
        self.assertTrue(frame["srcdoc"].startswith('<meta http-equiv="Content-Security-Policy" content="default-src \'none\';'))
        self.assertIn("alert('x')", page.text)

    def test_a_link_never_brings_what_is_outside_the_run(self):
        """The page may be sent to somebody else."""
        private = write(self.tmp / "private.txt", "confidentiel\n")
        folder = self.run_of("files", "with_skill", {}, files={"one.txt": b"un\n", "elsewhere.txt": b"x\n", "again.txt": b"x\n"})
        leads = {"elsewhere.txt": str(private), "again.txt": str(folder / "outputs/one.txt")}
        with mock.patch.object(L, "is_link", lambda p: Path(p).name in leads), mock.patch.object(L, "leads_to", lambda p: leads[Path(p).name]):      # creating one needs a right on Windows
            text = self.page().text
        self.assertNotIn("elsewhere.txt", text)
        self.assertIn("again.txt", text)

    def test_a_folder_of_a_run_that_cannot_be_read_stops_nothing(self):
        """Under Windows, Node makes paths that Python cannot open."""
        folder, scandir = self.run_of("files", "with_skill", {}, files={"one.txt": b"un\n"}), os.scandir
        (folder / "outputs/node_modules").mkdir()

        def scan(path="."):
            if str(path).endswith("node_modules"):          # it may also be the number of an open folder
                raise FileNotFoundError(3, "too long", str(path))
            return scandir(path)
        with mock.patch.object(os, "scandir", scan):
            text = self.page().text
        self.assertIn("one.txt", text)
        self.assertIn("dossier impossible à lire : outputs/node_modules", text)

    def test_images_are_embedded_and_large_or_binary_files_listed(self):
        self.run_of("files", "with_skill", {}, files={"graph.png": PIXEL, "data.bin": bytes(range(256)) * 8, "long.txt": b"a line\n" * 60000})
        page = self.page()
        self.assertEqual(page.all("img")[0]["src"], "data:image/png;base64," + base64.b64encode(PIXEL).decode())
        self.assertIn("data.bin", page.text)
        self.assertLess(page.text.count("a line"), 30000)
        self.assertIn("suite non affichée", page.text)

    def test_verdict_of_the_benchmark(self):
        self.assertIn("Pas encore de verdict", self.page().text)
        run_script("benchmark.py", self.it)
        text = self.page().text
        self.assertIn("Non concluant", text)
        self.assertIn("+50 points", text)

    def test_each_verdict_has_its_words_and_its_colour(self):
        table = {"gain": ("good", "Gain", "Improvement"), "gain probable": ("good", "Gain probable", "Likely improvement"),
                 "régression": ("bad", "Régression", "Regression"), "régression probable": ("bad", "Régression probable", "Likely regression"),
                 "aucun gain": ("undecided", "Aucun gain", "No improvement"), "déjà acquis": ("undecided", "Déjà acquis", "Already known without it"),
                 "échec des deux côtés": ("undecided", "Échec des deux côtés", "Failure on both sides"), "non concluant": ("undecided", "Non concluant", "Inconclusive")}
        for word, (colour, french, english) in table.items():
            for args, label in (((), french), (("--lang", "en"), english)):
                with self.subTest(word=word, label=label):
                    self.verdict(word)
                    self.page(*args)
                    self.assertIn(f'<p class="verdict"><b class="score {colour}">{label}</b>', self.source)
        for colour in ("good", "bad", "undecided"):
            self.assertRegex(self.source, rf"\n\.{colour}\{{background:")

    def test_advice_of_the_verdict_is_a_sentence(self):
        self.verdict("non concluant", advice="les cas se contredisent : regarde ceux qui reculent")
        self.assertIn("Non concluant Les cas se contredisent : regarde ceux qui reculent.", self.page().text)

    def test_agent_and_model_are_named_beside_the_verdict(self):
        """It holds for them only: two pages that disagree would look alike."""
        for config in ("with_skill", "without_skill"):
            write_json(self.it / f"two-types/{config}/run-1/timing.json", {"model": "claude-sonnet-5-6", "agent": "claude-code"})
        run_script("benchmark.py", self.it)
        self.assertIn("Non concluant avec claude-code + claude-sonnet-5-6. 1 cas comparé(s)", self.page().text)
        self.assertIn("Inconclusive with claude-code + claude-sonnet-5-6. ", self.page("--lang", "en").text)

    def test_the_english_page_holds_no_french_sentence(self):
        """Except what the user wrote. benchmark.py explains itself in French: each verdict has its own sentence here."""
        self.run_of("two-types", "with_skill", {"Two sections": True, "Numbers cited": True}, answer="Here they are.\n", files={"data.bin": bytes(range(256)) * 8})
        self.run_of("two-types", "without_skill", {"Two sections": True, "Numbers cited": None}, answer="A list.\n")
        write_json(self.it / "two-types/with_skill/run-2/grading.json", {"expectations": [{"text": "Two sections", "passed": True}, {"passed": True}]})
        write_json(self.it / "two-types/eval_metadata.json", {"eval_name": "two-types", "prompt": "Write the notes"})
        run_script("benchmark.py", self.it)
        seen = []
        for word in ("", "non concluant", *_evidence.SETTLES):      # first the page of what benchmark.py found here
            with self.subTest(word=word):
                if word:
                    self.verdict(word, advice="ces cas ont servi à écrire le skill", warnings=["ces cas ont déjà servi à 3 mesures", "rien ne le prouve"])
                text = self.page("--lang", "en").text
                self.assertNotRegex(text, r"[éèêàçùœ«»]|\b(?:le|la|les|des|une|du|de|cas|pas|et|avec|sans|essais?|Ko)\b| [:;?!]")
                self.assertIn("in French in benchmark.md", text)
                seen.append(re.search(r'class="verdict">.*?</b>(.*?)</p>', self.source)[1])
        self.assertEqual(len(set(seen)), len(seen))

    def announced(self, *args):
        """What the page says before its verdict."""
        self.page(*args)
        return Page(self.source[self.source.index("</h1>") + 5:self.source.index('<p class="verdict">')]).text

    def test_a_skill_changed_since_its_runs_is_announced_first(self):
        skill = make_skill(self.tmp)
        os.utime(skill / "SKILL.md", (1, 1))        # written long before the runs
        run_script("benchmark.py", self.it, "--skill", skill)
        plan = {"skill_path": str(skill), "fingerprint": L.fingerprint(skill), "tested_mark": L.tested_mark(skill),
                "runs": [{"case": "two-types", "configuration": c, "run": 1, "folder": f"two-types/{c}/run-1"} for c in ("with_skill", "without_skill")]}
        self.assertEqual(self.announced(), "")
        skill.rename(self.tmp / "elsewhere")
        self.assertEqual(self.announced(), "", "nobody knows what it became")
        (self.tmp / "elsewhere").rename(skill)
        write(skill / "references/more.md", "# Nouvelle règle\n")
        for source in ("benchmark.json", "runs.json"):
            with self.subTest(source=source):
                if source == "runs.json":
                    (self.it / "benchmark.json").unlink()
                    write_json(self.it / "runs.json", plan)
                self.assertIn("Le skill a été modifié depuis ces essais", self.announced())
                self.assertIn("The skill has changed since these runs", self.announced("--lang", "en"))

    def test_runs_that_nobody_ties_to_the_skill_are_announced_first(self):
        skill = make_skill(self.tmp)
        os.utime(skill / "SKILL.md", (2_000_000_000, 2_000_000_000))       # written after the runs
        run_script("benchmark.py", self.it, "--skill", skill)
        self.assertIn("Rien ne prouve que ces essais portent sur le skill d'aujourd'hui", self.announced())
        self.assertIn("Nothing proves that these runs used the skill as it is now", self.announced("--lang", "en"))

    def test_what_is_missing_from_the_measure_reaches_the_page(self):
        self.run_of("breaking", "with_skill", {"x": True})
        self.run_of("breaking", "without_skill", answer="Voici.\n")
        run_script("benchmark.py", self.it)
        text = self.page().text
        for said in ("1 cas noté(s) d'un seul côté (breaking)", "1 essai(s) sans note utilisable", "breaking/without_skill/run-1"):
            self.assertIn(said, text)

    def test_figures_without_a_verdict_still_show_the_table(self):
        """The benchmark.json of another tool has no opinion of its own."""
        write_json(self.it / "benchmark.json", {"runs": [{"eval_id": 1}], "run_summary": {"with_skill": {"pass_rate": {"mean": 0.75, "n": 4}}}})
        self.assertEqual(self.announced(), "", "its runs are not written the same way")
        text = self.page().text
        self.assertIn("Pas encore de verdict", text)
        self.assertIn("75 %", text)

    def test_grades_changed_since_the_verdict_are_announced_first(self):
        run_script("benchmark.py", self.it)
        grading = self.it / "two-types/with_skill/run-1/grading.json"
        os.utime(grading, (2_000_000_000, 2_000_000_000))
        self.assertEqual(self.announced(), "", "saved again without any change")
        write_json(grading, {"expectations": [{"text": t, "passed": False, "evidence": "vu"} for t in ("Deux sections", "Numéros cités")]})
        self.assertIn("Les notes ont changé depuis ce verdict : relance benchmark.py", self.announced())
        self.assertIn("The grades have changed since this verdict: run benchmark.py again", self.announced("--lang", "en"))
        run_script("benchmark.py", self.it)
        self.assertEqual(self.announced(), "")

    def test_the_table_agrees_with_the_gap(self):
        """A hard case run more often lowers the average of the runs, not the one of the cases. And no gap has no sign."""
        for run in ("run-1", "run-2", "run-3"):
            self.run_of("hard", "with_skill", {"x": False}, run=run)
        self.run_of("hard", "without_skill", {"x": False})
        run_script("benchmark.py", self.it)
        text = self.page().text
        for said in ("Avec le skill50 %", "Sans le skill25 %", "Écart moyen : +25 points"):
            self.assertIn(said, text)
        self.verdict("aucun gain", paired={"gain": -0.0004, "wins": 0, "losses": 1, "ties": 5})
        self.assertIn("Écart moyen : 0 points", self.page().text)

    def test_cases_won_and_lost_are_named(self):
        for case, (with_it, without) in {"breaking": (False, True), "empty-range": (True, True)}.items():
            self.run_of(case, "with_skill", {"x": with_it})
            self.run_of(case, "without_skill", {"x": without})
        write_json(self.it / "breaking/eval_metadata.json", {"eval_name": "api-removal"})   # its name is not the one of its folder
        before = self.page().text
        self.assertNotRegex(before, "gagné|perdu|égal", "nothing is compared before benchmark.py")
        run_script("benchmark.py", self.it)
        self.assertIn("Cas gagnés : 1, perdus : 1, égaux : 1.", self.page().text)
        for case, badge in (("two-types", '<span class="score good">gagné</span>'), ("api-removal", '<span class="score bad">perdu</span>'), ("empty-range", '<span class="score undecided">égal</span>')):
            self.assertRegex(self.source, rf'<a href="#case-\d">{case}</a> {badge}')
            self.assertIn(f"<h2>{case} {badge}</h2>", self.source)

    def test_what_to_know_about_the_measure_is_listed(self):
        self.verdict("gain", warnings=["ces cas ont déjà servi à 3 mesures", f"essai écarté, a/with_skill/run-1 : {ATTACK}", "essai écarté, b/with_skill/run-1 : panne du réseau."])
        page = self.page()
        for said in ("À savoir", "Ces cas ont déjà servi à 3 mesures.", ATTACK):
            self.assertIn(said, page.text)
        self.assertEqual(len(page.all("script")), 1)
        self.assertNotIn("réseau..", page.text)
        self.assertIn("3 remark(s)", self.page("--lang", "en").text)
        self.verdict("gain")
        self.assertEqual([u for u in self.page().all("ul") if u.get("class") == "warnings"], [])

    def test_statement_nobody_could_check_is_neither_right_nor_wrong(self):
        self.run_of("two-types", "with_skill", {"Deux sections": True, "Tests lancés": None})
        text = self.page().text
        self.assertIn("1/1", text)
        self.assertIn("1 non vérifiée(s)", text)
        self.assertIn('<li class="unknown">Tests lancés<span>notes.md, Tests lancés</span></li>', self.source)
        self.assertIn('.checks .unknown::before{content:"?"', self.source)
        self.assertEqual(self.source.count("non vérifiée(s)"), 1, "said only where it happens")

    def test_run_set_aside_is_shown_with_its_reason(self):
        folder = self.run_of("two-types", "without_skill", answer="Voici.\n")
        write_json(folder / "grading.json", {"invalid": f"limite de débit {ATTACK}"})
        page = self.page()
        self.assertIn(f"Écarté : limite de débit {ATTACK}", page.text)
        self.assertNotIn("Pas encore noté", page.text)
        self.assertIn("Voici.", page.text, "its answer can still be read")

    def test_grading_that_cannot_count_is_not_called_missing(self):
        self.run_of("two-types", "with_skill", {"Deux sections": None})
        write(self.run_of("two-types", "without_skill") / "grading.json", "{oops")
        text = self.page().text
        self.assertEqual(text.count("Note inutilisable"), 2)
        self.assertNotIn("Pas encore noté", text)

    def test_previous_remarks_are_shown(self):
        write_json(self.space / "iteration-1/feedback.json", {"reviews": [{"run_id": "two-types", "feedback": "Manque la date de sortie", "timestamp": "2026-12-01T10:00:00Z"}], "status": "complete"})
        self.assertIn("Manque la date de sortie", self.page().text)

    def test_one_field_for_remarks_per_case(self):
        self.run_of("breaking", "with_skill", {"x": True})
        fields = self.page().all("textarea")
        self.assertEqual([f["data-run"] for f in fields], ["breaking", "two-types"])

    def test_several_runs_and_layout_without_run_folders(self):
        self.run_of("two-types", "with_skill", {"Deux sections": False, "Numéros cités": False}, run="run-2")
        old = self.it / "flat/with_skill"
        write(old / "outputs/a.txt", "contenu plat\n")
        text = self.page().text
        self.assertIn("Essai 2", text)
        self.assertIn("contenu plat", text)

    def test_english_page_and_other_file(self):
        out = run_script("report_html.py", self.it, "--lang", "en", "--out", self.tmp / "review.html")
        self.assertEqual(out.returncode, 0, out.stderr)
        source = (self.tmp / "review.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="en">', source)
        self.assertIn("With the skill", source)
        self.assertNotIn("Avec le skill", source)

    def test_a_page_in_use_is_named_and_left_as_it_was(self):
        page, said = write(self.it / "report.html", "old page"), io.StringIO()
        with mock.patch.object(os, "replace", side_effect=PermissionError("in use")), mock.patch.object(time, "sleep"), mock.patch.object(sys, "argv", ["report_html.py", str(self.it)]):
            with contextlib.redirect_stderr(said), self.assertRaises(SystemExit) as stop:
                L.run(report_html.main)
        self.assertEqual((stop.exception.code, page.read_text(encoding="utf-8"), list(self.it.glob("*.tmp"))), (2, "old page", []))
        self.assertRegex(said.getvalue(), r"report\.html.*Ferme ce programme")

    def test_nothing_to_show(self):
        (self.space / "iteration-3").mkdir()
        self.assertEqual(run_script("report_html.py", self.space / "iteration-3").returncode, 3)
        self.assertEqual(run_script("report_html.py", self.tmp / "absent").returncode, 2)

    def test_runs_not_started_yet_are_visible(self):
        root = make_skill(self.tmp / "other", files={})
        write_json(root / "evals/evals.json", {"evals": [{"id": "a", "prompt": "Rédige", "assertions": ["Deux sections"]}]})
        home = str(self.tmp / "home")   # prepare looks for installed skills: never the real ones
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            run_script("eval_kit.py", "prepare", root)
        self.it = self.tmp / "other/release-notes-workspace/iteration-1"
        self.assertIn("Pas encore lancé", self.page().text)


if __name__ == "__main__":
    unittest.main()
