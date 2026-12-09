#!/usr/bin/env python3
"""Prepare KSign's ASRepository.swift for a Linux-only decode test.

The only modification is removing `import SwiftUI`; `compat/linux/ColorShim.swift`
provides the Codable Color type that the model uses.  The rest of the model is
compiled exactly as published in KSign v1.6.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: prepare_ksign_linux.py path/to/ASRepository.swift", file=sys.stderr)
        return 2
    path = Path(argv[1])
    text = path.read_text(encoding="utf-8")
    text = text.replace("import SwiftUI\n", "")
    path.write_text(text, encoding="utf-8")
    if "import SwiftUI" in text:
        print("failed to strip SwiftUI import", file=sys.stderr)
        return 1
    print(f"prepared {path} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
