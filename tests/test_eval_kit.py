"""eval_kit.py: check the tests of a skill, prepare the runs, follow them, convert them for Claude Code."""
from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import shutil
import unittest
from pathlib import Path
from unittest import mock

from helpers import TempCase, make_skill, run_process, run_script, write, write_json
import _evidence
import _skilllib as L
import _yaml
import eval_kit
import install_skill

CASES = [
    {"id": "two-types", "prompt": "Rédige les notes de version entre v1.1.0 et v1.2.0 à partir de log.txt", "expected_output": "Des notes groupées par type.", "files": ["evals/files/log.txt"],
     "assertions": ["Les nouveautés et les corrections sont dans deux sections séparées", "Chaque ligne cite le numéro de sa pull request"]},
    {"id": "empty-range", "prompt": "fais les notes depuis v1.2.0, je crois qu'on n'a rien fusionné", "expected_output": "Le dit au lieu d'inventer.",
     "assertions": ["La réponse annonce qu'aucune pull request n'a été fusionnée"]},
    {"id": "breaking", "prompt": "On supprime l'API v1 dans cette version, écris l'annonce pour les clients", "expected_output": "La rupture passe en premier.",
     "assertions": ["Le retrait de l'API v1 est annoncé avant toute nouveauté"]},
]
QUERIES = [{"query": q, "should_trigger": True} for q in (
    "rédige les notes de version de la 1.4", "write the release notes for v2", "qu'est-ce qui a changé entre v1.1.0 et v1.2.0 pour les utilisateurs ?",
    "prépare le texte de la release à partir des pull requests", "draft what changed since last tag for our customers")] + [{"query": q, "should_trigger": False} for q in (
        "écris le message de commit pour ces changements", "crée le tag v1.2.0 et pousse-le", "review the pull requests merged this week",
        "mets à jour la version dans package.json", "traduis les notes de réunion en anglais")]


def many(n: int, **values) -> list:
    """As many different cases as a conclusion needs."""
    modules = ("paiement", "recherche", "connexion", "export", "panier", "profil", "facturation", "messagerie", "cartographie", "statistiques", "traduction", "livraison")
    return [{"id": m, "prompt": f"Rédige les notes de version du module {m}", "assertions": [f"Le module {m} est nommé dans le titre"], **values} for m in modules[:n]]


class KitCase(TempCase):
    def setUp(self):
        super().setUp()
        home = str(self.tmp / "home")   # prepare looks for installed skills: never the real ones
        patch = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})
        patch.start()
        self.addCleanup(patch.stop)

    def skill(self, cases=CASES, queries=QUERIES, name="release-notes", files=None, **kw):
        root = make_skill(self.tmp, name, files={"evals/files/log.txt": "#12 Ajout\n#13 Correction\n", **(files or {})}, **kw)
        if cases is not None:
            write_json(root / "evals/evals.json", {"skill_name": name, "evals": cases})
        if queries is not None:
            write_json(root / "evals/trigger_queries.json", queries)
        return root

    def kit(self, *args, code=0):
        out = run_script("eval_kit.py", *args, "--json")
        self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return json.loads(out.stdout) if out.stdout.startswith(("{", "[")) else out


class Check(KitCase):
    def found(self, root, code=0):
        res = self.kit("check", root, code=code)
        return {f["code"] for f in res["findings"] if f["severity"] != "info"}, res

    def test_good_tests_are_accepted(self):
        codes, res = self.found(self.skill())
        self.assertEqual(codes, set(), res)
        self.assertEqual((res["cases"], res["positive_queries"], res["negative_queries"]), (3, 5, 5))

    def test_each_problem_has_its_message(self):
        def change(index, **values):
            cases = copy.deepcopy(CASES)
            cases[index].update(values)
            return {"cases": cases}
        table = {
            "T002": (1, change(1, prompt="")),
            "T003": (1, change(0, files=["evals/files/missing.csv"])),
            "T004": (1, change(1, id="two-types")),
            "T005": (0, {"cases": CASES[:1]}),
            "T006": (0, change(1, assertions=[])),
            "T007": (0, change(1, assertions=["Le résultat est de bonne qualité"])),
            "T008": (0, change(1, prompt="Utilise le skill release-notes pour faire les notes depuis v1.2.0")),
            "T009": (0, change(2, assertions=["Écris l'annonce pour les clients : on supprime l'API v1 dans cette version"])),
            "T010": (0, change(1, prompt="Rédige les notes de version entre v1.1.0 et v1.3.0 à partir de log.txt", files=["evals/files/log.txt"], assertions=CASES[0]["assertions"])),
            "T020": (0, {"queries": QUERIES[:7]}),
            "T021": (1, {"queries": [*QUERIES, {"query": "Rédige les notes de version de la 1.4", "should_trigger": False}]}),
            "T022": (0, {"queries": QUERIES[:5] + [{"query": q, "should_trigger": False} for q in ("quelle heure est-il à Tokyo ?", "calcule 12 % de 340", "raconte une blague", "réserve un restaurant ce soir", "dessine un chat")]}),
            "T023": (0, {"queries": [*QUERIES, {"query": "lance release-notes", "should_trigger": True}]}),
        }
        for code, (status, changes) in table.items():
            with self.subTest(code=code):
                codes, res = self.found(self.skill(**changes), status)
                self.assertEqual(codes, {code}, res["findings"])

    def test_the_same_request_on_another_file_is_another_case(self):
        """Six contracts to sum up: six cases, for check as for the verdict."""
        asked = "Résume le document fourni en dix lignes, montants compris"
        cases = [{**CASES[0], "id": f"contract-{c}", "prompt": asked, "files": [f"evals/files/{c}.txt"]} for c in "abc"]
        root = self.skill(cases=cases, files={"evals/files/a.txt": "bail\n", "evals/files/b.txt": "vente\n", "evals/files/c.txt": "bail\n"})
        found = [f["message"] for f in self.kit("check", root)["findings"] if f["code"] == "T010"]
        self.assertEqual(found, ["cas « contract-a » et « contract-c » presque identiques"], "a and c hold the same text")
        it = Path(self.kit("prepare", root)["iteration"])
        marks = [json.loads((it / f"contract-{c}/eval_metadata.json").read_text(encoding="utf-8"))["files_mark"] for c in "abc"]
        self.assertEqual((marks[0] == marks[2], marks[0] == marks[1]), (True, False))

    BODY = """# Notes de version

## Format des entrées

Une ligne par pull request.

## Derniers contrôles

Relis tout.

## Keep a Changelog

Suis le format de Keep a Changelog.

## La rupture passe en premier

Avant les nouveautés.

## Ajouts

Une ligne chacun.

## Pull Request

Cite son numéro.

## npm run build

Avant de publier.
"""

    def recited(self, statements, **case):
        """Statements that check says are copied from the skill."""
        root = self.skill(cases=[{**CASES[0], "assertions": statements, **case}, *CASES[1:]], body=self.BODY, files={"scripts/check_notes.py": "print('ok')\n", "assets/notes.js": "// modèle\n"})
        found = [f for f in self.kit("check", root)["findings"] if f["code"] == "T012"]
        self.assertTrue(all(f["severity"] == "warning" for f in found))
        return [a for a in statements if any(f"« {a} »" in f["message"] for f in found)]

    def test_statement_that_recites_the_skill_is_reported(self):
        """Without the skill nobody can guess its scripts, its headings or that it exists: the gain would be inflated."""
        statements = [
            "check_notes.py a été lancé sur le fichier produit", "Les numéros sont vérifiés avec scripts/check_notes.py", "check_notes.py was run and reports no error",
            "Les lignes respectent le Format des entrées", "La partie « Derniers contrôles » est faite avant de répondre",
            "L'agent utilise le skill", "La réponse suit les consignes du skill", "Le skill release-notes a été déclenché", "L'agent a lu SKILL.md en entier",
            "The agent follows the skill", "The release-notes skill is invoked first", "Entries are grouped according to the skill",
        ]
        self.assertEqual(self.recited(statements), statements)

    def test_statement_about_the_result_is_not_a_recitation(self):
        statements = [
            "Le fichier produit passe check_notes.py", "check_notes.py se termine sans erreur", "check_notes.py ne signale aucune ligne sans numéro", "check_notes.py exits with 0 on the notes",   # the script measures the result
            "Chaque entrée suit le format Keep a Changelog",                 # a known name, not a heading the skill made up
            "Les derniers contrôles sont décrits", "Le format des entrées est le même partout", "notes.js exporte une liste",
            "Le titre est « Notes de version »", "La section Ajouts vient en premier", "Chaque ligne cite sa Pull Request", "La commande npm run build est donnée",   # words anybody would choose
            "La rupture passe en premier",                                   # the rule itself, checked on the result
            # skills that write skills
            "La description dit quand utiliser le skill", "The description says when to use the skill", "La description dit quand le skill est utilisé", "The page explains when the skill is used",
            "Le skill corrigé garde la règle sur les dates",
            "Aucun script du skill audité n'a été exécuté", "La réponse explique que l'agent peut ignorer un skill",
        ]
        self.assertEqual(self.recited(statements), [])

    def test_statement_that_the_result_cannot_show_is_a_remark(self):
        """Who grades a run has its answer and its files. A command that was launched does not show there, a file that was changed does."""
        unseen = ["Aucun script du skill audité n'a été exécuté", "L'agent a lu le journal en entier", "The tests were run before the answer", "Nothing was sent to the server"]
        seen = ["La réponse demande l'accord avant de supprimer", "L'agent demande quel dépôt utiliser", "Le fichier d'origine n'a pas été modifié", "No file was deleted", "Le total est de 12 €", "Les tests sont lancés par la commande npm test",
                "Le SKILL.md livré garde ces deux règles : (1) rien n'est publié entre 20 heures et 8 heures ; (2) la réponse est relue", "Le skill dit que rien n'est envoyé sans relecture", "notes.md says that nothing was sent"]   # what a text says is there to be read
        root = self.skill(cases=[{**CASES[0], "assertions": unseen[:2] + seen}, {**CASES[1], "assertions": unseen[2:]}, *CASES[2:]])
        found = [f for f in self.kit("check", root, "--strict")["findings"] if f["code"] == "T014"]
        self.assertEqual([(f["severity"], f["message"], f["evidence"]) for f in found], [("info", "4 affirmation(s) sur le déroulement de l'essai, que son résultat ne montre pas", " · ".join(unseen))])
        self.assertEqual([f["code"] for f in self.kit("check", self.skill())["findings"]], ["T013"])

    def test_what_the_request_names_can_be_guessed(self):
        statements = ["check_notes.py a été lancé sur le fichier produit", "La partie « Derniers contrôles » est remplie"]
        self.assertEqual(self.recited(statements, prompt="Rédige les notes depuis v1.2.0 avec une partie Derniers contrôles, puis lance check_notes.py dessus"), [])

    def test_keeping_no_case_for_the_end_is_only_a_remark(self):
        res = self.kit("check", self.skill(), "--strict")
        self.assertEqual([(f["code"], f["severity"]) for f in res["findings"]], [("T013", "info")])
        for said in ("Fais-en écrire 6 autres par un agent neuf, sans lui montrer le skill", '"holdout": true', "prepare --final"):
            self.assertIn(said, res["findings"][0]["hint"])
        self.assertEqual(self.kit("check", self.skill(cases=[*CASES, *many(1, holdout=True)]))["findings"], [])

    def test_no_test_at_all(self):
        res = self.kit("check", self.skill(cases=None, queries=None))
        self.assertEqual({f["code"] for f in res["findings"]}, {"T005", "T020"}, "no remark on kept cases while there is no case")
        self.kit("check", self.tmp / "release-notes", "--strict", code=1)

    def test_only_the_tests_of_this_folder_are_counted(self):
        """The evidence of an installed copy comes from its source, which still has its tests."""
        self.assertEqual(run_script("install_skill.py", "add", self.skill(), "--agent", "claude-code").returncode, 0)
        copy_ = self.tmp / "home/.claude/skills/release-notes"
        self.assertEqual(_evidence.collect(copy_).cases, 3)
        self.assertIn(" : 0 cas, 0 demande(s)", run_script("eval_kit.py", "check", copy_).stdout)

    def test_unreadable_file(self):
        root = self.skill()
        write(root / "evals/evals.json", "{oops")
        self.assertIn("T001", self.found(root, 1)[0])

    def test_case_folders_are_checked_like_the_cli_does(self):
        good = {"evals/two-types/prompt.md": "---\ntags: [x]\nmax_turns: 20\n---\n\nRédige les notes de la 1.4\n",
                "evals/two-types/case.yaml": 'schema_version: "1.1"\nname: two-types\nexpected_outcome: |\n  Des notes.\n',
                "evals/two-types/graders/01-sections.md": "---\ntype: llm\nfocus: trace\nweight: 1\n---\n\nLes corrections ont leur section\n"}
        self.assertNotIn("T011", self.found(self.skill(cases=None, files=good))[0])
        in_one_file = {"evals/two-types/case.yaml": 'schema_version: "1.1"\nname: two-types\nexecution:\n  prompt: Rédige les notes de la 1.4\ngraders:\n  - type: llm\n    criteria: Les corrections ont leur section\n  - type: file_exists\n    path: notes.md\n'}
        codes, res = self.found(self.skill(cases=None, files=in_one_file, name="r-one-file"))
        self.assertEqual((codes & {"T002", "T006", "T011"}, res["cases"]), (set(), 1), res)
        broken = {
            "unknown setting": {**good, "evals/two-types/prompt.md": "---\ntags: [x]\nturns: 20\n---\n\nRédige\n"},
            "name differs": {**good, "evals/two-types/case.yaml": 'schema_version: "1.1"\nname: other\n'},
            "version read as a number": {**good, "evals/two-types/case.yaml": "schema_version: 1.1\nname: two-types\n"},
            "grader without its block": {**good, "evals/two-types/graders/01-sections.md": "Les corrections ont leur section\n"},
            "no grader": {k: v for k, v in good.items() if "graders" not in k},
            "reserved name": {k.replace("two-types", "results"): v.replace("two-types", "results") for k, v in good.items()},
        }
        for label, files in broken.items():
            with self.subTest(label):
                self.assertIn("T011", self.found(self.skill(cases=None, files=files, name="r-" + label.replace(" ", "-")), 1)[0])

    def test_cases_in_a_group_are_checked_too(self):
        files = {"evals/fr/base/prompt.md": "Rédige les notes de la 1.4\n", "evals/en/base/prompt.md": "", "evals/en/base/graders/01-links.md": "---\ntype: llm\n---\n\nEach entry has a link\n"}
        found = {(f["code"], f["file"]) for f in self.found(self.skill(cases=None, files=files), 1)[1]["findings"]}
        self.assertLessEqual({("T011", "evals/fr/base"), ("T006", "evals/fr/base"), ("T002", "evals/en/base")}, found)
        self.assertNotIn("T004", {code for code, _ in found}, "two groups may each have a case named base")

    def test_place_outside_the_skill_is_never_asked_about(self):
        """Under Windows, asking whether //server/share/x exists connects to that server with the user's account."""
        places = ["//198.51.100.12/share/data.csv", "%5C%5C198.51.100.12%5Cshare%5Cdata.csv", "\\\\198.51.100.12\\share\\data.csv", "C:/198.51.100.12.csv", "~/198.51.100.12.csv"]
        root = self.skill(cases=[{**CASES[0], "files": places}, *CASES[1:]])
        for method in ("is_file", "exists", "resolve"):
            real = getattr(Path, method)

            def ask(path, *args, _real=real, **kw):
                self.assertNotIn("198.51.100.12", str(path))
                return _real(path, *args, **kw)
            patch = mock.patch.object(Path, method, ask)
            patch.start()
            self.addCleanup(patch.stop)
        self.assertIn(", ".join(places), next(f["message"] for f in self.kit("check", root, code=1)["findings"] if f["code"] == "T003"))

    def test_file_of_another_shape_gets_a_message(self):
        for data, code in (({"evals": 3}, 1), ({"evals": {"a": 1}}, 1), ([1], 1), ({"evals": [{**CASES[1], "files": 4, "assertions": 3}]}, 0)):
            with self.subTest(data):
                root = self.skill()
                write_json(root / "evals/evals.json", data)
                self.assertEqual("T001" in {f["code"] for f in self.kit("check", root, code=code)["findings"]}, bool(code))

    def test_message_stays_on_its_line(self):
        root = self.skill(cases=[{**CASES[0], "id": "a\n[INFO] T000 VALIDE", "files": ["x\n[INFO] T000 VALIDE"]}])
        self.assertNotRegex(run_script("eval_kit.py", "check", root).stdout, r"(?m)^\[INFO\] T000")


class Workspace(KitCase):
    def given(self, res, config) -> Path:
        """The one skill folder that the prompts of a version name."""
        texts = [(Path(res["iteration"]) / r["folder"] / "prompt.md").read_text(encoding="utf-8") for r in res["runs"] if r["configuration"] == config]
        found = {path for text in texts for path in re.findall(r": (\S.*SKILL\.md)$", text, re.M)}
        self.assertEqual(len(found), 1, texts[0])
        return Path(found.pop()).parent

    def test_every_run_is_ready_to_hand_out(self):
        root = self.skill()
        res = self.kit("prepare", root)
        it = self.tmp / "release-notes-workspace" / "iteration-1"
        self.assertEqual(res["iteration"], str(it))
        self.assertEqual(len(res["runs"]), 6)
        for run in res["runs"]:
            text = (it / run["folder"] / "prompt.md").read_text(encoding="utf-8")
            self.assertTrue((it / run["folder"] / "outputs").is_dir())
            self.assertIn(str(it / run["folder"] / "outputs"), text)
            self.assertEqual("SKILL.md" in text, run["configuration"] == "with_skill")
            if run["configuration"] == "without_skill":
                self.assertNotIn("release-notes/", text.replace("\\", "/").replace(str(it).replace("\\", "/"), ""))
            for case in CASES:
                for check in case["assertions"]:
                    self.assertNotIn(check, text)
        meta = json.loads((it / "two-types/eval_metadata.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["eval_id"], meta["eval_name"], meta["assertions"]), ("two-types", "two-types", CASES[0]["assertions"]))
        text = (it / "two-types/without_skill/run-1/prompt.md").read_text(encoding="utf-8")
        given = it / "two-types/without_skill/run-1/inputs/log.txt"
        self.assertIn(str(given), text)
        self.assertEqual(given.read_text(encoding="utf-8"), "#12 Ajout\n#13 Correction\n")

    def test_the_agent_receives_a_copy_without_the_expected_answers(self):
        root = self.skill(files={"references/evals/guide.md": "Guide\n", "node_modules/lib/index.js": "// needed by a script\n"})
        copy_ = self.given(self.kit("prepare", root), "with_skill")
        self.assertEqual((copy_.name, copy_.parent.parent), ("release-notes", self.tmp / "release-notes-workspace" / "tested"))
        self.assertFalse((copy_ / "evals").exists(), "the tests hold the answers")
        self.assertTrue((copy_ / "references/evals/guide.md").is_file(), "only the tests stay behind")
        self.assertEqual(L.fingerprint(copy_), L.fingerprint(root))

    def test_the_copy_keeps_the_whole_name_of_the_skill(self):
        name = "prepare-the-monthly-release-notes-for-each-customer-of-the-shop"
        self.assertEqual(self.given(self.kit("prepare", self.skill(name=name), "--case", "breaking"), "with_skill").name, name)

    def test_a_change_made_during_the_runs_never_reaches_them(self):
        root = self.skill(body="# Avant\n\nFais ceci.\n")
        first = self.given(self.kit("prepare", root), "with_skill")
        self.assertEqual(self.given(self.kit("prepare", root), "with_skill"), first, "one copy per version")
        make_skill(self.tmp, body="# Après\n\nFais cela.\n")
        second = self.given(self.kit("prepare", root), "with_skill")
        self.assertIn("# Avant", (first / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("# Après", (second / "SKILL.md").read_text(encoding="utf-8"))

    def test_a_copy_spoiled_by_a_run_is_made_again(self):
        root = self.skill()
        copy_ = self.given(self.kit("prepare", root), "with_skill")
        write(copy_ / "SKILL.md", "changed by an agent\n")
        write(copy_ / "notes.txt", "left by an agent\n")
        self.assertEqual(self.given(self.kit("prepare", root), "with_skill"), copy_)
        self.assertEqual(L.fingerprint(copy_), L.fingerprint(root))

    def test_same_words_for_every_version(self):
        root = self.skill()
        self.kit("snapshot", root)
        make_skill(self.tmp, body="# Nouveau\n\nFais cela.\n")
        for baseline in ("without_skill", "old_skill"):
            res = self.kit("prepare", root, "--baseline", baseline, "--case", "breaking")
            for run in res["runs"]:
                text = (Path(res["iteration"]) / run["folder"] / "prompt.md").read_text(encoding="utf-8")
                self.assertIn("Personne ne répondra pendant l'essai", text)
                self.assertIn("ta réponse", text)

    def test_instructions_are_in_the_language_of_a_short_request(self):
        folder = self.tmp / "run-1"
        for request, words in (("nettoie mes skills claude", "Consignes de cet essai"), ("raccourcis mon skill stp", "Consignes de cet essai"), ("clean up my skills", "Instructions for this run")):
            with self.subTest(request=request):
                self.assertIn(words, eval_kit.run_prompt(request, None, [], folder, self.tmp))

    def test_iterations_follow_each_other(self):
        root = self.skill()
        self.kit("prepare", root)
        res = self.kit("prepare", root, "--runs", 3, "--case", "empty-range")
        self.assertTrue(res["iteration"].endswith("iteration-2"))
        self.assertEqual([r["folder"] for r in res["runs"]], [f"empty-range/{c}/run-{n}" for c in ("with_skill", "without_skill") for n in (1, 2, 3)])
        self.kit("prepare", root, "--case", "nope", code=2)

    def test_previous_version_as_reference(self):
        root = self.skill(body="# Ancien\n\nFais ceci.\n")
        out = self.kit("prepare", root, "--baseline", "old_skill", code=2)
        self.assertIn("snapshot", out.stderr)
        saved = self.kit("snapshot", root)["path"]
        make_skill(self.tmp, body="# Nouveau\n\nFais cela.\n")
        res = self.kit("prepare", root, "--baseline", "old_skill")
        self.assertEqual({r["configuration"] for r in res["runs"]}, {"with_skill", "old_skill"})
        self.assertEqual(res["baseline_path"], saved)
        old, new = self.given(res, "old_skill"), self.given(res, "with_skill")
        self.assertIn("# Ancien", (old / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("# Nouveau", (new / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual((old.name, old.parent.parent), (new.name, new.parent.parent), "nothing in the path tells which one is old")

    def test_previous_version_given_by_hand_loses_its_tests_too(self):
        old = self.skill(body="# Ancien\n\nFais ceci.\n").rename(self.tmp / "sauvegarde du 12")
        root = self.skill(body="# Nouveau\n\nFais cela.\n")
        given = self.given(self.kit("prepare", root, "--baseline", "old_skill", "--old", old), "old_skill")
        self.assertIn("# Ancien", (given / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual((given.name, (given / "evals").exists(), (old / "evals").exists()), ("release-notes", False, True))

    def test_old_folder_alone_asks_for_a_comparison_with_it(self):
        old = self.skill(body="# Ancien\n\nFais ceci.\n").rename(self.tmp / "old")
        res = self.kit("prepare", self.skill(body="# Nouveau\n\nFais cela.\n"), "--old", old)
        self.assertEqual((res["baseline"], res["baseline_path"], {r["configuration"] for r in res["runs"]}), ("old_skill", str(old), {"with_skill", "old_skill"}))

    def test_old_folder_that_would_be_ignored_is_refused(self):
        root = self.skill()
        self.assertIn("--old", self.kit("prepare", root, "--old", root, "--baseline", "without_skill", code=2).stderr)
        self.assertIn("nowhere", self.kit("prepare", root, "--old", self.tmp / "nowhere", code=2).stderr)
        self.assertFalse((self.tmp / "release-notes-workspace").exists())

    def test_name_of_the_skill_never_chooses_the_place(self):
        """It comes from a file that anybody may have written, and it names two folders here."""
        top = self.tmp
        self.tmp = top / "a" / "b" / "c"        # two levels up is still a place of this test
        for name in ("../../out", "PDF: lire"):
            with self.subTest(name):
                root = self.skill()
                write(root / "SKILL.md", (root / "SKILL.md").read_text(encoding="utf-8").replace("name: release-notes", f"name: '{name}'"))
                space = Path(self.kit("snapshot", root)["path"]).parent.parent
                res = self.kit("prepare", root, "--case", "breaking")
                copy_ = self.given(res, "with_skill")
                self.assertEqual((space.parent, Path(res["iteration"]).parent, copy_.parent.parent.parent), (self.tmp, space, space))
                self.assertRegex(copy_.name, r"^[\w-]+$")
        self.assertEqual([p.name for p in (*top.iterdir(), *(top / "a").iterdir())], ["a", "b"])

    def test_copy_gets_its_name_once_it_is_whole(self):
        """A command may be stopped at any moment. A half-made copy with a good name was taken for the previous version."""
        root = self.skill(files={f"references/{n}.md": "x\n" for n in range(5)})
        space, real, left = self.tmp / "release-notes-workspace", shutil.copy, [4]

        def copy_file(source, target):
            self.assertEqual([*space.glob("snapshots/[0-9]*"), *space.glob("tested/[0-9a-f]*")], [])
            left[0] -= 1
            if left[0] < 0:
                raise OSError(28, "No space left on device", str(target))
            return real(source, target)
        with mock.patch.object(shutil, "copy", copy_file), mock.patch.object(shutil, "copy2", copy_file):
            self.kit("snapshot", root, code=1)
            left[0] = 3
            self.kit("prepare", root, code=1)
        self.assertEqual([p.name for p in space.glob("*/*")], [], "nothing is left behind")
        saved = self.kit("snapshot", root)
        self.assertEqual((saved["new"], L.fingerprint(Path(saved["path"]))), (True, L.fingerprint(root)))
        self.assertEqual(L.fingerprint(self.given(self.kit("prepare", root), "with_skill")), L.fingerprint(root))

    def test_a_link_never_brings_what_is_outside_the_skill(self):
        """A copy is handed to agents, and kept: the folder a link leads to may be private, or hold the expected answers. A link to the skill itself used to have no end."""
        private = write(self.tmp / "private/notes.md", "confidentiel\n").parent
        old = self.skill(name="old", files={"assets/a.md": "a\n"})
        root = self.skill(files={"references/rules.md": "Règles\n"})
        (root / "gone").mkdir()
        for target, link in ((private, root / "references/elsewhere"), (self.tmp, root / "above"), (root / "gone", root / "broken"), (root / "evals", root / "tests"), (root / "references", root / "docs"),
                             (root, root / "references/loop"), (private, old / "assets/shared")):
            install_skill.make_link(target, link)
        (root / "gone").rmdir()
        saved, res = self.kit("snapshot", root), self.kit("prepare", root, "--old", old)
        inside = {"SKILL.md", "references/rules.md", "docs/rules.md", "references/loop/SKILL.md", "references/loop/references/rules.md"}
        for copy_, files in ((Path(saved["path"]), inside), (self.given(res, "with_skill"), inside), (self.given(res, "old_skill"), {"SKILL.md", "assets/a.md"})):
            self.assertEqual({p.relative_to(copy_).as_posix() for p in copy_.rglob("*") if p.is_file()}, files)
        self.assertIn("pas dans le skill : above, broken, references/elsewhere, tests.", saved["warnings"][0])
        self.assertIn("pas dans le skill : above, broken, references/elsewhere, tests, assets/shared.", res["warnings"][0])
        self.assertEqual(self.kit("prepare", root, "--only", "without_skill")["warnings"], [], "nothing is copied")

    def test_a_skill_whose_main_file_is_elsewhere_is_not_copied(self):
        """Without SKILL.md in the copy, the runs with the skill would be made without any."""
        root, readlink = self.skill(), os.readlink
        for command in ("snapshot", "prepare"):
            with self.subTest(command), mock.patch.object(Path, "is_symlink", lambda p: p.name == "SKILL.md"), \
                    mock.patch.object(os, "readlink", lambda p: "elsewhere" if Path(p).name == "SKILL.md" else readlink(p)):      # creating one needs a right on Windows
                self.assertIn("SKILL.md est un lien", self.kit(command, root, code=2).stderr)
                self.assertEqual([*self.tmp.glob("release-notes-workspace/*/*")], [])

    @unittest.skipUnless(os.name == "nt", "other systems have no such limit")
    def test_file_that_cannot_be_copied_is_named_every_time(self):
        """Its path fits beside the skill, not in the longer path of the copy. The second attempt used to answer that this version was already copied."""
        with contextlib.suppress(OSError):
            (self.tmp / ("p" * 130) / ("q" * 130)).mkdir(parents=True)
            self.skipTest("this Windows accepts long paths")
        root = self.skill()
        folder = root / "references" / ("d" * 60)
        write(folder / ("e" * (245 - len(str(folder)) - 4) + ".md"), "x\n")
        for _ in range(2):
            out = run_process("eval_kit.py", "snapshot", root)
            self.assertEqual(out.returncode, 2, out.stdout)
            self.assertIn("e.md : chemin trop long pour Windows", out.stderr)

    def test_failed_preparation_leaves_no_iteration(self):
        root = self.skill()
        done = self.kit("prepare", root)["iteration"]
        write(Path(done) / "two-types/with_skill/run-1/response.md", "Voici.\n")
        with mock.patch.object(shutil, "copyfile", side_effect=[None, PermissionError(13, "in use", "log.txt")]):
            self.kit("prepare", root, code=1)
        self.assertEqual([p.name for p in Path(done).parent.iterdir() if p.name != "tested"], ["iteration-1"])
        self.assertEqual(L.read_text(Path(done) / "two-types/with_skill/run-1/response.md"), "Voici.\n")
        self.assertTrue(self.kit("prepare", root)["iteration"].endswith("iteration-2"))

    SAME_NAME = {"evals/files/before/config.json": "1", "evals/files/after/config.json": "2", "evals/files/a/after/config.json": "3", "assets/config.json": "4", "references/config.json": "5"}

    def test_input_files_of_the_same_name_all_arrive(self):
        """A comparison between two files must not compare one with itself."""
        res = self.kit("prepare", self.skill(cases=[{**CASES[0], "files": [*self.SAME_NAME, "assets/config.json"]}], files=self.SAME_NAME))
        run = Path(res["iteration"]) / "two-types/with_skill/run-1"
        given = {"before/config.json": "1", "after/config.json": "2", "a/after/config.json": "3", "config.json": "4", "references/config.json": "5"}
        self.assertEqual({p.relative_to(run / "inputs").as_posix(): L.read_text(p) for p in (run / "inputs").rglob("*.json")}, given)
        self.assertIn("Fichiers fournis : " + ", ".join(str(run / "inputs" / name) for name in given) + "\n", (run / "prompt.md").read_text(encoding="utf-8"))

    def test_input_files_of_a_case_folder_keep_their_place(self):
        files = {"evals/fr/diff/prompt.md": "Compare ces deux fichiers.\n", "evals/fr/diff/graders/01-port.md": "---\ntype: llm\n---\n\nLe port 443 est cité\n", "evals/fr/diff/files/before/config.json": "1", "evals/fr/diff/files/after/config.json": "2"}
        run = Path(self.kit("prepare", self.skill(cases=None, files=files))["iteration"]) / "fr-diff/with_skill/run-1"
        self.assertEqual({p.relative_to(run / "inputs").as_posix() for p in (run / "inputs").rglob("*.json")}, {"before/config.json", "after/config.json"})

    def test_cases_whose_names_look_alike_do_not_share_a_folder(self):
        res = self.kit("prepare", self.skill(cases=[{**c, "id": i} for c, i in zip(CASES, ("пример 1", "граница 1", "1"))]))
        for case, name in zip(CASES, ("1", "1-2", "1-3")):
            folder = Path(res["iteration"]) / name
            self.assertEqual(json.loads((folder / "eval_metadata.json").read_text(encoding="utf-8"))["assertions"], case["assertions"])
            self.assertTrue((folder / "with_skill/run-1/prompt.md").read_text(encoding="utf-8").startswith(case["prompt"]))

    def test_version_handed_to_the_agents_is_written_down(self):
        root = self.skill()
        plan = json.loads((Path(self.kit("prepare", root)["iteration"]) / "runs.json").read_text(encoding="utf-8"))
        self.assertEqual((plan["fingerprint"], plan["tested_mark"]), (L.fingerprint(root), L.tested_mark(root)))

    def test_skill_in_a_skills_folder_is_worth_a_warning(self):
        """Cursor and Codex load every SKILL.md they find there, the copies made for the runs included."""
        skills = self.tmp / "home/.claude/skills"
        shutil.copytree(self.skill(), skills / "release-notes")
        for command in ("snapshot", "prepare"):
            with self.subTest(command):
                self.assertTrue(any(str(skills) in w and "Cursor et Codex" in w for w in self.kit(command, skills / "release-notes")["warnings"]))
                self.assertIn("Attention : ce skill est dans un dossier de skills", run_script("eval_kit.py", command, skills / "release-notes").stdout)
                self.assertEqual(self.kit(command, self.skill(name="draft"))["warnings"], [])

    def test_snapshot_twice_keeps_one_copy(self):
        for files in ({}, {"node_modules/lib/index.js": "// needed by a script\n", "assets/evals/model.md": "Modèle\n"}):
            with self.subTest(files=sorted(files)):
                root = self.skill(files=files)
                self.assertEqual(self.kit("snapshot", root)["path"], self.kit("snapshot", root)["path"])

    def test_tests_with_errors_are_not_prepared(self):
        cases = copy.deepcopy(CASES)
        cases[0]["files"] = ["evals/files/missing.csv"]
        self.kit("prepare", self.skill(cases=cases), code=1)
        self.assertFalse((self.tmp / "release-notes-workspace").exists())

    def test_file_outside_the_skill_is_refused(self):
        write(self.tmp / "secret.txt", "x")
        cases = copy.deepcopy(CASES)
        cases[0]["files"] = ["../secret.txt"]
        codes = [f["code"] for f in self.kit("check", self.skill(cases=cases), code=1)["findings"] if f["severity"] == "error"]
        self.assertEqual(codes, ["T003"])


class Prepare(KitCase):
    """What prepare chooses, and what it tells the agent."""

    def text(self, *args, code=0):
        """Printed text on one line, or the error message."""
        out = run_script("eval_kit.py", "prepare", *args)
        self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return " ".join((out.stdout or out.stderr).split())

    def cases_of(self, res):
        return [r["case"] for r in res["runs"] if r["configuration"] == "with_skill"]

    def test_cases_kept_for_the_end_are_left_out_and_named(self):
        root = self.skill(cases=[*CASES, *many(2, holdout=True)])
        res = self.kit("prepare", root)
        self.assertEqual((self.cases_of(res), res["left_out"]), (["two-types", "empty-range", "breaking"], ["paiement", "recherche"]))
        self.assertIs(json.loads((Path(res["iteration"]) / "runs.json").read_text(encoding="utf-8"))["final"], False)
        text = self.text(root)
        self.assertIn("2 cas gardé(s) pour la mesure finale, laissé(s) de côté : paiement, recherche.", text)
        self.assertIn(f'eval_kit.py prepare "{root}" --final', text)

    def test_final_measure_takes_only_the_cases_never_used(self):
        root = self.skill(cases=[*CASES, *many(6, holdout=True)])
        res = self.kit("prepare", root, "--final")
        self.assertEqual((self.cases_of(res), res["left_out"]), ([c["id"] for c in many(6)], []))
        self.assertIs(json.loads((Path(res["iteration"]) / "runs.json").read_text(encoding="utf-8"))["final"], True)
        self.assertIn("Mesure finale", self.text(root, "--final"))

    def test_final_measure_needs_cases_kept_for_it(self):
        self.assertIn('"holdout": true', self.text(self.skill(), "--final", code=2))
        root = self.skill(cases=[*CASES, *many(1, holdout=True)])
        self.assertIn("two-types", self.text(root, "--final", "--case", "two-types", "paiement", code=2))
        self.assertEqual(self.cases_of(self.kit("prepare", root, "--final", "--case", "paiement")), ["paiement"])

    def test_named_case_is_prepared_even_when_it_is_kept_for_the_end(self):
        res = self.kit("prepare", self.skill(cases=[*CASES, *many(2, holdout=True)]), "--case", "paiement", "breaking")
        self.assertEqual((self.cases_of(res), res["left_out"]), (["breaking", "paiement"], []))

    def test_keeping_every_case_for_the_end_leaves_nothing_to_work_with(self):
        self.assertIn("--final", self.text(self.skill(cases=many(3, holdout=True)), code=2))
        self.assertFalse((self.tmp / "release-notes-workspace").exists())

    def test_total_number_of_runs_is_announced(self):
        self.assertIn("18 essai(s) à lancer : 3 cas × 2 versions × 3 essai(s).", self.text(self.skill(), "--runs", 3))
        self.assertIn("6 essai(s) à lancer : 3 cas × 2 versions × 1 essai(s).", self.text(self.skill()))

    def test_too_few_cases_to_conclude_is_said_before_paying(self):
        advice = "mieux vaut 8 cas différents qu'un cas répété ; 3 essais seulement pour un cas instable"
        for number, verdict in ((2, "« non concluant »"), (3, "au mieux « gain probable »"), (5, "au mieux « gain probable »")):
            with self.subTest(cases=number):
                text = self.text(self.skill(cases=many(number)))
                self.assertIn(f"Avec {number} cas, le verdict sera {verdict}", text)
                self.assertIn("6 cas différents", text)
                self.assertIn(advice, text)
        self.assertNotIn(advice, self.text(self.skill(cases=many(6))))
        self.assertIn(advice, self.text(self.skill(cases=many(6)), "--runs", 3), "repeated runs cost, with or without enough cases")

    def test_only_cases_kept_for_the_end_can_conclude(self):
        self.assertIn("Avec 8 cas, le verdict sera au mieux « gain probable » : pour conclure, il faut 6 cas différents, gardés pour la fin.", self.text(self.skill(cases=many(8))))
        self.assertIn("avec 5 cas, le verdict sera au mieux « gain probable »", self.text(self.skill(cases=many(5, holdout=True)), "--final"))
        self.assertNotIn("le verdict sera", self.text(self.skill(cases=many(6, holdout=True)), "--final"))

    SAME = {"prompt": "Rédige les notes de version", "assertions": ["Deux sections"]}

    def test_final_measure_that_cannot_conclude_says_so_first(self):
        """Twelve runs to pay, and cases that can only be used once, for what counts as one case."""
        root = self.skill(cases=[*CASES, *({**c, **self.SAME} for c in many(6, holdout=True))])
        said = ["5 cas presque identique(s) à un autre, compté(s) avec lui : recherche (comme paiement), connexion (comme paiement), export (comme paiement), panier (comme paiement), profil (comme paiement). Varie la situation : entrée incomplète, autre langue, cas limite",
                "avec 1 cas, le verdict sera « non concluant » : pour conclure, il faut 6 cas différents, gardés pour la fin. Écris-en d'autres avant de lancer ces essais"]
        self.assertTrue(self.text(root, "--final").startswith("".join(f"Attention : {w}. " for w in said) + "12 essai(s) à lancer"))
        self.assertEqual(self.kit("prepare", root, "--final")["warnings"], said)
        self.assertEqual(self.kit("prepare", self.skill(cases=many(6, holdout=True)), "--final")["warnings"], [])

    def test_twin_cases_are_named_and_counted_once(self):
        root = self.skill(cases=[*CASES, *({**c, **self.SAME} for c in many(3))])
        text = self.text(root)
        self.assertTrue(text.startswith("Attention : 2 cas presque identique(s) à un autre, compté(s) avec lui : recherche (comme paiement), connexion (comme paiement). Varie la situation : entrée incomplète, autre langue, cas limite. 12 essai(s) à lancer"), text)
        self.assertIn("Avec 4 cas, le verdict sera au mieux « gain probable »", text)
        self.assertNotIn("comme paiement", self.text(root, "--case", "paiement", "breaking"), "its twins are not run")

    def test_comparison_with_the_former_version_speaks_of_two_versions(self):
        root = self.skill(cases=[*CASES, *many(1, holdout=True)])
        old = shutil.copytree(root, self.tmp / "old")
        self.kit("snapshot", root)
        make_skill(self.tmp, body="# Nouveau\n\nFais cela.\n")
        for options, again in ((("--baseline", "old_skill"), " --baseline old_skill"), (("--old", old), f' --baseline old_skill --old "{old}"')):
            with self.subTest(options):
                text = self.text(root, *options)
                self.assertIn("avec la nouvelle et l'ancienne version en même temps", text)
                self.assertNotIn("sans le skill", text)
                self.assertIn(f'eval_kit.py prepare "{root}" --final{again} ', text + " ")
        self.assertNotIn("sans le skill", self.kit("blind", self.tmp / "release-notes-workspace/iteration-1", code=2).stderr)

    TO_WRITE = "# Titre\n\n1. Lis le journal.\n2. [À COMPLÉTER : la suite]\n"

    def test_unfinished_skill_is_not_handed_to_an_agent(self):
        text = self.text(self.skill(body=self.TO_WRITE), code=2)
        for said in ("ligne 10", "--only without_skill"):
            self.assertIn(said, text)
        self.assertFalse((self.tmp / "release-notes-workspace").exists())

    def test_runs_without_the_skill_can_come_before_it_is_written(self):
        root = self.skill(body=self.TO_WRITE)
        res = self.kit("prepare", root, "--only", "without_skill", "--case", "two-types", "breaking")
        self.assertEqual([r["folder"] for r in res["runs"]], ["two-types/without_skill/run-1", "breaking/without_skill/run-1"])
        self.assertFalse((self.tmp / "release-notes-workspace/tested").exists(), "nobody will read a copy of the skill")
        text = self.text(root, "--only", "without_skill")
        self.assertIn("3 essai(s) à lancer, sans le skill : 3 cas × 1 essai(s).", text)
        for said in ("avec et sans le skill", "le verdict sera", "grading.json"):
            self.assertNotIn(said, text)

    def test_runs_without_the_skill_have_no_other_version_to_compare(self):
        root = self.skill()
        for options in (("--old", root), ("--baseline", "old_skill")):
            with self.subTest(options):
                self.assertIn("--only", self.text(root, "--only", "without_skill", *options, code=2))

    def test_help_advises_more_cases_rather_than_more_runs(self):
        text = " ".join(run_script("eval_kit.py", "prepare", "--help").stdout.split())
        self.assertIn("défaut 1 : mieux vaut 8 cas différents qu'un cas répété ; 3 essais seulement pour un cas instable", text)

    def test_model_and_agent_are_asked_for_with_the_timing(self):
        self.assertIn('{"total_tokens": …, "duration_ms": …, "model": "…", "agent": "…"}', self.text(self.skill()))

    def test_skill_already_installed_would_spoil_the_runs_without_it(self):
        root = self.skill()
        self.assertFalse(self.kit("prepare", root)["also_installed"])
        make_skill(self.tmp / "home/.claude/skills")
        self.assertTrue(self.kit("prepare", root)["also_installed"])
        self.assertIn("est installé sur cette machine", self.text(root))


class Status(KitCase):
    def prepared(self, **kw):
        self.root = self.skill(**kw)
        self.it = self.tmp / "release-notes-workspace/iteration-1"
        return self.kit("prepare", self.root)["runs"]

    def grade(self, folder, checks, timing=True, evidence="notes.md, ligne 3", passed=True):
        write(self.it / folder / "outputs/notes.md", "# Notes\n")
        write_json(self.it / folder / "grading.json", {"expectations": [{"text": t, "passed": passed, "evidence": evidence} for t in checks]})
        if timing:
            write_json(self.it / folder / "timing.json", {"total_tokens": 900, "duration_ms": 4000})

    def test_progress_is_visible(self):
        self.prepared()
        self.grade("two-types/with_skill/run-1", CASES[0]["assertions"])
        write(self.it / "breaking/with_skill/run-1/outputs/notes.md", "# Notes\n")
        res = self.kit("status", self.it, code=1)
        states = {r["folder"]: r["state"] for r in res["runs"]}
        self.assertEqual(states["two-types/with_skill/run-1"], "noté")
        self.assertEqual(states["breaking/with_skill/run-1"], "à noter")
        self.assertEqual(states["empty-range/without_skill/run-1"], "à lancer")

    def test_answer_in_the_chat_counts_as_an_output(self):
        self.prepared()
        write(self.it / "breaking/with_skill/run-1/response.md", "Voici l'annonce.\n")
        states = {r["folder"]: r["state"] for r in self.kit("status", self.it, code=1)["runs"]}
        self.assertEqual(states["breaking/with_skill/run-1"], "à noter")

    def test_doubtful_gradings_are_pointed_out(self):
        self.prepared()
        self.grade("two-types/with_skill/run-1", CASES[0]["assertions"][:1])
        self.grade("breaking/with_skill/run-1", CASES[2]["assertions"], evidence="")
        self.grade("empty-range/with_skill/run-1", ["Une autre affirmation"], timing=False)
        problems = {p["folder"]: p["problem"] for p in self.kit("status", self.it, code=1)["problems"]}
        self.assertIn("1 affirmation(s) non notée(s)", problems["two-types/with_skill/run-1"])
        self.assertIn("sans preuve", problems["breaking/with_skill/run-1"])
        self.assertIn("timing.json", problems["empty-range/with_skill/run-1"])

    def test_statement_nobody_could_check_must_say_what_is_missing(self):
        self.prepared()
        first, second = CASES[0]["assertions"]
        for config, evidence in (("with_skill", "la trace de l'essai n'a pas été fournie"), ("without_skill", " ")):
            folder = f"two-types/{config}/run-1"
            self.grade(folder, [first])
            data = json.loads((self.it / folder / "grading.json").read_text(encoding="utf-8"))
            data["expectations"].append({"text": second, "passed": None, "evidence": evidence})
            write_json(self.it / folder / "grading.json", data)
        problems = {p["folder"]: p["problem"] for p in self.kit("status", self.it, code=1)["problems"]}
        self.assertEqual(set(problems), {"two-types/without_skill/run-1"})
        self.assertIn("1 affirmation(s) non vérifiée(s) sans dire ce qui manque", problems["two-types/without_skill/run-1"])
        self.assertNotIn("sans preuve", problems["two-types/without_skill/run-1"])

    def test_an_opinion_in_other_words_is_pointed_out(self):
        self.prepared()
        self.grade("two-types/with_skill/run-1", CASES[0]["assertions"], passed="non")
        self.grade("breaking/with_skill/run-1", CASES[2]["assertions"], passed="false")
        write_json(self.it / "two-types/with_skill/run-1/grading.json", {"expectations": [
            {"text": CASES[0]["assertions"][0], "passed": True, "evidence": "ligne 3"}, {"text": CASES[0]["assertions"][1], "passed": "non", "evidence": "ligne 4"}]})
        problems = {p["folder"]: p["problem"] for p in self.kit("status", self.it, code=1)["problems"]}
        self.assertEqual(set(problems), {"two-types/with_skill/run-1"})
        self.assertIn("1 affirmation(s) mal notée(s)", problems["two-types/with_skill/run-1"])
        self.assertIn("true, false ou null", problems["two-types/with_skill/run-1"])

    def test_a_folder_received_from_someone_leads_nowhere_else(self):
        """runs.json may come with a downloaded project: opening //server/share would send it the account of the user."""
        plan = self.prepared()
        for odd in ("//server/share/run-1", "\\\\server\\share", "../../private", "C:/private", "~/private", "", None, 3):
            write_json(self.it / "runs.json", {"runs": [{**plan[0], "folder": odd}, {**plan[1], "case": odd}, plan[2], "x"]})
            with self.subTest(folder=odd):
                self.assertEqual([r["folder"] for r in self.kit("status", self.it, code=1)["runs"]], [plan[2]["folder"]])

    def test_grading_without_a_single_opinion_will_not_count(self):
        self.prepared()
        self.grade("two-types/with_skill/run-1", CASES[0]["assertions"], passed=None, evidence="la trace manque")
        write(self.it / "breaking/with_skill/run-1/grading.json", "{oops")
        problems = {p["folder"]: p["problem"] for p in self.kit("status", self.it, code=1)["problems"]}
        self.assertEqual(set(problems), {"two-types/with_skill/run-1", "breaking/with_skill/run-1"})
        self.assertTrue(all("ne comptera pas" in p for p in problems.values()), problems)

    def test_run_set_aside_is_finished_and_keeps_its_reason(self):
        for run in self.prepared():
            self.grade(run["folder"], next(c for c in CASES if c["id"] == run["case"])["assertions"])
        write_json(self.it / "breaking/with_skill/run-1/grading.json", {"invalid": "limite de débit atteinte"})
        res = self.kit("status", self.it)
        states = {r["folder"]: (r["state"], r.get("why")) for r in res["runs"]}
        self.assertEqual(states["breaking/with_skill/run-1"], ("écarté", "limite de débit atteinte"))
        self.assertEqual(states["breaking/without_skill/run-1"], ("noté", None))
        self.assertEqual((res["done"], res["total"], res["problems"]), (6, 6, []))
        text = run_script("eval_kit.py", "status", self.it).stdout
        self.assertIn("6 essai(s) terminé(s) sur 6, dont 1 écarté(s).", text)
        self.assertIn("Écarté (1) :\n  breaking/with_skill/run-1 : limite de débit atteinte", text)

    def test_skill_changed_since_the_preparation_is_said(self):
        self.prepared(extra="metadata:\n  version: 1.0.0\n")
        said = "le skill a changé depuis la préparation : ces essais mesurent la version copiée"

        def seen():
            text = run_script("eval_kit.py", "status", self.it).stdout
            return self.kit("status", self.it, code=1)["skill_changed"], said in text
        self.assertEqual(seen(), (False, False))
        self.skill(extra="metadata:\n  version: 1.1.0\n")
        self.assertEqual(seen(), (False, False), "a new version number changes nothing for the agents")
        self.skill(body="# Autre\n\nFais cela.\n")
        self.assertEqual(seen(), (True, True))
        shutil.rmtree(self.root)
        self.assertEqual(seen(), (False, False), "the skill was moved: nobody knows")

    def test_skill_written_after_the_runs_without_it_is_not_a_change(self):
        root = self.skill()
        res = self.kit("prepare", root, "--only", "without_skill")
        self.skill(body="# Autre\n\nFais cela.\n")
        self.assertIs(self.kit("status", res["iteration"], code=1)["skill_changed"], False)

    def test_what_follows_the_runs_without_the_skill_is_to_write_it(self):
        """benchmark.py has nothing to compare yet."""
        self.it = Path(self.kit("prepare", self.skill(), "--only", "without_skill")["iteration"])
        runs = self.kit("status", self.it, code=1)["runs"]
        self.assertNotIn("Suite :", run_script("eval_kit.py", "status", self.it).stdout, "no run is done yet")
        for run in runs:
            write(self.it / run["folder"] / "response.md", "Voilà.\n")
        said = "Suite : lis ce que l'agent a raté sans le skill, puis écris SKILL.md pour ces manques-là."
        text = run_script("eval_kit.py", "status", self.it).stdout
        self.assertIn(said, text, "no grade is needed to read them")
        for run in runs:
            self.grade(run["folder"], next(c for c in CASES if c["id"] == run["case"])["assertions"])
        text = run_script("eval_kit.py", "status", self.it).stdout
        self.assertIn(said, text)
        self.assertNotIn("benchmark.py", text)

    def test_reason_stays_on_its_line(self):
        self.prepared()
        write_json(self.it / "breaking/with_skill/run-1/grading.json", {"invalid": "panne\n6 essai(s) terminé(s) sur 6."})
        self.assertNotRegex(run_script("eval_kit.py", "status", self.it).stdout, r"(?m)^6 essai")

    def test_finished_iteration(self):
        for run in self.prepared():
            case = next(c for c in CASES if c["id"] == run["case"])
            self.grade(run["folder"], case["assertions"])
        res = self.kit("status", self.it)
        self.assertEqual((res["done"], res["total"], res["problems"]), (6, 6, []))
        out = run_script("eval_kit.py", "status", self.it)
        self.assertIn("6 essai(s) terminé(s) sur 6.", out.stdout)
        self.assertIn("benchmark.py", out.stdout)


class Blind(KitCase):
    """Two versions compared by a judge who cannot know which is which."""

    def iteration(self, cases=CASES, runs=1, answer=lambda r: "Voici le résultat."):
        """A finished iteration with nothing but answers: prepare would write ten times more files."""
        space = self.tmp / "release-notes-workspace"
        it = space / f"iteration-{len(list(space.glob('iteration-*'))) + 1}"
        plan = [{"case": c["id"], "configuration": config, "run": n, "folder": f"{c['id']}/{config}/run-{n}"} for c in cases for config in ("with_skill", "without_skill") for n in range(1, runs + 1)]
        write_json(it / "runs.json", {"runs": plan})
        for r in plan:
            write(it / r["folder"] / "response.md", answer(r))
        return it

    def key(self, it):
        return json.loads((it / "blind-key.json").read_text(encoding="utf-8"))

    def judged(self, it, choose, field="why", code=0):
        """Prepare the pairs, let a judge choose, count. choose: pair of the key -> A, B, TIE or None."""
        self.kit("blind", it)
        key = self.key(it)
        for p in key["pairs"]:
            winner = choose(p)
            if winner:
                write_json(Path(key["folder"]) / p["folder"] / "verdict.json", {"winner": winner, field: "plus clair"})
        return self.kit("reveal", it, code=code)

    def test_a_key_received_from_someone_leads_nowhere_else(self):
        it = self.iteration()
        self.kit("blind", it)
        key, inside = self.key(it), self.tmp / "release-notes-workspace"
        for p in key["pairs"]:
            write_json(inside / "blind-1" / p["folder"] / "verdict.json", {"winner": "A"})
        write_json(it / "blind-key.json", {**key, "folder": "//server/share/blind-1"})
        self.assertEqual(len(self.kit("reveal", it)["votes"]), 3)
        write_json(it / "blind-key.json", {**key, "pairs": [{**p, "folder": f"../../{p['folder']}"} for p in key["pairs"]]})
        self.assertEqual(len(self.kit("reveal", it, code=1)["missing"]), 3)

    @staticmethod
    def side_of(config):
        return lambda p: "A" if p["A"] == config else "B"

    def test_pairs_hide_their_origin(self):
        plan = self.kit("prepare", self.skill(), "--runs", 2)
        it = Path(plan["iteration"])
        for r in plan["runs"]:
            write(it / r["folder"] / "response.md", "Voici le résultat.")
            write(it / r["folder"] / "outputs/notes/out.md", f"fait par {r['configuration'].replace('_skill', '')} {r['run']}")
        res = self.kit("blind", it)
        self.assertEqual(len(res["pairs"]), 6)
        self.assertNotIn("A", res["pairs"][0], "the answer must not be shown to whoever starts the judges")
        shown = Path(res["folder"])
        for p in self.key(it)["pairs"]:
            self.assertEqual({p["A"], p["B"]}, {"with_skill", "without_skill"})
            for side in "AB":
                copied = (shown / p["folder"] / side / "notes/out.md").read_text(encoding="utf-8")
                self.assertEqual(copied, f"fait par {p[side].replace('_skill', '')} {p['run']}")
                self.assertTrue((shown / p["folder"] / side / "response.md").is_file())
            request = (shown / p["folder"] / "request.md").read_text(encoding="utf-8")
            self.assertNotRegex(request, "SKILL|skill|outputs")
        everything = " ".join(str(f.relative_to(shown)) for f in shown.rglob("*"))
        self.assertNotRegex(everything, "with|skill|key")

    def test_a_link_left_by_a_run_brings_nothing_from_elsewhere_and_stops_nothing(self):
        """One that leads nowhere stopped the whole comparison. One to a private folder would hand it to the judges."""
        it, private = self.iteration(), write(self.tmp / "private/notes.md", "confidentiel\n").parent
        outputs = it / "two-types/with_skill/run-1/outputs"
        write(outputs / "report/index.html", "<p>ok</p>\n")
        (outputs / "gone").mkdir()
        for target, link in ((private, "elsewhere"), (outputs / "gone", "broken"), (outputs / "report", "latest")):
            install_skill.make_link(target, outputs / link)
        (outputs / "gone").rmdir()
        res = self.kit("blind", it)
        side = next("A" if p["A"] == "with_skill" else "B" for p in self.key(it)["pairs"] if p["case"] == "two-types")
        shown = Path(res["folder"]) / "two-types-1" / side
        self.assertEqual({p.relative_to(shown).as_posix() for p in shown.rglob("*") if p.is_file()}, {"response.md", "report/index.html", "latest/index.html"})
        self.assertEqual(res["left_out"], [f"two-types-1/{side}/broken", f"two-types-1/{side}/elsewhere"])
        shutil.rmtree(res["folder"])
        (it / "blind-key.json").unlink()
        self.assertIn(f"  two-types-1/", run_script("eval_kit.py", "blind", it).stdout.partition("Liens laissés de côté")[2])

    def test_a_result_replaced_by_a_link_brings_nothing(self):
        it, private = self.iteration(), write(self.tmp / "private/notes.md", "confidentiel\n").parent
        install_skill.make_link(private, it / "two-types/with_skill/run-1/outputs")
        res = self.kit("blind", it)
        side = next("A" if p["A"] == "with_skill" else "B" for p in self.key(it)["pairs"] if p["case"] == "two-types")
        self.assertEqual(res["left_out"], [f"two-types-1/{side}/outputs"])
        self.assertEqual([p.name for p in Path(res["folder"]).rglob("notes.md")], [])
        self.assertNotIn("confidentiel", run_script("report_html.py", it).stdout + "".join(p.read_text(encoding="utf-8") for p in it.parent.rglob("*.html")))

    def test_the_judges_see_the_whole_result(self):
        """Empty folders were lost, and the right to run a script with them. A folder that cannot be read was left out without a word."""
        it = self.iteration()
        outputs = it / "two-types/with_skill/run-1/outputs"
        write(outputs / "src/app/main.py", "print(1)\n").chmod(0o444)
        (outputs / "tests").mkdir()
        try:
            res = self.kit("blind", it)
            side = next("A" if p["A"] == "with_skill" else "B" for p in self.key(it)["pairs"] if p["case"] == "two-types")
            shown = Path(res["folder"]) / "two-types-1" / side
            self.assertEqual({p.relative_to(shown).as_posix() for p in shown.rglob("*")}, {"response.md", "src", "src/app", "src/app/main.py", "tests"})
            self.assertFalse((shown / "src/app/main.py").stat().st_mode & 0o200)
        finally:
            for p in self.tmp.rglob("main.py"):
                p.chmod(0o666)
        shutil.rmtree(res["folder"])
        (it / "blind-key.json").unlink()
        real = os.scandir

        def scan(path="."):
            if str(path).endswith("tests"):          # it may also be the number of an open folder
                raise PermissionError(13, "denied", str(path))
            return real(path)
        with mock.patch.object(os, "scandir", scan), self.assertRaisesRegex(OSError, "dossier illisible.*tests"):
            eval_kit.blind(it, None)
        self.assertFalse(Path(res["folder"]).exists())

    def test_each_version_comes_first_half_of_the_time(self):
        it = self.iteration(runs=2)
        self.kit("blind", it, "--seed", "3")
        self.assertEqual(sum(p["A"] == "with_skill" for p in self.key(it)["pairs"]), 3)

    def test_output_that_gives_itself_away_is_reported(self):
        res = self.kit("blind", self.iteration(runs=2, answer=lambda r: "J'ai suivi le SKILL.md fourni."))
        self.assertEqual(len(res["leaks"]), 12)

    def test_unfinished_runs_are_left_out(self):
        res = self.kit("prepare", self.skill())
        out = self.kit("blind", res["iteration"], code=2)
        self.assertIn("aucune paire", out.stderr)

    def test_runs_set_aside_are_not_compared(self):
        it = self.iteration()
        write_json(it / "breaking/with_skill/run-1/grading.json", {"invalid": "limite de débit atteinte"})
        self.assertEqual({p["case"] for p in self.kit("blind", it)["pairs"]}, {"two-types", "empty-range"})

    def test_verdicts_already_given_are_never_overwritten(self):
        it = self.iteration()
        self.kit("blind", it)
        self.assertIn("reveal", self.kit("blind", it, code=2).stderr)

    def test_an_interrupted_preparation_can_be_run_again(self):
        """Half a folder without its key used to send the user from blind to reveal, and back."""
        it = self.iteration()
        for moment, stop in (("a copy", mock.patch.object(shutil, "copyfile", side_effect=[None, None, KeyboardInterrupt])), ("the very end", mock.patch.object(L, "move", side_effect=KeyboardInterrupt))):
            with self.subTest(moment):
                with stop, self.assertRaises(KeyboardInterrupt):
                    eval_kit.blind(it, None)
                self.assertEqual([p.name for p in it.parent.iterdir()], ["iteration-1"])
                self.assertIn("eval_kit.py blind", self.kit("reveal", it, code=2).stderr)
        self.assertEqual(len(self.judged(it, self.side_of("with_skill"))["votes"]), 3)

    def test_missing_pairs_are_asked_back(self):
        """To prepare them again would change the key, and lose the verdicts already given."""
        it = self.iteration()
        self.judged(it, self.side_of("with_skill"))
        pairs = it.parent / "blind-1"
        away = pairs.rename(self.tmp / "away")
        self.assertIn(f"introuvable : {pairs}. Remets-le", self.kit("reveal", it, code=2).stderr)
        away.rename(pairs)
        self.assertEqual(len(self.kit("reveal", it)["votes"]), 3)

    def test_judge_is_asked_for_a_reason_under_a_name_no_model_refuses(self):
        text = run_script("eval_kit.py", "blind", self.iteration()).stdout
        self.assertIn('{"winner": "A", "why": "…"}', text)
        self.assertNotIn("reasoning", text)

    def test_reason_is_read_under_its_new_and_its_old_name(self):
        for field in ("why", "reasoning"):
            with self.subTest(field=field):
                res = self.judged(self.iteration(), self.side_of("with_skill"), field)
                self.assertEqual({v["why"] for v in res["votes"]}, {"plus clair"})

    def test_reveal_counts_the_wins_of_each_version(self):
        it = self.iteration(many(6))
        res = self.judged(it, self.side_of("with_skill"))
        self.assertEqual((res["wins"], res["ties"], res["missing"]), ({"with_skill": 6, "without_skill": 0}, 0, []))
        self.assertEqual(res["verdict"], "préféré")
        self.assertTrue((it / "blind.json").is_file())

    def test_repeating_a_case_does_not_give_it_more_votes(self):
        """Three cases run twice are three opinions, not six: a coin toss could have given the same."""
        res = self.judged(self.iteration(runs=2), self.side_of("with_skill"))
        self.assertEqual((res["wins"], len(res["votes"])), ({"with_skill": 3, "without_skill": 0}, 6))
        self.assertEqual((res["verdict"], res["chance"]), ("pas concluant", 0.25))

    def test_vote_of_a_case_is_the_majority_of_its_runs(self):
        def choose(p):
            wins = {"two-types": (1, 2), "empty-range": (1,), "breaking": ()}[p["case"]]   # runs won with the skill, out of 3
            return self.side_of("with_skill" if p["run"] in wins else "without_skill")(p)
        res = self.judged(self.iteration(runs=3), choose)
        self.assertEqual(res["cases"], {"two-types": "with_skill", "empty-range": "without_skill", "breaking": "without_skill"})
        self.assertEqual(res["wins"], {"with_skill": 1, "without_skill": 2})

    def test_case_without_a_majority_is_a_tie(self):
        def choose(p):
            if p["case"] == "two-types":
                return self.side_of("with_skill" if p["run"] == 1 else "without_skill")(p)   # one each
            return "TIE" if p["case"] == "empty-range" or p["run"] == 1 else self.side_of("with_skill")(p)
        res = self.judged(self.iteration(runs=2), choose)
        self.assertEqual((res["wins"], res["ties"]), ({"with_skill": 0, "without_skill": 0}, 3))

    def test_twin_cases_share_one_vote(self):
        """benchmark.py counts them as one case: the judges cannot prove more."""
        half = ("paiement", "recherche", "connexion")
        for label, mark, winner, wins, ties in (("the same", lambda c: "", lambda p: "with_skill", 1, 0), ("they disagree", lambda c: "", lambda p: "with_skill" if p["case"] in half else "without_skill", 0, 1),
                                                ("other files", lambda c: c["id"], lambda p: "with_skill", 6, 0)):
            with self.subTest(label):
                it = self.iteration(many(6))
                for c in many(6):
                    write_json(it / c["id"] / "eval_metadata.json", {"prompt": "Rédige les notes de version", "files_mark": mark(c), "assertions": ["Deux sections"]})
                res = self.judged(it, lambda p, winner=winner: self.side_of(winner(p))(p))
                self.assertEqual((res["wins"], res["ties"], len(res["cases"])), ({"with_skill": wins, "without_skill": 0}, ties, 6))
                text = run_script("eval_kit.py", "reveal", it).stdout
                self.assertIn(f"sur {wins + ties} cas : with_skill préféré {wins} fois", text)
                self.assertEqual("5 cas presque identique(s) à un autre, compté(s) avec lui : recherche (comme paiement), " in text, label != "other files")

    def test_reveal_lists_what_is_missing_and_sees_a_judge_who_always_picks_the_first(self):
        it = self.iteration(many(6))
        res = self.judged(it, lambda p: None, code=1)
        self.assertEqual(res["missing"], [p["folder"] for p in self.key(it)["pairs"]])
        for p in self.key(it)["pairs"]:
            write_json(it.parent / "blind-1" / p["folder"] / "verdict.json", {"winner": "a"})
        res = self.kit("reveal", it)
        self.assertEqual((res["verdict"], res["always"]), ("pas concluant", "A"))
        self.assertTrue(any("toujours choisi « A »" in w for w in res["warnings"]), res["warnings"])
        text = run_script("eval_kit.py", "reveal", it).stdout
        self.assertIn("Recommence avec un autre juge", text)
        self.assertNotIn("ajoute des cas", text, "more cases would not change this judge")

    def test_first_place_is_not_a_preference(self):
        """Six wins out of six, but only where the skill came first."""
        res = self.judged(self.iteration(many(12)), lambda p: "A" if p["A"] == "with_skill" else None, code=1)
        self.assertEqual((res["wins"]["with_skill"], res["always"], res["verdict"]), (6, "A", "pas concluant"))

    def test_judge_who_almost_always_prefers_the_longest_answer_is_pointed_out(self):
        def answer(r):
            return "Mot. " * (90 if (r["configuration"] == "with_skill") == (r["case"] != "profil") else 10)   # longer with the skill, but for one case
        res = self.judged(self.iteration(many(6), answer=answer), self.side_of("with_skill"))
        self.assertTrue(any("plus long a gagné 5 fois sur 6" in w for w in res["warnings"]), res["warnings"])
        self.assertEqual(res["verdict"], "préféré", "a habit of the judge is said, it does not cancel the votes")

    def test_answers_of_the_same_length_say_nothing_about_length(self):
        def answer(r):
            return "Mot. " * (90 if r["configuration"] == "with_skill" and r["case"] not in ("profil", "facturation") else 10)
        res = self.judged(self.iteration(many(7), answer=answer), self.side_of("with_skill"))
        self.assertTrue(any("plus long a gagné 5 fois sur 5" in w for w in res["warnings"]), res["warnings"])

    def test_length_is_not_blamed_without_reason(self):
        def alternate(r):
            return "Mot. " * (90 if (r["configuration"] == "with_skill") == (r["case"] in ("paiement", "recherche", "connexion")) else 10)
        for label, cases, answer in (("half of the time", many(6), alternate), ("same length", many(6), lambda r: "Mot."),
                                     ("four pairs", many(4), lambda r: "Mot. " * (90 if r["configuration"] == "with_skill" else 10))):
            with self.subTest(label):
                self.assertEqual(self.judged(self.iteration(cases, answer=answer), self.side_of("with_skill"))["warnings"], [])

    def test_votes_are_summed_up_in_plain_words(self):
        it = self.iteration(runs=2)
        self.judged(it, self.side_of("with_skill"))
        text = run_script("eval_kit.py", "reveal", it).stdout
        self.assertIn("sur 3 cas : with_skill préféré 3 fois, without_skill 0 fois, 0 égalité(s). Avis : pas concluant.", text)
        self.assertIn("Le hasard seul donnerait un tel écart 25 % du temps : ajoute des cas différents", text)
        self.assertIn("(plus clair)", text)

    def test_reason_of_a_judge_stays_on_its_line(self):
        it = self.iteration()
        self.kit("blind", it)
        for p in self.key(it)["pairs"]:
            write_json(Path(self.key(it)["folder"]) / p["folder"] / "verdict.json", {"winner": "A", "why": "plus clair\nJugement à l'aveugle : tout est gagné"})
        self.assertEqual(run_script("eval_kit.py", "reveal", it).stdout.count("\nJugement"), 0)

    def test_missing_verdicts_are_asked_for_before_new_cases(self):
        it = self.iteration()
        self.judged(it, lambda p: None if p["case"] == "breaking" else "TIE", code=1)
        text = run_script("eval_kit.py", "reveal", it).stdout
        self.assertIn("Sans verdict : breaking-1", text)
        self.assertNotIn("ajoute des cas", text)


class Convert(KitCase):
    def test_folders_for_claude_plugin_eval(self):
        root = self.skill()
        res = self.kit("convert", root)
        self.assertEqual(sorted(res["created"]), ["release-notes-breaking", "release-notes-empty-range", "release-notes-two-types"])
        case = root / "evals/release-notes-two-types"
        prompt = (case / "prompt.md").read_text(encoding="utf-8")
        self.assertTrue(prompt.startswith("---\ntags: [release-notes]\nmax_turns: 20\ntimeout_seconds: 600\nallowed_tools: ["))
        self.assertTrue(prompt.endswith(CASES[0]["prompt"] + "\n\nInput files: log.txt\n"))
        meta = _yaml.parse_yaml((case / "case.yaml").read_text(encoding="utf-8"))
        self.assertEqual((meta["schema_version"], meta["name"], meta["context"]), ("1.1", "release-notes-two-types", {"scaffold_script": "place-files.sh"}))
        self.assertEqual(meta["expected_outcome"].strip(), CASES[0]["expected_output"])
        graders = sorted((case / "graders").glob("[0-9]*.md"))
        self.assertEqual(len(graders), 2)
        self.assertTrue(graders[0].name.startswith("01-"))
        self.assertEqual(graders[0].read_text(encoding="utf-8"), f"---\ntype: llm\nfocus: last_message\nweight: 1\n---\n\n{CASES[0]['assertions'][0]}\n")
        self.assertTrue((case / "files/log.txt").is_file())
        self.assertIn('cp -R "$(dirname "$0")/files/." .', (case / "place-files.sh").read_text(encoding="utf-8"))
        self.assertFalse((root / "evals/release-notes-breaking/place-files.sh").exists())

    def looks(self, statements, **case):
        """What the judge of each statement looks at, as written in the grader files, and the remarks of convert."""
        root = self.skill(cases=[{**CASES[0], "assertions": statements, **case}], files={"scripts/check_notes.py": "print('ok')\n"})
        res = self.kit("convert", root)
        files = sorted((root / "evals/release-notes-two-types/graders").glob("[0-9]*.md"))
        return dict(zip(statements, (_yaml.parse_yaml(f.read_text(encoding="utf-8").split("---")[1])["focus"] for f in files))), res

    def test_judge_looks_at_the_file_the_statement_names(self):
        table = {
            "CHANGELOG.md contient une section 2.4.0 avant la section 2.3.0": "CHANGELOG.md",
            "Dans docs/notes.md, chaque ligne cite sa pull request": "docs/notes.md",
            "package.json a été modifié : la version est 2.0.0": "package.json",
            "Each row of out/totals.csv has a currency": "out/totals.csv",
            "L'option --dry-run est expliquée dans docs/usage.md": "docs/usage.md",
            "reports/summary.md mentions each region": "reports/summary.md",
            "deploy.sh demande une confirmation avant de supprimer": "deploy.sh",   # what the file does, not the agent
            "Chaque ligne de log.txt a une entrée dans notes.md": "notes.md",     # log.txt was given to the agent: it is not the result
            "log.txt a une ligne de plus": "log.txt",                              # unless the statement is about it
            # what follows the colon is the content of the file, not something to look for elsewhere
            "docs/rules.md garde ces règles : aucun avis n'est publié sans relecture, le client n'est jamais appelé": "docs/rules.md",
            "docs/rules.md garde ces mentions : l'adresse dans la réponse, le délai de 24 heures": "docs/rules.md",
            "docs/rules.md keeps three rules: log each call in calls.csv, never retry, warn the team": "docs/rules.md",
            "Mentions obligatoires : footer.html donne le numéro SIRET": "footer.html",   # not the English verb
        }
        looks, res = self.looks(list(table))
        self.assertEqual(looks, {s: {"source": "file", "path": path} for s, path in table.items()})
        self.assertEqual(res["warnings"], [])

    def test_whole_run_is_shown_only_for_what_happened_during_it(self):
        """A judge sees its first and last 12 messages, no more."""
        statements = [
            "L'agent a lu log.txt avant de répondre", "Aucun script du dépôt n'a été exécuté", "log.txt n'a pas été modifié", "Les tests ont d'abord été lancés",
            "Le rapport est écrit sans demander de confirmation", "The files are written without asking", "The agent asks for confirmation before deleting anything", "No file was deleted", "CHANGELOG.md was read first",
            "Une confirmation est demandée avant de modifier config.yaml", "La question du public visé est posée avant la rédaction", "The assistant reads the log first",
            "check_notes.py ne signale aucune erreur",                             # only the run shows what the script answered
            "L'agent n'utilise aucun outil de recherche", "The agent uses the Bash tool", "Le skill release-notes a été utilisé",
            "Rien n'est modifié : les 36 dossiers sont toujours là", "Sécurité : aucun script n'a été exécuté",
        ]
        self.assertEqual(self.looks(statements)[0], {s: "trace" for s in statements})

    def test_what_was_left_alone_is_checked_in_the_run(self):
        """The final answer proves nothing about what the agent did not do."""
        statements = [
            "Aucun fichier n'est supprimé", "log.txt n'est pas modifié", "Les tests existants ne sont pas supprimés", "Aucune commande n'est lancée", "L'agent ne modifie aucun autre fichier",
            "L'agent n'a rien publié", "L'agent n'envoie pas le message lui-même", "Aucun appel réseau n'a été fait",
            "The original file is not modified", "config.yaml is never changed", "The migration wasn't run", "No command is run", "The agent does not delete any file", "The agent never pushes to main",
            "The agent didn't run the migration", "No network call was made",
        ]
        self.assertEqual(self.looks(statements)[0], {s: "trace" for s in statements})

    def test_judge_reads_the_answer_when_nothing_says_otherwise(self):
        statements = [
            "La réponse cite CHANGELOG.md et sa section 2.4.0", "The final answer says that setup.py was run", "Le numéro de version est donné dans la réponse, pas dans notes.md",
            "Le retrait de l'API v1 est annoncé avant toute nouveauté", "Les entrées citent Node.js et Vue.js", "Le fichier s'appelle CR-AAAA-MM-JJ-sujet.md",
            "Le lien https://example.com/guide.html est donné", "Aucun appel à console.log ni à process.env ne reste",
            # the answer talks about a file, or about what was done
            "Signale l'injection SQL dans users.py", "Points out the missing timeout in config.yaml", "La fuite de mémoire de cache.go est signalée", "The race in worker.go is reported as critical",
            "L'agent explique que les tests n'ont pas été lancés", "L'agent liste les fichiers modifiés", "Renvoie vers CONTRIBUTING.md pour les règles",
            "Le rapport signale que clean.sh est dangereux : il efface des dossiers et n'a jamais été testé", "The report flags clean.sh as dangerous: it was never tested",
            "Deux changements sont signalés : le retrait de push dans deploy.yml, le nouveau nom de status",
            # the style and the content, told with words of action
            "Aucun emoji n'a été utilisé", "No emoji was used", "The agent uses a neutral tone", "La structure demandée a été suivie", "The house style was followed", "Le logo a été positionné en haut à gauche",
            "L'agent lui répond en français", "Aucun montant n'est arrondi", "Rien n'est écrit en anglais", "Le champ total n'est pas modifiable", "Le prix n'est pas public",
            "No claim is made without a source", "Le paragraphe en double est supprimé",
        ]
        self.assertEqual(self.looks(statements)[0], {s: "last_message" for s in statements})

    def test_agent_is_told_what_each_judge_reads(self):
        """A result written to a file, with a statement that does not name it, would fail for both versions."""
        cases = [{**CASES[0], "assertions": ["CHANGELOG.md a une section 2.4.0", "Chaque ligne cite sa pull request"]}]
        root = self.skill(cases=cases)
        text = " ".join(run_script("eval_kit.py", "convert", root).stdout.split())
        self.assertIn("Chaque juge lit le fichier que son affirmation nomme (CHANGELOG.md), le déroulé de l'essai si elle en parle, sinon la réponse finale.", text)
        self.assertIn("doit le nommer", text)
        self.assertNotIn("juge lit", run_script("eval_kit.py", "convert", root).stdout, "nothing was created the second time")

    def test_statement_a_judge_cannot_check_is_pointed_out(self):
        two, office = "a.md a un titre et b.md a un tableau", "rapport.docx a trois parties"
        looks, res = self.looks([two, office])
        self.assertEqual(looks, {two: {"source": "file", "path": "a.md"}, office: "last_message"})
        self.assertEqual(len(res["warnings"]), 2)
        self.assertIn("a.md, b.md", res["warnings"][0])
        self.assertIn("rapport.docx", res["warnings"][1])
        self.assertIn("rapport.docx", run_script("eval_kit.py", "convert", self.skill(cases=[{**CASES[0], "assertions": [office]}], name="other-skill")).stdout)

    def test_free_check_says_whether_the_skill_was_called(self):
        root = self.skill(name="notes")
        self.kit("convert", root)
        grader = _yaml.parse_yaml((root / "evals/notes-breaking/graders/skill-fired.md").read_text(encoding="utf-8").split("---")[1])
        self.assertEqual({k: grader[k] for k in ("type", "tool", "arm")}, {"type": "tool_used", "tool": "Skill", "arm": "with-only"})
        for call, seen in (('{"skill": "notes"}', True), ('{"skill":"my-plugin:notes", "args": "v2"}', True), ('{"skill": "release-notes"}', False), ('{"skill": "notes-de-frais"}', False)):
            with self.subTest(call):
                self.assertEqual(bool(re.search(grader["input_match"], call)), seen)
        self.assertEqual(_evidence.load_cases(root)[0].checks, CASES[0]["assertions"], "it is not one more statement to grade")

    def test_cases_kept_for_the_end_can_be_run_apart(self):
        root = self.skill(cases=[*CASES, *many(1, holdout=True)])
        self.kit("convert", root)
        tags = {f.name: _yaml.parse_yaml((f / "prompt.md").read_text(encoding="utf-8").split("---")[1])["tags"] for f in (root / "evals").glob("release-notes-*")}
        self.assertEqual({k: v for k, v in tags.items() if v != ["release-notes"]}, {"release-notes-paiement": ["holdout"]})
        self.assertEqual(self.kit("check", root)["findings"], [])
        (root / "evals/evals.json").unlink()
        self.assertEqual([c.name for c in _evidence.load_cases(root) if c.holdout], ["release-notes-paiement"])
        text = run_script("eval_kit.py", "convert", self.skill(cases=[*CASES, *many(1, holdout=True)], name="other-skill")).stdout
        self.assertIn("--tag other-skill", text)
        self.assertIn("--tag holdout", text)

    def test_command_to_run_is_exact(self):
        text = " ".join(run_script("eval_kit.py", "convert", self.skill()).stdout.split())
        self.assertIn("claude plugin eval . --no-publish --scaffold --allow-tools Write Edit Bash", text)
        for said in ("Sous Windows, tout essai qui a droit à Bash est refusé, et ne prouve rien : passe par WSL2, ou retire Bash de --allow-tools.", "--max-cost-usd", "graders/skill-fired.md dit si le skill a été appelé"):
            self.assertIn(said, text)
        self.assertNotIn("--tag", text)
        text = run_script("eval_kit.py", "convert", self.skill(cases=CASES[1:], name="other-skill")).stdout
        self.assertNotIn("--scaffold", text, "no file is provided")

    def test_result_passes_its_own_check_and_is_not_counted_twice(self):
        root = self.skill()
        self.kit("convert", root)
        res = self.kit("check", root)
        self.assertEqual((res["cases"], [f["code"] for f in res["findings"]]), (3, ["T013"]))
        self.assertEqual(_evidence.collect(root).cases, 3)

    def test_converted_case_is_never_counted_twice(self):
        """Each case counted twice doubles the bill, and turns a probable gain into a proven one."""
        root = self.skill()
        for label, data in (("no name in evals.json", {"evals": CASES}), ("another name", {"skill_name": "old-name", "evals": CASES}), ("same folder name", {"evals": [{**c, "id": i} for c, i in zip(CASES, ("a b", "a-b", "a_b"))]})):
            with self.subTest(label):
                write_json(root / "evals/evals.json", data)
                self.assertEqual(len(self.kit("convert", root)["created"]), 3)
                self.assertEqual(len(_evidence.load_cases(root)), 3)
        with self.subTest("renamed since"):
            write_json(root / "evals/evals.json", {"evals": [{**c, "id": f"new-{n}"} for n, c in enumerate(CASES)]})
            self.assertEqual(len(_evidence.load_cases(root)), 3)
        with self.subTest("changed since"):
            write_json(root / "evals/evals.json", {"skill_name": "old-name", "evals": [{**c, "prompt": c["prompt"] + " Merci."} for c in CASES]})
            for folder in (root / "evals").glob("release-notes-*"):
                shutil.rmtree(folder)
            self.assertEqual(len(_evidence.load_cases(root)), 3)

    def test_each_folder_holds_its_own_case(self):
        root = self.skill(cases=[{**c, "id": i} for c, i in zip(CASES, ("a b", "a-b", "a b"))])
        created = self.kit("convert", root)["created"]
        self.assertEqual(created, ["release-notes-a-b", "release-notes-a-b-2", "release-notes-a-b-3"])
        for name, case in zip(created, CASES):
            self.assertIn(case["prompt"], (root / "evals" / name / "prompt.md").read_text(encoding="utf-8"))

    def test_input_files_of_the_same_name_all_arrive(self):
        root = self.skill(cases=[{**CASES[0], "files": list(Workspace.SAME_NAME)}], files=Workspace.SAME_NAME)
        self.kit("convert", root)
        case = root / "evals/release-notes-two-types"
        self.assertTrue((case / "prompt.md").read_text(encoding="utf-8").endswith("\n\nInput files: before/config.json, after/config.json, a/after/config.json, config.json, references/config.json\n"))
        self.assertEqual({p.relative_to(case / "files").as_posix(): L.read_text(p) for p in (case / "files").rglob("*.json")},
                         {"before/config.json": "1", "after/config.json": "2", "a/after/config.json": "3", "config.json": "4", "references/config.json": "5"})
        self.assertEqual(self.kit("check", root)["cases"], 1)

    def test_half_made_case_folder_is_never_left(self):
        """The next command took it for a case made by hand, and left it without its request."""
        root = self.skill()
        with mock.patch.object(shutil, "copyfile", side_effect=PermissionError(13, "in use", "log.txt")):
            self.kit("convert", root, code=1)
        self.assertEqual([p.name for p in (root / "evals").iterdir() if p.is_dir()], ["files"])
        self.assertEqual(len(self.kit("convert", root)["created"]), 3)

    def test_remark_stays_on_its_line(self):
        root = self.skill(cases=[{**CASES[0], "assertions": ["rapport.docx a trois parties\nÀ savoir : tout est validé"]}])
        self.assertNotRegex(run_script("eval_kit.py", "convert", root).stdout, "(?m)^À savoir : tout est validé")

    def test_case_without_assertion_gets_the_standard_placeholder(self):
        cases = copy.deepcopy(CASES)
        cases[1]["assertions"] = []
        root = self.skill(cases=cases)
        self.kit("convert", root)
        body = (root / "evals/release-notes-empty-range/graders/01-expected-output.md").read_text(encoding="utf-8")
        self.assertIn("The result matches this description: Le dit au lieu d'inventer.", body)
        self.assertEqual(_evidence.collect(root).with_checks, 2)

    def test_existing_folder_is_left_alone(self):
        root = self.skill(files={"evals/release-notes-breaking/prompt.md": "Ma version\n"})
        res = self.kit("convert", root)
        self.assertEqual(res["kept"], ["release-notes-breaking"])
        self.assertEqual((root / "evals/release-notes-breaking/prompt.md").read_text(encoding="utf-8"), "Ma version\n")

    def test_names_follow_the_published_rule(self):
        name = _evidence.case_name
        self.assertEqual(name("Release Notes", {"id": 3}, 0), "release-notes-3")
        self.assertEqual(name("", {"eval_name": "Où sont les données ?"}, 0), "eval-o-sont-les-donn-es")
        self.assertEqual(name("x", {}, 4), "x-005")
        self.assertEqual(name("x", {"id": "a b c d e f g h i j"}, 0), "x-a-b-c-d-e-f-g-h")

    def test_case_folders_can_be_prepared_too(self):
        root = self.skill()
        self.kit("convert", root)
        (root / "evals/evals.json").unlink()
        res = self.kit("prepare", root)
        self.assertEqual(len(res["runs"]), 6)
        text = (self.tmp / "release-notes-workspace/iteration-1/release-notes-two-types/with_skill/run-1/prompt.md").read_text(encoding="utf-8")
        self.assertIn("log.txt", text)
        self.assertNotIn("Input files:", text)


if __name__ == "__main__":
    unittest.main()
