"""Splitting skills into comparable units, similarity, hard facts."""
from __future__ import annotations

import time
import unittest

import helpers  # noqa: F401
import _text as T

MD = """# Skill

Intro sentence. Second sentence.

## Règles

- Regroupe les entrées par type.
- Cite le numéro de PR :
  suite de la ligne.

| Colonne | Valeur |
|---|---|
| délai | 30 s |

1. Lance `git log`.

```bash
git describe --tags
```
"""


class Units(unittest.TestCase):
    def test_each_rule_row_sentence_and_block_is_a_unit(self):
        units = T.units(MD, "SKILL.md")
        got = [(u.kind, u.line, u.section, u.text) for u in units]
        self.assertEqual(got, [
            ("phrase", 3, "Skill", "Intro sentence."),
            ("phrase", 3, "Skill", "Second sentence."),
            ("règle", 7, "Règles", "Regroupe les entrées par type."),
            ("règle", 8, "Règles", "Cite le numéro de PR : suite de la ligne."),
            ("ligne", 13, "Règles", "délai · 30 s"),
            ("règle", 15, "Règles", "Lance `git log`."),
            ("code", 17, "Règles", "git describe --tags"),
        ])

    def test_line_numbers_can_be_shifted_past_the_frontmatter(self):
        self.assertEqual(T.units("- a rule here\n", "SKILL.md", first_line=10)[0].line, 10)


class Speed(unittest.TestCase):
    def test_a_crafted_line_takes_no_time(self):
        start = time.perf_counter()
        for md in ("# a" + " " * 30_000 + "b", "- a" + " " * 30_000 + "b", "| a" + " " * 30_000 + "|", "|" * 30_000, "1" * 30_000, "`" * 30_001, "a. " * 20_000, "<!--" * 20_000, "never " * 15_000, "p. A " * 20_000, "p. `A " * 20_000):
            with self.subTest(md=md[:6]):
                T.units(md, "SKILL.md")
        self.assertLess(time.perf_counter() - start, 6)

    def test_blanks_in_the_middle_of_a_rule_take_no_time(self):
        start = time.perf_counter()
        self.assertEqual(T.contradiction("Écoute sur le port" + " \t" * 20000 + "8080 du serveur.", "Écoute sur le port 9090 du serveur."), "valeur différente")
        self.assertLess(time.perf_counter() - start, 1)


class Similarity(unittest.TestCase):
    def test_reworded_rule_is_close(self):
        a = "N'inclus jamais une PR étiquetée internal dans les notes."
        b = "Une PR étiquetée internal n'est jamais incluse dans les notes."
        self.assertGreater(T.similarity(a, b), 0.7)

    def test_unrelated_rules_are_far(self):
        self.assertLess(T.similarity("Écris les dates au format ISO.", "Remercie les contributeurs externes."), 0.2)

    def test_short_rule_inside_a_longer_one_is_covered(self):
        long = "Formule chaque entrée du point de vue de l'utilisateur, sans superlatif, et cite la PR."
        self.assertGreater(T.coverage("Formule du point de vue de l'utilisateur.", long), 0.8)


class Twins(unittest.TestCase):
    def test_requests_that_say_the_same_thing(self):
        asked = ["Rédige les notes de la version 2.0", "Audite ce skill avant de l'installer", "rédige les notes de version 2.0 !", "", "Rédige les notes, version 2.0", ""]
        self.assertEqual(T.twins(asked), [(0, 2), (0, 4)])

    def test_the_same_request_on_another_file_is_another_case(self):
        asked = ["Résume ce contrat en dix lignes"] * 4
        self.assertEqual(T.twins(asked, ["file a", "file b", "file a", ""]), [(0, 2)])
        self.assertEqual(T.twins(asked, [""] * 4), [(0, 1), (0, 2), (0, 3)])

    def test_another_expected_result_makes_another_case(self):
        """Six delays of payment are six cases when the message to write changes, even if only one word changes in the request."""
        late = [f"Écris le message de relance pour une facture en retard de {n} jours" for n in (3, 14, 31, 90)]
        self.assertEqual(T.twins(late, None, ["ton amical", "ton neutre", "ton ferme", "mise en demeure"]), [])
        for expected in (["un ton poli"] * 4, None):
            with self.subTest(expected):
                self.assertEqual(T.twins(late, None, expected), [(0, 1), (0, 2), (0, 3)])

    def test_a_copy_is_a_copy_whatever_is_expected_and_in_any_alphabet(self):
        for text in ("Rédige la facture de mars", "Подготовь счёт за март", "3月の請求書を作成してください", "أعد فاتورة مارس"):
            with self.subTest(text):
                self.assertEqual(T.twins([text, "autre chose", f"  {text.upper()} ! "], None, ["a", "b", "c"]), [(0, 2)])

    def test_a_hundred_requests_are_compared_at_once(self):
        start = time.perf_counter()
        self.assertEqual(len(T.twins([f"{'mot' + chr(97 + i % 26) * 3} " + " ".join(f"terme{i}x{k}" for k in range(60)) for i in range(150)])), 0)
        self.assertLess(time.perf_counter() - start, 1.5)


class Words(unittest.TestCase):
    def test_words_are_shown_whole_not_as_stems(self):
        self.assertEqual(T.words("Rédige les releases, avec les nouveautés."), {"redig": "rédige", "releas": "releases", "nouveaut": "nouveautés"})


class HardFacts(unittest.TestCase):
    def test_extracts_code_numbers_urls_and_paths(self):
        facts = T.hard_facts("Lance `git log --merges` sur 80 caractères, voir https://ex.org/a et scripts/collect.py (v2.3.0).")
        self.assertEqual(facts, {"git log --merges", "80", "https://ex.org/a", "scripts/collect.py", "2.3.0"})

    def test_a_date_format_is_a_value(self):
        self.assertEqual(T.hard_facts("Date les entrées au format AAAA-MM-JJ, puis YYYY/MM/DD HH:mm."), {"AAAA-MM-JJ", "YYYY/MM/DD", "HH:mm"})
        self.assertEqual(T.hard_facts("La norme ISO, le PDF et la PR."), set())

    def test_list_numbers_and_years_in_words_are_not_noise(self):
        self.assertEqual(T.hard_facts("Première étape : relire le texte."), set())


class Contradictions(unittest.TestCase):
    def test_opposite_orders_on_the_same_subject(self):
        self.assertEqual(T.contradiction("Inclus toujours les PR étiquetées internal.",
                                         "N'inclus jamais les PR étiquetées internal."), "consigne opposée")

    def test_different_values_for_the_same_rule(self):
        self.assertEqual(T.contradiction("Une entrée tient en 80 caractères au maximum.",
                                         "Une entrée fait 120 caractères au plus."), "valeur différente")

    def test_same_rule_said_twice_is_not_a_contradiction(self):
        self.assertIsNone(T.contradiction("N'inclus jamais une PR internal.", "Ne jamais inclure de PR internal."))

    def test_real_contradictions(self):
        for a, b, kind in (
            ("Always squash commits before merging.", "Never squash commits before merging.", "consigne opposée"),
            ("Exclude drafts from the report.", "Include drafts in the report.", "consigne opposée"),
            ("Run the tests before each commit, because reviewers read the branch commit by commit.", "Do not run the tests before each commit: CI does it.", "consigne opposée"),
            ("Indent code with 2 spaces.", "Indent code with 4 spaces.", "valeur différente"),
            ("Name release branches `release/x`.", "Name release branches `rel-x`.", "valeur différente"),
            ("Écris les dates au format ISO : 2026-12-30.", "Écris les dates au format français : 30/12/2026.", "valeur différente"),
            ("Écris les dates au format AAAA-MM-JJ.", "Écris les dates au format JJ/MM/AAAA.", "valeur différente"),
            ("Pas d'émojis dans les titres.", "Mets des émojis dans les titres.", "consigne opposée"),
            ("Never merge before the review.", "Merge without the review.", "consigne opposée"),
            ("Pas d’abréviation dans les quantités.", "Utilise une abréviation dans les quantités.", "consigne opposée"),
            ("Ne donne jamais un temps de cuisson sans indiquer la température du four.", "Donne un temps de cuisson sans indiquer la température du four.", "consigne opposée"),
            ("Never deploy to production without asking the user for approval.", "Deploy to production without asking the user for approval when the tests pass.", "consigne opposée"),
        ):
            with self.subTest(a=a):
                self.assertEqual(T.contradiction(a, b), kind)
                self.assertEqual(T.contradiction(b, a), kind)

    def test_what_one_wants_is_what_the_other_refuses(self):
        for a, b, kind in (
            ("Use tabs, never spaces.", "Use spaces, never tabs.", "consigne opposée"),
            ("Indente avec des tabulations, jamais avec des espaces.", "Indente avec des espaces, jamais avec des tabulations.", "consigne opposée"),
            ("Write in the imperative, never in the past tense.", "Write in the past tense, never in the imperative.", "consigne opposée"),
            ("Dans un titre, garde les dates en ISO.", "Garde les dates au format français, jamais en ISO.", "consigne opposée"),
            ("Use tabs, never spaces.", "Use tabs, not spaces.", None),
            ("Commit the lock file, not the build folder.", "Delete the build folder, not the lock file.", None),
            ("Name the author, not the reviewer.", "Thank the reviewer, not the author.", None),
            ("Indent Python with spaces, not tabs.", "Indent Makefiles with tabs, not spaces.", None),
        ):
            with self.subTest(a=a, b=b):
                self.assertEqual((T.contradiction(a, b), T.contradiction(b, a)), (kind, kind))

    def test_a_negation_elsewhere_in_the_sentence_is_not_a_contradiction(self):
        for a, b in (
            ("Use technical reasons, not emotions.", "Answer with technical reasons."),
            ("Commit on main only when the user asked for it.", "No commit on main unless the user asked for it."),
            ("Always name the model explicitly when starting an agent.", "Name the model explicitly; an unnamed model is inherited, which may not be the best one."),
            ("Run `bash scripts/start PLAN` by its absolute path, from the working tree you are in.", "Run `bash scripts/review PLAN HEAD` by its absolute path, from the working tree you are in."),
            ("Execute all tasks of the plan without stopping.", "Every task of the plan is complete."),
            ("Hand over the diff as a file: run `bash scripts/review PLAN BASE HEAD` by its absolute path, from the working tree you are in, and pass the path it prints, never the diff.",
             "Run `bash scripts/start PLAN BASE` by its absolute path, from the working tree you are in, and read the path it prints."),
            ("All tests of the project pass?", "A test of the project does not pass."),
            ("Say how to fix the bug (if not obvious).", "Fix the bug."),
            ("Garde les pages dont le titre est court.", "Garde les pages au titre court."),   # "dont" is not "don't"
            ("Never deploy to production without asking the user for approval.", "Ask the user for approval before deploying to production."),
            ("Ne publie jamais sans l'accord de l'utilisateur.", "Demande l'accord de l'utilisateur avant de publier."),
            ("Rédige le résumé sans jargon.", "N'utilise pas de jargon dans le résumé."),
            ("Do not merge without a review.", "Never merge before someone has reviewed it."),
            ("Do not merge without a review.", "Do not merge until the review is done."),
            ("Ne fusionne jamais sans une revue.", "Ne fusionne pas tant que la revue n'est pas faite."),
        ):
            with self.subTest(a=a):
                self.assertIsNone(T.contradiction(a, b))
                self.assertIsNone(T.contradiction(b, a))

    def test_different_subjects_are_not_a_contradiction(self):
        self.assertIsNone(T.contradiction("Attends 30 s avant de réessayer.", "Limite la table à 12 colonnes."))


class Wording(unittest.TestCase):
    def test_french_participles_share_a_stem(self):
        self.assertEqual({tuple(T.tokenize(w)) for w in ("annulée", "annulées", "annulé", "annulés")}, {("annul",)})

    def test_ni_ni_is_a_negation(self):
        self.assertIsNone(T.contradiction("Les PR annulées par un revert n'apparaissent pas.", "Une PR annulée par un revert ne doit apparaître ni en ajout ni en correction.", 0.3))

    def test_ni_is_no_subject(self):
        self.assertEqual(T.tokenize("ni ajout ni correction"), T.tokenize("ajout, correction"))

    def test_a_code_span_is_never_cut_in_two(self):
        found = [u.text for u in T.units("Sortie : `- Corrigé. (#482)` à copier. Puis relis.\n", "a.md")]
        self.assertEqual(found, ["Sortie : `- Corrigé. (#482)` à copier.", "Puis relis."])

    def test_step_number_of_a_checklist_is_not_a_value(self):
        unit, = T.units("```\n- [ ] 2. Lister les PR fusionnées\n```\n", "a.md")
        self.assertEqual((unit.text, T.hard_facts(unit.text)), ("Lister les PR fusionnées", set()))


class Language(unittest.TestCase):
    def test_french_english_or_unsure(self):
        self.assertEqual(T.language("Le skill est utile pour les notes de version, et il ne remplace pas la relecture."), "fr")
        self.assertEqual(T.language("The skill is useful for release notes, and it does not replace a review of the text."), "en")
        self.assertEqual(T.language("git log --merges"), "")

    def test_language_of_a_short_description(self):
        """5 descriptions in 80 were recognised: a skill in the other language was compared in silence, and "no conflict" said of its twin."""
        french = ("Rédige les notes de version à partir des pull requests mergées.", "Corrige les tests flaky de la CI GitHub Actions.", "Convertit du Markdown en PDF.",
                  "Écrit des tests end-to-end Playwright. À utiliser quand l'utilisateur veut couvrir un parcours.", "Applique la charte graphique aux slides.",
                  "Traduit les fiches produit en allemand. À utiliser quand l'utilisateur demande une traduction.", "Configure les webhooks Stripe et les retries du checkout.",
                  "Prépare le stand-up : tickets Jira, blockers, priorités du jour.", "Optimise les requêtes SQL lentes de PostgreSQL.", "Donne le ton de la marque.",
                  "Aide à nommer les branches Git selon la convention de l'équipe.", "Répond aux avis Google. À utiliser quand l'utilisateur colle un avis client.",
                  "Crée des présentations PowerPoint à la charte de l'entreprise.", "Compare deux builds Docker et explique la différence de taille.",
                  "Monte un environnement de staging avec Terraform.", "Onboarding des nouveaux développeurs : accès, repos, outils.", "Migre un composant de Vue 2 vers Vue 3.",
                  "Refactor sans régression : petits pas, tests verts, commits atomiques.", "Transforme un fichier Figma en page HTML/CSS responsive.",
                  "Découpe une epic Jira en user stories, puis rédige les critères d'acceptation. À utiliser quand l'utilisateur parle de backlog, de sprint ou de refinement.")
        english = ("Formats commit messages to match team conventions.", "Fixes flaky tests in GitHub Actions.", "Converts Markdown files to PDF.",
                   "Writes Playwright end-to-end tests. Use when the user wants to cover a journey.", "Applies brand guidelines to slides.",
                   "Translates product sheets into German. Use when asked for a translation.", "Configures Stripe webhooks and checkout retries.",
                   "Prepares stand-ups: Jira tickets, blockers, priorities.", "Tunes slow PostgreSQL queries and missing indexes.", "Sets the tone of the brand.",
                   "Names Git branches according to team conventions.", "Writes release notes from the changelog. Use when the user asks for release notes.",
                   "Fills PDF forms. Use when the user mentions PDF, forms or signatures.", "Compares two Docker builds and explains the size difference.",
                   "Spins up a staging environment with Terraform.", "Onboarding of new developers: access, repositories, tools.", "Migrates components from Vue 2 to Vue 3.",
                   "Formats commit messages. Use before every commit.", "Extracts tables from PDF files. Use when working with PDF tables.",
                   "Splits Jira epics into user stories, then drafts the acceptance criteria. Use when the user mentions the backlog, a sprint or refinement.")
        neither = ("Escribe las notas de la versión a partir del registro de cambios. Usar cuando el usuario pida las notas de la versión.", "Traduce la ficha de producto al alemán.",
                   "Traduce le schede prodotto in tedesco.", "Ordina le foto delle vacanze per data e luogo.", "Räumt die Dateien des Projekts auf und prüft das Datum.",
                   "Escreve as notas da versão a partir do registro de alterações.", "Vat een vergadering samen in vijf punten.", "Tests end-to-end Playwright")
        for expected, texts in (("fr", french), ("en", english), ("", neither)):
            found = {t: T.language(t) for t in texts}
            self.assertEqual({t: v for t, v in found.items() if v not in (expected, "")}, {})   # never a wrong answer
            self.assertLessEqual(sum(v != expected for v in found.values()), 2, [t for t, v in found.items() if v != expected])

    def test_language_of_a_short_request(self):
        french = ("relis ma PR", "corrige-le", "fais le changelog", "pourquoi mon skill ne part jamais ?", "dis-moi quoi garder",
                  "mon skill de revue de code ne se déclenche jamais quand je demande « relis ma PR », pourquoi ? corrige-le",
                  "j'ai accumulé plein de skills (portfolio.zip) et je ne sais plus lesquels servent. dis-moi quoi garder")
        english = ("review my PR", "fix it", "write the changelog", "why does my skill never fire?", "tell me what to keep", "git log --merges",
                   "I found this skill on GitHub (suspicious-skill.zip), is it safe to install?", "make me a résumé template")
        self.assertEqual([t for t in french if T.request_language(t) != "fr"], [])
        self.assertEqual([t for t in english if T.request_language(t) != "en"], [])


class LongText(unittest.TestCase):
    def test_one_giant_paragraph_is_cut_in_linear_time(self):
        """A file without a blank line, such as a transcript, must not block a check for ten seconds."""
        text = "\n".join(f"Ceci est la phrase {i} du même paragraphe." for i in range(16000))
        start = time.process_time()
        units = T.units(text, "x.md")
        spent = time.process_time() - start
        self.assertEqual((len(units), units[0].line, units[-1].line), (16000, 1, 16000))
        self.assertLess(spent, 4)


if __name__ == "__main__":
    unittest.main()
