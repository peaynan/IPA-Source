"""Validate a generated repo.json against the strict KSign/AltStore shape."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.source_validator import validate_source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="repo.json file(s) to validate")
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Require all files to have identical contents (root/public mirror check).",
    )
    args = parser.parse_args(argv)

    contents: list[bytes] = []
    failed = False
    for raw_path in args.paths:
        path = Path(raw_path)
        try:
            data = path.read_bytes()
            contents.append(data)
            source = json.loads(data.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            print(f"FAIL {path}: {exc}", file=sys.stderr)
            failed = True
            continue
        errors = validate_source(source, ksign=True, require_apps=True)
        if errors:
            failed = True
            print(f"FAIL {path}", file=sys.stderr)
            for error in errors:
                print(f"  - {error}", file=sys.stderr)
        else:
            app_count = len(source.get("apps", []))
            print(f"OK   {path}: {app_count} app(s), KSign/AltStore schema valid")

    if args.compare and len(set(contents)) > 1:
        failed = True
        print("FAIL root/public repo.json contents differ", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
