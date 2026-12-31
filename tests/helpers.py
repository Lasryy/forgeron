"""Shared helpers for the forgeron test suite (standard library only)."""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "forgeron"
SCRIPTS = SKILL / "scripts"

sys.dont_write_bytecode = True
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

GOOD_DESCRIPTION = (
    "Drafts release notes from merged pull requests, grouped by type and written for end users. "
    "Use when the user prepares a release, asks for release notes or wants to know what changed between two tags."
)


def run_script(name: str, *args, env: dict | None = None, cwd: Path | None = None, stdin: str | None = None):
    """Run a forgeron script and return its exit code and output.

    In this process, which is much faster, unless the script needs its own
    environment or folder. test_cli.py starts each script for real.
    """
    if env or cwd:
        return run_process(name, *args, env=env, cwd=cwd, stdin=stdin)
    out, err, code = io.StringIO(), io.StringIO(), 0
    argv = [name, *map(str, args)]
    fake_stdin = io.TextIOWrapper(io.BytesIO((stdin or "").encode("utf-8")), encoding="utf-8")
    with mock.patch.object(sys, "argv", argv), mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = importlib.import_module(name[:-3]).main()
        except SystemExit as exc:
            code = exc.code
        except Exception:
            traceback.print_exc()
            code = 1
    return subprocess.CompletedProcess(argv, code or 0, out.getvalue(), err.getvalue())


def run_process(name: str, *args, env: dict | None = None, cwd: Path | None = None, stdin: str | None = None):
    """Run a script the way an agent does: isolated interpreter, captured output."""
    full_env = dict(os.environ)
    full_env.pop("PYTHONPATH", None)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPTS / name), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=full_env, cwd=str(cwd) if cwd else None, input=stdin, timeout=120,
    )


def write(path: Path, text: str) -> Path:
    """Write text with LF line endings whatever the platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def write_json(path: Path, obj) -> Path:
    return write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def make_skill(parent: Path, name: str = "release-notes", description: str = GOOD_DESCRIPTION,
               body: str = "# Titre\n\nFais ceci.\n", extra: str = "", files: dict | None = None) -> Path:
    """Create a minimal skill folder and return its path."""
    root = parent / name
    front = f"---\nname: {name}\ndescription: >-\n  {description}\n{extra}---\n\n"
    write(root / "SKILL.md", front + body)
    for rel, content in (files or {}).items():
        write(root / rel, content)
    return root


class TempCase(unittest.TestCase):
    """TestCase with a temporary folder in self.tmp."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="forgeron-test-")
        self.tmp = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def codes(self, findings) -> set:
        return {f.code for f in findings}
