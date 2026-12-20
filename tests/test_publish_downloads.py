#!/usr/bin/env python3
"""Regression tests for the staged-download publish helper.

Run from the plugin root:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HELPER = PLUGIN / "bin" / "publish-downloads.py"


def load_module():
    spec = importlib.util.spec_from_file_location("publish_downloads", str(HELPER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_helper(payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HELPER)],
        input=json.dumps(payload) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
    )


class PublishDownloadsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(tempfile.mkdtemp(prefix="ytdlp-publish-test-"))
        self.outdir = self.top / "output"
        self.outdir.mkdir()
        self.outside = self.top / "outside"
        self.outside.mkdir()
        self.stage = self.outdir / ".ytdlp-stage.test"
        self.stage.mkdir(mode=0o700)

    def tearDown(self) -> None:
        shutil.rmtree(self.top, ignore_errors=True)

    def payload(self, records: list[dict], approved: list[Path] | None = None,
                stagedir: Path | None = None) -> dict:
        return {
            "outdir": str(self.outdir),
            "stagedir": str(stagedir or self.stage),
            "records": records,
            "approved": [str(path) for path in (approved or [])],
        }

    def staged(self, name: str, content: bytes = b"downloaded") -> tuple[Path, Path]:
        source = self.stage / name
        source.write_bytes(content)
        return source, self.outdir / name

    def test_publishes_unapproved_file_atomically(self) -> None:
        source, final = self.staged("song.opus")
        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(final), "info": "/run/info.json"}]))

        self.assertEqual(result.returncode, 0, result.stderr)
        records = json.loads(result.stdout)["records"]
        self.assertEqual(records, [{"file": str(final), "info": "/run/info.json"}])
        self.assertEqual(final.read_bytes(), b"downloaded")
        self.assertFalse(source.exists())

    def test_refuses_to_replace_unapproved_existing_file(self) -> None:
        source, final = self.staged("song.opus")
        final.write_bytes(b"previous")

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(final), "info": ""}]))

        self.assertEqual(result.returncode, 3, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["conflicts"], [{"file": str(final)}])
        self.assertEqual(final.read_bytes(), b"previous")
        self.assertEqual(source.read_bytes(), b"downloaded")

    def test_replaces_approved_existing_file(self) -> None:
        source, final = self.staged("song.opus")
        final.write_bytes(b"previous")

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(final), "info": ""}],
            approved=[final]))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(final.read_bytes(), b"downloaded")
        self.assertFalse(source.exists())

    def test_only_approved_file_in_batch_is_replaced(self) -> None:
        first, first_final = self.staged("first.opus")
        second, second_final = self.staged("second.opus")
        first_final.write_bytes(b"approved old")
        second_final.write_bytes(b"unapproved old")

        result = run_helper(self.payload(
            [{"staged": str(first), "final": str(first_final), "info": ""},
             {"staged": str(second), "final": str(second_final), "info": ""}],
            approved=[first_final]))

        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(first_final.read_bytes(), b"approved old")
        self.assertEqual(second_final.read_bytes(), b"unapproved old")
        self.assertTrue(first.exists() and second.exists())

    def test_destination_appearing_during_publish_is_refused(self) -> None:
        source, final = self.staged("song.opus")
        mod = load_module()
        real_link = mod.os.link

        def refuse_link(_src, _dst):
            raise FileExistsError(17, "File exists", str(final))

        mod.os.link = refuse_link
        payload = json.dumps(self.payload(
            [{"staged": str(source), "final": str(final), "info": ""}])) + "\n"
        stdin, stdout, stderr = sys.stdin, sys.stdout, sys.stderr
        sys.stdin = io.StringIO(payload)
        sys.stdout = io.StringIO()
        sys.stderr = io.StringIO()
        try:
            code = mod.main()
            report = json.loads(sys.stdout.getvalue())
        finally:
            sys.stdin, sys.stdout, sys.stderr = stdin, stdout, stderr
            mod.os.link = real_link

        self.assertEqual(code, 1)
        self.assertEqual(report["conflicts"], [{"file": str(final)}])
        self.assertTrue(source.exists())

    def test_staged_file_outside_staging_dir_is_rejected(self) -> None:
        decoy = self.outdir / "decoy.opus"
        decoy.write_bytes(b"outside")
        final = self.outdir / "song.opus"

        result = run_helper(self.payload(
            [{"staged": str(decoy), "final": str(final), "info": ""}]))

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(decoy.read_bytes(), b"outside")
        self.assertFalse(final.exists())

    def test_final_outside_output_dir_is_rejected(self) -> None:
        source, _ = self.staged("song.opus")
        outside_final = self.outside / "song.opus"

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(outside_final), "info": ""}]))

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(outside_final.exists())
        self.assertTrue(source.exists())

    def test_nested_output_template_creates_parent_directories(self) -> None:
        source, _ = self.staged("song.opus")
        nested = self.outdir / "Artist" / "Album" / "song.opus"

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(nested), "info": ""}]))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(nested.read_bytes(), b"downloaded")
        self.assertFalse(source.exists())

    def test_symlinked_parent_of_final_is_rejected(self) -> None:
        source, _ = self.staged("song.opus")
        link = self.outdir / "link"
        link.symlink_to(self.outside, target_is_directory=True)
        final = link / "song.opus"

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(final), "info": ""}]))

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.outside / "song.opus").exists())
        self.assertTrue(source.exists())

    def test_approval_outside_output_dir_is_ignored(self) -> None:
        source, final = self.staged("song.opus")
        final.write_bytes(b"previous")
        decoy = self.outside / "song.opus"
        decoy.write_bytes(b"decoy")

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(final), "info": ""}],
            approved=[decoy]))

        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(final.read_bytes(), b"previous")
        self.assertEqual(decoy.read_bytes(), b"decoy")

    def test_bad_staging_dir_is_rejected(self) -> None:
        source, final = self.staged("song.opus")
        wrong = self.outdir / "not-a-stage"
        wrong.mkdir()

        result = run_helper(self.payload(
            [{"staged": str(source), "final": str(final), "info": ""}],
            stagedir=wrong))

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(final.exists())

    def test_invalid_manifest_rejected(self) -> None:
        for payload in ({"outdir": str(self.outdir), "stagedir": str(self.stage),
                         "records": []},
                        {"outdir": str(self.outdir), "stagedir": str(self.stage),
                         "records": "x"},
                        {"outdir": "relative", "stagedir": str(self.stage),
                         "records": [{}]}):
            with self.subTest(payload=payload):
                result = run_helper(payload)
                self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
