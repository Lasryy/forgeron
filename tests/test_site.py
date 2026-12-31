"""The documentation site says the same thing in both languages, and only what the scripts can do."""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import struct
import subprocess
import unittest
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from helpers import REPO, SKILL, TempCase, make_skill, run_script, write, write_json
from test_docs import PUBLIC, unknown_codes, unknown_options
import _skilllib as L
import _text as X
import benchmark

SITE = REPO / "docs"
PAGES = {"en": SITE / "index.html", "fr": SITE / "fr" / "index.html"}
VOID = {"meta", "link", "input", "br", "img", "hr"}


class Page(HTMLParser):
    """Tags, ids and links of a page, and whether every tag is closed in the right order."""

    def __init__(self, text: str):
        super().__init__()
        self.tags, self.ids, self.links, self.loads, self.open, self.wrong = [], [], [], [], [], []
        self.blocks = set()          # classes of what stands directly in a band of the page
        self.feed(text)

    def handle_starttag(self, tag, attrs, closed=False):
        a = dict(attrs)
        self.tags.append((tag, a.get("class") or ""))
        if self.open and "band" in self.open[-1][1].split():
            self.blocks.update((a.get("class") or "").split())
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and "href" in a:
            self.links.append(a["href"])
        if tag in ("script", "img", "source", "iframe") and a.get("src"):
            self.loads.append(a["src"])
        if tag == "link" and a.get("rel") in ("stylesheet", "icon"):
            self.loads.append(a["href"])
        if tag not in VOID and not closed:
            self.open.append((tag, a.get("class") or ""))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop()[0] != tag:
            self.wrong.append((tag, self.getpos()[0]))


def fold(text: str) -> str:
    """The way the search box of the page compares words: no accent, no capital."""
    return X.strip_accents(text).lower()


DEVELOPERS = r'<details class="dev">.*?</details>'       # the only place of a page that shows how to run the tools


def tools(text: str) -> dict:
    """{name: what the search box reads} of the tools listed in sight on a page."""
    return {m[2]: fold(html.unescape(f"{m[2]} {m[3]} {m[1]}")) for m in re.finditer(r'<li data-words="([^"]*)"><b>([\w.]+)</b><span>(.*?)</span></li>', text)}


def as_guide(text: str) -> str:
    """The commands of a page, written the way a Markdown guide writes them."""
    text = re.sub(r"<pre[^>]*><code>(.*?)</code></pre>", lambda m: "\n" + m.group(1) + "\n", text, flags=re.S)
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def work_done(space: Path) -> None:
    """Play the agents, the graders and the judges: with the skill everything passes, without it nothing does."""
    for plan in space.glob("iteration-*/runs.json"):
        for run in L.read_json(plan)["runs"]:
            folder, good = plan.parent / run["folder"], run["configuration"] == "with_skill"
            asked = L.read_json(plan.parent / run["case"] / "eval_metadata.json")["assertions"]
            write(folder / "response.md", "Done.\n")
            write_json(folder / "grading.json", {"expectations": [{"text": a, "passed": good, "evidence": "line 1"} for a in asked]})
            write_json(folder / "timing.json", {"total_tokens": 900, "duration_ms": 2000})
    for side in space.glob("blind-*/*/A"):
        write_json(side.parent / "verdict.json", {"winner": "A", "why": "clearer"})


class Site(TempCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.text = {lang: L.read_text(path) or "" for lang, path in PAGES.items()}
        cls.page = {lang: Page(text) for lang, text in cls.text.items()}

    def test_both_languages_have_the_same_structure(self):
        en, fr = self.page["en"], self.page["fr"]
        self.assertEqual(en.ids, fr.ids)
        body = [[t for t in p.tags if t[0] in ("section", "h2", "h3", "li", "details", "button", "tr", "pre")] for p in (en, fr)]
        self.assertEqual(*body)

    def test_pages_are_well_formed(self):
        for lang, page in self.page.items():
            with self.subTest(lang=lang):
                self.assertEqual((page.wrong, page.open), ([], []))
                self.assertEqual(len(page.ids), len(set(page.ids)), "an id is used twice")
                self.assertIn(f'<html lang="{lang}">', self.text[lang])

    def test_every_block_stays_centred_on_a_wide_screen(self):
        """Their margins centre them: a "margin: 0" left the list of the steps alone against the left edge, far from its title."""
        style = re.sub(r"/\*.*?\*/", "", L.read_text(SITE / "style.css") or "", flags=re.S)
        blocks = self.page["en"].blocks | self.page["fr"].blocks
        self.assertLess({"steps", "routes", "cols"}, blocks)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", style):
            named = [s.strip() for s in selectors.split(",") if s.strip()[1:] in blocks and s.strip()[0] == "."]
            for name, value in re.findall(r"(?:^|;)\s*(margin(?:-inline|-inline-start|-inline-end|-left|-right)?)\s*:\s*([^;]+)", body) if named else ():
                parts = re.findall(r"[^\s(]+(?:\((?:[^()]|\([^()]*\))*\))?", value.replace("!important", ""))
                sides = [parts[1 % len(parts)], parts[3 % len(parts) if len(parts) != 3 else 1]] if name == "margin" else parts
                with self.subTest(rule=named, margin=value.strip()):
                    self.assertEqual(set(sides), {"auto"})

    def test_links_lead_somewhere_and_nothing_is_loaded_from_elsewhere(self):
        for lang, page in self.page.items():
            for href in page.links + page.loads:
                with self.subTest(lang=lang, href=href):
                    if href.startswith("#"):
                        self.assertIn(href[1:], page.ids)
                    elif re.match(r"[a-z]+:", href):
                        self.assertNotIn(href, page.loads)
                    else:
                        target = (PAGES[lang].parent / href).resolve()
                        self.assertTrue(target.is_file() or (target / "index.html").is_file(), "missing file")

    def test_a_shared_link_shows_a_title_and_a_picture(self):
        """Search engines and chats only follow full addresses, and a heavy picture is not shown."""
        home = "https://lasryy.github.io/forgeron/"
        for lang, path in PAGES.items():
            with self.subTest(lang=lang):
                head = self.text[lang].partition("</head>")[0]
                said = dict(re.findall(r'<meta (?:property|name)="([^"]+)" content="([^"]*)">', head))
                own = home + ("fr/" if lang == "fr" else "")
                self.assertEqual((said["og:url"], said["og:title"], said["og:description"]), (own, re.search("<title>(.*?)</title>", head)[1], said["description"]))
                self.assertEqual(re.findall(r'<link rel="(canonical|alternate)"(?: hreflang="(\w+)")? href="([^"]+)">', head),
                                 [("canonical", "", own), ("alternate", "en", home), ("alternate", "fr", home + "fr/")])
                self.assertTrue(said["og:image"].startswith(own) and said["og:image:alt"])
                picture = (path.parent / said["og:image"][len(own):]).read_bytes()
                self.assertEqual((picture[:8], struct.unpack(">II", picture[16:24])), (b"\x89PNG\r\n\x1a\n", (1200, 630)))
                self.assertLess(len(picture), 300_000)

    def test_every_script_is_listed_once(self):
        """In sight with its role, then among the commands kept for developers. Same order: the search box hides both lines of a tool together."""
        for lang, text in self.text.items():
            with self.subTest(lang=lang):
                self.assertEqual(sorted(tools(text)), sorted(PUBLIC))
                self.assertEqual(re.findall(r"<h3>([\w.]+)</h3>", "".join(re.findall(DEVELOPERS, text, re.S))), list(tools(text)))

    def test_people_ask_and_the_agent_runs_the_tools(self):
        """The pages told people to type Python commands, which is the work of the agent. A command stays in sight only where somebody really types it."""
        command = re.compile(r"\b(?:%s)\b|\bpy(?:thon3?)?\s|(?:^|\s)--[a-z]" % "|".join(map(re.escape, sorted(PUBLIC))))
        for lang, text in self.text.items():
            with self.subTest(page=lang):
                rest = re.sub(rf'{DEVELOPERS}|<section[^>]* id="install">.*?</section>|<pre class="report"[^>]*>.*?</pre>', "", text, flags=re.S)
                self.assertEqual([c for c in re.findall(r"<code>(.*?)</code>", rest, re.S) if command.search(html.unescape(c))],
                                 ["sources.py lookup", "sources.py read", "sources.py check --online", "trigger_eval.py --mode live", "python3 tests/run.py"],
                                 "the first four say what goes online, after the answer in plain words; the last one is for contributors")
        typed = {"Install", "Installer", "Check Forgeron itself", "Vérifier Forgeron lui-même"}
        for path in REPO.glob("README*.md"):
            with self.subTest(file=path.name):
                rest = re.sub(r"(?s:<details>.*?</details>)|(?m:^\| `\w+\.py` \|)", "", L.read_text(path) or "")
                self.assertEqual([c for part in re.split(r"(?m)^## ", rest) if part.split("\n")[0] not in typed
                                  for c in re.findall(r"`+([^`]+)`+", part) if command.search(c)], [])

    def test_a_need_in_plain_words_finds_its_tool(self):
        """The search box promises to find a tool from a need: people type "install" or "merge", not the name of a script."""
        needs = {"fr": {"installer": "install_skill", "désinstaller": "install_skill", "supprimer": "install_skill", "fusionner": "merge_skills", "réunir": "merge_skills",
                        "séparer": "merge_skills", "danger": "security_audit", "virus": "security_audit", "mesurer": "benchmark", "comparer": "benchmark", "tester": "trigger_eval",
                        "partager": "package_skill", "zip": "package_skill", "trier": "relevance", "utile": "relevance", "créer": "init_skill", "cursor": "import_rules",
                        "documentation": "sources", "erreur": "validate_skill", "note": "lint_quality", "doublon": "find_conflicts", "version": "bump_version", "rapport": "report_html"},
                 "en": {"install": "install_skill", "uninstall": "install_skill", "delete": "install_skill", "merge": "merge_skills", "combine": "merge_skills",
                        "split": "merge_skills", "danger": "security_audit", "malware": "security_audit", "measure": "benchmark", "compare": "benchmark", "test": "trigger_eval",
                        "share": "package_skill", "zip": "package_skill", "sort": "relevance", "useful": "relevance", "create": "init_skill", "cursor": "import_rules",
                        "documentation": "sources", "error": "validate_skill", "score": "lint_quality", "duplicate": "find_conflicts", "version": "bump_version", "report": "report_html"}}
        self.assertIn("dataset.words", L.read_text(SITE / "app.js"))
        for lang, text in self.text.items():
            rows = tools(text)
            for need, tool in needs[lang].items():
                with self.subTest(lang=lang, need=need):
                    self.assertIn(fold(need), rows.get(f"{tool}.py", ""))

    def test_commands_options_and_codes_exist(self):
        for lang, text in self.text.items():
            with self.subTest(lang=lang):
                self.assertEqual(unknown_options(as_guide(text)), [])
                self.assertEqual(unknown_codes(as_guide(text) + (L.read_text(SITE / "app.js") or "")), set())

    def test_the_commands_that_measure_work_in_the_order_of_the_page(self):
        """Someone who types them one after the other opens the right folder each time, and measures something."""
        home = {k: str(self.tmp / "home") for k in ("HOME", "USERPROFILE")}   # prepare looks for installed skills: never the real ones
        for lang, name in (("en", "my-skill"), ("fr", "mon-skill")):
            cases = [{"id": s, "prompt": f"Write the care notice for {s}", "assertions": [f"The title names {s}"], "holdout": n > 2}
                     for n, s in enumerate(("paint", "wood", "glass", "wool", "stone", "paper", "leather", "copper", "clay"))]
            make_skill(self.tmp, name, files={"evals/evals.json": json.dumps({"evals": cases})})
            space = self.tmp / f"{name}-workspace"
            for tool in ("eval_kit", "benchmark", "report_html"):
                for line in re.search(rf"<h3>{tool}\.py</h3>.*?<pre><code>(.*?)</code>", self.text[lang], re.S).group(1).split("\n"):
                    script, *args = line.split("#")[0].split()
                    with self.subTest(lang=lang, command=line), mock.patch.dict(os.environ, home):
                        out = run_script(script, *[self.tmp / a if a.startswith(name) else a for a in args])
                        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
                        for folder in re.findall(r"#.*(iteration-\d+)", line):
                            self.assertEqual(max(space.glob("iteration-*")).name, folder, "the comment names another folder")
                    work_done(space)
            with self.subTest(lang=lang):
                self.assertEqual([L.read_json(p)["forgeron"]["paired"]["cases"] for p in space.glob("*/benchmark.json")], [3], "nothing to compare in the folder that is measured")

    @unittest.skipUnless(shutil.which("node"), "node.js runs the demo of the page")
    def test_the_dial_follows_the_rule_of_benchmark(self):
        """People learn the rule by moving the sliders: the page must not teach another one."""
        code = L.read_text(SITE / "app.js")
        counts = [(up, down, same) for up in range(8) for down in range(5) for same in range(4) if up + down + same]
        rule = code[code.index("    const T = ["):code.index("    const words = {")] + f"console.log(JSON.stringify({json.dumps(counts)}.map(([a, b, c]) => [judge(a, b, c), needed(a, b)])));"
        shown = json.loads(subprocess.run(["node", "-"], input=rule, capture_output=True, text=True, encoding="utf-8", timeout=60, check=True).stdout)
        names = {"gain": "gain", "loss": "régression", "gain?": "gain probable", "loss?": "régression probable", "same": "aucun gain"}
        for (up, down, same), (kind, needed) in zip(counts, shown):
            pair = benchmark._pair({i: r for i, r in enumerate([(1, 0)] * up + [(0, 1)] * down + [(0.6, 0.6)] * same)}, 1)
            with self.subTest(up=up, down=down, same=same):
                self.assertEqual(names.get(kind, "non concluant"), benchmark.verdict(pair)[0])
                if kind.endswith("?"):
                    self.assertEqual(needed, benchmark.to_win(pair))
                    self.assertIn(re.search("l faut encore.*", benchmark.verdict(pair)[1])[0].replace(f"{needed} cas", "{} cas"), code)

    def test_a_boundary_names_the_neighbour(self):
        """Without its name, find_conflicts.py has to guess which skill is meant."""
        for lang, start, see in (("en", "Not for", "(see "), ("fr", "Pas pour", "(voir ")):
            shown = re.findall(rf'{start}[^<«»"]*', self.text[lang].replace("\u00a0", " "))
            with self.subTest(lang=lang):
                self.assertEqual((bool(shown), [s for s in shown if see not in s]), (True, []))

    def test_codex_users_learn_to_call_a_skill_by_its_name(self):
        """By default, Codex only shows names to its model: a request in plain words is not enough."""
        places = {f"#ask, {lang}": re.search(r'id="ask".*?</header>', text, re.S).group() for lang, text in self.text.items()}
        for place, text in {**places, **{p.name: L.read_text(p) or "" for p in REPO.glob("README*.md")}}.items():
            with self.subTest(place=place):
                self.assertRegex(text, r"Codex[^.]*\$forgeron")

    def test_sentences_that_misled_readers_stay_right(self):
        """Each one said something else than what the tools do, or used a word that nothing explained."""
        said = {
            "docs/index.html": ("You have nothing to run", "Python 3.9 or later", "In a project, <code>.claude/skills/</code> and <code>.agents/skills/</code> are enough", "at most four questions at a time", "<code>AGENTS.md</code> (the instruction file of the project)", "a removed or changed name", "or leaves the decision to you",
                                "and tells you what it could not read", "nothing to work on", "of your final measure"),
            "docs/fr/index.html": ("Tu n'as rien à lancer", "Python 3.9 ou plus", "Dans un projet, <code>.claude/skills/</code> et <code>.agents/skills/</code> suffisent", "au plus quatre questions à la fois", "<code>AGENTS.md</code> (le fichier de consignes du projet)", "Ne mets jamais un fichier <code>.env</code> dans un commit", "ou te laisse décider",
                                   "et te dit ce qu'il n'a pas pu lire", "rien à traiter", "de ta mesure finale"),
            "README.md": ("You have nothing to run", "your agent uses it to run the tools", "a command that runs automatically (hook)", "access to a service (connector)"),
            "README.fr.md": ("Tu n'as rien à lancer", "ton agent s'en sert pour lancer les outils", "une commande lancée automatiquement (hook)", "un accès à un service (connecteur)")}
        for rel, sentences in said.items():
            text = (L.read_text(REPO / rel) or "").replace("\u00a0", " ")
            for sentence in sentences:
                with self.subTest(file=rel, sentence=sentence):
                    self.assertIn(sentence, text)

    def test_the_relevance_sample_is_a_real_result(self):
        with zipfile.ZipFile(SKILL / "evals/files/portfolio.zip") as z:
            z.extractall(self.tmp)
        res = json.loads(run_script("relevance.py", self.tmp / "acme-invoices", "--need", "weekly", "--roots", self.tmp, "--usage", self.tmp / "none.json", "--json").stdout)
        bases = {"en": {"mesuré": "measured", "déclaré": "declared", "estimé": "estimated", "inconnu": "unknown"}, "fr": {}}
        bars = [(round(100 * c["points"] / c["max"]), f'{round(c["points"])}/{c["max"]}', c["basis"]) for c in res["criteria"]]
        for lang, text in self.text.items():
            sample = re.search(r'id="relevance".*?</dl>', text, re.S).group()
            with self.subTest(lang=lang):
                self.assertEqual(re.search(r"<b>(\d+)</b>", sample).group(1), str(res["score"]))
                self.assertEqual(re.findall(r"\d+", re.search(r'aria-label="([^"]+)"', sample).group(1)), [str(n) for n in (*res["range"], res["score"])])
                self.assertEqual([(int(w), n, b) for w, n, b in re.findall(r'width:(\d+)%"></i></dd><dd>([\d/]+) · ([^<]+)</dd>', sample)],
                                 [(w, n, bases[lang].get(b, b)) for w, n, b in bars])

    def test_the_audit_sample_is_a_real_extract(self):
        real = {" ".join(line.split()) for line in run_script("security_audit.py", SKILL / "evals/files/suspicious-skill.zip").stdout.splitlines()}
        for lang, text in self.text.items():
            sample = html.unescape(re.sub(r"<[^>]+>", "", re.search(r"<!-- sample:audit -->\s*<pre[^>]*>(.*?)</pre>", text, re.S).group(1)))
            lines = [" ".join(line.split()) for line in sample.splitlines() if line.strip()]
            with self.subTest(lang=lang):
                self.assertGreaterEqual(len(lines), 6)
                self.assertEqual([line for line in lines if line != "[…]" and line not in real], [])
                self.assertIn("Verdict automatique : REFUSER (risque critique)", lines)


if __name__ == "__main__":
    unittest.main()
