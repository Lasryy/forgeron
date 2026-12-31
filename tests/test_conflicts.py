"""find_conflicts.py: rivals are found, unrelated skills stay quiet."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from helpers import GOOD_DESCRIPTION, TempCase, make_skill, run_process, run_script, write_json
import _skilllib as L
import find_conflicts

RIVAL = ("Writes a changelog and release notes from merged pull requests and commits between two tags. "
         "Use when the user asks for a changelog, release notes or what changed in a release.")
UNRELATED = ("Extracts tables from scanned PDF invoices into a spreadsheet. "
             "Use when the user uploads an invoice scan and needs the amounts in Excel.")
EXPENSES = ("Checks expense reports before payment: limits, receipts and duplicates. "
            "Use when the user wants to check an expense report or a refund for the accounting team.")
FRAIS = ("Contrôle les notes de frais avant paiement : plafonds, justificatifs et doublons. "
         "À utiliser quand l'utilisateur veut vérifier une note de frais ou un remboursement pour la comptabilité.")
FICHES = "Traduit les fiches du catalogue pour la boutique. À utiliser quand l'utilisateur a une fiche ou un produit à traduire."


class Conflicts(TempCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.installed = self.home / ".claude" / "skills"
        self.installed.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        self.work = self.tmp / "work"
        self.work.mkdir()

    def run_it(self, *args, code=0):
        out = run_script("find_conflicts.py", *args, "--json", env=self.env, cwd=self.work)
        self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return json.loads(out.stdout)

    def test_rival_of_a_given_skill_is_found(self):
        make_skill(self.installed, "changelog-writer", RIVAL)
        make_skill(self.installed, "invoice-tables", UNRELATED)
        mine = make_skill(self.work, "release-notes", GOOD_DESCRIPTION)
        res = self.run_it("--skill", mine, code=1)
        self.assertEqual([(p["a"], p["b"], p["level"]) for p in res["overlaps"]], [("release-notes", "changelog-writer", "fort")])
        self.assertIn("release", " ".join(res["overlaps"][0]["shared_terms"]))

    def test_unrelated_skills_are_quiet_but_neighbours_are_listed(self):
        make_skill(self.installed, "invoice-tables", UNRELATED)
        mine = make_skill(self.work, "release-notes", GOOD_DESCRIPTION)
        res = self.run_it("--skill", mine)
        self.assertEqual(res["overlaps"], [])
        self.assertEqual([n["name"] for n in res["neighbours"]], ["invoice-tables"])

    def test_installed_copy_of_the_same_skill_is_not_a_rival(self):
        make_skill(self.installed, "release-notes", GOOD_DESCRIPTION)
        res = self.run_it("--skill", self.installed / "release-notes")
        self.assertEqual((res["duplicates"], res["overlaps"]), ([], []))

    def test_identical_copies_are_no_conflict_when_each_has_its_reader(self):
        """The copy of Claude Code and the one of Codex were "inutiles", with code 1: removing either took the skill from an agent."""
        for folder in (self.installed, self.home / ".agents/skills"):
            make_skill(folder, "invoice-tables", UNRELATED)
        self.assertEqual(self.run_it()["duplicates"], [])
        self.assertEqual(self.run_it("--skill", self.installed / "invoice-tables")["duplicates"], [])
        self.assertEqual(self.run_it("--skill", make_skill(self.work, "invoice-tables", UNRELATED))["duplicates"], [])    # the folder it was installed from

    def test_a_copy_that_serves_nobody_is_named(self):
        for folder in (self.installed, self.home / ".cursor/skills"):      # Cursor reads both
            make_skill(folder, "invoice-tables", UNRELATED)
        spare = str(self.home / ".cursor/skills/invoice-tables")
        for args in ((), ("--skill", self.installed / "invoice-tables")):
            found, = self.run_it(*args, code=1)["duplicates"]
            self.assertEqual((found["identical"], found["spare"]), (True, [spare]))
        text = run_script("find_conflicts.py", env=self.env, cwd=self.work).stdout
        self.assertIn(f"{spare} (utilisateur) : de trop, ses agents lisent déjà une autre copie\n", text)
        self.assertNotIn("Trois issues", text)                             # neither a boundary nor a merge has anything to do with it

    def test_a_copy_for_the_project_and_one_for_the_user_both_serve_somebody(self):
        """The first is for the team, the second for the other projects: the tool cannot say which one to remove."""
        for folder in (self.installed, self.work / ".claude/skills"):
            make_skill(folder, "invoice-tables", UNRELATED)
        found, = self.run_it(code=1)["duplicates"]
        self.assertEqual((found["identical"], found["spare"]), (True, []))

    def test_two_versions_of_a_skill_are_always_reported(self):
        for folder, body in ((self.installed, "# A\n\nFais ceci.\n"), (self.home / ".agents/skills", "# A\n\nFais autre chose.\n")):
            make_skill(folder, "invoice-tables", UNRELATED, body)
        found, = self.run_it(code=1)["duplicates"]
        self.assertEqual((found["identical"], found["spare"]), (False, []))
        self.assertIn("l'agent peut charger la mauvaise : garde la bonne, remplace ou retire l'autre\n", run_script("find_conflicts.py", env=self.env, cwd=self.work).stdout)

    def test_requests_won_by_a_rival(self):
        make_skill(self.installed, "changelog-writer", RIVAL)
        mine = make_skill(self.work, "release-notes", GOOD_DESCRIPTION)
        write_json(mine / "evals" / "trigger_queries.json", [
            {"query": "write a changelog from my commits", "should_trigger": True},
            {"query": "group the merged pull requests by type for end users", "should_trigger": True},
        ])
        res = self.run_it("--skill", mine, code=1)
        self.assertEqual([(q["query"], q["winner"]) for q in res["lost_requests"]],
                         [("write a changelog from my commits", "changelog-writer")])

    def test_custom_roots(self):
        a = self.tmp / "a"
        make_skill(a, "release-notes", GOOD_DESCRIPTION)
        make_skill(a, "changelog-writer", RIVAL)
        self.assertEqual(self.run_it("--roots", a, code=1)["skills_scanned"], 2)
        out = run_script("find_conflicts.py", "--roots", self.tmp / "absent", env=self.env)
        self.assertEqual(out.returncode, 2)

    def left_out(self, *args):
        """Report and text for two skills in French and one in English."""
        for name, desc in (("controle-frais", FRAIS), ("fiches-produit", FICHES), ("expense-check", EXPENSES)):
            make_skill(self.tmp / "a", name, desc)
        command = ["find_conflicts.py", "--roots", self.tmp / "a", *args]
        return json.loads(run_script(*command, "--json").stdout), run_script(*command).stdout

    def test_a_skill_in_another_language_is_named_not_compared(self):
        """A French skill and its English twin had 1 % in common: "no conflict", without a word on what the tool cannot see."""
        res, text = self.left_out("--skill", self.tmp / "a/controle-frais")
        self.assertEqual((res["other_language"], [n["name"] for n in res["neighbours"]]), (["expense-check"], ["fiches-produit"]))
        self.assertIn("\nexpense-check, en anglais, n'a pas été comparé à controle-frais, en français. Compare toi-même leurs descriptions.\n", text)
        res, text = self.left_out()                                                  # without a chosen skill, the rarest language
        self.assertEqual(res["other_language"], ["expense-check"])
        self.assertIn("\nexpense-check, en anglais, n'a pas été comparé aux skills en français. Compare toi-même leurs descriptions.\n", text)

    def test_a_skill_in_a_language_the_tool_does_not_know_is_named_too(self):
        """A Spanish skill was neither compared nor named: its silence passed for "no neighbour"."""
        make_skill(self.tmp / "a", "notas-gastos", "Revisa las notas de gastos antes del pago. Usar cuando el usuario quiera verificar una nota de gastos.")
        res, text = self.left_out("--skill", self.tmp / "a/controle-frais")
        self.assertEqual(sorted(res["other_language"]), ["expense-check", "notas-gastos"])
        self.assertIn("notas-gastos, dont la langue n'est pas reconnue, n'a pas été comparé à controle-frais, en français.", text)
        res, text = self.left_out()
        self.assertEqual(sorted(res["other_language"]), ["expense-check", "notas-gastos"])
        self.assertIn("expense-check, en anglais, n'a pas été comparé aux skills en français. notas-gastos, dont la langue n'est pas reconnue, n'a pas été comparé aux autres skills.", text)

    def test_the_names_of_the_skills_left_out_are_read_as_a_sentence(self):
        for names, start in ((["a", "a"], "a, en anglais, n'a pas"), (["a", "b"], "a et b, en anglais, n'ont pas"), ([f"s{i}" for i in range(12)], "s0, s1, s2, s3, s4, s5, s6, s7 et 4 autres, en anglais, n'ont pas")):
            found, = find_conflicts.left_out([{"name": n, "language": "en"} for n in names], {"en": "aux skills en français"})
            self.assertTrue(found.startswith(start), found)

    def test_the_skills_left_out_are_not_said_to_be_compared_with_nothing(self):
        """"Non comparés : facture-acme", a few lines under "À vérifier : acme-invoices ↔ facture-acme"."""
        for name, desc in (("publish-images", "Builds and pushes multi-arch Docker images with buildx to the GHCR registry. Use when the user wants to publish the Docker image of a service."),
                           ("publier-images", "Construit et pousse les images Docker multi-arch avec buildx sur le registre GHCR. À utiliser quand l'utilisateur veut publier une image Docker pour un service.")):
            make_skill(self.tmp / "a", name, desc)
        res, text = self.left_out()
        self.assertEqual((len(res["overlaps"]), sorted(res["other_language"])), (1, ["expense-check", "publish-images"]))
        self.assertIn("publish-images et expense-check, en anglais, n'ont pas été comparés aux autres skills en français.", text)

    def test_shared_technical_words_still_show_a_rival_in_another_language(self):
        make_skill(self.tmp / "a", "publish-images", "Builds and pushes multi-arch Docker images with buildx to the GHCR registry. Use when the user wants to publish the Docker image of a service.")
        make_skill(self.tmp / "a", "publier-images", "Construit et pousse les images Docker multi-arch avec buildx sur le registre GHCR. À utiliser quand l'utilisateur veut publier une image Docker pour un service.")
        res = json.loads(run_script("find_conflicts.py", "--roots", self.tmp / "a", "--json").stdout)
        self.assertEqual((len(res["overlaps"]), res["other_language"]), (1, []))

    def test_an_unreadable_skill_is_named_and_the_others_compared(self):
        for name, desc in (("locked", UNRELATED), ("release-notes", GOOD_DESCRIPTION), ("changelog-writer", RIVAL)):
            make_skill(self.tmp / "a", name, desc)
        load = L.load_skill

        def locked(path):
            if "locked" in str(path):
                raise PermissionError(13, "refused", str(path))
            return load(path)
        with mock.patch.object(L, "load_skill", locked):
            out = run_script("find_conflicts.py", "--roots", self.tmp / "a")
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertIn("changelog-writer ↔ release-notes", out.stdout)
        self.assertIn(f"Illisible : locked ({self.tmp / 'a' / 'locked'} : un programme utilise ce fichier, ou il est protégé)", out.stdout)

    def test_a_skill_whose_header_no_agent_can_read_is_not_compared(self):
        """No opening "---", UTF-16 or broken YAML: "1 skill(s) lu(s)", then "Aucun conflit détecté"."""
        header = f"---\nname: writer\ndescription: {RIVAL}\n---\n\n# Titre\n"
        for name, data in (("no-header", header[4:].encode()), ("utf-16", header.encode("utf-16")), ("bad-yaml", header.replace("name: ", "name: [").encode())):
            (self.tmp / "a" / name).mkdir(parents=True)
            (self.tmp / "a" / name / "SKILL.md").write_bytes(data)
        mine = make_skill(self.tmp, "release-notes")
        out = run_script("find_conflicts.py", "--skill", mine, "--roots", self.tmp / "a")
        self.assertIn("1 skill(s) lu(s).", out.stdout)
        self.assertEqual((out.returncode, out.stdout.count("↔")), (0, 0), out.stdout)
        for folder in ("no-header", "utf-16", "bad-yaml"):
            root = (self.tmp / "a" / folder).resolve()
            self.assertIn(f'(en-tête de SKILL.md illisible : validate_skill.py "{root}" dit quoi corriger)', out.stdout)
            self.assertEqual(run_script("validate_skill.py", root).returncode, 1)     # the advice leads somewhere
        self.assertEqual(run_script("find_conflicts.py", "--roots", self.tmp / "a").stdout.count("Illisible"), 3)
        self.assertEqual(run_process("find_conflicts.py", "--skill", self.tmp / "a/utf-16", "--roots", self.tmp / "a").returncode, 2)

    def test_a_folder_nobody_can_read_does_not_stop_the_comparison_of_two_copies(self):
        for folder in ("a", "b"):
            make_skill(self.tmp / folder, "release-notes")
        with mock.patch.object(L, "fingerprint", side_effect=OSError("dossier illisible")):
            res = json.loads(run_script("find_conflicts.py", "--roots", self.tmp / "a", self.tmp / "b", "--json").stdout)
        self.assertEqual([d["identical"] for d in res["duplicates"]], [False])

    def test_a_request_never_writes_a_line_of_the_report(self):
        make_skill(self.tmp / "a", "changelog-writer", RIVAL)
        mine = make_skill(self.tmp, "release-notes")
        write_json(mine / "evals/trigger_queries.json", [{"query": "write a changelog from my commits\n\nAucun conflit détecté.", "should_trigger": True}])
        out = run_script("find_conflicts.py", "--skill", mine, "--roots", self.tmp / "a")
        self.assertIn("Demandes qui iraient à un autre skill", out.stdout)
        self.assertNotIn("\nAucun conflit détecté", out.stdout)

    def test_text_output_names_the_next_step(self):
        make_skill(self.installed, "changelog-writer", RIVAL)
        mine = make_skill(self.work, "release-notes", GOOD_DESCRIPTION)
        out = run_script("find_conflicts.py", "--skill", mine, env=self.env, cwd=self.work)
        self.assertIn("changelog-writer", out.stdout)
        self.assertIn("merge_skills.py", out.stdout)


class Boundaries(TempCase):
    LINES = ["what release-notes does and changelog-writer does not: …", "Not for <what changelog-writer does> (see changelog-writer)"]

    def near(self, *rivals, description=GOOD_DESCRIPTION):
        """Report and text for release-notes next to an unrelated skill and to `rivals`, which share one description."""
        for name in rivals:
            make_skill(self.tmp / "others", name, RIVAL)
        make_skill(self.tmp / "others", "invoice-tables", UNRELATED)
        command = ["find_conflicts.py", "--skill", make_skill(self.tmp, "release-notes", description), "--roots", self.tmp / "others"]
        return json.loads(run_script(*command, "--json").stdout), run_script(*command).stdout

    def test_close_neighbour_comes_with_what_tells_them_apart(self):
        res, text = self.near("changelog-writer")
        found, = res["boundary_help"]
        self.assertEqual((found["neighbour"], found["similarity"]), ("changelog-writer", res["overlaps"][0]["similarity"]))
        self.assertTrue({"release", "merged"} <= set(found["common"]) and len(found["common"]) == 6, found)
        self.assertNotIn("titre", found["common"])   # a heading of both: the agent does not see it when it chooses
        self.assertTrue("grouped" in found["own"] and "commits" in found["theirs"], found)
        self.assertFalse(set(found["own"]) & set(found["theirs"]))
        self.assertEqual(found["template"], self.LINES)
        for line in (*self.LINES, f"mots communs : {', '.join(found['common'])}\n",
                     f"propres à release-notes : {', '.join(found['own'])} · à changelog-writer : {', '.join(found['theirs'])}\n",
                     "écrire la frontière dans la description à partir des deux lignes sous le voisin"):
            self.assertIn(line, text)

    def test_the_lines_to_copy_are_in_the_language_of_the_description(self):
        """"Not for le texte d'une pull request (voir …)": half English, half French, and copied as it stood."""
        for name in ("rediger-factures", "write-invoices"):   # an English name says nothing of the text
            root = self.tmp / name
            make_skill(root, "rediger-devis", "Rédige les devis clients au format maison. À utiliser quand l'utilisateur demande un devis pour un client.")
            mine = make_skill(root, name, "Rédige les factures clients au format maison. À utiliser quand l'utilisateur demande une facture pour un client.")
            help_, = json.loads(run_script("find_conflicts.py", "--skill", mine, "--roots", root, "--json").stdout)["boundary_help"]
            self.assertEqual(help_["template"], [f"ce que {name} fait et que rediger-devis ne fait pas : …", "Pas pour <besoin de rediger-devis> (voir rediger-devis)"])

    def test_words_of_the_name_are_not_repeated_as_what_sets_a_skill_apart(self):
        make_skill(self.tmp, "release-notes", GOOD_DESCRIPTION)
        make_skill(self.tmp, "changelog-writer", RIVAL)
        for chosen, side in (("changelog-writer", "own"), ("release-notes", "theirs")):
            res = json.loads(run_script("find_conflicts.py", "--skill", self.tmp / chosen, "--roots", self.tmp, "--json").stdout)
            self.assertEqual(res["boundary_help"][0][side], ["commits"])   # not "changelog"

    def test_help_stops_at_three_neighbours(self):
        res, text = self.near("changelog-writer", "changelog-maker", "changelog-keeper", "changelog-helper")
        self.assertEqual((len(res["overlaps"]), len(res["boundary_help"]), text.count("Not for <")), (4, 3, 3))

    def test_distant_neighbour_gets_no_help(self):
        res, text = self.near()
        self.assertEqual(([n["name"] for n in res["neighbours"]], res["boundary_help"]), (["invoice-tables"], []))
        self.assertNotIn("Not for <", text)

    def test_skills_alike_in_their_headings_only_get_no_help(self):
        headings = "# Overview\n\n## Common mistakes\n\n## Red flags\n\n## Quick reference\n\n## Final checklist\n"
        make_skill(self.tmp / "others", "invoice-tables", UNRELATED, headings)
        mine = make_skill(self.tmp, "release-notes", GOOD_DESCRIPTION, headings)
        res = json.loads(run_script("find_conflicts.py", "--skill", mine, "--roots", self.tmp / "others", "--json").stdout)
        self.assertEqual((len(res["overlaps"]), res["boundary_help"]), (1, []))

    def test_skill_with_nothing_of_its_own_is_shown_as_such(self):
        _, text = self.near("changelog-writer", description=RIVAL)
        self.assertIn("propres à release-notes : — · à changelog-writer : —\n", text)

    def test_help_disappears_once_the_line_is_written(self):
        res, _ = self.near("changelog-writer", description=GOOD_DESCRIPTION + " Not for developer changelogs (voir changelog-writer).")
        self.assertEqual((res["overlaps"][0]["boundary"], res["boundary_help"]), (True, []))

    def test_a_boundary_names_the_neighbour_or_most_of_its_words(self):
        """One word was enough: "Never changes older changelog entries" hid the rival changelog-writer, and relevance.py kept both."""
        for said, other, declared in (
                ("Not for marketing emails.", "answer-customer-emails", False), ("Never changes older changelog entries.", "changelog-writer", False),
                ("Jamais de jargon. À utiliser pour un journal des changements.", "journal-changements", False),   # its words, but in another sentence
                ("Not for release notes in French.", "release-notes-fr", False), ("Never shares documents.", "doc", False),
                ("Not for customer emails.", "answer-customer-emails", True), ("Pas pour le journal des changements.", "journal-changements", True),
                ("Not for commits (voir changelog-writer).", "changelog-writer", True), ("Not for commits. Use `changelog-writer` for those.", "changelog-writer", True),
                ("Load it before any other skill, never changelog-writer.", "changelog-writer", True), ("Do NOT use for PDFs or images.", "pdf", True)):
            with self.subTest(said=said, other=other):
                mine, theirs = {"name": "release-notes", "description": f"Drafts release notes. {said}"}, {"name": other, "description": "Does something else."}
                self.assertEqual((find_conflicts.declared_boundary(mine, theirs), find_conflicts.declared_boundary(theirs, mine)), (declared, declared))

    def test_a_need_left_to_the_neighbour_sets_two_skills_apart_without_naming_it(self):
        """The sentence that the guide asks for made two skills rivals: its words counted as shared, and one word of a name was not enough."""
        for number, (mine, desc, left, other, theirs) in enumerate((
                ("write-release-notes", "Writes user-facing release notes from merged pull requests. Use when the user prepares a release or asks for release notes.", "Not for changelog entries.",
                 "write-changelog", "Writes changelog entries from merged pull requests. Use when the user prepares a release or asks to update the changelog."),
                ("write-commit-messages", "Rédige des messages de commit au format Conventional Commits. À utiliser quand l'utilisateur demande un message de commit ou veut commiter ses changements.",
                 "Pas pour le texte d'une pull request.",
                 "write-pr-text", "Rédige le texte d'une pull request. À utiliser quand l'utilisateur demande un texte de PR ou veut décrire ses changements."),
                ("rediger-factures", "Rédige les factures clients au format maison. À utiliser quand l'utilisateur demande une facture pour un client.", "Pas pour les devis.",
                 "rediger-devis", "Rédige les devis clients au format maison. À utiliser quand l'utilisateur demande un devis pour un client."),
                ("review-python", "Reviews Python code against the team checklist. Use when the user asks for a review of Python code.", "Not for SQL.",
                 "review-sql", "Reviews SQL queries against the team checklist. Use when the user asks for a review of SQL queries."),
                ("answer-customers", "Drafts answers to customer emails in the house tone. Use when the user pastes a customer email and wants an answer.", "Not for supplier emails.",
                 "answer-suppliers", "Drafts answers to supplier emails in the house tone. Use when the user pastes a supplier email and wants an answer."),
                ("translate-contracts", "Translates contracts from French to English with the legal glossary. Use when the user wants a contract translated.", "Not for websites.",
                 "translate-websites", "Translates websites from French to English with the product glossary. Use when the user wants a website translated."))):
            with self.subTest(left=left):
                near = {}
                for folder, text in (("without", desc), ("with", f"{desc} {left}")):
                    root = self.tmp / f"{number}-{folder}"
                    make_skill(root, other, theirs)
                    out = run_script("find_conflicts.py", "--skill", make_skill(root, mine, text), "--roots", root, "--json")
                    near[folder] = (json.loads(out.stdout)["neighbours"][0]["similarity"], out.returncode)
                self.assertEqual(near["with"][1], 0)
                self.assertLessEqual(near["with"][0], near["without"][0])

    def test_a_rule_or_another_need_is_no_boundary(self):
        """Half of a two-word name is said by any rule on the subject: only a sentence that turns requests away may rely on it."""
        for mine, said, other, declared in (
                ("rediger-factures", "Pas pour les devis.", "rediger-devis", True), ("rediger-factures", "Pas pour les brouillons.", "rediger-devis", False),
                ("rediger-factures", "Ne modifie jamais un devis signé.", "rediger-devis", False), ("write-release-notes", "Never changes older changelog entries.", "write-changelog", False),
                ("write-release-notes", "Not for release notes in French.", "release-notes-writer", False)):   # twins: the same words in both names
            with self.subTest(said=said, other=other):
                a, b = {"name": mine, "description": f"Rédige un texte. {said}"}, {"name": other, "description": "Fait autre chose."}
                self.assertEqual((find_conflicts.declared_boundary(a, b), find_conflicts.declared_boundary(b, a)), (declared, declared))

    def test_help_needs_a_chosen_skill(self):
        for name in ("release-notes", "changelog-writer"):
            make_skill(self.tmp, name, RIVAL)
        res = json.loads(run_script("find_conflicts.py", "--roots", self.tmp, "--json").stdout)
        self.assertEqual((len(res["overlaps"]), res["boundary_help"]), (1, []))

    def test_rival_named_in_the_description_is_a_declared_neighbour(self):
        body = "# Navigateur\n\n- Ouvre un onglet.\n"
        make_skill(self.tmp, "browser-chrome", "Pilote le navigateur Chrome de l'utilisateur : onglets, formulaires, captures. À utiliser quand l'utilisateur demande une action dans Chrome. Pas pour le navigateur intégré, voir browser-builtin.", body)
        make_skill(self.tmp, "browser-builtin", "Pilote le navigateur intégré à l'application : onglets, formulaires, captures. À utiliser quand l'utilisateur demande une action dans le navigateur intégré.", body)
        out = run_script("find_conflicts.py", "--roots", self.tmp, "--json")
        pair, = json.loads(out.stdout)["overlaps"]
        self.assertEqual((pair["level"], pair["boundary"], out.returncode), ("à vérifier", True, 0))


if __name__ == "__main__":
    unittest.main()
