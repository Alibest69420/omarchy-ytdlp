#!/usr/bin/env python3
"""Report which planned download destinations already exist.

Reads one JSON line {"paths": [...]} on stdin and prints
{"status": "conflict" | "clear", "conflicts": [{"file": ...}]}. Nothing is
written or removed. Exit codes: 0 report printed, 2 invalid manifest.
"""

from __future__ import annotations

import json
import os
import sys

MAX_PATHS = 1000


def log(message: str) -> None:
    print(message, file=sys.stderr)


def main() -> int:
    line = sys.stdin.readline()
    if line.strip() == "":
        log("missing manifest")
        return 2
    try:
        payload = json.loads(line)
        paths = payload.get("paths")
        if not isinstance(paths, list) or len(paths) > MAX_PATHS:
            raise ValueError("invalid paths")
        if any(not isinstance(path, str) or path == "" for path in paths):
            raise ValueError("invalid path")
    except (ValueError, AttributeError):
        log("invalid manifest")
        return 2

    conflicts = [path for path in dict.fromkeys(paths) if os.path.lexists(path)]
    print(json.dumps({
        "status": "conflict" if conflicts else "clear",
        "conflicts": [{"file": path} for path in conflicts],
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
