#!/usr/bin/env python3
"""Regression tests for the destination pre-check helper.

Run from the plugin root:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HELPER = PLUGIN / "bin" / "check-destinations.py"


def run_helper(payload: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HELPER)],
        input=payload + "\n",
        capture_output=True,
        text=True,
    )


class CheckDestinationsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="check-dest-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clear_when_nothing_exists(self) -> None:
        target = self.tmp / "song.opus"
        result = run_helper(json.dumps({"paths": [str(target)]}))
        self.assertEqual(result.returncode, 0)
        report = json.loads(result.stdout)
        self.assertEqual(report, {"status": "clear", "conflicts": []})
        self.assertFalse(target.exists())

    def test_reports_existing_destination(self) -> None:
        existing = self.tmp / "song.opus"
        existing.write_bytes(b"old")
        free = self.tmp / "other.opus"
        result = run_helper(json.dumps({"paths": [str(existing), str(free)]}))
        self.assertEqual(result.returncode, 0)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "conflict")
        self.assertEqual(report["conflicts"], [{"file": str(existing)}])
        self.assertEqual(existing.read_bytes(), b"old")

    def test_dangling_symlink_counts_as_taken(self) -> None:
        link = self.tmp / "song.opus"
        link.symlink_to(self.tmp / "missing-target")
        result = run_helper(json.dumps({"paths": [str(link)]}))
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "conflict")

    def test_invalid_manifest_rejected(self) -> None:
        for payload in ("", "not json", json.dumps({"paths": "x"}), json.dumps({"paths": [""]}), "[]"):
            with self.subTest(payload=payload):
                result = run_helper(payload)
                self.assertEqual(result.returncode, 2)

    def test_path_count_capped(self) -> None:
        paths = [str(self.tmp / f"{index}.opus") for index in range(1001)]
        result = run_helper(json.dumps({"paths": paths}))
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
