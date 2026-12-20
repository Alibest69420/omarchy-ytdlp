#!/usr/bin/env python3
"""Report which planned download destinations already exist.

Reads one JSON line on stdin:

    {"paths": [...], "approved": [...]}

"approved" holds the exact destinations the user confirmed for replacement.
They are excluded from the report so a re-check after the user's decision can
detect only files that appeared afterwards. Nothing is written or removed.
Prints {"status": "conflict" | "clear", "conflicts": [{"file": ...}]}.
Exit codes: 0 report printed, 2 invalid manifest.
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
        approved = payload.get("approved", [])
        if not isinstance(approved, list):
            raise ValueError("invalid approved")
        if any(not isinstance(path, str) or path == "" for path in approved):
            raise ValueError("invalid approved path")
    except (ValueError, AttributeError):
        log("invalid manifest")
        return 2

    approved_set = {os.path.abspath(path) for path in approved}
    conflicts = [
        path for path in dict.fromkeys(paths)
        if os.path.abspath(path) not in approved_set and os.path.lexists(path)
    ]
    print(json.dumps({
        "status": "conflict" if conflicts else "clear",
        "conflicts": [{"file": path} for path in conflicts],
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
