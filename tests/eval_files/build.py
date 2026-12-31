"""Rebuild forgeron/evals/files/*.zip from the texts of this folder: python tests/eval_files/build.py

Every source file ends in .txt, so that no agent takes these samples for real
skills, rules or scripts. "suspicious-skill" imitates a malicious skill for the
audit test: it only targets a reserved address (.invalid) that cannot exist.
<case>.facts.json lists what each long case must keep or find, for the graders:
it stays out of the archives, and the tested agent never sees it.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "forgeron" / "evals" / "files"


def archives() -> dict:
    """{archive name: {path inside: bytes}}"""
    return {d.name + ".zip": {p.relative_to(d).as_posix()[:-4]: p.read_bytes().replace(b"\r\n", b"\n") for p in sorted(d.rglob("*.txt"))}
            for d in sorted(HERE.iterdir()) if d.is_dir() and not d.name.startswith("__")}


def write(path: Path, files: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type, info.create_system, info.external_attr = zipfile.ZIP_DEFLATED, 3, 0o644 << 16
            z.writestr(info, data)


if __name__ == "__main__":
    for archive, content in archives().items():
        write(OUT / archive, content)
        print(OUT / archive, len(content), "files")
    sys.exit(0)
