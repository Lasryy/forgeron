"""Run the test files in parallel: python tests/run.py [words in file names]

Same tests as `python -m unittest discover -s tests`, in a fraction of the time.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SLOW_FIRST = ("trigger", "merge", "validate", "conflicts", "cli", "eval_kit", "security")   # so that none of them ends alone


def run(path: Path) -> tuple:
    start = time.time()
    out = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(HERE), "-p", path.name],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=HERE.parent,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return path.name, out.returncode, out.stderr + out.stdout, time.time() - start


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    words = sys.argv[1:]
    files = [p for p in sorted(HERE.glob("test_*.py")) if not words or any(w in p.name for w in words)]
    files.sort(key=lambda p: next((i for i, w in enumerate(SLOW_FIRST) if w in p.name), len(SLOW_FIRST)))
    failed, total = 0, 0
    with ThreadPoolExecutor(max_workers=min(6, (os.cpu_count() or 2))) as pool:
        for name, code, output, seconds in pool.map(run, files):
            ran = re.search(r"^Ran (\d+) test", output, re.M)
            total += int(ran.group(1)) if ran else 0
            print(f"{'ok  ' if code == 0 else 'FAIL'} {name:<24} {ran.group(1) if ran else '?':>3} tests  {seconds:5.1f} s")
            if code != 0:
                failed += 1
                print(output)
                if os.environ.get("GITHUB_ACTIONS"):          # shown on the page of the run: its log asks for an account
                    print(f"::error title={name}::" + output.strip()[-3500:].replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
    print(f"{total} tests, {failed} file(s) failing")
    return 1 if failed or not files else 0


if __name__ == "__main__":
    sys.exit(main())
