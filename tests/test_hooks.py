"""Tests for the models of hooks in assets/hooks/, the ones an agent copies when a skill is not enough."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SKILL, run_script

MODELS = SKILL / "assets" / "hooks"
GUIDE = SKILL / "references" / "hooks.md"
PASS = "{}" + os.linesep


def call(command: str) -> dict:
    """The same command, as each agent describes it to a hook."""
    return {
        "Claude Code": {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "tool_input": {"command": command, "description": "x"}},
        "Codex": {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/w"},
        "Gemini CLI": {"hook_event_name": "BeforeTool", "tool_name": "run_shell_command", "tool_input": {"command": command}},
        "Cursor": {"hook_event_name": "beforeShellExecution", "command": command, "cwd": "/w", "sandbox": False},
        "GitHub Copilot": {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}},
        "GitHub Copilot, camelCase": {"toolName": "bash", "toolArgs": json.dumps({"command": command})},
        "Antigravity": {"hookEventName": "PreToolUse", "toolCall": {"id": "1", "name": "run_command", "args": {"CommandLine": command, "WaitMsBeforeAsync": 5000}}},
    }


class RefuseCommand(unittest.TestCase):
    """assets/hooks/refuse-command.py, started the way an agent starts it."""

    def hook(self, payload, *args):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        done = subprocess.run([sys.executable, str(MODELS / "refuse-command.py"), *args], input=raw, capture_output=True, timeout=60)
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def test_every_agent_is_refused_with_the_reason(self):
        for agent, payload in call("cd app && git push --force origin main").items():
            with self.subTest(agent=agent):
                code, out, err = self.hook(payload)
                self.assertEqual((code, out), (2, ""))   # 2 is the only code that blocks everywhere
                self.assertIn("forc", err)
                self.assertNotIn("Traceback", err)

    def test_other_commands_go_through_with_an_empty_answer(self):
        """Not in silence: with "failClosed", Cursor blocks the command when its hook answers nothing."""
        for command in ("git push origin feature", "git status", "npm test", "echo « déjà vu » 😀", "git push --follow-tags", "git push -u origin fix-f", "git commit -am 'x'", "git commit --amend --no-edit",
                        "git config core.hooksPath .githooks", "git config --local core.hooksPath '.githooks'", "git config core.hooksPath", "git config --get core.hooksPath; ls", "git log -n 5"):
            for agent, payload in call(command).items():
                with self.subTest(agent=agent, command=command):
                    self.assertEqual(self.hook(payload), (0, PASS, ""))

    def test_other_ways_to_write_the_same_command(self):
        for command in ("git -C . push -f", "git push origin +main", "git push --force-with-lease", "git push origin main --force", "GIT_TRACE=1 git push -uf origin main",
                        "git status; git push --force", "git commit --no-verify -m x", "git push --no-verify", "git config core.hooksPath /dev/null", "GIT PUSH --FORCE",
                        "git push \\\n  --force", "git push `\n  --force", "git push -fu origin main", "git push -fq", "git commit -n -m x", "git commit -anm x", "git -c core.hooksPath= push",
                        "git -c core.hooksPath=/dev/null push", "git config --unset core.hooksPath", "git config unset core.hooksPath"):
            with self.subTest(command=command):
                self.assertEqual(self.hook(call(command)["Claude Code"])[0], 2)

    def test_what_it_cannot_read_is_refused(self):
        """A hook that fails lets everything through with most agents: this one never fails in silence."""
        for payload in (b"", b"not json", b"[]", b"null", b'{"tool_name": "Bash"}', b'{"tool_input": {"command": null}}', b"\xff\xfe\x00"):
            with self.subTest(payload=payload):
                code, out, err = self.hook(payload)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.strip())
                self.assertNotIn("Traceback", err)

    def test_rule_written_badly_refuses_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "refuse-command.py"
            text = (MODELS / "refuse-command.py").read_text(encoding="utf-8")
            broken.write_text(re.sub(r"RULES = \(\n.*?\n\)\n", 'RULES = ((r"(git", "x"),)\n', text, count=1, flags=re.S), encoding="utf-8")
            done = subprocess.run([sys.executable, str(broken)], input=json.dumps(call("ls")["Codex"]).encode(), capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 2)
            self.assertNotIn(b"Traceback", done.stderr)

    def test_marks_and_odd_characters_do_not_break_it(self):
        self.assertEqual(self.hook(b"\xef\xbb\xbf" + json.dumps(call("git push -f")["Codex"]).encode())[0], 2)       # PowerShell adds a mark
        self.assertEqual(self.hook(b'{"tool_input": {"command": "echo \\ud800"}}'), (0, PASS, ""))                       # half a character
        self.assertEqual(self.hook('{"tool_input": {"command": "echo é"}}'.encode("latin-1")), (0, PASS, ""))

    def test_answer_as_data_for_the_agent_that_ignores_exit_codes(self):
        code, out, err = self.hook(call("git push --force")["Antigravity"], "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["decision"], "deny")
        self.assertIn("forc", json.loads(out)["reason"])
        self.assertEqual(self.hook(call("git status")["Antigravity"], "--json"), (0, PASS, ""))
        self.assertEqual(json.loads(self.hook(b"not json", "--json")[1])["decision"], "deny")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class PrePush(unittest.TestCase):
    """assets/hooks/pre-push, in a real repository."""

    def git(self, *args):
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
               "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.invalid", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.invalid"}
        return subprocess.run(["git", *args], cwd=self.work, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / "work"
        self.work.mkdir()
        self.git("init", "-q", "--bare", str(Path(tmp.name) / "server.git"))
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("remote", "add", "origin", str(Path(tmp.name) / "server.git"))
        self.git("commit", "-q", "--allow-empty", "-m", "start")
        (self.work / ".githooks").mkdir()
        shutil.copyfile(MODELS / "pre-push", self.work / ".githooks" / "pre-push")
        os.chmod(self.work / ".githooks" / "pre-push", 0o755)
        self.git("config", "core.hooksPath", ".githooks")

    def test_no_push_reaches_the_protected_branch_however_it_is_written(self):
        self.git("config", "alias.envoie", "push origin main")
        self.git("tag", "v1")
        for args in (("push", "origin", "main"), ("push", "origin", "HEAD:main"), ("-C", ".", "push", "origin", "+main"), ("push", "--all", "origin"), ("envoie",),
                     ("push", "origin", "main:feature", "main:refs/heads/main"), ("push", "origin", "v1", "main")):
            with self.subTest(args=args):
                done = self.git(*args)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("main", done.stderr)
        self.assertEqual(self.git("ls-remote", "origin").stdout, "")

    def test_other_branches_and_tags_go_through(self):
        self.git("tag", "v1")
        for args in (("push", "origin", "main:feature"), ("push", "origin", "main:refs/heads/fix/main"), ("push", "origin", "main:maintenance"), ("push", "origin", "v1")):
            with self.subTest(args=args):
                done = self.git(*args)
                self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.git("ls-remote", "origin").stdout.count("refs/"), 4)

    def test_it_can_be_proved_without_sending_anything(self):
        """The way the guide gives, in a clone that is up to date: there, sending HEAD proves nothing."""
        self.assertIn('git push --dry-run origin "$(git commit-tree -p origin/main -m essai \'origin/main^{tree}\'):refs/heads/main"', GUIDE.read_text(encoding="utf-8"))
        self.git("push", "--no-verify", "-u", "origin", "main")
        before = self.git("ls-remote", "origin").stdout
        self.assertEqual(self.git("push", "--dry-run", "origin", "HEAD:main").returncode, 0)
        commit = self.git("commit-tree", "-p", "origin/main", "-m", "essai", "origin/main^{tree}").stdout.strip()
        done = self.git("push", "--dry-run", "origin", f"{commit}:refs/heads/main")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Envoi vers main refusé", done.stderr)
        self.assertEqual(self.git("push", "--dry-run", "origin", "HEAD:essai").returncode, 0)
        self.assertEqual(self.git("ls-remote", "origin").stdout, before)

    def test_a_pattern_protects_a_family_of_branches(self):
        hook = self.work / ".githooks" / "pre-push"
        hook.write_text(hook.read_text(encoding="utf-8").replace('protected="main master"', 'protected="main release/*"'), encoding="utf-8", newline="\n")
        (self.work / "release").mkdir()
        (self.work / "release" / "notes.md").write_text("x", encoding="utf-8")   # the pattern is not for files
        self.assertIn("release/1.0", self.git("push", "origin", "main:refs/heads/release/1.0").stderr)
        self.assertEqual(self.git("push", "origin", "main:refs/heads/fix/release").returncode, 0)
        self.assertNotIn("release/1.0", self.git("ls-remote", "origin").stdout)

    def test_the_way_around_it_is_the_one_the_other_model_refuses(self):
        self.assertEqual(self.git("push", "--no-verify", "origin", "main").returncode, 0)


class Guide(unittest.TestCase):
    """references/hooks.md: what an agent copies from it must be right."""

    def settings(self):
        """{agent: its settings}, as the guide gives them."""
        text = GUIDE.read_text(encoding="utf-8")
        return {name: json.loads(block) for name, block in re.findall(r"^(Claude Code|Codex|Cursor|Gemini CLI|GitHub Copilot|Antigravity)\b[^\n]*:\n\n```json\n(.*?)^```", text, re.M | re.S)}

    def test_settings_refuse_the_command_when_they_are_pasted(self):
        """Each one is put in a project with the model beside it, then started the way its agent does."""
        def handler(found):
            """The entry that holds the command, however deep."""
            if isinstance(found, dict) and "command" in found or isinstance(found, dict) and "bash" in found:
                return found
            return next(filter(None, map(handler, found.values() if isinstance(found, dict) else found)), None) if isinstance(found, (dict, list)) else None
        folders = {"Claude Code": ".claude", "Codex": ".codex", "Cursor": ".cursor", "Gemini CLI": ".gemini", "GitHub Copilot": ".github", "Antigravity": ".agents"}
        given = self.settings()
        self.assertEqual(set(given), set(folders))
        for agent, settings in given.items():
            with self.subTest(agent=agent), tempfile.TemporaryDirectory() as tmp:
                project, entry = Path(tmp).resolve(), handler(settings)
                (project / folders[agent] / "hooks").mkdir(parents=True)
                shutil.copyfile(MODELS / "refuse-command.py", project / folders[agent] / "hooks" / "refuse-command.py")
                line = (entry.get("commandWindows") or entry.get("powershell") if os.name == "nt" else entry.get("bash")) or entry["command"]
                if "args" in entry:
                    line = [sys.executable, *(a.replace("${CLAUDE_PROJECT_DIR}", str(project)) for a in entry["args"])]
                else:
                    self.assertNotRegex(line, r"\$\w")   # a variable of a POSIX shell means nothing to PowerShell or cmd
                    line = re.sub(r"^python3?\b", lambda _: f'"{sys.executable}"', line.replace("$(git rev-parse --show-toplevel)", str(project)))
                payload = json.dumps(call("git push --force")["GitHub Copilot" if agent == "GitHub Copilot" else agent]).encode()
                done = subprocess.run(line, shell="args" not in entry, cwd=project / ".agents" if agent == "Antigravity" else project, input=payload, capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0 if agent == "Antigravity" else 2, done.stderr)
                self.assertIn(b"forc", done.stdout if agent == "Antigravity" else done.stderr)

    def test_settings_do_not_let_a_broken_hook_go_unseen(self):
        given = {name: json.dumps(s) for name, s in self.settings().items()}
        self.assertIn('"onFailure": "block"', given["Claude Code"])
        self.assertIn('"failClosed": true', given["Cursor"])
        self.assertIn('"Bash|PowerShell"', given["Claude Code"])   # Claude Code has two shells on Windows

    def test_models_named_by_the_guide_exist(self):
        text = GUIDE.read_text(encoding="utf-8")
        named = set(re.findall(r"assets/hooks/([\w.-]+\w)", text))
        self.assertEqual(named, {p.name for p in MODELS.iterdir()})

    def test_idea_that_needs_a_hook_leads_to_the_models(self):
        """A small model wrote its hook from memory, with an interpreter that is missing here: the tool says where to start."""
        with tempfile.TemporaryDirectory() as empty:
            done = run_script("relevance.py", "--idea", "bloquer les git push --force", "--roots", empty)
            self.assertEqual(done.returncode, 0, done.stderr)
            for word in (str(GUIDE), str(MODELS), sys.executable):
                self.assertIn(word, done.stdout)
            self.assertNotIn("hooks.md", run_script("relevance.py", "--idea", "rédiger les notes de version", "--roots", empty).stdout)
            data = json.loads(run_script("relevance.py", "--idea", "bloquer les git push --force", "--roots", empty, "--json").stdout)
            self.assertTrue(all(Path(p).is_file() for p in [data["hook"]["guide"], *data["hook"]["models"]]))
            self.assertEqual(data["hook"]["python"], sys.executable)


if __name__ == "__main__":
    unittest.main()
