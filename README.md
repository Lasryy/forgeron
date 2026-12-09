<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/forgeron-logo-dark.svg">
    <img src=".github/assets/forgeron-logo.svg" alt="forgeron" width="440">
  </picture>
</p>

<p align="center">
  <strong>The skill that forges Agent Skills.</strong><br>
  Create, test, audit and package <code>SKILL.md</code> skills for Claude Code, Codex, Gemini CLI and Cursor.
</p>

<p align="center">
  <img alt="Version 1.0.0" src="https://img.shields.io/badge/version-1.0.0-E8590C?style=flat-square">
  <img alt="License MIT" src="https://img.shields.io/badge/license-MIT-1D1B18?style=flat-square">
  <img alt="Python 3.9+, standard library only" src="https://img.shields.io/badge/python-3.9%2B%20%C2%B7%20stdlib%20only-1D1B18?style=flat-square">
  <img alt="Quality 98/100" src="https://img.shields.io/badge/self--lint-98%2F100-E8590C?style=flat-square">
</p>

<p align="center">
  <b>English</b> · <a href="README.fr.md">Français</a>
  <br><br>
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-what-it-does">What it does</a> ·
  <a href="#-what-happens-when-you-ask-for-a-skill">Step by step</a> ·
  <a href="#-just-ask">Just ask</a> ·
  <a href="#️-how-to-ask-for-a-skill">How to ask</a> ·
  <a href="#-the-toolbox">Toolbox</a> ·
  <a href="#-how-it-compares">Comparison</a> ·
  <a href="#-sources">Sources</a>
</p>

---

Most skills fail quietly: they never trigger, trigger on everything, or were written from the model's memory instead of real expertise. **forgeron** runs the whole lifecycle of a skill, from *"is a skill even the right tool?"* to a tested, audited, versioned `.skill` archive. Every step is checked by a bundled script, and none of them needs a dependency.

> [!NOTE]
> The skill's own instructions are written in French. It triggers on **English and French** requests, and it writes each new skill in the language of that skill's users.

## ⚡ Quick start

```bash
git clone --depth 1 https://github.com/Lasryy/forgeron.git
cp -r forgeron/forgeron ~/.claude/skills/
```

Then, in Claude Code, ask *"create a skill that writes our release notes"*. Run `/skills` to check that it is loaded.

<details>
<summary><b>Codex</b></summary>

```bash
mkdir -p ~/.agents/skills && cp -r forgeron/forgeron ~/.agents/skills/
```
Call it explicitly with `$forgeron`.
</details>

<details>
<summary><b>Gemini CLI</b></summary>

```bash
gemini skills install forgeron/forgeron
```
Or copy the folder into `~/.agents/skills/`, then run `/skills reload` in the session.
</details>

<details>
<summary><b>Cursor</b></summary>

```bash
mkdir -p ~/.cursor/skills && cp -r forgeron/forgeron ~/.cursor/skills/
```
Cursor also reads `~/.agents/skills/` and `.claude/skills/`.
</details>

<details>
<summary><b>One copy for all four agents</b></summary>

Put it in `.agents/skills/`, which Codex, Gemini CLI and Cursor all read, then link it for Claude Code:
```bash
mkdir -p .agents/skills .claude/skills
cp -r forgeron/forgeron .agents/skills/
ln -s "$PWD/.agents/skills/forgeron" .claude/skills/forgeron
```
</details>

<details>
<summary><b>claude.ai, the API, or an offline install</b></summary>

Download [`forgeron.skill`](https://github.com/Lasryy/forgeron/releases/latest/download/forgeron.skill) from the [latest release](https://github.com/Lasryy/forgeron/releases/latest) (36 files, 106 KB). On claude.ai, go to *Customize → Skills → Upload*. The frontmatter uses only the six standard fields, so it is accepted everywhere. The scripts never need the network.
```bash
curl -LO https://github.com/Lasryy/forgeron/releases/latest/download/forgeron.skill
unzip forgeron.skill -d ~/.claude/skills
```
</details>

## 🔨 What it does

```mermaid
flowchart TB
    subgraph r1 [" "]
        direction LR
        Q{"Skill or<br>something else?"} -->|skill| A[Frame] --> B[Create from<br>one of 7 templates] --> C[Validate<br>& lint /100]
    end
    subgraph r2 [" "]
        direction LR
        D[Evals with vs.<br>without the skill] --> E[Trigger tests<br>& conflicts] --> F[Version<br>& package] -. later .-> G[Improve · merge<br>split · retire]
    end
    r1 --> r2
    style r1 fill:none,stroke:none
    style r2 fill:none,stroke:none
```

If a hook, an MCP connector, a `CLAUDE.md` line or a subagent fits better than a skill, forgeron says so before building anything.

forgeron picks one of five routes from what you ask:

| Route | When |
|---|---|
| **A · Create** | A new skill, or *"make a skill out of what we just did"* |
| **B · Improve** | Fix, extend or shorten an existing skill, with non-regression checks |
| **C · Audit** | Check a third-party skill **before** installing it, without running its code |
| **D · Merge or split** | Two skills overlap, or one does too much |
| **E · Diagnose** | A skill never triggers, or triggers on everything |

## 🔬 What happens when you ask for a skill

forgeron doesn't just write a `SKILL.md`. It proves the skill is worth having, in 11 steps it shows you as a checklist:

1. **Frame**: goal, the words that should trigger it, inputs and outputs, real examples, target agents. If the workflow is already in the conversation, it extracts it and only asks about the gaps.
2. **Check the mechanism**: if a hook, a `CLAUDE.md` line, an MCP connector or a subagent fits better, it says so and stops there.
3. **Design**: picks one of 7 skill types and decides what goes in `SKILL.md`, in references, scripts or templates.
4. **Scaffold** the folder from the matching template.
5. **Evals first**: writes 3 to 5 realistic scenarios plus an edge case, and runs some of them on the agent **without** the skill. Only the failures it sees justify content in the skill.
6. **Write** the description and the instructions.
7. **Validate** until there are 0 errors (frontmatter, lengths, links, orphan files, encoding…).
8. **Test with and without the skill**: each eval runs in a fresh context, both ways, and is graded with evidence. If the skill doesn't beat the baseline, it iterates.
9. **Test triggering**: about 20 queries, half that should fire the skill, half *near-misses* that look similar but shouldn't, in every language the users speak. Plus a check for clashes with skills you already have installed.
10. **Quality and security gate**: at least 80/100 on the published rubric, no critical or high security finding.
11. **Ship**: version number, CHANGELOG, `.skill` archive, install for your agents.

The other routes follow the same idea:
- **Improve**: snapshot the old version, show you the diff before applying it, then rerun the evals old vs. new. A test that used to pass must not fail.
- **Audit**: scan a third-party skill *without running it*, read every script, then give a verdict (install / fix first / refuse) with `file:line` evidence.
- **Diagnose**: walk through the usual causes in order: invalid YAML, disabled invocation, missing user words in the description, too many skills installed, another skill catching the request.

## 💬 Just ask

| You say | forgeron |
|---|---|
| *"Create a skill that writes our meeting minutes in our house format"* | A · interviews you, picks a template, builds and tests it |
| *"Make a skill out of what we just did"* | A · extracts the workflow from the conversation |
| *"Turn our on-call runbook into a skill for Codex and Cursor"* | A · portable layout for several agents |
| *"My release-notes skill fires on everything"* | B + E · rewrites the description, re-tests triggers |
| *"I found this skill on GitHub, is it safe to install?"* | C · offline security audit, archives included |
| *"docx-writer and word-docs do the same thing, should we merge them?"* | D · overlap report, then merge plan |
| *"My pdf skill never triggers, why?"* | E · trigger evals with near-miss queries |
| *"Bump my skill's version and package it for claude.ai"* | B · semver + CHANGELOG, then `.skill` |

## ✍️ How to ask for a skill

**Keep the prompt short, but bring real material.** forgeron runs the interview itself (at most 4 questions at a time, never one your message or files already answer), then chooses the structure, writes and tests the description, validates and packages. What it can't invent is your know-how: a skill written from the model's memory does worse than no skill at all.

| Worth giving | Not worth writing |
|---|---|
| 2–3 **real examples** of a good result | Long descriptions of the format |
| The **mistakes** the agent makes today without the skill | *"Be rigorous and professional"* |
| Your **house rules**: always do this, never do that | Things any agent already knows |
| Files, templates or scripts you already use | |

**The easiest way:** do the task once with the agent, correct it along the way, then say *"make a skill out of what we just did"*. Your corrections become the skill.

**Otherwise, four lines are enough:** what, examples, what goes wrong today, which agents.

```text
Create a skill that writes our release notes from the commits.
Here are 2 release notes we published and liked: [paste them or point to the files].
Without a skill, the agent lists every technical commit instead of what changes for users.
It's for Claude Code and Cursor.
```

Then answer its questions and review its test results: that is where being precise pays off.

## 🧰 The toolbox

Nine Python scripts. They need only the standard library, run under `python3 -I`, and support `--json` and distinct exit codes, so they also fit CI.

| Script | What it checks or does | Exit codes |
|---|---|---|
| `init_skill.py` | Scaffolds a skill from a type template | 0 ok · 1 refused |
| `validate_skill.py` | Frontmatter, lengths, names, links, anchors, orphans, encoding, nested `SKILL.md` | 0 ok · 1 errors · 3 warnings (`--strict`) |
| `lint_quality.py` | Score out of 100 on 10 published criteria | 0 ≥ threshold · 1 below |
| `security_audit.py` | Network, deletion, exfiltration, secrets, prompt injection, hidden Unicode, zip-slip | 0 safe · 1 high · 4 critical |
| `find_conflicts.py` | Duplicate names and overlapping descriptions across installed skills | 0 none · 1 conflicts |
| `trigger_eval.py` | Trigger rate, false positives and negatives (live, static or report mode) | 0 pass · 1 failures |
| `benchmark.py` | Aggregates `grading.json` runs with vs. without the skill | 0 ok · 3 nothing found |
| `bump_version.py` | Semver bump + CHANGELOG entry | 0 ok · 1 refused |
| `package_skill.py` | Validates, then builds a reproducible `.skill` / `.zip` | 0 ok · 1 invalid |

```bash
python3 forgeron/scripts/validate_skill.py path/to/skill
python3 forgeron/scripts/lint_quality.py path/to/skill --min 80
python3 forgeron/scripts/security_audit.py downloaded-skill.skill
python3 forgeron/scripts/find_conflicts.py
```

## 📊 How it compares

| Need | Anthropic | OpenAI | superpowers | agent-skill-creator | tessl | **forgeron** |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Guided, adaptive creation | ✓ | partial | ✓ | ✓ | — | **✓** |
| *"Skill or another mechanism?"* | — | — | — | — | — | **✓** |
| Templates per skill type | — | — | — | partial | — | **7** |
| Full validator (links, anchors, orphans, nesting…) | minimal | minimal | — | partial | online | **offline** |
| Quality score with a published rubric | — | — | — | — | opaque | **✓** |
| Security audit of third-party skills | — | — | — | ✓ | online | **offline** |
| Evals with vs. without the skill | ✓ | — | method | — | — | **✓** |
| Trigger tests with near-misses, 60/40 split | Claude Code | — | — | — | — | **3 modes** |
| Conflicts between installed skills | — | — | — | — | — | **✓** |
| Claude Code · Codex · Gemini CLI · Cursor | Claude | Codex | ✓ | ✓ | — | **✓** |
| Maintenance: non-regression, merge/split, semver | partial | — | — | — | — | **✓** |
| Zero dependencies | PyYAML | PyYAML | n/a | — | account | **✓** |
| Concise `SKILL.md` that follows its own rules | 485 lines | 368 lines | ✓ | ~50 KB | n/a | **251 lines · 98/100** |

Anthropic's skill-creator is still the reference for subagent-based evaluation, with its HTML viewer and blind comparator. forgeron follows the same protocol but has no viewer.

## 🗂 What's inside

```
forgeron/
├── SKILL.md             the workflow: 5 routes, rules, pitfalls, examples
├── references/          loaded only when needed: spec, best practices, evaluation, security…
├── assets/templates/    7 skill-type templates + evals and trigger-query templates
├── scripts/             the 9 stdlib-only tools above
├── evals/               forgeron's own test cases (left out of the .skill archive)
├── CHANGELOG.md
└── LICENSE.txt
```

forgeron passes its own checks. Run them yourself:
```bash
python3 forgeron/scripts/validate_skill.py forgeron --strict        # 0 errors, 0 warnings
python3 forgeron/scripts/lint_quality.py forgeron                   # 98/100
python3 forgeron/scripts/security_audit.py forgeron --honor-suppressions   # 0 findings
```

## 📚 Sources

<details>
<summary>Official docs, open standard, other agents, community research</summary>

**Anthropic**
- [Agent Skills — Overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview) · [Best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) · [Skills for enterprise](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise) · [Skills API guide](https://platform.claude.com/docs/en/build-with-claude/skills-guide)
- [Claude Code skills](https://code.claude.com/docs/en/skills) · [Engineering blog post](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills)
- Support: [Using skills](https://support.claude.com/en/articles/12512180-using-skills-in-claude) · [Creating custom skills](https://support.claude.com/en/articles/12512198-creating-custom-skills)
- [anthropics/skills](https://github.com/anthropics/skills) (skill-creator and its scripts)

**Open standard**
- [agentskills.io/specification](https://agentskills.io/specification), with its pages on best practices, descriptions, evaluation and scripts
- [skills-ref](https://github.com/agentskills/agentskills/tree/main/skills-ref)

**Other agents**
- [Codex skills](https://developers.openai.com/codex/skills) · [openai/skills](https://github.com/openai/skills)
- [Gemini CLI skills](https://geminicli.com/docs/cli/skills/) · [Cursor skills](https://cursor.com/docs/skills)

**Community and research**
- [superpowers writing-skills](https://github.com/obra/superpowers/tree/main/skills/writing-skills) · [agent-skill-creator](https://github.com/FrancyJGLisboa/agent-skill-creator)
- Destefanis, arXiv:2607.25032 · *Empirical Study of Agent Skills' Downstream Utility*, arXiv:2610.08875
- Philipp Schmid: [8 tips](https://www.philschmid.de/agent-skills-tips) · [Testing skills](https://www.philschmid.de/testing-skills)
- [Arize — 6 data-backed practices](https://arize.com/blog/how-to-write-effective-ai-agent-skills/) · [tessl review](https://docs.tessl.io/improving-your-skills/reviewing-skills)

</details>

## License

[MIT](LICENSE)
