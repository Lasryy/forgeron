<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/forgeron-logo-dark.svg">
    <img src=".github/assets/forgeron-logo.svg" alt="forgeron" width="440">
  </picture>
</p>

<p align="center">
  <strong>The skill that forges Agent Skills.</strong><br>
  It finds the sources, writes, tests, merges, audits, installs and sorts your skills.
</p>

<p align="center">
  <img alt="Version 2.0.0" src="https://img.shields.io/badge/version-2.0.0-E8590C?style=flat-square">
  <a href="https://github.com/Lasryy/forgeron/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Lasryy/forgeron/tests.yml?style=flat-square&label=tests&color=1D1B18"></a>
  <img alt="Python 3.9+, standard library only" src="https://img.shields.io/badge/python-3.9%2B%20%C2%B7%20stdlib%20only-1D1B18?style=flat-square">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-1D1B18?style=flat-square">
</p>

<p align="center">
  <b>English</b> · <a href="README.fr.md">Français</a><br><br>
  <a href="https://lasryy.github.io/forgeron/"><b>Full documentation</b></a> ·
  <a href="#install">Install</a> ·
  <a href="#just-ask">Just ask</a> ·
  <a href="#what-changes-with-forgeron">What changes</a> ·
  <a href="#the-tools-forgeron-uses-for-you">Tools</a> ·
  <a href="#what-it-does-not-promise">Limits</a> ·
  <a href="forgeron/CHANGELOG.md">Changelog</a>
</p>

---

A skill is a folder of instructions that your agent (Claude Code, Cursor…) opens by itself when a request calls for it. It can fail quietly: it never triggers, it triggers on everything, or it gives wrong instructions, written from memory. **Forgeron** ("blacksmith" in French) looks after your skills from the first idea to the last update, and shows its evidence at every step: where each fact comes from, what the skill really adds, what a merge kept, what an audit could not read.

It works with Claude Code, Codex, Cursor, Gemini CLI, Antigravity, GitHub Copilot, OpenCode and Grok Build, and on claude.ai through an archive. Its own instructions and tool messages are in French; it answers requests **in English and in French**, and writes each skill in the language of its users.

## Install

One method is enough. Except for claude.ai, your machine also needs [Python 3.9 or later](https://www.python.org/downloads/): your agent uses it to run the tools of Forgeron. All you do is ask.

**Claude Code** 2.1.275 or later, inside a session:
```text
/plugin install forgeron --marketplace Lasryy/forgeron
```

**Any agent**, with the `skills` command from skills.sh and Node.js 22.20 or later:
```bash
npx skills add Lasryy/forgeron -g
```
Without `-g`, it is installed for the open project only.

**By hand**, if the other methods do not suit you:
```bash
git clone --depth 1 https://github.com/Lasryy/forgeron.git
cd forgeron
python3 forgeron/scripts/install_skill.py add forgeron --agent claude-code codex cursor
```
On Windows, if `python3` does not answer, use `py -3`.

**claude.ai**: download [`forgeron.skill`](https://github.com/Lasryy/forgeron/releases/latest/download/forgeron.skill), then open *Plugins → Add → Upload plugin* and pick this file. Code execution must be turned on in the settings.

## Just ask

| You say | Forgeron |
|---|---|
| *"Make a skill out of what we just did"* | extracts the steps, your corrections and the formats from the conversation, then asks only about what is missing |
| *"Create a skill to deploy with Terraform the way we do"* | reads your project and the documentation of **your** version, records every source, then writes |
| *"My release-notes skill triggers on everything"* | measures triggering, finds the other skill that gets in the way, rewrites the description |
| *"These two skills do the same thing, merge them"* | compares them, lists the contradictions you must settle, then looks for each original rule in the result |
| *"Is this skill I found online safe?"* | audits it without running anything, and says what it could not read |
| *"I have thirty skills, which ones should I keep?"* | gives one verdict per skill, with the reason and what is missing to be sure |
| *"Does my skill actually help?"* | has the agent work with and without it, grades both, and works out whether the gap is luck |
| *"Turn my Cursor rules into skills"* | separates what deserves a skill from what should stay a rule |

In Codex, start your request with `$forgeron`, or with `$skill-name` for another skill: by default, it only sees the names of skills.

**For a good result, give it real material**: two or three examples you liked, the mistakes the agent makes today, your house rules. The easiest way is to do the task once with the agent, correct it along the way, then say "make a skill out of it".

## What changes with Forgeron

- **Nothing is quietly written from memory.** Every value, command or limit points to a source in `sources.json`, or is marked "to be checked" in the skill itself. Forgeron reads the exact text of the pages, with their limits and conditions. Ask it to check the sources of a skill: it compares every quote with its page, then finds what has aged: pages gone or rewritten, outdated versions, packages that do not exist.
- **It says whether a skill is worth it.** Need, gain, triggering, overlap, cost, freshness: a score with its range, where each criterion is measured, declared, estimated or unknown. When a skill is the wrong shape, it suggests something else: a command that runs automatically (hook), with two models that it adapts to your case, access to a service (connector) or a plain rule.
- **It merges with no hidden loss.** Every original rule, value, file and test is looked for in the result. A dropped rule has a written reason. This check compares words, not meaning: so Forgeron also runs the tests of both originals again, with your consent.
- **It measures before it concludes.** A gain is only announced with at least 6 different cases, kept for the end and never used to fix the skill, and less than a 5% chance of being luck. Otherwise it says "probable gain", "already known" or "inconclusive".
- **It sorts your installed skills**, including those whose description Claude Code dropped without telling you.

## Forgeron, measured with its own tools

A skill that does not start is useless. Forgeron was installed among 34 other skills, then Claude Code was given 78 new requests, once each: 48 that call for it, and 30 neighbouring ones that do not.

| What is counted | Forgeron 1.0 | Forgeron 2.0 |
|---|---|---|
| It starts when it should<br><sub>with Sonnet 5.6</sub> | 25 of 48 | **46 of 48** |
| It starts when it should<br><sub>with Haiku 5.5, a small model</sub> | 4 of 48 | **24 of 48** |

It never started by mistake on the 30 neighbouring requests.

The quality of the work is not proven yet. A first trial of 14 requests, with a working version of 2.0, showed no clear gain with Sonnet 5.6: 108 checks passed out of 113 with Forgeron, and already 104 out of 112 with no skill at all. The measure on new requests is still to be done.

## The tools Forgeron uses for you

You have nothing to run: just ask. The agent picks the tool and answers in plain words.

| Script | Purpose |
|---|---|
| `init_skill.py` | creates a skill from one of 7 templates, in French or English |
| `import_rules.py` | finds what deserves a skill in your rules, commands and `AGENTS.md` |
| `sources.py` | looks for sources, links each fact to its own, spots what has aged |
| `validate_skill.py` | checks format, limits, links and compatibility |
| `lint_quality.py` | scores the writing out of 100 |
| `security_audit.py` | looks for risks in a folder or archive, without running anything |
| `trigger_eval.py` | tests triggering, for free or with real calls |
| `find_conflicts.py` | finds skills that compete for the same requests |
| `eval_kit.py` | prepares runs with and without the skill, and blind judging |
| `benchmark.py` | computes the gain and says whether it is proven |
| `report_html.py` | builds the page to review the results |
| `relevance.py` | judges an idea, a skill, or everything installed |
| `merge_skills.py` | compares, prepares and verifies a merge or a split |
| `bump_version.py` | updates the version and the changelog |
| `package_skill.py` | builds the `.skill` archive |
| `install_skill.py` | installs, lists, removes and restores, for eight agents |

<details>
<summary>For developers: run them yourself, or in continuous integration</summary>

They need Python 3.9 or later, and nothing else to install. Each has a `--help`, and most have a `--json`. Every command is in the [documentation](https://lasryy.github.io/forgeron/#tools).

```bash
python3 forgeron/scripts/relevance.py --installed                # sort your skills
python3 forgeron/scripts/security_audit.py downloaded-skill.zip  # before installing
python3 forgeron/scripts/merge_skills.py compare skill-a skill-b # should they be one?
```

</details>

## What it does not promise

- **The audit does not prove that a skill is safe.** It looks for known signs of danger, and lists what it could not read: you still have to read the skill yourself.
- **A good score does not prove that a skill helps.** Only a comparison with and without it does, for the agent and model you tested.
- **The free triggering test is an approximation.** The real test does run Claude Code, and uses your plan or your credit: Forgeron asks for your consent first.
- **Some steps need a fresh agent** that saw nothing of the work: a subagent, or another session. Without one, Forgeron says so and marks the result as biased.

## Check Forgeron itself

Only if you change Forgeron, or want to check it yourself:

```bash
python3 tests/run.py                                          # every test
python3 forgeron/scripts/validate_skill.py forgeron --strict
python3 forgeron/scripts/sources.py check forgeron
python3 forgeron/scripts/security_audit.py forgeron
```

Its sources are in [`forgeron/sources.json`](forgeron/sources.json), and its own tests in [`forgeron/evals/`](forgeron/evals/).

## License

[MIT](LICENSE)
