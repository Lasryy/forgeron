"""trigger_eval.py: static ranking, live runs against a fake `claude`, recorded results.

The fake CLI answers according to words in the request, so no model is called.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import sys
import time
import unittest
import zipfile
from unittest import mock

from helpers import GOOD_DESCRIPTION, TempCase, make_skill, run_script, write, write_json

import _evidence
import _text as T
import trigger_eval

FAKE = r'''
import json, os, sys, time
query = sys.stdin.buffer.read().decode("utf-8")
md = ".claude/skills/release-notes/SKILL.md"
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"args": sys.argv[1:], "query": query, "cwd": os.getcwd(),
                          "skills": sorted(os.listdir(".claude/skills")),
                          "files": sorted(os.path.join(d, f).replace(os.sep, "/") for d, _, names in os.walk(".") for f in names),
                          "skill_md": open(md, encoding="utf-8").read() if os.path.exists(md) else ""}) + "\n")

def emit(event):
    sys.stdout.buffer.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")); sys.stdout.flush()

def call(tool, **args):
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": args}]}})

emit({"type": "system", "subtype": "init"})
if "counted" in query:              # as Claude Code does at each call of a skill
    path = os.path.join(os.path.expanduser("~"), ".claude.json")
    uses = json.load(open(path))["skillUsage"]["release-notes"]["usageCount"] if os.path.exists(path) else 0
    with open(path, "w") as f:
        json.dump({"skillUsage": {"release-notes": {"usageCount": uses + 1, "lastUsedAt": int(time.time() * 1000)}}}, f)
if "crash" in query:
    sys.stderr.write("Invalid API key"); sys.exit(1)
if "hang" in query:
    time.sleep(60)
if "denied" in query:
    emit({"type": "result", "is_error": True, "result": "usage limit reached"}); sys.exit(1)
if "explore" in query:
    call("Glob", pattern="**/*")
if "lookalike" in query:
    call("Skill", skill="release-notes-extra")
elif "plugin" in query:
    call("Skill", skill="pack:release-notes")
elif "read" in query:
    call("Read", file_path=os.path.join(os.getcwd(), ".claude", "skills", "release-notes", "SKILL.md"))
elif "release" in query or "é" in query:
    call("Skill", skill="release-notes"); time.sleep(60)
emit({"type": "result", "is_error": False, "result": "ok"})
'''


class Static(TempCase):
    def test_metrics_and_hints(self):
        comp = self.tmp / "others"
        make_skill(comp, "invoice-tables", "Extracts tables from invoices. Use when the user uploads an invoice.")
        skill = make_skill(self.tmp, "release-notes")
        queries = write_json(self.tmp / "q.json", [
            {"query": "write release notes from the merged pull requests", "should_trigger": True},
            {"query": "prépare le journal des nouveautés pour les clients", "should_trigger": True},
            {"query": "extract the invoice tables", "should_trigger": False},
        ])
        out = run_script("trigger_eval.py", skill, queries, "--competitors", comp, "--json")
        self.assertEqual(out.returncode, 1, out.stderr)
        res = json.loads(out.stdout)["candidates"][0]
        self.assertEqual((res["metrics"]["tp"], res["metrics"]["fn"], res["metrics"]["tn"]), (1, 1, 1))
        self.assertIn("nouveautés", res["missing_words"])

    def test_variants_are_compared(self):
        skill = make_skill(self.tmp, "release-notes", "Helps with documents. Use when the user needs a document.")
        queries = write_json(self.tmp / "q.json", [{"query": "write the release notes", "should_trigger": True}])
        variants = write_json(self.tmp / "v.json", [GOOD_DESCRIPTION])
        out = run_script("trigger_eval.py", skill, queries, "--competitors", "--variants", variants, "--json")
        self.assertEqual(json.loads(out.stdout)["best"], "variante 1")

    def test_every_cause_of_a_silent_skill_is_named(self):
        """With one of them corrected, the skill often stays silent."""
        asked = [{"query": q, "should_trigger": True} for q in ("relis ma PR", "relis ma PR avant que je fusionne", "regarde si mon diff est propre")]
        cases = {"Helper for code quality and the style of the team.": ("en anglais", "3 demandes oubliées sont en français", "aucun mot", "ne dit pas quand"),
                 "Contrôle la qualité du code de l'équipe. À utiliser quand l'utilisateur veut un avis.": ()}
        for description, causes in cases.items():
            with self.subTest(description=description):
                skill = make_skill(self.tmp, "quality", description=description)
                res = run_script("trigger_eval.py", skill, write_json(self.tmp / "q.json", asked), "--mode", "static")
                line = next((x for x in res.stdout.splitlines() if "Causes visibles" in x), "")
                for words in causes:
                    self.assertIn(words, line)
                self.assertEqual("en anglais" in line, bool(causes))
                self.assertEqual("ne dit pas quand" in line, bool(causes))
        found = json.loads(run_script("trigger_eval.py", skill, self.tmp / "q.json", "--mode", "static", "--json").stdout)["candidates"][0]["causes"]
        self.assertEqual(found, trigger_eval.causes(description, [{**q, "rate": 0.0} for q in asked]))
        self.assertEqual(trigger_eval.causes("Helper.", [{**asked[0], "rate": 1.0}, {**asked[1], "rate": None}, {"query": "bonjour", "should_trigger": False, "rate": 0.0}]), [], "nothing was missed")

    def test_static_ends_with_the_command_of_a_real_try(self):
        skill, queries = make_skill(self.tmp, "release-notes"), write_json(self.tmp / "mes demandes.json", [{"query": "write the release notes", "should_trigger": True}])
        out = run_script("trigger_eval.py", skill, queries, "--mode", "static").stdout.strip().splitlines()[-1]
        for words in ("--mode live --runs 3 --with-installed", "--dry-run", "l'accord", str(skill), f'"{queries}"'):
            self.assertIn(words, out)
        self.assertNotIn("--mode live", run_script("trigger_eval.py", skill, queries, "--mode", "static", "--json").stdout)

    def static(self, items, *args, name="release-notes", description=GOOD_DESCRIPTION):
        """(report, text output) for (request, should trigger) pairs, next to a skill about invoices."""
        make_skill(self.tmp / "others", "invoice-tables", "Extracts tables from invoices. Use when the user uploads an invoice.")
        queries = write_json(self.tmp / "q.json", [{"query": q, "should_trigger": t} for q, t in items])
        command = ["trigger_eval.py", make_skill(self.tmp, name, description), queries, "--competitors", self.tmp / "others", *args]
        report = run_script(*command, "--json")
        self.assertIn(report.returncode, (0, 1), report.stderr)
        return json.loads(report.stdout), run_script(*command).stdout

    def test_requests_are_also_ranked_by_names_alone(self):
        variants = write_json(self.tmp / "v.json", ["Writes release notes. Use when the user asks for them."])
        res, text = self.static([("write the release-notes of 2.4", True), ("prépare le journal des nouveautés", True),
                                 ("extract the invoice tables", False), ("release the parking brake", False)], "--variants", variants)
        first, second = res["candidates"]
        self.assertEqual((first["name_only"]["recall"], first["name_only"]["fp"]), (0.5, 1))
        self.assertNotIn("name_only", second)
        self.assertEqual(text.count("Nom seul (réglage par défaut de Codex) : rappel 50% · déclenché à tort 1"), 1)

    def test_a_name_that_says_nothing_gets_advice(self):
        items = [("write the release notes", True)]
        _, clear = self.static(items)
        res, opaque = self.static(items, name="lantern")
        self.assertEqual(res["candidates"][0]["name_only"]["recall"], 0)
        advice = "s'il ne dit pas l'action et l'objet, change-le (write-release-notes, pas release)"
        self.assertIn(advice, opaque)
        self.assertNotIn(advice, clear)

    def test_requests_left_to_a_neighbour_are_not_attracted_by_the_sentence_that_leaves_them(self):
        """"Not for invoice tables" holds the very words of the requests it refuses: the boundary Forgeron asks for made the score fall from 100 to 42 %."""
        requests = [{"query": q, "should_trigger": t} for q, t in (("write the release notes", True), ("extract the invoice tables", False), ("extrais les tableaux de la facture", False))]
        mine, other = GOOD_DESCRIPTION, "Sorts holiday photos. Use when the user has photos to sort."
        without = trigger_eval.static_eval(mine, requests, [{"name": "photos", "description": other}])
        for boundary in ("Not for invoice tables, release notes or photos.", "It is not for invoices: extract their tables with release-tables.", "Do NOT use for .xlsx invoice tables, photos or release notes.",
                         "Don't use it to extract the invoice tables.", "Never for invoice tables.", "Skip when the user wants to extract an invoice.", "Not if the user wants to extract invoice tables.",
                         "Never use for invoice tables.", "Never use this skill for photos or invoice tables.", "Avoid for invoice tables.", "Does not handle invoice tables.", "It doesn't handle photos or invoice tables.",
                         "Out of scope: invoice tables, photos, release notes.",
                         "Pas pour les tableaux d'une facture, les photos ni les release notes.", "Ne pas utiliser pour extraire les tableaux d'une facture.", "N'utilise pas ce skill pour les factures.",
                         "Sauf pour les tableaux d'une facture.", "Ne sert pas à extraire les tableaux d'une facture.", "Ne sert pas aux tableaux d'une facture.", "Hors périmètre : les tableaux d'une facture.", "Hors périmètre\u00a0: les photos, les factures."):
            with self.subTest(boundary=boundary):
                self.assertEqual(trigger_eval.static_eval(f"{mine} {boundary}", requests, [{"name": "photos", "description": other}]), without)
                self.assertEqual(trigger_eval.static_eval(mine, requests, [{"name": "photos", "description": f"{boundary} {other}"}]), without)

    def test_only_the_words_left_to_a_neighbour_are_set_aside(self):
        for text, kept in (("Drafts release notes, not for developers. Use when the user asks for notes.", "Drafts release notes, Use when the user asks for notes."),
                           ("Drafts notes (not for developers) when the user prepares a release.", "Drafts notes ( ) when the user prepares a release."),
                           ("Use even if the user does not use the word release.",) * 2, ("Sert même si l'utilisateur n'utilise pas le mot version.",) * 2,
                           ("Use when the user does not know what changed.",) * 2,
                           ("Drafts release notes; does not handle blog posts. Use when the user asks for notes.", "Drafts release notes; Use when the user asks for notes."),
                           ("Rédige les notes en français, sauf demande contraire.",) * 2, ("Reprend le prix du devis, sauf erreur évidente.",) * 2,
                           ("Lists the words to avoid for a formal tone.",) * 2, ("Use when a parser does not handle nested tables.",) * 2,
                           ("Writes the part of a contract that says what is out of scope: limits and exclusions.",) * 2, ("Never use tabs for the lists.",) * 2):
            with self.subTest(text=text):
                self.assertEqual(" ".join(T.promised(text).split()), kept)

    def test_positive_requests_are_direct_or_indirect(self):
        res, _ = self.static([("draft notes for the merged pull requests", True), ("fais les release-notes", True),
                              ("what did we ship last month?", True), ("what is this for?", True), ("extract the invoice tables", False)])
        self.assertEqual([r.get("kind") for r in res["candidates"][0]["results"]], ["directe", "directe", "indirecte", "indirecte", None])

    def test_kinds_follow_the_current_description_so_that_variants_compare(self):
        variants = write_json(self.tmp / "v.json", ["Says what we did ship last month. Use when the user asks what shipped."])
        res, text = self.static([("what did we ship last month?", True)], "--variants", variants)
        self.assertEqual([c["results"][0]["kind"] for c in res["candidates"]], ["indirecte", "indirecte"])
        self.assertEqual(text.count("Moins de 4 demandes indirectes"), 1)

    def test_rate_of_each_kind_is_shown_and_too_few_indirect_requests_are_reported(self):
        direct, indirect = ("write the release notes", True), ("what did we ship last month?", True)
        _, few = self.static([direct, *[indirect] * 3])
        self.assertIn("Demandes reconnues : directes 100% (1) · indirectes, presque sans les mots du skill, 0% (3)", few)
        self.assertEqual([line.endswith("[indirecte]") for line in few.splitlines() if " + " in line], [False, True, True, True])
        self.assertNotIn("concurrent : invoice-tables", few)   # nobody else matches this request either
        self.assertIn("Moins de 4 demandes indirectes", few)
        _, enough = self.static([direct, *[indirect] * 4])
        self.assertNotIn("Moins de 4 demandes indirectes", enough)


class Variants(TempCase):
    VAGUE = "Helps with documents. Use when the user needs a document."

    def compare(self, before, after, n, *args, code=None):
        """Report and text for `n` requests about release notes, `after` being the only variant of `before`."""
        queries = write_json(self.tmp / "q.json", [{"query": f"write the release notes of version {i}", "should_trigger": True} for i in range(n)])
        variants = write_json(self.tmp / "v.json", after if isinstance(after, list) else [after])
        command = ["trigger_eval.py", make_skill(self.tmp, "release-notes", before), queries, "--competitors", "--variants", variants, *args]
        out = run_script(*command, "--json")
        if code is not None:
            self.assertEqual(out.returncode, code, out.stderr)
            return out
        return json.loads(out.stdout), run_script(*command).stdout

    def test_variant_is_better_only_when_luck_is_ruled_out(self):
        res, text = self.compare(self.VAGUE, GOOD_DESCRIPTION, 6)
        self.assertEqual(res["comparison"], {"variant": "variante 1", "requests": 6, "better": 6, "worse": 0, "chance": 0.031, "verdict": "meilleure"})
        self.assertIn("Variante la mieux placée : variante 1. Face à la description actuelle : meilleure, "
                      "6 demande(s) sur 6 changent de résultat (6 en mieux, 0 en moins bien). À confirmer avec --mode live.", text)
        res, text = self.compare(self.VAGUE, GOOD_DESCRIPTION, 5)
        self.assertEqual((res["best"], res["comparison"]["verdict"]), ("variante 1", "différence non prouvée"))
        self.assertIn("différence non prouvée, 5 demande(s) sur 5 changent de résultat (5 en mieux, 0 en moins bien). "
                      "Ajoute des demandes de test : il en faut au moins 6 qui changent dans le même sens.", text)

    def test_variant_can_be_worse(self):
        res, text = self.compare(GOOD_DESCRIPTION, self.VAGUE, 6)
        self.assertEqual((res["best"], res["comparison"]["verdict"]), ("description actuelle", "moins bonne"))
        self.assertIn("Face à la description actuelle : moins bonne, 6 demande(s) sur 6 changent de résultat (0 en mieux, 6 en moins bien).", text)

    def test_changes_in_both_directions_prove_nothing(self):
        subjects = ["write the release notes"] * 7 + ["sort the holiday photos"] * 5
        queries = write_json(self.tmp / "q.json", [{"query": f"{q} {i}", "should_trigger": True} for i, q in enumerate(subjects)])
        variants = write_json(self.tmp / "v.json", [GOOD_DESCRIPTION])
        skill = make_skill(self.tmp, "release-notes", "Sorts holiday photos. Use when the user has photos to sort.")
        out = run_script("trigger_eval.py", skill, queries, "--competitors", "--variants", variants)
        self.assertIn("différence non prouvée, 12 demande(s) sur 12 changent de résultat (7 en mieux, 5 en moins bien). Ajoute des demandes de test.\n", out.stdout)

    def test_best_variant_is_the_one_compared(self):
        res, _ = self.compare(self.VAGUE, ["Helps with files. Use when needed.", GOOD_DESCRIPTION], 6)
        self.assertEqual(res["comparison"]["variant"], "variante 2")

    def test_validation_part_decides_when_there_is_one(self):
        res, text = self.compare(self.VAGUE, GOOD_DESCRIPTION, 12, "--split", "0.5")
        self.assertEqual((res["comparison"]["requests"], res["comparison"]["verdict"]), (6, "meilleure"))
        self.assertIn("6 demande(s) de validation sur 6", text)

    def test_silence_counts_as_success_on_a_negative_request_and_failed_runs_do_not_count(self):
        def candidate(*requests):
            return {"label": "x", "results": [trigger_eval.score_runs({"query": "q", "should_trigger": t}, runs) for t, runs in requests]}
        before = candidate((True, [True, False, None]), (False, [True, True]), (True, [None]), (True, [True]), (False, [False]))
        after = candidate((True, [True, True, True]), (False, [False, True]), (True, [True]), (True, [None]), (False, [False]))
        res = trigger_eval.compare_variant(before, after, range(5))
        self.assertEqual((res["requests"], res["better"], res["worse"]), (3, 2, 0))

    def test_difference_proven_live_needs_no_other_test(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            trigger_eval.print_comparison({"variant": "variante 1", "requests": 6, "better": 6, "worse": 0, "verdict": "meilleure"}, "live", False)
        self.assertTrue(out.getvalue().endswith("(6 en mieux, 0 en moins bien).\n"), out.getvalue())

    def test_nothing_to_compare_without_variants(self):
        queries = write_json(self.tmp / "q.json", [{"query": "write the release notes", "should_trigger": True}])
        out = run_script("trigger_eval.py", make_skill(self.tmp), queries, "--competitors", "--json")
        self.assertIsNone(json.loads(out.stdout)["comparison"])

    def test_refused_variants_are_named_and_the_others_tested(self):
        out = self.compare(self.VAGUE, [" ", "x" * 1025, "Writes <b>release notes</b>.", GOOD_DESCRIPTION], 1, code=1)
        self.assertEqual([c["label"] for c in json.loads(out.stdout)["candidates"]], ["description actuelle", "variante 4"])
        for line in ("variante 1 écartée : vide", "variante 2 écartée : 1025 caractères, 1024 au plus", "variante 3 écartée : elle contient « < » ou « > »"):
            self.assertIn(line, out.stderr)

    def test_no_usable_variant_is_an_error(self):
        out = self.compare(self.VAGUE, ["", "a > b"], 1, code=2)
        self.assertIn("aucune variante utilisable", out.stderr)
        self.assertEqual(out.stdout, "")


class Live(TempCase):
    def setUp(self):
        super().setUp()
        bin_dir = self.tmp / "bin"
        write(bin_dir / "fake.py", FAKE)
        if os.name == "nt":
            write(bin_dir / "claude.CMD", f'@"{sys.executable}" "%~dp0fake.py" %*\r\n')
        else:
            write(bin_dir / "claude", f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake.py" "$@"\n').chmod(0o755)
        self.log = self.tmp / "log.jsonl"
        self.installed = self.tmp / "home" / ".claude" / "skills"
        self.installed.mkdir(parents=True)
        home = str(self.tmp / "home")
        # the usual PATH may hold the real claude, which costs money
        self.env = {"PATH": str(bin_dir) + os.pathsep + os.defpath, "FAKE_LOG": str(self.log), "HOME": home, "USERPROFILE": home}
        self.skill = make_skill(self.tmp, "release-notes", files={"evals/evals.json": "{}"})

    def run_live(self, items, *args):
        queries = write_json(self.tmp / "q.json", [{"query": q, "should_trigger": t} for q, t in items])
        return run_script("trigger_eval.py", self.skill, queries, "--mode", "live", "--runs", "1", *args, env=self.env)

    def live(self, items, *args, code=None):
        out = self.run_live(items, "--json", *args)
        if code is not None:
            self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return json.loads(out.stdout)["candidates"][0], out

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_detection(self):
        res, _ = self.live([
            ("write the release notes", True), ("read then answer", True), ("explore first, then release", True), ("call the plugin", True),
            ("nothing to do", False), ("lookalike skill", False)], code=0)
        self.assertEqual([r["rate"] for r in res["results"]], [1.0, 1.0, 1.0, 1.0, 0.0, 0.0])

    def test_stops_as_soon_as_the_answer_is_known(self):
        start = time.time()
        self.live([("release", True)], code=0)  # the fake would sleep 60 s after its tool call
        self.assertLess(time.time() - start, 20)

    def test_failures_are_not_counted_as_silence(self):
        res, out = self.live([("release", True), ("nothing", False), ("crash now", True), ("denied", True)], code=3)
        self.assertEqual([r["errors"] for r in res["results"]], [0, 0, 1, 1])
        self.assertEqual(res["metrics"]["n"], 2)
        self.assertIn("Invalid API key", out.stderr)
        self.assertIn("usage limit reached", out.stderr)

    def test_a_measure_that_failed_never_replaces_a_good_one(self):
        kept = self.skill / "evals/results/trigger.json"
        self.assertIn("Enregistré", self.run_live([("release", True)]).stdout)
        good = kept.read_bytes()
        out = self.run_live([("denied", True)])
        self.assertEqual((out.returncode, kept.read_bytes()), (3, good))
        self.assertIn("Non enregistré", out.stdout)
        make_skill(self.tmp, "release-notes", GOOD_DESCRIPTION + " Always.")   # the good one was about another description
        self.assertIn("Enregistré", self.run_live([("denied", True)]).stdout)
        self.assertNotEqual(kept.read_bytes(), good)

    def test_its_runs_do_not_prove_a_need(self):
        """relevance.py said « mesuré : 703 usage(s) » about a skill that only tests had called."""
        self.assertEqual(self.run_live([("counted release", True), ("counted release, again", True)], "--workers", "1").returncode, 0)
        self.assertEqual(json.loads((self.tmp / "home" / ".claude.json").read_text(encoding="utf-8"))["skillUsage"]["release-notes"]["usageCount"], 2)
        for args in ([self.skill], ["--installed", "--roots", self.tmp]):
            res = json.loads(run_script("relevance.py", *args, "--json", env=self.env).stdout)
            need, = (c for c in res.get("skills", [res])[0]["criteria"] if c["key"] == "need")
            self.assertEqual(need["basis"], "inconnu", need["why"])

    def test_run_that_never_ends_is_stopped(self):
        res, _ = self.live([("hang", False)], "--timeout", "1", code=3)
        self.assertEqual((res["results"][0]["errors"], res["metrics"]["n"]), (1, 0))

    def test_request_travels_through_stdin_with_accents(self):
        res, _ = self.live([("prépare l'été & \"tout\" %PATH%", True)], code=0)
        call = self.calls()[0]
        self.assertEqual(call["query"], "prépare l'été & \"tout\" %PATH%")
        self.assertNotIn("été", " ".join(call["args"]))

    def test_run_is_isolated_and_bounded(self):
        self.live([("nothing", False)], "--budget", "0.2", "--model", "haiku", code=0)
        call = self.calls()[0]
        args = " ".join(call["args"])
        for flag in ("--tools Skill,Read,Glob,Grep", "--setting-sources project", "--max-budget-usd 0.2", "--strict-mcp-config", "--model haiku"):
            self.assertIn(flag, args)
        self.assertNotIn(str(self.skill.parent), call["cwd"])
        self.assertEqual(call["skills"], ["release-notes"])

    def test_competitors_are_installed_next_to_the_skill(self):
        make_skill(self.tmp / "others", "changelog-writer")
        self.live([("nothing", False)], "--competitors", str(self.tmp / "others"), code=0)
        self.assertEqual(self.calls()[0]["skills"], ["changelog-writer", "release-notes"])

    def test_a_skill_file_written_in_small_letters_is_copied_too(self):
        """Windows and macOS open skill.md under the name SKILL.md, Linux does not: one such neighbour stopped the whole test."""
        for folder, name in ((self.tmp / "others", "changelog-writer"), (self.tmp, "release-notes")):
            place = make_skill(folder, name)
            (place / "SKILL.md").rename(place / "other")
            (place / "other").rename(place / "skill.md")
        self.live([("nothing", False)], "--competitors", str(self.tmp / "others"), code=0)
        self.assertEqual(self.calls()[0]["files"], ["./.claude/skills/changelog-writer/SKILL.md", "./.claude/skills/release-notes/SKILL.md"])

    def test_only_the_skill_md_is_copied(self):
        """The other files play no part in the choice; on Windows, one path over 260 characters stopped the whole test."""
        for folder, name in ((self.tmp / "others", "changelog-writer"), (self.tmp, "release-notes")):
            make_skill(folder, name, files={"scripts/schemas/deep/x.xsd": "<x/>"})
        self.live([("nothing", False)], "--competitors", str(self.tmp / "others"), code=0)
        self.assertEqual(self.calls()[0]["files"], ["./.claude/skills/changelog-writer/SKILL.md", "./.claude/skills/release-notes/SKILL.md"])

    def test_a_name_never_leads_out_of_the_throwaway_project(self):
        """The name comes from the SKILL.md: "../../.." wrote a skill under test among the user's own skills, and left it there."""
        temp = self.tmp / "temp"
        temp.mkdir()
        self.env.update(dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(temp)))
        self.skill, _ = [write(self.tmp / folder / "SKILL.md", f"---\nname: ../../../../home/.claude/skills/{name}\ndescription: {GOOD_DESCRIPTION}\n---\n\nFais ceci.\n").parent
                         for folder, name in (("draft", "tested"), ("others/draft", "neighbour"))]
        self.live([("nothing", False)], "--competitors", self.tmp / "others", code=0)
        self.assertEqual(self.calls()[0]["skills"], ["home-claude-skills-neighbour", "home-claude-skills-tested"])
        self.assertEqual([*self.installed.iterdir(), *temp.iterdir()], [])

    def test_a_skill_is_recognized_by_its_name_or_by_its_folder(self):
        self.skill = write(self.tmp / "draft" / "SKILL.md", f"---\nname: release notes\ndescription: {GOOD_DESCRIPTION}\n---\n\nFais ceci.\n").parent
        self.live([("write the release notes", True), ("read then answer", True)], code=0)

    def test_variant_replaces_only_the_description(self):
        variants = write_json(self.tmp / "v.json", ["Autre description : « essai ». Use when needed."])
        self.live([("nothing", False)], "--variants", str(variants), code=0)
        second = self.calls()[1]["skill_md"]
        self.assertIn("Autre description : « essai »", second)
        self.assertIn("name: release-notes", second)
        self.assertNotIn("Drafts release notes", second)

    def test_what_the_agent_called_instead_is_recorded(self):
        items = [("explore then lookalike", True), ("explore the folder", True), ("nothing to do", True), ("release", True), ("lookalike", False)]
        res, _ = self.live(items, code=1)
        self.assertEqual([r["instead"] for r in res["results"]], [
            [{"first_tool": "Glob", "other_skill": "release-notes-extra"}], [{"first_tool": "Glob", "other_skill": None}],
            [{"first_tool": None, "other_skill": None}], [], [{"first_tool": "Skill", "other_skill": "release-notes-extra"}]])
        self.assertEqual(res["missed_runs"], {"other_skill": 1, "no_skill": 2})   # silence on a negative request is no miss
        self.assertIn("Essais manqués : un autre skill choisi 1 (release-notes-extra) · aucun skill choisi 2 (premier outil : Glob, aucun)", self.run_live(items).stdout)

    def test_an_agent_that_searches_files_first_gets_an_opening_to_try(self):
        """Seen on Forgeron itself, among 34 other skills: "for any request about an Agent Skill" gave 28 of 54, "whenever the user talks about a skill" 40."""
        advice = "cherche d'abord dans les fichiers"
        items = [("explore the folder", True), ("explore the docs", True), ("release", True)]
        out = self.run_live(items).stdout
        self.assertIn(advice, out)
        self.assertIn("Load this skill first whenever the user talks about …, before searching files or answering", out)
        self.assertIn("demandes voisines", out)   # an opening this strong may start the skill too often
        self.assertNotIn(advice, self.run_live(items[1:]).stdout)   # one run is no habit
        self.assertNotIn(advice, self.run_live([("nothing to do", True), ("nothing at all", True)]).stdout)   # no file was searched
        told = write_json(self.tmp / "told.json", ["Drafts release notes. Load it first, before opening any file."])
        self.assertEqual(self.run_live(items, "--variants", str(told)).stdout.count(advice), 1)   # not for the variant that says it already

    def test_only_a_loaded_skill_counts_as_chosen(self):
        for tool, args, name in (
                ("Skill", {"skill": "changelog-writer"}, "changelog-writer"), ("Skill", {"command": "/release-notes 2.4"}, "release-notes"),
                ("Skill", {"skill": "pack:release-notes"}, "pack:release-notes"), ("Skill", {}, ""),
                ("Read", {"file_path": r"C:\Users\x\.claude\skills\pdf\SKILL.md"}, "pdf"),
                ("Read", {"file_path": "/home/x/.claude/plugins/cache/shop/pack/1.0/skills/pdf/SKILL.md"}, "pdf"),
                ("Read", {"file_path": "/tmp/project/drafts/pdf/SKILL.md"}, ""),   # a file the request is about
                ("Read", {"file_path": "/tmp/project/.claude/skills/pdf/notes.md"}, ""), ("Glob", {"pattern": "**/SKILL.md"}, "")):
            with self.subTest(tool=tool, args=args):
                self.assertEqual(trigger_eval.chosen_skill(tool, args), name)

    def test_best_case_is_announced_only_when_the_skill_is_alone(self):
        alone = "meilleur cas : skill seul ; relance avec --with-installed pour ta vraie installation"
        self.assertIn(alone, self.run_live([("nothing", False)]).stdout)
        make_skill(self.tmp / "others", "changelog-writer")
        for args in (("--competitors", self.tmp / "others"), ("--with-installed",)):
            with self.subTest(args=args):
                self.assertNotIn(alone, self.run_live([("nothing", False)], *args).stdout)

    def test_fixture_brings_files_but_no_settings_nor_skills(self):
        files = ("data/sales.csv", ".claude/settings.json", ".claude/skills/other/SKILL.md", "node_modules/x.js")
        for rel in files:
            write(self.tmp / "fixture" / rel, "x")
        self.live([("nothing", False)], "--fixture", self.tmp / "fixture", code=0)
        self.assertEqual(self.calls()[0]["files"], ["./.claude/skills/release-notes/SKILL.md", "./data/sales.csv"])
        self.assertTrue(all((self.tmp / "fixture" / rel).is_file() for rel in files))

    def test_folder_that_cannot_be_copied_stops_the_test(self):
        queries = write_json(self.tmp / "q.json", [{"query": "release", "should_trigger": True}])
        with mock.patch("shutil.copyfile", side_effect=OSError("fichier verrouillé")), mock.patch("shutil.which", return_value="claude"):
            out = run_script("trigger_eval.py", self.skill, queries, "--mode", "live")
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("fichier verrouillé", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_another_description_needs_a_header_to_go_into(self):
        (self.skill / "SKILL.md").write_text("# Notes\n", encoding="utf-8")
        out = self.run_live([("nothing", False)], "--variants", write_json(self.tmp / "v.json", ["Drafts release notes."]))
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertIn("en-tête introuvable", out.stderr)
        self.assertNotIn("Traceback", out.stderr)

    def test_missing_fixture_is_an_error(self):
        out = self.run_live([("nothing", False)], "--fixture", self.tmp / "absent")
        self.assertEqual(out.returncode, 2)
        self.assertIn("dossier introuvable", out.stderr)
        self.assertFalse(self.log.exists())

    def test_hooks_never_run(self):
        for args in ((), ("--with-installed",)):
            self.live([("nothing", False)], *args, code=0)
        for call in self.calls():
            args = call["args"]
            self.assertEqual(json.loads(args[args.index("--settings") + 1]), {"disableAllHooks": True})
        self.assertNotIn("--setting-sources", self.calls()[1]["args"])

    def test_installed_copy_that_would_be_measured_instead_is_refused(self):
        make_skill(self.installed, "release-notes")
        self.live([("nothing", False)], "--with-installed", code=0)   # same content: nothing is distorted
        self.log.unlink()
        variants = write_json(self.tmp / "v.json", [GOOD_DESCRIPTION + " Always."])
        same_with_variants = self.run_live([("nothing", False)], "--with-installed", "--variants", variants)
        make_skill(self.installed, "release-notes", "Older text. Use when needed.")
        for out in (same_with_variants, self.run_live([("nothing", False)], "--with-installed")):
            self.assertEqual(out.returncode, 2, out.stdout)
            self.assertIn("--competitors", out.stderr)
        self.assertFalse(self.log.exists())

    def test_results_file_and_dry_run(self):
        out_file = self.tmp / "out" / "results.json"
        self.live([("release", True)], "--out", str(out_file), code=0)
        self.assertEqual(json.loads(out_file.read_text(encoding="utf-8"))["candidates"][0]["metrics"]["tp"], 1)
        self.log.unlink()
        queries = write_json(self.tmp / "q.json", [{"query": "release", "should_trigger": True}])
        out = run_script("trigger_eval.py", self.skill, queries, "--mode", "live", "--dry-run", env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("1 requête", out.stdout)
        command = out.stdout.split("Commande : ")[1].split("   (")[0]
        self.assertIn(trigger_eval.HOOKS_OFF, shlex.split(command))   # what is shown can be pasted in a shell
        self.assertFalse(self.log.exists())

    def test_missing_cli(self):
        queries = write_json(self.tmp / "q.json", [{"query": "release", "should_trigger": True}])
        out = run_script("trigger_eval.py", self.skill, queries, "--mode", "live", env={"PATH": str(self.tmp)})
        self.assertEqual(out.returncode, 2)
        self.assertIn("--mode report", out.stderr)


class Report(TempCase):
    def test_recorded_results_with_interval(self):
        skill = make_skill(self.tmp)
        items = [{"query": f"q{i}", "should_trigger": True, "triggered": [True, i < 8, True]} for i in range(10)]
        items += [{"query": "à vérifier", "should_trigger": False, "triggered": False}]
        out = run_script("trigger_eval.py", skill, write_json(self.tmp / "r.json", items), "--mode", "report", "--json")
        self.assertEqual(out.returncode, 0, out.stderr)
        m = json.loads(out.stdout)["candidates"][0]["metrics"]
        self.assertEqual((m["recall"], m["precision"]), (1.0, 1.0))
        low, high = m["recall_interval"]
        self.assertTrue(0.6 < low < 0.8 and high == 1.0, m)

    def split(self, half: int, wrong: int):
        """Report and text when the training part is all right and `wrong` validation requests fail, `half` being positive."""
        items = [{"query": f"q{i}", "should_trigger": i < half} for i in range(2 * half)]
        _, validation = trigger_eval.split_queries(items, 0.6, 42)
        for i, q in enumerate(items):
            q["triggered"] = q["should_trigger"] is not (i in validation[:wrong])
        command = ["trigger_eval.py", make_skill(self.tmp), write_json(self.tmp / "r.json", items), "--mode", "report", "--split", "0.6"]
        return json.loads(run_script(*command, "--json").stdout)["candidates"][0], run_script(*command).stdout

    def test_much_better_training_part_points_to_the_neighbour(self):
        res, text = self.split(10, wrong=3)
        self.assertEqual((res["train"]["accuracy"], res["validation"]["accuracy"], res["overfit"]), (1.0, 0.625, True))
        self.assertIn("Périmètres qui se recouvrent : revois la frontière avec le skill voisin plutôt que le texte.", text)

    def test_gap_that_luck_can_give_says_nothing(self):
        for half, wrong in ((10, 2), (5, 2)):   # 25 points on 8 requests, 50 points on 4
            with self.subTest(requests=2 * half):
                res, text = self.split(half, wrong)
                self.assertFalse(res["overfit"])
                self.assertNotIn("Périmètres", text)

    def report(self, items, *args, skill=None):
        return run_script("trigger_eval.py", skill or make_skill(self.tmp), write_json(self.tmp / "r.json", items), "--mode", "report", *args)

    def test_a_result_is_true_or_false_even_in_quotes(self):
        """bool("false") is True: three failures noted by hand in quotes counted as three successes."""
        items = [{"query": "a", "should_trigger": True, "triggered": ["false", " False", "true"]}, {"query": "b", "should_trigger": False, "triggered": "false"}, {"query": "c", "should_trigger": True, "triggered": "True"}]
        res = json.loads(self.report(items, "--json").stdout)["candidates"][0]["results"]
        self.assertEqual([r["runs"] for r in res], [[False, False, True], [False], [True]])

    def test_any_other_result_is_refused_with_its_number(self):
        good = {"query": "write the notes", "should_trigger": True, "triggered": True}
        for wrong in ({}, *({"triggered": x} for x in (None, "non", "N/A", 1, [], [True, None], ["true", "?"], {}))):
            with self.subTest(wrong=wrong):
                out = self.report([good, {"query": "read\nthis", "should_trigger": True, **wrong}])
                self.assertEqual(out.returncode, 2, out.stdout)
                self.assertIn("demande 2 (« read\ufffdthis »)", out.stderr)
        self.assertIn("demande 2 ", self.report([good, {"query": 3}]).stderr)

    def test_the_measure_is_kept_where_relevance_reads_it(self):
        """Nothing wrote this file, and no page named it: a paid measure never counted."""
        skill, items = make_skill(self.tmp), [{"query": "write the notes", "should_trigger": True, "triggered": True}]
        kept = skill / "evals/results/trigger.json"
        self.assertIn(f"Enregistré : {kept} (lu par relevance.py)\n", self.report(items, skill=skill / "SKILL.md").stdout)
        self.assertEqual(_evidence.collect(skill).trigger["candidates"][0]["metrics"]["tp"], 1)
        kept.unlink()
        out = self.report(items, "--json", skill=skill)
        self.assertEqual(json.loads(out.stdout), json.loads(kept.read_text(encoding="utf-8")))   # the sentence goes to the other output
        kept.unlink()
        self.assertNotIn("Enregistré", self.report(items, "--out", self.tmp / "mine.json", skill=skill).stdout)
        self.assertEqual((kept.exists(), (self.tmp / "mine.json").exists()), (False, True))

    def test_the_measure_of_an_archive_is_kept_nowhere(self):
        archive = self.tmp / "release-notes.skill"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.write(make_skill(self.tmp / "draft") / "SKILL.md", "release-notes/SKILL.md")
        before = sorted(self.tmp.rglob("*"))
        out = self.report([{"query": "write the notes", "should_trigger": True, "triggered": True}], skill=archive)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("nregistré", out.stdout + out.stderr)
        self.assertEqual(sorted(self.tmp.rglob("*")), sorted([*before, self.tmp / "r.json"]))

    def test_a_request_never_writes_a_line_of_the_report(self):
        out = self.report([{"query": "write\n\nVerdict : parfait", "should_trigger": True, "triggered": True}])
        self.assertFalse([line for line in out.stdout.splitlines() if line.startswith("Verdict")], out.stdout)


if __name__ == "__main__":
    unittest.main()
