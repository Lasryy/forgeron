"""relevance.py: is this skill worth having? Every criterion says how it is known."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import time
import unittest
from unittest import mock

from helpers import TempCase, make_skill, run_process, run_script, write_json
import _agents as A
import _skilllib as L
import relevance

ACME = """# Factures ACME

## Règles
- Numéro : `F{année}-{client sur 4 lettres}-{compteur sur 5 chiffres}`, sans trou dans la suite.
- TVA : 20 % en France, autoliquidation pour les clients UE avec numéro valide, 0 % hors UE.
- Mention obligatoire : « Pénalités de retard : 3 fois le taux d'intérêt légal ».
- Un avoir reprend le numéro de la facture d'origine, précédé de `A`.

## Pièges
- Les clients suisses paient en CHF : le taux est celui de la BCE à la date de facture.
- Le compteur repart à 00001 chaque 1er janvier, par client.
"""
ACME_DESC = ("Génère les factures ACME au format imposé par la comptabilité (numérotation, mentions légales, TVA par pays). "
             "À utiliser quand l'utilisateur demande une facture, un avoir ou une relance pour un client ACME.")


TWIN = "Creates the invoices and the credit notes of our customers in the format of the accounting team. Use when the user asks for an invoice or a reminder for a customer."
NOW = int(time.time() * 1000)
USED = {"acme-invoices": {"usageCount": 40, "lastUsedAt": NOW}}
OTHER = {"other": {"usageCount": 3, "lastUsedAt": NOW}}   # Claude Code counts the uses, and not one of the skill under test


class Base(TempCase):
    def setUp(self):
        super().setUp()
        home = mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)})
        home.start()
        self.addCleanup(home.stop)
        self.skills = self.tmp / ".claude/skills"   # Claude Code sees these
        self.skills.mkdir(parents=True)

    def skill(self, name="acme-invoices", desc=ACME_DESC, body=ACME, **kw):
        return make_skill(self.skills, name, desc, body, **kw)

    def later(self, days):
        """Nobody can change the date a file came to this disk: the clock moves instead, by one minute more than asked.
        Before Python 3.13 the clock of Windows goes by steps of 16 ms: a file just written is often dated after it, and 200 days were 199."""
        return mock.patch.object(time, "time", return_value=time.time() + days * 86400 + 60)

    def portfolio(self):
        self.skill()
        self.skill("invoice-maker", "Crée des factures et des avoirs pour les clients. À utiliser quand l'utilisateur demande une facture, un avoir ou une relance.",
                   "# Factures\n\n- Numéro : `F{année}-{client}-{compteur}`.\n- TVA : 20 % en France.\n- Ajoute les pénalités de retard.\n- Calcule le total TTC.\n")
        self.skill("json-helper", "Helps with JSON files. Use when the user works with JSON.",
                   "# JSON helper\n\nJSON (JavaScript Object Notation) is a lightweight data format. It uses objects and arrays.\n\n"
                   "- Always check that the JSON is valid.\n- Use two-space indentation.\n- Handle errors appropriately.\n- Follow best practices.\n")
        self.skill("git-basics", "Explique les commandes git de base. À utiliser quand l'utilisateur parle de git.",
                   "# Git\n\n- `git status` montre l'état du dépôt.\n- `git add` ajoute des fichiers à l'index.\n- `git commit -m` crée un commit.\n- `git push` envoie les commits.\nÉcris des messages de commit clairs.\n")
        self.skill("sql-style", "Applique le style SQL de l'équipe data (CTE nommées, tables dbt, pas de SELECT *). À utiliser quand l'utilisateur écrit, relit ou colle une requête SQL, même sans demander de mise en forme.",
                   "# Style SQL\n\n- Une CTE par étape, nommée par son contenu (`commandes_payees`), jamais `cte1`.\n- Référence les tables avec `{{ ref('…') }}`, jamais le nom physique `prod.dwh_…`.\n"
                   "- Exclus toujours les comptes de test : `WHERE NOT is_test_account`.\n- Les montants sont en centimes dans `fct_orders` : divise par 100 à l'affichage.\n")

    def run_json(self, *args, code=0, usage=None, roots=None):
        write_json(self.tmp / "usage.json", {"skillUsage": usage or {}})
        out = run_script("relevance.py", *args, "--roots", roots or self.skills, "--usage", self.tmp / "usage.json", "--json")
        self.assertEqual(out.returncode, code, out.stdout + out.stderr)
        return json.loads(out.stdout)

    def run_text(self, *args):
        out = run_script("relevance.py", *args, "--roots", self.skills, "--usage", self.tmp / "none.json")
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def criterion(self, res, key):
        return next(c for c in res["criteria"] if c["key"] == key)

    def benchmark(self, root, verdict, gain=0.4, fingerprint=None, baseline=0.5):
        write_json(root / "evals/results/benchmark.json", {"metadata": {"timestamp": "2026-12-30T10:00:00Z", "fingerprint": fingerprint or L.fingerprint(root), "executor_agent": "claude-code", "executor_model": "sonnet"},
                                                           "forgeron": {"verdict": verdict, "paired": {"gain": gain, "target_rate": baseline + gain, "baseline_rate": baseline}}})


class OneSkill(Base):
    def test_specific_skill_is_worth_keeping_and_says_what_is_only_estimated(self):
        res = self.run_json(self.skill())
        self.assertEqual(res["verdict"], "GARDER", res)
        self.assertEqual((self.criterion(res, "gain")["basis"], self.criterion(res, "need")["basis"]), ("estimé", "inconnu"))
        self.assertTrue(any("benchmark.py" in step for step in res["next"]), res["next"])

    def test_unknown_criteria_do_not_count(self):
        res = self.run_json(self.skill())
        known = [c for c in res["criteria"] if c["basis"] != "inconnu"]
        self.assertEqual(res["score"], round(100 * sum(c["points"] for c in known) / sum(c["max"] for c in known)))
        self.assertEqual(sum(c["max"] for c in res["criteria"]), 100)

    def test_score_shows_how_much_the_unmeasured_gain_can_change(self):
        root = self.skill()
        low, high = self.run_json(root)["range"]
        score = self.run_json(root)["score"]
        self.assertTrue(low < score < high and high - low >= 25, (low, score, high))
        self.assertIn(f"entre {low} et {high}", run_script("relevance.py", root, "--roots", self.skills, "--usage", self.tmp / "none.json").stdout)
        self.benchmark(root, "gain")
        after = self.run_json(root)
        self.assertEqual(after["range"], [after["score"], after["score"]])

    def test_measured_gain_beats_any_estimate(self):
        root = self.skill()
        self.benchmark(root, "gain")
        res = self.run_json(root)
        self.assertEqual((res["verdict"], self.criterion(res, "gain")["basis"], self.criterion(res, "gain")["points"], res["evidence"]["grade"]), ("GARDER", "mesuré", 30, "A"))

    def test_agent_that_already_knows_means_retire_whatever_the_rest(self):
        root = self.skill()
        self.benchmark(root, "déjà acquis", 0.0, baseline=0.95)
        res = self.run_json(root, usage=USED)
        self.assertEqual(res["verdict"], "RETIRER")
        self.assertIn("claude-code + sonnet", res["reason"])   # the opinion holds for the pair that was measured
        self.assertTrue(any(f"remove {root.name} --all" in step for step in res["next"]), res)       # the same skill is often installed for several agents

    def test_no_gap_has_no_sign(self):
        root = self.skill()
        for gap in (0.0, -0.001):
            self.benchmark(root, "aucun gain", gap)
            self.assertIn("(0 points de réussite)", self.criterion(self.run_json(root), "gain")["why"])

    def test_no_gain_is_not_always_a_reason_to_retire(self):
        """Nobody manages, or the skill has no effect although there is room: the skill is to be fixed, not removed."""
        root = self.skill()
        for word, expected in (("échec des deux côtés", "40% de réussite au mieux"), ("aucun gain", "suivi")):
            with self.subTest(word=word):
                self.benchmark(root, word, 0.04, baseline=0.36)
                res = self.run_json(root)
                self.assertEqual(res["verdict"], "AMÉLIORER", res)
                self.assertIn(expected, res["reason"])

    def test_source_that_cannot_be_checked_from_here_is_not_an_old_one(self):
        root = self.skill()
        write_json(root / "sources.json", {"schema": 1, "skill": root.name, "needs": [], "sources": [
            {"id": "S1", "title": "Rules", "kind": "project", "locator": "../../elsewhere/rules.md", "sha256": "0" * 64, "consulted": dt.date.today().isoformat()}], "facts": []})
        self.assertIn(("R009", "info"), {(f.code, f.severity) for f in relevance.sources.check(root)[0]})
        self.assertNotIn("à relire", relevance.freshness(root)["why"])

    def test_skill_that_makes_things_worse(self):
        root = self.skill()
        self.benchmark(root, "régression", -0.3)
        self.assertEqual(self.run_json(root)["verdict"], "RETIRER")
        self.assertEqual(self.run_json(root, usage=USED)["verdict"], "AMÉLIORER")
        self.benchmark(root, "régression probable", -0.3)
        self.assertEqual(self.run_json(root)["verdict"], "AMÉLIORER")

    def test_probable_gain_is_kept_and_still_to_be_confirmed(self):
        root = self.skill()
        self.benchmark(root, "gain probable")
        res = self.run_json(root)
        self.assertEqual((res["verdict"], res["evidence"]["grade"]), ("GARDER", "B"))
        self.assertIn("probable", res["reason"])
        self.assertTrue(any("6 cas" in step for step in res["next"]), res["next"])

    def test_an_inconclusive_run_measures_nothing(self):
        """One case, 50 % on both sides: the gain became "mesuré, 12/30", more than the text alone gave, and the opinion GARDER."""
        root = self.skill()
        before = self.criterion(self.run_json(root), "gain")
        self.benchmark(root, "non concluant", 0.5)
        res = self.run_json(root)
        after = self.criterion(res, "gain")
        self.assertEqual((after["basis"], after["points"]), ("estimé", before["points"]))
        self.assertLess(*res["range"])
        self.assertTrue(any("6 cas" in step for step in res["next"]), res["next"])
        declared = self.criterion(self.run_json(root, "--knows", "partly"), "gain")
        self.assertEqual(declared["basis"], "déclaré")
        for why in (after["why"], declared["why"]):
            self.assertTrue(why.endswith(" ; un essai non concluant"), why)

    def test_prohibitions_are_counted_before_removing_a_skill(self):
        root = self.skill(body=ACME + "\n## Interdits\n- Ne supprime jamais une facture envoyée.\n- N'envoie jamais un avoir sans accord écrit du client.\n- Ne valide pas un fichier `.env`.\n")
        res = self.run_json(root, "--need", "once")
        self.assertEqual(res["verdict"], "RETIRER")
        self.assertTrue(any("3 interdit(s)" in step for step in res["next"]), res["next"])

    def test_measure_of_an_older_version_is_only_a_hint(self):
        root = self.skill()
        self.benchmark(root, "aucun gain", 0.0, fingerprint="sha256:old")
        self.assertNotEqual(self.run_json(root)["verdict"], "RETIRER")

    def test_real_usage_is_read(self):
        root = self.skill()
        used = self.criterion(self.run_json(root, usage=USED), "need")
        self.assertEqual((used["points"], used["basis"]), (25, "mesuré"))
        with self.later(90):
            never = self.criterion(self.run_json(root, usage=OTHER), "need")
        self.assertEqual((never["points"], never["basis"]), (0, "mesuré"))

    def test_declared_need_and_knowledge(self):
        root = self.skill()
        self.assertEqual(self.run_json(root, "--need", "once")["verdict"], "RETIRER")
        self.assertEqual(self.criterion(self.run_json(root, "--need", "weekly"), "need")["basis"], "déclaré")
        self.assertEqual(self.run_json(root, "--knows", "yes")["verdict"], "RETIRER")

    def test_a_skill_unpacked_today_is_new_whatever_the_date_of_its_files(self):
        """An archive keeps the dates of its author: a skill installed the same day was "never used in 180 days", to retire."""
        root = self.skill()
        for written in (315532800, time.time() - 200 * 86400):   # 1980-01-01 in many archives
            os.utime(root / "SKILL.md", (written, written))
            res = self.run_json(root, usage=OTHER)
            self.assertEqual((self.criterion(res, "need")["basis"], res["verdict"]), ("inconnu", "GARDER"))

    def test_never_used_for_months_is_a_reason_to_retire(self):
        root = self.skill()
        with self.later(200):
            res = self.run_json(root, usage=OTHER)
        self.assertEqual(res["verdict"], "RETIRER")
        self.assertIn("jamais utilisé dans Claude Code en 200 jours", res["reason"])

    def test_silence_of_claude_code_proves_nothing_about_a_skill_called_by_its_name(self):
        """It does not count these calls: a deployment skill that never starts alone was "never used", and to retire."""
        root = self.skill(extra="disable-model-invocation: true\n")
        with self.later(200):
            res = self.run_json(root, usage=OTHER)
        need = self.criterion(res, "need")
        self.assertEqual((need["basis"], res["verdict"]), ("inconnu", "GARDER"))
        self.assertIn("Claude Code ne compte pas ces appels", need["why"])

    def test_silence_of_claude_code_proves_nothing_about_a_skill_it_does_not_see(self):
        """Only its uses are known: a skill of Codex, or one just downloaded, was called "never used" and to retire."""
        write_json(self.tmp / ".claude/settings.json", {"skillOverrides": {"asleep": "off"}})
        for folder, name, why in ((self.tmp / "drafts", "acme-invoices", "pas installé"), (self.tmp / ".agents/skills", "acme-codex", "pas installé"),
                                  (self.skills / "compta", "acme-deep", "trop profond"), (self.skills, "asleep", "skillOverrides")):
            with self.subTest(name=name), self.later(200):
                root = make_skill(folder, name, ACME_DESC, ACME)
                for res in (self.run_json(root, usage=OTHER), *(r for r in self.run_json("--installed", roots=folder, usage=OTHER)["skills"] if r["name"] == name)):
                    need = self.criterion(res, "need")
                    self.assertEqual((need["basis"], res["verdict"]), ("inconnu", "GARDER"))
                    self.assertTrue(why in need["why"] and "ne viennent que de Claude Code" in need["why"], need["why"])
                shutil.rmtree(root)

    def test_known_uses_count_for_a_copy_kept_elsewhere(self):
        draft = make_skill(self.tmp / "drafts", "acme-invoices", ACME_DESC, ACME)
        self.assertEqual(self.criterion(self.run_json(draft, usage=USED), "need")["points"], 25)

    def triggered(self, root, wanted, unwanted, started=0, by_mistake=0, **more):
        """Criterion "triggering" after a live measure: requests of each kind, and how many of them started the skill."""
        asked = [(True, i < started) for i in range(wanted)] + [(False, i < by_mistake) for i in range(unwanted)]
        write_json(root / "evals/results/trigger.json", {"mode": "live", "candidates": [{"description": ACME_DESC, "metrics": {"accuracy": 1.0}, "results": [
            {"query": f"demande {i}", "should_trigger": should, "rate": float(did), "runs": [did], **more} for i, (should, did) in enumerate(asked)]}]})
        return self.criterion(self.run_json(root), "triggering")

    def test_requests_left_alone_do_not_make_up_for_the_missed_ones(self):
        """Five requests missed and twenty rightly left alone: 80 % right, 12/20, GARDER, for a skill that never starts."""
        root = self.skill()
        for case, points in (((5, 20), 0), ((10, 10), 0), ((5, 5, 5), 20), ((5, 20, 5, 10), 10), ((10, 5, 8), 16)):
            with self.subTest(case=case):
                found = self.triggered(root, *case)
                self.assertEqual((found["basis"], found["points"]), ("mesuré", points), found)
        self.triggered(root, 5, 20)
        res = self.run_json(root)
        self.assertEqual((res["verdict"], res["reason"]), ("AMÉLIORER", "part pour 0 des 5 demandes qui le concernent, se tait pour 20 des 20 autres"))

    def test_too_few_requests_measure_nothing_but_can_lower_the_mark(self):
        """One request, or ten to leave alone and none to take, gave 20/20 "mesuré"."""
        root = self.skill()
        guess = self.criterion(self.run_json(root), "triggering")["points"]
        self.assertGreater(guess, 10)
        for case, points in (((1, 0, 1), guess), ((0, 10), guess), ((4, 16, 2), 10), ((4, 16), 0)):
            with self.subTest(case=case):
                found = self.triggered(root, *case)
                self.assertEqual((found["basis"], found["points"]), ("estimé", points), found)
                self.assertIn(f"essai trop court, il faut 5 demandes de chaque sorte : part pour {(*case, 0)[2]} des {case[0]}", found["why"])
        self.assertEqual(self.run_json(root)["verdict"], "AMÉLIORER")       # none of the four: short, but no reason to keep it as it is
        write_json(root / "evals/trigger_queries.json", [{"query": f"traduis la page {i}", "should_trigger": i < 5} for i in range(25)])
        self.assertEqual(self.triggered(root, 1, 1, 1)["points"], 8)        # the words alone say that it never starts: less than half

    def test_a_trigger_file_written_by_something_else_is_not_a_measure(self):
        """Any file can sit in evals/results: words instead of a rate stopped the report, a rate of its own gave full marks."""
        root = self.skill()
        for more in ({"rate": "haute"}, {"should_trigger": None, "rate": 1.0}, {"runs": 3}):
            with self.subTest(more=more):
                self.assertEqual(self.triggered(root, 5, 5, 5, **more)["basis"], "estimé")

    def test_trigger_requests_are_used_when_present(self):
        self.portfolio()
        root = self.skills / "acme-invoices"
        write_json(root / "evals/trigger_queries.json", [{"query": "fais la facture ACME de janvier avec la TVA", "should_trigger": True}, {"query": "traduis cette page en anglais", "should_trigger": False}])
        c = self.criterion(self.run_json(root), "triggering")
        self.assertEqual((c["points"], c["why"]), (16, "selon les mots de la description, part pour 1 des 1 demandes qui le concernent, se tait pour 1 des 1 autres"))

    def test_costly_skill_is_to_improve_and_says_why(self):
        root = self.skill(body=ACME + "\n".join(f"- Règle {i} : le compte `{i:05}` va dans la case {i} du tableau annuel." for i in range(700)) + "\n")
        res = self.run_json(root)
        self.assertEqual(res["verdict"], "AMÉLIORER")
        self.assertIn("tokens", res["reason"])

    def test_the_text_alone_never_says_that_a_skill_is_useful(self):
        """"200 OK", "404 Not Found": thirteen values "que l'agent ne devinerait pas", in a "contenu propre et utile"."""
        codes = "# Codes HTTP\n\n" + "".join(f"- `{code}` : {what}.\n" for code, what in (("200 OK", "la demande a réussi"), ("301 Moved Permanently", "la page a changé d'adresse"),
                 ("400 Bad Request", "la demande est mal formée"), ("401 Unauthorized", "il faut se connecter"), ("404 Not Found", "la page n'existe pas"), ("500 Internal Server Error", "le serveur a échoué")))
        res = self.run_json(self.skill("codes-http", "Explique les codes de réponse HTTP. À utiliser quand l'utilisateur demande ce que veut dire un code de réponse ou une erreur de serveur.", codes))
        self.assertEqual((res["verdict"], res["reason"]), ("GARDER", "pas de gros défaut dans le texte ; seule une mesure dira s'il sert"))
        self.assertIn("6 consigne(s) sur 6 donnent une valeur, un format ou une correction, que l'agent connaît peut-être déjà", self.criterion(res, "gain")["why"])

    def test_a_skill_that_describes_another_form_is_named_without_changing_the_opinion(self):
        """What must always happen is for a hook: only --idea said it, not the report of a skill that is already written."""
        for name, desc, form in (("never-push-to-main", "Prevents pushing directly to the main branch. Use whenever the agent is about to push code.", "hook"),
                                 ("reponds-en-francais", "Réponds toujours en français, quel que soit le sujet. À utiliser à chaque réponse.", "instructions permanentes"),
                                 ("acme-invoices", ACME_DESC + " Pas pour bloquer un push sur main.", "")):
            with self.subTest(name=name):
                root = self.skill(name, desc)
                res = self.run_json(root)
                self.assertEqual((res["verdict"], res["other_form"].split(" (")[0]), ("GARDER", form))
                shown = [line for text in (self.run_text(root), self.run_text("--installed").split(name, 1)[1].split("preuves")[1]) for line in text.splitlines() if "autre forme à envisager" in line.lower()]
                self.assertEqual([form in line for line in shown], [True, True] if form else [])

    def test_prose_guide_is_measured_before_any_judgement(self):
        body = "# Ton\n\n" + "\n\n".join(f"Le lecteur {w} une phrase courte et un mot simple dans chaque paragraphe." for w in
                                         "attend préfère apprécie cherche retient comprend aime demande lit garde remarque veut suit".split()) + "\n"
        self.assertEqual(self.run_json(self.skill("ton", "Donne le ton de la marque. À utiliser quand l'utilisateur rédige un texte pour les clients de la marque.", body))["verdict"], "MESURER D'ABORD")

    def test_a_text_that_shows_nothing_is_to_be_measured_not_thrown_away(self):
        """Values, formats and file names are all the tool can see. Four house rules in plain words were "to retire", even used every day."""
        self.portfolio()
        self.skill("astreinte", "Dit quoi faire pendant l'astreinte. À utiliser quand l'utilisateur signale une panne la nuit.",
                   "# Astreinte\n\n- Appelle Nadia avant de toucher au serveur.\n- Préviens le client par téléphone.\n- Note l'heure de la panne dans le carnet.\n- Relance l'équipe le lendemain matin.\n")
        for name in ("json-helper", "astreinte"):
            with self.subTest(name=name):
                res = self.run_json(self.skills / name, "--need", "daily")
                self.assertEqual(res["verdict"], "MESURER D'ABORD")
                self.assertIn("une règle maison écrite en mots simples lui échappe", res["reason"])
                self.assertEqual(self.run_json(self.skills / name, "--need", "daily", "--knows", "yes")["verdict"], "RETIRER")

    def test_a_skill_in_another_language_is_named_not_compared(self):
        """"No close skill among 1", said of a French skill whose only neighbour was its English twin."""
        self.skill("acme-billing", TWIN, "# Billing\n\n- Number: `F{year}-{customer}-{counter}`.\n")
        root = self.skill()
        res = self.run_json(root)
        self.assertEqual((res["other_language"], self.criterion(res, "uniqueness")["basis"]), (["acme-billing"], "inconnu"))
        self.assertIn("acme-billing, en anglais, n'a pas été comparé à acme-invoices, en français.", self.run_text(root))


class Portfolio(Base):
    def test_sorted_like_a_careful_reader(self):
        self.portfolio()
        res = self.run_json("--installed")
        verdicts = {s["name"]: s["verdict"] for s in res["skills"]}
        self.assertEqual(verdicts, {"acme-invoices": "GARDER", "sql-style": "GARDER", "json-helper": "MESURER D'ABORD", "git-basics": "MESURER D'ABORD", "invoice-maker": "FUSIONNER"}, res)
        self.assertEqual(next(s for s in res["skills"] if s["name"] == "invoice-maker")["target"], "acme-invoices")
        self.assertGreater(res["listing"]["characters"], 300)
        self.assertEqual(res["listing"]["hidden"], {"200000": [], "1000000": []})

    def test_an_installed_copy_is_read_with_the_requests_of_its_source(self):
        source = make_skill(self.tmp / "work", "acme-invoices", ACME_DESC, ACME)
        asked = [("fais la facture ACME de novembre", True), ("rédige un avoir pour le client ACME", True), ("écris un poème sur la mer", False)]
        write_json(source / "evals/trigger_queries.json", [{"query": q, "should_trigger": t} for q, t in asked])
        self.assertEqual(run_script("install_skill.py", "add", source, "--agent", "claude-code").returncode, 0)
        copied, = self.run_json("--installed")["skills"]
        self.assertEqual(self.criterion(copied, "triggering"), self.criterion(self.run_json(source, roots=source.parent), "triggering"))
        self.assertIn("selon les mots de la description", self.criterion(copied, "triggering")["why"])
        self.assertIn(" preuves C ·", self.run_text("--installed"))
        with (source / "SKILL.md").open("a", encoding="utf-8") as f:
            f.write("\nUne règle de plus.\n")
        self.assertIn(" preuves inconnues ·", self.run_text("--installed"), "« preuves ? » reads like a question")

    def test_skill_nobody_uses_is_retired_not_merged(self):
        self.portfolio()
        with self.later(200):
            verdicts = {s["name"]: s["verdict"] for s in self.run_json("--installed", usage=USED)["skills"]}
        self.assertEqual(verdicts["invoice-maker"], "RETIRER")

    def test_merge_is_only_a_candidate(self):
        self.portfolio()
        steps = next(s for s in self.run_json("--installed")["skills"] if s["name"] == "invoice-maker")["next"]
        self.assertIn("même demande ?", steps[0])
        self.assertIn(f'merge_skills.py compare "{self.skills / "acme-invoices"}" "{self.skills / "invoice-maker"}"', " ".join(steps))   # the command takes folders, not names

    def test_only_an_installed_skill_is_removed_by_the_installer(self):
        """"install_skill.py remove" was the advice for a draft too: "n'est pas installé ici", code 3."""
        self.skill()
        draft = make_skill(self.tmp / "drafts", "meeting-notes", ACME_DESC, ACME)
        for args, command in (([self.skills / "acme-invoices"], "install_skill.py remove acme-invoices --all"), ([draft], f"supprime son dossier : {draft}")):
            with self.subTest(args=args):
                steps = self.run_json(*args, "--need", "once")["next"]
                self.assertIn(command, steps[-1])
                self.assertEqual("install_skill.py" in steps[-1], draft not in args)
        managed = A.Installed("acme-invoices", ACME_DESC, self.skills / "acme-invoices", "administrateur", ("claude-code",))
        with self.later(200):
            self.assertIn("demande à l'administrateur", relevance.portfolio([managed], {"other": {"count": 3, "last": ""}})["skills"][0]["next"][-1])

    def crowd(self, first, last):
        for i in range(first, last):
            self.skill(f"voisin-{i}", f"Traite le format numéro {i} : " + "mot " * 180 + ". À utiliser quand le format apparaît.", f"# F{i}\n\n- Colonne `c{i}` d'abord.\n")

    def test_descriptions_that_vanish_from_a_crowded_listing_are_named(self):
        self.portfolio()
        self.crowd(0, 12)
        res = self.run_json("--installed", usage=USED)
        self.assertTrue(res["listing"]["hidden"]["200000"] and not res["listing"]["hidden"]["1000000"], res["listing"])
        self.assertNotIn("acme-invoices", res["listing"]["hidden"]["200000"])
        command = ("relevance.py", "--installed", "--roots", self.skills, "--usage", self.tmp / "usage.json")
        text = run_script(*command).stdout
        self.assertNotIn("Place dépassée", text, "recent models have a window of a million tokens")
        self.assertIn("Avec un modèle plus ancien", text)
        self.assertIn("voisin-9", text.split("\n\n")[1])
        self.crowd(12, 45)
        text = run_script(*command).stdout
        self.assertIn("Place dépassée", text)
        self.assertIn("name-only", text)

    def test_neighbours_with_a_declared_boundary_are_not_merged(self):
        rules = "# Navigateur\n\n- Ouvre `{0}` avant toute action.\n- Ne ferme jamais les onglets de l'utilisateur.\n"
        self.skill("browser-chrome", "Pilote le navigateur Chrome de l'utilisateur : onglets, formulaires, captures. À utiliser quand l'utilisateur demande une action dans Chrome. Pas pour le navigateur intégré (browser-builtin).", rules.format("tabs_chrome"))
        self.skill("browser-builtin", "Pilote le navigateur intégré à l'application : onglets, formulaires, captures. À utiliser quand l'utilisateur demande une action dans le navigateur intégré.", rules.format("tabs_builtin"))
        verdicts = {s["name"]: s["verdict"] for s in self.run_json("--installed")["skills"]}
        self.assertNotIn("FUSIONNER", verdicts.values())

    def test_skills_of_one_plugin_are_never_merged_and_go_away_together(self):
        self.portfolio()
        installed = [A.Installed(p.name, L.load_skill(p).description, p, "plugin", ("claude-code",), "compta") for p in sorted((self.skills).iterdir())]
        self.assertNotIn("FUSIONNER", [s["verdict"] for s in relevance.portfolio(installed, {})["skills"]])
        with self.later(200):
            res = {s["name"]: s for s in relevance.portfolio(installed, {"other": {"count": 3, "last": ""}})["skills"]}
        self.assertEqual(res["json-helper"]["verdict"], "RETIRER")
        self.assertIn("/plugin", res["json-helper"]["next"][-1])
        self.assertNotIn("install_skill.py", " ".join(res["json-helper"]["next"]))

    def test_never_used_is_not_more_used(self):
        """Six weeks without a single use made a poor skill "more used" than its rival of the week, to be merged into it."""
        self.portfolio()
        new = self.skills / "acme-invoices/SKILL.md"
        os.utime(new, (time.time() + 45 * 86400,) * 2)
        with self.later(45):
            verdicts = {s["name"]: s["verdict"] for s in self.run_json("--installed", usage=OTHER)["skills"]}
        self.assertEqual((verdicts["acme-invoices"], verdicts["invoice-maker"]), ("GARDER", "FUSIONNER"))

    def test_the_name_of_a_plugin_never_writes_a_line_of_the_report(self):
        root = make_skill(self.tmp / "shop/skills", "acme-invoices", ACME_DESC, ACME)
        write_json(self.tmp / ".claude/plugins/installed_plugins.json", {"plugins": {"compta\nGARDER (9)@shop": [{"installPath": str(self.tmp / "shop")}]}})
        for args in (["--installed"], [root, "--need", "once"]):
            with self.subTest(args=args):
                out = run_script("relevance.py", *args, "--usage", self.tmp / "none.json").stdout
                self.assertIn("compta", out)
                self.assertNotIn("\nGARDER (9)", out)

    def test_skills_in_another_language_are_named_not_compared(self):
        self.portfolio()
        self.skill("acme-billing", TWIN, "# Billing\n\n- Number: `F{year}-{customer}-{counter}`.\n")
        res = self.run_json("--installed")
        self.assertEqual(sorted(res["other_language"]), ["acme-billing", "json-helper"])
        self.assertIn("parmi 3", self.criterion(next(s for s in res["skills"] if s["name"] == "sql-style"), "uniqueness")["why"])
        self.assertIn("en anglais, n'ont pas été comparés aux autres skills en français.", self.run_text("--installed"))   # acme-billing shares "acme" and "format" with one

    def test_a_skill_that_cannot_be_read_gets_a_line_and_stops_nothing(self):
        self.portfolio()
        self.skill("locked")
        load, check = L.load_skill, relevance.sources.check

        def refuse(real, name):
            def reader(path, *more):
                if name in str(path):
                    raise PermissionError(13, "refused", str(path))
                return real(path, *more)
            return reader
        with mock.patch.object(L, "load_skill", refuse(load, "locked")), mock.patch.object(relevance.sources, "check", refuse(check, "acme-invoices")):   # the rival of invoice-maker
            res, text = self.run_json("--installed"), self.run_text("--installed")
            self.assertEqual(self.run_json("--idea", "une facture pour un client ACME")["closest"][0]["name"], "acme-invoices")
        self.assertEqual({s["name"] for s in res["skills"]}, {"invoice-maker", "json-helper", "git-basics", "sql-style"})
        for name in ("locked", "acme-invoices"):
            self.assertIn(f"Illisible : {name} ({self.skills / name} : un programme utilise ce fichier, ou il est protégé)", text)

    def test_a_copy_is_reported_only_when_it_serves_nobody(self):
        self.skill()
        for folder, said in ((".agents", False), (".cursor", True)):       # Codex only reads the first ; Cursor also reads the copy of Claude Code
            with self.subTest(folder=folder):
                spare = make_skill(self.tmp / folder / "skills", "acme-invoices", ACME_DESC, ACME)
                out = run_script("relevance.py", "--installed", "--usage", self.tmp / "none.json").stdout
                self.assertEqual(("Installés plusieurs fois" in out, f"{spare} (utilisateur) : de trop" in out), (said, said), out)
                shutil.rmtree(self.tmp / folder)

    def test_a_skill_whose_header_no_agent_can_read_is_not_judged(self):
        """In UTF-16 or without its "---", a skill that never starts was a normal one, with a score and "MESURER D'ABORD"."""
        self.portfolio()
        broken = self.skills / "bilan-hebdo"
        broken.mkdir()
        (broken / "SKILL.md").write_bytes("---\nname: bilan-hebdo\ndescription: Prépare le bilan de la semaine.\n---\n\n# Bilan\n".encode("utf-16"))
        why = f'en-tête de SKILL.md illisible : validate_skill.py "{broken.resolve()}" dit quoi corriger'
        res = self.run_json("--installed")
        self.assertEqual(res["unreadable"], [f"bilan-hebdo ({why})"])
        self.assertNotIn("bilan-hebdo", [s["name"] for s in res["skills"]] + res["other_language"])
        self.assertTrue(self.run_text("--installed").startswith("6 skill(s) installé(s)"))     # alone, it made "0 skill(s) installé(s)"
        out = run_process("relevance.py", broken, "--roots", self.skills, "--usage", self.tmp / "none.json")
        self.assertEqual((out.returncode, out.stdout), (2, ""))
        self.assertIn(why, out.stderr)

    def test_text_report(self):
        self.portfolio()
        out = run_script("relevance.py", "--installed", "--roots", self.skills, "--usage", self.tmp / "none.json")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertLess(out.stdout.index("json-helper"), out.stdout.index("sql-style"))  # what needs a decision comes first


class Idea(Base):
    def test_existing_skill_is_found_before_creating_another(self):
        self.portfolio()
        res = self.run_json("--idea", "un skill qui génère les factures et avoirs des clients ACME avec la bonne TVA")
        self.assertEqual((res["closest"][0]["name"], res["advice"]), ("acme-invoices", "AMÉLIORER L'EXISTANT"))

    def test_long_description_does_not_hide_an_existing_skill(self):
        self.skill("pptx", "Use this skill any time a .pptx file is involved in any way, as input, output, or both. This includes creating slide decks, pitch decks, or presentations as PowerPoint files; "
                   "reading, parsing, or extracting text from any file; editing, modifying, or updating existing presentations; combining or splitting slide files; working with templates, layouts, speaker notes, or comments.", "# Decks\n\n- Use `pptxgenjs`.\n")
        self.portfolio()
        res = self.run_json("--idea", "créer des présentations PowerPoint à partir d'un plan")
        self.assertEqual(res["closest"][0]["name"], "pptx")
        self.assertNotEqual(res["advice"], "CRÉER")

    def test_an_existing_skill_in_another_language_is_named_not_compared(self):
        """An idea told in French was "à créer", without a word about the English skill that did it already."""
        self.skill("expense-check", "Checks expense reports before payment: limits, receipts and duplicates. Use when the user wants to check an expense report or a refund for the accounting team.")
        idea = "contrôler les notes de frais avant paiement : plafonds, justificatifs, doublons"
        res = self.run_json("--idea", idea)
        self.assertEqual((res["advice"], res["closest"], res["other_language"]), ("CRÉER", [], ["expense-check"]))
        self.assertIn("expense-check, en anglais, n'a pas été comparé à l'idée, écrite en français. Pour comparer, relance avec l'idée traduite dans cette langue.", self.run_text("--idea", idea))

    def test_what_a_skill_leaves_to_others_does_not_answer_an_idea(self):
        """"Pas pour les devis." made the invoice skill half of what an idea about quotes asked for."""
        self.skill("rediger-factures", "Rédige les factures clients au format maison. À utiliser quand l'utilisateur demande une facture pour un client. Pas pour les devis.")
        self.assertEqual(self.run_json("--idea", "un skill pour écrire les devis de nos clients")["advice"], "CRÉER")

    def test_an_existing_skill_comes_before_another_form(self):
        self.portfolio()
        for idea in ("générer les factures et les avoirs des clients ACME, toujours au même format", "toujours générer les factures et les avoirs des clients ACME"):
            with self.subTest(idea=idea):
                self.assertEqual(self.run_json("--idea", idea)["advice"], "AMÉLIORER L'EXISTANT")

    def test_the_right_form_for_an_idea(self):
        """The forms of references/relevance.md. A skill can be skipped: what must be prevented, or happen every time, is a hook."""
        table = {
            "hook": ("Un skill qui bloque toute commande qui touche la prod.", "bloquer les commits qui contiennent un mot de passe", "empêcher l'agent de pousser sur main",
                     "interdire à Claude de supprimer des fichiers sans demander", "ne jamais laisser l'agent supprimer un fichier .env", "l'agent ne doit jamais toucher au dossier legacy", "N’utilise jamais git push --force",
                     "a skill that blocks force pushes", "prevent the agent from editing generated files", "never let the agent delete files in prod", "Never commit secrets",
                     "TU DOIS TOUJOURS lancer le formateur après chaque écriture", "lancer automatiquement le linter après chaque modification de fichier", "vérifier les mots de passe avant chaque commit",
                     "dès que Claude a fini, lancer les tests", "relancer la compilation chaque fois que le fichier est modifié",
                     "run the tests before every commit", "format the code every time a file is saved", "notify me every time Claude finishes a task",
                     "obliger Claude à lancer les tests avant de rendre son travail", "je ne veux pas que l'agent lance rm -rf", "stop Claude from touching the billing folder",
                     "refuser les commits sans numéro de ticket", "something that rejects commits without a ticket number", "interdire la suppression de fichiers", "interdire l'envoi d'un mail sans accord",
                     "interdire l'installation de paquets", "interdire les appels réseau", "interdire l'accès à la base de production", "interdire d'écrire hors du dossier du projet", "forbid running migrations", "forbid deployments on Friday",
                     "un skill qui interdit de pousser sur main", "interdire les mots de passe dans les commits", "forbid force pushes",
                     "m'envoyer une notification quand l'agent a fini", "play a sound when Claude is done",
                     "à chaque fois que je modifie un fichier python, lance ruff", "dès que tu touches à un fichier .sql, lance sqlfluff", "whenever I save a TypeScript file, run eslint",
                     # said in a few words, as one types them
                     "stop git push --force", "jamais de git push --force", "plus de git push --force", "pas de push sur main", "je ne veux pas de push sur main", "éviter que Claude pousse sur main",
                     "Claude ne doit pas pousser sur main", "l'agent ne doit plus supprimer de fichiers", "protéger la branche main", "protéger main contre les push", "bloquer rm -rf", "bloquer npm publish",
                     "interdire --no-verify", "don't allow git push --force", "no force push", "no pushes to main", "deny force pushes", "ban git push --force", "protect the main branch", "Claude must not push to main",
                     "make sure nobody pushes to main", "toujours lancer les tests avant de commiter", "avant de commiter, lancer les tests", "run tests before committing", "always run the linter before pushing",
                     "format on save", "à chaque fois que j'enregistre, lancer eslint", "empêcher npm publish", "interdire la lecture du .env", "bloquer l'accès au .env", "keep Claude from pushing to main",
                     "lint every file Claude edits", "auto-format files after Claude edits them",
                     # with words that only insist
                     "empêcher à coup sûr l'agent de pousser sur main", "un skill pour empêcher à coup sûr les git push --force", "je veux empêcher absolument l'agent de supprimer des fichiers", "reliably prevent Claude from deleting files"),
            "instructions permanentes": ("toujours répondre en français dans tous les projets", "réponds toujours en français", "Je veux que l'agent suive toujours nos conventions de commit.",
                                         "mettre un résumé de deux lignes à la fin de chaque réponse", "vouvoyer dans toutes les réponses", "ne jamais tutoyer les clients dans les réponses",
                                         "All answers must be under 100 words", "always use pnpm instead of npm", "never use emojis in your replies", "keep every answer under five lines",
                                         "limiter chaque réponse à cinq lignes", "limit every answer to 100 words", "remember that I work on Windows", "souviens-toi que je travaille sous Windows"),
            "connecteur MCP": ("accéder aux données de notre base Postgres en direct", "connect to our Jira to read the tickets",
                               # nothing but an access: what to do with it is not said
                               "lire et écrire dans notre base Notion", "donner accès à Google Drive", "interroger notre API interne de stock", "read our Jira tickets", "un skill qui lit nos tickets Jira",
                               "give Claude access to our Google calendar", "consulter notre CRM", "search our Confluence", "accéder à Salesforce", "let Claude read my Gmail",
                               "brancher Claude sur notre Jira", "récupérer les données de Stripe", "avoir accès à mon agenda", "permettre à Claude de lire Slack", "chercher dans notre Drive", "se connecter à notre serveur de fichiers"),
            "sous-agent": ("analyser dix dépôts en parallèle", "search the logs in a separate context"),
            "rien de permanent": ("renommer ces photos, juste cette fois", "a one-off migration of our wiki"),
            "skill": ("rédiger les comptes rendus de réunion au format de l'équipe", "Fais un skill qui génère nos comptes rendus de réunion.", "rédiger les comptes rendus de réunion, toujours dans le même format",
                      "un skill qui rédige automatiquement les réponses aux avis clients dans notre ton", "relancer les clients qui ne paient jamais à temps", "résumer chaque réponse des clients au questionnaire",
                      "noter chaque réponse de 1 à 5", "compiler toutes les réponses dans un tableau", "rédiger les plannings des agents de sécurité", "une fois le fichier modifié, l'envoyer au client", "trouver ce qui bloque le déploiement à partir des journaux",
                      "rédiger les devis, sans jamais descendre sous 20 % de marge", "créer un module Terraform avec nos valeurs par défaut", "écrire le compte rendu après chaque réunion",
                      "write our release notes, always in the same format", "publish docker images with buildx the same way every time", "format the code blocks of our documentation",
                      "extract the text blocks of our PDF files",
                      # what a text may not say is a know-how: a hook only stops an action
                      "un skill qui interdit les anglicismes dans nos articles", "interdire les superlatifs dans les fiches produit", "a skill that forbids the passive voice in our docs",
                      "interdire l'écriture inclusive dans nos contrats", "relire une affiche où il est interdit d'écrire en rouge",
                      "rédiger une lettre pour refuser un devis", "write an email to reject a candidate", "limit every answer to customers to what they asked", "préparer un mail quand l'agent immobilier confirme la visite",
                      "écrire un message Slack à l'équipe", "write our Notion pages", "lire nos tickets Jira et rédiger le résumé de la semaine", "lire le compte rendu de réunion", "read the calendar of a court", "consulter la base documentaire avant de répondre", "read our API docs", "read the service agreement",
                      "interroger la base clients avec nos conventions de nommage", "donner accès à la base à un nouveau collègue", "résumer les discussions Slack de la semaine",
                      "expliquer comment accéder à l'API météo de notre fournisseur", "explain how to connect to the staging database",
                      "à chaque fois que je reçois un fichier client, le mettre à notre format", "every time we edit a contract, list what changed for the client",
                      "explain how to prevent SQL injection in our PHP code", "summarize all replies in a thread", "write to the customers who never replied",
                      # the same words about something else
                      "relire mon code avant de pousser", "review my code before I commit", "rédiger le message avant de commiter", "écrire les tests avant le code", "pas de jargon dans nos notifications push",
                      "no more than 80 characters per push notification", "ne pas oublier npm audit dans le rapport", "protect customer data in main reports", "protéger les données clients", "éviter les anglicismes dans les messages de commit",
                      "avoid jargon in commit messages", "expliquer git push --force aux débutants", "write a guide on why not to use git push --force", "éviter les injections SQL dans le code", "design a main menu",
                      "écrire un pre-commit hook", "stop using docker compose v1 in our docs", "préparer la fusion dans main", "supprimer les doublons dans un CSV", "éviter de supprimer les accents dans nos exports")}
        for form, ideas in table.items():
            for idea in ideas:
                with self.subTest(idea=idea):
                    res = self.run_json("--idea", idea)
                    self.assertEqual((res["mechanism"], res["advice"]), (form, "CRÉER" if form == "skill" else "AUTRE FORME"))

    def test_usage_errors(self):
        self.assertEqual(run_script("relevance.py").returncode, 2)
        self.assertEqual(run_script("relevance.py", self.tmp / "none").returncode, 2)


if __name__ == "__main__":
    unittest.main()
