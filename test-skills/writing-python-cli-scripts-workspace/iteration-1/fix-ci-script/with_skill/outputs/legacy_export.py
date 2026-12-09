#!/usr/bin/env python3
"""Download the export of an environment and save it as JSON.

Exit codes: 0 ok, 1 download or write failed, 2 usage.

Examples:
  python3 legacy_export.py --env staging --out export.json
  python3 legacy_export.py --env prod --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

TIMEOUT = 30  # seconds; exports usually answer in < 10 s, margin for slow CI runners


def main() -> int:
    ap = argparse.ArgumentParser(description="Télécharge l'export d'un environnement.",
                                 epilog="Codes : 0 ok · 1 échec du téléchargement ou de l'écriture · 2 usage.")
    ap.add_argument("--env", required=True, choices=("dev", "staging", "prod"), help="environnement source")
    ap.add_argument("--out", type=Path, default=Path("export.json"), help="fichier de sortie (défaut export.json)")
    ap.add_argument("--dry-run", action="store_true", help="affiche l'URL et la destination sans rien écrire")
    args = ap.parse_args()
    url = f"https://{args.env}.example.com/export"
    if args.dry_run:
        print(json.dumps({"url": url, "out": str(args.out), "dry_run": True}))
        return 0
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
            data = resp.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"Téléchargement impossible depuis {url} : {exc}", file=sys.stderr)
        return 1
    try:
        args.out.write_text(data, encoding="utf-8")
    except OSError as exc:
        print(f"Écriture impossible dans {args.out} : {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"url": url, "out": str(args.out), "bytes": len(data)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
