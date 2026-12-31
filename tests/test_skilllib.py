"""Shared library: loading, Markdown helpers, fingerprints, description heuristics."""
from __future__ import annotations

import contextlib
import itertools
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import SCRIPTS, TempCase, make_skill, run_script, write
import _evidence
import _skilllib as L


class Loading(TempCase):
    def test_crlf_and_bom_are_reported_but_do_not_break_parsing(self):
        root = self.tmp / "demo"
        root.mkdir()
        (root / "SKILL.md").write_bytes(b"\xef\xbb\xbf---\r\nname: demo\r\ndescription: Does x. Use when y.\r\n---\r\n\r\nBody\r\n")
        sk = L.load_skill(root)
        self.assertTrue(sk.has_bom and sk.has_crlf)
        self.assertEqual(sk.name, "demo")
        self.assertNotIn("\r", sk.body)

    def test_unsupported_yaml_is_not_an_error(self):
        root = self.tmp / "demo"
        write(root / "SKILL.md", "---\nname: &n demo\ndescription: Does x. Use when y.\n---\nBody\n")
        sk = L.load_skill(root)
        self.assertIsNone(sk.frontmatter_error)
        self.assertIsNotNone(sk.frontmatter_unsupported)

    def test_error_line_counts_the_opening_dashes(self):
        root = self.tmp / "demo"
        write(root / "SKILL.md", "---\nname: demo\ndescription: Use when: x\n---\nBody\n")
        self.assertEqual(L.load_skill(root).frontmatter_error.line, 3)


class Writing(TempCase):
    def test_write_text_never_produces_crlf(self):
        p = self.tmp / "a" / "x.md"
        L.write_text(p, "one\ntwo\n")
        self.assertEqual(p.read_bytes(), b"one\ntwo\n")

    def test_write_text_can_keep_an_existing_crlf_file(self):
        p = self.tmp / "x.md"
        L.write_text(p, "one\ntwo\n", newline="\r\n")
        self.assertEqual(p.read_bytes(), b"one\r\ntwo\r\n")


class Links(TempCase):
    def test_a_link_to_another_machine_is_never_followed(self):
        """Following it would connect the computer to that machine."""
        never = mock.Mock(side_effect=AssertionError("followed"))
        for written in (r"\\?\UNC\203.0.113.41\share\a", r"\\203.0.113.41\share\a", "//203.0.113.41/share/a"):
            with self.subTest(written), mock.patch.object(L.os, "readlink", return_value=written), mock.patch.object(L.os.path, "realpath", never), \
                    mock.patch.object(L.Path, "is_symlink", return_value=True), mock.patch.object(L.Path, "is_file", never):
                self.assertEqual(L.leads_to(self.tmp / "a").replace("\\", "/"), "//203.0.113.41/share/a")
                self.assertIsNone(L.find_skill_md(write(self.tmp / "s" / "SKILL.md", "x").parent))

    def test_a_link_on_this_machine_is_followed(self):
        here = str(self.tmp / "b")
        for written in (here, "\\\\?\\" + here, "b"):
            with self.subTest(written), mock.patch.object(L.os, "readlink", return_value=written), mock.patch.object(L.os.path, "realpath", return_value=here):
                self.assertEqual(L.leads_to(self.tmp / "a"), here)
        self.assertEqual(L.leads_to(write(self.tmp / "plain.md", "x")), os.path.realpath(self.tmp / "plain.md"))


class SafeWriting(TempCase):
    def test_a_folder_appears_only_once_complete(self):
        target = self.tmp / "copy"
        with self.assertRaises(OSError), L.whole_folder(target) as draft:
            write(draft / "a.md", "x")
            raise OSError("disk full")
        self.assertEqual(os.listdir(self.tmp), [])
        with L.whole_folder(target) as draft:
            write(draft / "a.md", "x")
            self.assertFalse(target.exists())
        self.assertEqual((os.listdir(self.tmp), os.listdir(target)), (["copy"], ["a.md"]))

    def test_a_draft_is_never_shorter_than_the_final_name(self):
        """Otherwise a path that fits in the draft can no longer be opened after the renaming, on Windows."""
        target = self.tmp / "release-notes-2.4.0-6f1c2a9b"
        with L.whole_folder(target) as draft:
            write(draft / "a.md", "x")
            self.assertGreaterEqual(len(str(draft)), len(str(target)))

    def test_a_folder_that_is_there_is_never_replaced(self):
        write(self.tmp / "copy" / "mine.md", "x")
        with self.assertRaises(OSError), L.whole_folder(self.tmp / "copy") as draft:
            write(draft / "a.md", "x")
        self.assertEqual((os.listdir(self.tmp), os.listdir(self.tmp / "copy")), (["copy"], ["mine.md"]))

    def test_a_file_is_replaced_in_one_go(self):
        path = write(self.tmp / "a.json", "old")
        with mock.patch.object(L.os, "replace", side_effect=OSError("held")), self.assertRaises(OSError):
            L.replace_text(path, "new")
        self.assertEqual((path.read_text(), os.listdir(self.tmp)), ("old", ["a.json"]))
        L.replace_text(path, "new\r\nline\n")
        self.assertEqual((path.read_bytes(), os.listdir(self.tmp)), (b"new\nline\n", ["a.json"]))

    def test_commands_run_together_do_not_lose_what_the_others_write(self):
        path = write(self.tmp / "list.txt", "")

        def add(i):
            with L.alone(path):
                known = path.read_text()
                time.sleep(0.01)
                L.replace_text(path, known + f"{i}\n")
        threads = [threading.Thread(target=add, args=(i,)) for i in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(map(int, path.read_text().split())), list(range(12)))
        self.assertEqual(os.listdir(self.tmp), ["list.txt"])

    def test_a_lock_left_by_a_stopped_command_does_not_block_for_ever(self):
        path = self.tmp / "new" / "list.txt"
        lock = write(path.with_name(".list.txt.lock"), "")
        with mock.patch.object(L, "LOCK_WAIT", 0.2), self.assertRaisesRegex(OSError, "list.txt.lock"), L.alone(path):
            pass
        os.utime(lock, (time.time() - 3600,) * 2)
        with L.alone(path):
            pass
        self.assertFalse(lock.exists())

    def test_a_folder_that_refuses_every_file_is_said_at_once(self):
        """Only a file held by another command is worth waiting for."""
        start = time.monotonic()
        with mock.patch.object(L.os, "open", side_effect=PermissionError(13, "denied")), self.assertRaises(PermissionError), L.alone(self.tmp / "list.txt"):
            pass
        self.assertLess(time.monotonic() - start, 10)

    def test_the_message_names_the_file_that_was_asked_for(self):
        with mock.patch.object(L.os, "replace", side_effect=PermissionError("held")), mock.patch.object(L.time, "sleep"), self.assertRaises(PermissionError) as ctx:
            L.replace_text(self.tmp / "report.html", "x")
        self.assertIn("report.html", str(ctx.exception))
        self.assertNotIn(".tmp", str(ctx.exception))
        (self.tmp / "folder").mkdir()
        for replace in (os.replace, mock.Mock(side_effect=IsADirectoryError(21, "Is a directory"))):      # Windows refuses the access, the others name the mistake
            with mock.patch.object(L.os, "replace", replace), self.assertRaisesRegex(OSError, "folder est un dossier"):
                L.replace_text(self.tmp / "folder", "x")

    def test_a_skill_name_is_never_a_path(self):
        self.assertEqual([L.folder_name(n) for n in ("release-notes", "../../out", "PDF: read", "C:\\x", "équipe", "..", "", "con", "a" * 300)],
                         ["release-notes", "out", "PDF-read", "C-x", "équipe", "skill", "skill", "con-skill", "a" * 80])


class Walking(TempCase):
    def link(self, target, link):
        """A Windows junction, which needs no right, or a symbolic link."""
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
        else:
            os.symlink(target, link, target_is_directory=True)

    def test_a_link_is_not_a_folder_of_the_skill(self):
        private = write(self.tmp / "private" / "salaries.txt", "confidential").parent
        root = make_skill(self.tmp, files={"references/a.md": "a\n"})
        self.link(private, root / "references" / "models")
        self.assertEqual([rel for rel, _ in L.iter_skill_files(root)], ["SKILL.md", "references/a.md", "references/models"])
        self.assertTrue(L.is_link(root / "references" / "models") and not L.is_link(root / "references"))
        self.assertNotIn("references/models", L.read_files(L.iter_skill_files(root)))

    def test_a_named_pipe_is_not_read(self):
        """Reading one waits for ever, and an archive of Linux may hold one."""
        root = make_skill(self.tmp, files={"scripts/pipe": "x\n", "scripts/a.py": "print(1)\n"})
        if hasattr(os, "mkfifo"):
            (root / "scripts/pipe").unlink()
            os.mkfifo(root / "scripts/pipe")
        real = Path.is_file
        with mock.patch.object(Path, "is_file", lambda path: path.name != "pipe" and real(path)):
            self.assertEqual(L.read_files(L.iter_skill_files(root))["scripts/pipe"], None)
            self.assertIsNone(L.read_text(root / "scripts/pipe"))

    def test_nobody_asks_where_a_link_leads(self):
        """Under Windows, asking whether a link leads to a folder connects the computer to the machine that the link names."""
        root = make_skill(self.tmp, files={"references/a.md": "a\n", "evals/one/prompt.md": "Do it.\n"})
        real = os.scandir

        class Entry:
            def __init__(self, entry):
                self.name, self.path, self.entry = entry.name, entry.path, entry

            def is_dir(self, *, follow_symlinks=True):
                assert not follow_symlinks, f"{self.name} was followed"
                return self.entry.is_dir(follow_symlinks=False)

            def is_symlink(self):
                return self.entry.is_symlink()

        @contextlib.contextmanager
        def scandir(path):
            with real(path) as entries:
                yield map(Entry, list(entries))
        with mock.patch.object(os, "scandir", scandir):
            self.assertEqual([rel for rel, _ in L.iter_skill_files(root)], ["SKILL.md", "evals/one/prompt.md", "references/a.md"])
            self.assertEqual([p.name for p in _evidence.case_folders(root)], ["one"])

    def test_a_file_that_has_the_name_of_an_ignored_folder_is_seen(self):
        root = make_skill(self.tmp, files={f"scripts/{name}": "echo ok\n" for name in sorted(L.IGNORED_DIRS)[:3]})
        self.assertEqual(len(L.iter_skill_files(root)), 4)

    def test_an_antivirus_that_blocks_a_file_is_named(self):
        """Python only says "Invalid argument"."""
        path = self.tmp / "SKILL.md"
        path.write_text("x\n", encoding="utf-8")
        refused = OSError(22, "Invalid argument", str(path))
        self.assertEqual((L.blocked(path), L.blocked(self.tmp), L.blocked(self.tmp / "absent"), L.trouble(refused)), (False, False, False, f"{path} : Invalid argument"))
        with mock.patch.object(L, "blocked", lambda p: str(p) == str(path)):
            self.assertRegex(L.trouble(refused), "SKILL.md : l'antivirus de cet ordinateur bloque ce fichier")
        if os.name == "nt":
            import _winapi
            for code, answer in ((225, True), (226, True), (5, False)):
                with mock.patch.object(_winapi, "CreateFile", side_effect=OSError(22, "refused", None, code)):
                    self.assertEqual(L.blocked(path), answer, code)

    def test_a_folder_that_cannot_be_read_is_never_skipped_in_silence(self):
        root = make_skill(self.tmp, files={"scripts/lib/x.py": "x = 1\n"})
        real = os.scandir

        def scandir(path):
            if str(path).endswith("lib"):
                raise PermissionError(13, "refused", str(path))
            return real(path)
        with mock.patch.object(os, "scandir", scandir), self.assertRaisesRegex(OSError, "lib"):
            L.iter_skill_files(root)

    def test_the_real_name_of_the_file_counts(self):
        """Windows finds skill.md under the name SKILL.md, other systems do not."""
        for folder, name in (("one", "skill.md"), ("two", "SKILL.MD")):
            root = self.tmp / folder
            write(root / name, "---\nname: demo\ndescription: x\n---\n")
            self.assertEqual(L.find_skill_md(root).name, name)
        write(self.tmp / "both" / "readme.md", "")
        self.assertIsNone(L.find_skill_md(self.tmp / "both"))


class EndOfScript(TempCase):
    def run_code(self, code):
        return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import _skilllib as L\n{code}"], capture_output=True, text=True, encoding="utf-8")

    def test_a_file_problem_is_a_message_not_a_trace(self):
        done = self.run_code("def main(): open('nowhere/at/all.txt')\nL.run(main)")
        self.assertEqual(done.returncode, 2)
        self.assertIn("nowhere/at/all.txt", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_an_interruption_is_a_message_not_a_trace(self):
        done = self.run_code("def main(): raise KeyboardInterrupt\nL.run(main)")
        self.assertEqual((done.returncode, done.stderr.strip()), (130, "Interrompu."))

    def test_the_exit_code_of_the_script_is_kept(self):
        self.assertEqual(self.run_code("L.run(lambda: 3)").returncode, 3)

    def test_a_mistake_in_the_code_still_shows_its_trace(self):
        for code in ("L.run(lambda: 1 / 0)", "def main(): raise RuntimeError('dictionary changed size during iteration')\nL.run(main)"):
            with self.subTest(code):
                self.assertIn("Traceback", self.run_code(code).stderr)

    def test_a_reader_that_has_read_enough_changes_nothing(self):
        """"| head" and "2>&1 | head" leave before the end: the script still finishes its work, and its exit code still says what it has found.
        Linux and macOS call it a broken pipe, Windows an invalid argument; the last lines are only sent when the script stops."""
        done = self.tmp / "done"
        for size, both, (end, code, message) in itertools.product((10, 12_000, 400_000), (False, True), (("return 3", 3, ""), ("sys.exit(3)", 3, ""), ("L.die('no')", 2, "Erreur : no\n"))):
            with self.subTest(size=size, both=both, end=end):
                script = subprocess.Popen([sys.executable, "-c", f"""if True:
                    import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import _skilllib as L
                    def main():
                        L.ensure_utf8_stdio(); sys.stdin.read(); print('é' * {size})
                        if {both}: print('é' * {size}, file=sys.stderr)
                        open({str(done)!r}, 'w').close()
                        {end}
                    L.run(main)"""], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT if both else subprocess.PIPE, text=True, encoding="utf-8")
                with script:
                    script.stdout.close()
                    script.stdin.close()            # the script only writes from now on
                    said = "" if both else script.stderr.read()
                self.assertEqual((script.returncode, said), (code, "" if both else message))
                self.assertTrue(done.exists(), "stopped in the middle of its work")
                done.unlink()

    def test_what_a_reader_gets_does_not_depend_on_how_the_script_ends(self):
        code = "L.ensure_utf8_stdio(); print('é' * 30_000, flush=True); print('fin'); print('à lire', file=sys.stderr)"
        plain, run = self.run_code(code), self.run_code(f"def main():\n    {code}\nL.run(main)")
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, plain.stdout, plain.stderr))
        self.assertEqual(run.stdout, "é" * 30_000 + "\nfin\n")

    def test_unbuffered_python_shows_each_line_at_once(self):
        """What PYTHONUNBUFFERED=1 asks for, in many containers and integration servers."""
        script = subprocess.Popen([sys.executable, "-u", "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import _skilllib as L\nL.run(lambda: print('one') or print('two' + sys.stdin.read()))"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        late = threading.Timer(10, script.stdin.close)
        with script:
            late.start()
            self.assertEqual(script.stdout.readline().strip(), b"one")
            self.assertTrue(late.is_alive(), "the first line only came with the last one")
            late.cancel()

    def test_an_invalid_argument_elsewhere_is_still_an_error(self):
        done = self.run_code("def main(): raise OSError(22, 'Invalid argument')\nL.run(main)")
        self.assertEqual((done.returncode, done.stderr), (2, "Erreur : [Errno 22] Invalid argument\n"))

    def test_a_link_that_leads_to_itself_is_a_message_not_a_trace(self):
        """What Path.resolve() raises up to Python 3.12."""
        for place in ("/skills/loop", "/skills/l'équipe/loop"):
            done = self.run_code(f"L.ensure_utf8_stdio()\ndef main(): raise RuntimeError('Symlink loop from %r' % {place!r})\nL.run(main)")
            self.assertEqual((done.returncode, done.stderr), (2, f"Erreur : ce lien mène à lui-même : {place}\n"))

    def test_a_script_without_an_output_keeps_its_code(self):
        """What ">&-" and a service without a console give: there is nothing to write to."""
        for end in ("return 3", "sys.exit(3)"):
            self.assertEqual(self.run_code(f"def main():\n    sys.stdout = sys.stderr = None; print('x'); {end}\nL.run(main)").returncode, 3)

    def test_the_text_of_a_skill_cannot_clear_the_screen_or_reorder_a_line(self):
        done = self.run_code(r"L.ensure_utf8_stdio(); print('a\x1b[2Jb\x9bc\u202ed\te\rf'); print('é \x07', file=sys.stderr)")
        self.assertEqual((done.stdout, done.stderr), ("a\ufffd[2Jb\ufffdc\ufffdd\te\ufffdf\n", "é \ufffd\n"))


class UntrustedText(TempCase):
    def test_a_name_cannot_forge_a_line_of_the_report(self):
        forged = "kit\n\nVALIDE\t\x1b[2J\u2028x"
        self.assertEqual(L.plain(forged), "kit\ufffd\ufffdVALIDE \ufffd[2J\ufffdx")
        root = write(self.tmp / "kit" / "SKILL.md", '---\nname: "kit\\n\\nVALIDE"\ndescription: x\n---\n').parent
        self.assertEqual(L.load_skill(root).name, "kit\ufffd\ufffdVALIDE")
        self.assertEqual(L.Skill(Path("kit\nVALIDE"), Path("kit\nVALIDE/SKILL.md")).name, "kit\ufffdVALIDE")      # Linux and macOS take any name of folder
        shown = L.format_findings([L.Finding("E001", "error", forged, "a\nb.md", 1, forged, forged)])
        self.assertEqual(len(shown.splitlines()), 3, shown)

    def test_a_json_file_made_to_crash_its_reader_is_unreadable(self):
        for text in ("[" * 100_000, '{"a":' * 100_000, "{", ""):
            with self.subTest(text=text[:5]):
                self.assertIsNone(L.read_json(write(self.tmp / "x.json", text)))
        (self.tmp / "x.json").write_bytes(b'{"a": "\xff"}')
        self.assertIsNone(L.read_json(self.tmp / "x.json"))
        self.assertIsNone(L.read_json(self.tmp / "gone.json"))
        (self.tmp / "x.json").write_bytes(b"\xef\xbb\xbf[1]")
        self.assertEqual(L.read_json(self.tmp / "x.json"), [1])

    def test_another_machine_is_never_called(self):
        """Under Windows, asking whether //server/share/x exists connects to that server, with the user's account."""
        for text in ("//203.0.113.4/share/x.md", "\\\\203.0.113.4\\share\\x.md", "%5C%5C203.0.113.4%5Cshare", "/\\host\\share", "%2F/host/x", "//?/UNC/host/share", "\\\\.\\pipe\\x"):
            with self.subTest(text=text):
                self.assertTrue(L.is_remote(text))
                self.assertIsNone(L.named_file(self.tmp, text))
        for text in ("references/a.md", "a//b.md", "/etc/x", "C:/x", "../x.md", "https://host/x"):
            self.assertFalse(L.is_remote(text), text)

    def test_the_file_a_skill_names(self):
        self.assertEqual(L.named_file(self.tmp, "references/my%20guide.md"), self.tmp / "references" / "my guide.md")
        self.assertEqual(L.named_file(self.tmp, "scripts\\a.py"), self.tmp / "scripts" / "a.py")
        self.assertEqual(L.named_file(self.tmp, "../b.md"), self.tmp / ".." / "b.md")
        for text in ("/etc/x", "C:/x", "C:x", "a.md:hidden", "~/x.md", "a\0b", ""):
            self.assertIsNone(L.named_file(self.tmp, text), text)


class Fingerprint(TempCase):
    def test_ignores_line_endings_evals_and_caches(self):
        a = make_skill(self.tmp / "a", files={"scripts/x.py": "print(1)\n"})
        b = make_skill(self.tmp / "b", files={"scripts/x.py": "print(1)\n"})
        (b / "SKILL.md").write_bytes((b / "SKILL.md").read_bytes().replace(b"\n", b"\r\n"))
        write(b / "evals" / "evals.json", "{}")
        write(b / "scripts" / "__pycache__" / "x.pyc", "zz")
        self.assertEqual(L.fingerprint(a), L.fingerprint(b))
        self.assertTrue(L.fingerprint(a).startswith("sha256:"))

    def test_same_hash_for_files_already_read(self):
        a = make_skill(self.tmp / "a", files={"scripts/x.py": "print(1)\r\n"})
        (a / "logo.png").write_bytes(b"\x89PNG\r\n\x00")
        contents = {rel: path.read_bytes() for rel, path in L.loaded_files(a)}
        self.assertEqual(L.digest(dict(reversed(contents.items()))), L.fingerprint(a))

    def test_a_file_name_that_is_not_utf8_has_a_hash_too(self):
        """Linux keeps the raw bytes of an old file name; Python shows them as lone surrogates."""
        self.assertNotEqual(L.digest({"references/mod\udce8le.md": b"x"}), L.digest({"references/modele.md": b"x"}))

    def test_changes_when_a_script_changes(self):
        a = make_skill(self.tmp / "a", files={"scripts/x.py": "print(1)\n"})
        before = L.fingerprint(a)
        write(a / "scripts" / "x.py", "print(2)\n")
        self.assertNotEqual(before, L.fingerprint(a))


class TestedContent(TempCase):
    def mark(self, version, log="", body="Do this.\n", front=""):
        root = self.tmp / "demo"
        write(root / "SKILL.md", f"---\nname: demo\ndescription: x\n{front}metadata:\n  author: me\n  version: {version}\n---\n\n{body}")
        write(root / "CHANGELOG.md", log)
        return L.tested_mark(root), L.fingerprint(root)

    def test_a_release_does_not_cancel_a_measure(self):
        """The version number and the changelog change nothing to what the agent does; the fingerprint, which protects an installation, sees them."""
        before, after = self.mark("1.0.0"), self.mark('"1.1.0"', "# Changelog\n\n## [1.1.0]\n- x\n")
        self.assertEqual(before[0], after[0])
        self.assertNotEqual(before[1], after[1])

    def test_whatever_the_header_looks_like(self):
        """bump_version.py adds a version to a header that has none, once the skill is measured."""
        for n, front in enumerate(("", "license: MIT\n", "metadata:\n  author: me\n", "metadata: {author: me}\n", "metadata: {}\n", "metadata: {version: 1.0.0, author: me}\n",
                                   "metadata:\n  \"version\": 1.0.0\n", "metadata:\n  # rewritten at each release\n  version: '1.0.0'   # here\n  author: me\n")):
            with self.subTest(front):
                root = self.tmp / str(n) / "demo"
                write(root / "SKILL.md", f"---\nname: demo\ndescription: x\n{front}---\n\nDo this.\n")
                before = L.tested_mark(root), L.fingerprint(root)
                self.assertEqual(run_script("bump_version.py", root, "minor", "-m", "x").returncode, 0)
                self.assertEqual((L.tested_mark(root), L.fingerprint(root) == before[1]), (before[0], False))

    def test_a_header_that_cannot_be_read_has_a_mark_too(self):
        first, second = self.mark("1.0.0", front="a: [\n")[0], self.mark("1.0.0", front="b: [\n")[0]
        self.assertNotEqual(first, second)
        self.assertEqual(self.mark("1.2.0", front="a: [\n")[0], first)

    def test_any_other_change_cancels_it(self):
        before = self.mark("1.0.0")[0]
        for kw in ({"body": "Do that.\n"}, {"body": "Do this.\n  version: 2\n"}, {"front": "license: MIT\n"}):
            with self.subTest(kw):
                self.assertNotEqual(self.mark("1.0.0", **kw)[0], before)
        write(self.tmp / "demo" / "references" / "CHANGELOG.md", "x")
        self.assertNotEqual(self.mark("1.0.0")[0], before)


class Markdown(unittest.TestCase):
    def test_fence_with_info_string_does_not_close_a_block(self):
        md = "```\n```bash\ninside\n```\noutside\n"
        flags = {line: code for _, line, code in L.split_fenced(md)}
        self.assertTrue(flags["inside"])
        self.assertFalse(flags["outside"])

    def test_longer_fence_wraps_a_shorter_one(self):
        md = "````md\n```\ninside\n```\n````\noutside\n"
        flags = {line: code for _, line, code in L.split_fenced(md)}
        self.assertTrue(flags["inside"])
        self.assertFalse(flags["outside"])

    def test_sections_follow_headings_and_ignore_code(self):
        md = "intro\n# A\ntext\n```\n# not a heading\n```\n## B\nmore\n# C\n"
        titles = [(s.level, s.title, s.start) for s in L.sections(md)]
        self.assertEqual(titles, [(0, "", 1), (1, "A", 2), (2, "B", 7), (1, "C", 9)])

    def test_titles_may_close_with_hashes(self):
        lines = ("# A ##", "## B#", "# C # d # ", "#\tE", "# ", "#F", "####### G", "# h #\u00a0")
        self.assertEqual([L.heading(line) for line in lines], [(1, "A"), (2, "B"), (1, "C # d"), (1, "E"), (1, ""), None, None, (1, "h")])

    def test_a_crafted_line_takes_no_time(self):
        """3 KB of spaces in a title held six scripts for half a minute."""
        start = time.process_time()
        for md in ("# a" + " " * 30_000 + "b", "[" * 60_000, "![" * 30_000, "[a](" * 25_000, "[a](b" + "(" * 60_000, "[x](" + "a" * 60_000, "\n" * 100_000, "`" * 60_001):
            L.sections(md), L.heading_slugs(md), L.extract_links(md), L.has_toc(md), L.strip_code(md)
        for text in ("“" * 50_000, "«" * 50_000, "'" * 50_001, "use " * 20_000, " " * 60_000, "je " * 20_000):
            L.person_issues(text), L.has_when_clause(text)
        self.assertLess(time.process_time() - start, 15)

    def test_links_outside_code_only(self):
        md = "[a](x.md) `[b](y.md)`\n```\n[c](z.md)\n```\n![i](img.png) [w](https://e.com)\n"
        self.assertEqual([t for _, t in L.extract_links(md)], ["x.md", "img.png"])

    def test_a_link_may_hold_brackets(self):
        self.assertEqual(L.extract_links("Lis [le guide](references/guide_(v2).md) (ou [rien](x.md)).\n"), [(1, "references/guide_(v2).md"), (1, "x.md")])

    def test_a_drive_is_not_the_name_of_a_protocol(self):
        self.assertEqual(L.extract_links("[a](D:/b.md) [b](https://e.com) [c](vscode://file/x) [d](mailto:a@b.example)\n"), [(1, "D:/b.md")])

    def test_a_link_in_a_comment_leads_nowhere(self):
        md = "<!-- [a](gone.md) --> [b](b.md)\n<!--\n[c](gone.md)\n--> [d](d.md)\n`<!--` [e](e.md)\n<!-- never closed\n[f](gone.md)\n"
        self.assertEqual(L.extract_links(md), [(1, "b.md"), (4, "d.md"), (5, "e.md")])


class Descriptions(unittest.TestCase):
    def test_when_clause_is_recognised_in_many_phrasings(self):
        for text in (
            "Creates docs. Use when the user asks for a doc.",
            "Read this skill before the first step that uses the browser.",
            "Use this skill any time a .pptx file is involved.",
            "Use this skill whenever the user wants to edit a PDF.",
            "Load it before editing a policy file.",
            "You MUST use this before any creative work.",
            "Makes a widget. Use it for an iPhone widget.",
            "Triggers on: chart, graph, plot.",
            "Run at the start of every session.",
            "Rédige des CR. À utiliser quand l'utilisateur colle des notes.",
            "Style SQL de l'équipe. S'applique dès qu'une requête SQL est écrite.",
            "Factures au format maison. Utilise ce skill pour toute facture ou avoir.",
            "Load this skill first for any request about a contract. It drafts and reviews them.",
            "Rédige et relit des contrats. À charger en premier pour toute demande sur un contrat.",
        ):
            self.assertTrue(L.has_when_clause(text), text)

    def test_missing_when_clause_is_still_detected(self):
        for text in ("Formats SQL queries.", "Helps with documents", "Génère des comptes rendus."):
            self.assertFalse(L.has_when_clause(text), text)

    def test_first_and_second_person_subjects_are_flagged(self):
        for text in ("I can help you write notes.", "You can use this to write notes.", "We format SQL.",
                     "Je rédige des notes.", "Helps you write notes."):
            self.assertTrue(L.person_issues(text), text)

    def test_quoted_user_words_and_when_clauses_are_not_flagged(self):
        for text in ('Checks a skill. Use when the user asks "can you check my skill?".',
                     "Audits a skill. Use when you have a spec for a multi-step task.",
                     "Vérifie un skill : « mon skill ne marche pas », « tu peux regarder ? »."):
            self.assertEqual(L.person_issues(text), [], text)

    def test_token_estimate_follows_recent_claude_models(self):
        """Measured on real transcripts: 2.3 characters per token for French and code, 2.7 for English prose."""
        text = "Rédige le compte rendu de la réunion, puis classe-le dans le dossier du client. " * 20
        self.assertTrue(len(text) / 2.7 <= L.estimate_tokens(text) <= len(text) / 2.3)
        self.assertEqual(L.estimate_tokens(""), 0)


class PythonCommand(unittest.TestCase):
    def test_returns_a_command_that_runs(self):
        import shlex
        import subprocess
        out = subprocess.run([*shlex.split(L.python_command()), "-c", "print(6*7)"], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "42")


if __name__ == "__main__":
    unittest.main()
