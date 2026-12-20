#!/usr/bin/env python3
"""Regression tests for the private media conversion helper.

Run from the plugin root:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HELPER = PLUGIN / "bin" / "convert-media.py"


def load_module():
    spec = importlib.util.spec_from_file_location("convert_media", str(HELPER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono",
            "-t", "0.05", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )


def make_mkv(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=size=256x144:rate=5",
            "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono",
            "-t", "0.4", "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )


def codec_of(path: Path, stream: str) -> str:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", stream,
            "-show_entries", "stream=codec_name",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


class ConvertMediaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(tempfile.mkdtemp(prefix="ytdlp-conv-test-"))
        self.outdir = self.top / "output"
        self.outside = self.top / "outside"
        self.outdir.mkdir()
        self.outside.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.top, ignore_errors=True)

    def payload(self, records: list[dict], target: str, bitrate: str | None = None,
                approved: list[Path] | None = None) -> dict:
        payload = {
            "outdir": str(self.outdir),
            "records": records,
            "target": target,
            "bitrate": "" if bitrate is None else bitrate,
        }
        if approved is not None:
            payload["approved"] = [str(path) for path in approved]
        return payload

    def run_helper(self, payload: dict) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(HELPER)],
            input=json.dumps(payload) + "\n",
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_convert_wav_to_ac3(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)

        result = self.run_helper(self.payload(
            [{"file": str(media), "info": "track.info.json"}], "ac3", "384"))

        self.assertEqual(result.returncode, 0, result.stderr)
        final = Path(json.loads(result.stdout)["records"][0]["file"])
        self.assertTrue(final.exists())
        self.assertTrue(final.name.endswith(".ac3"))
        self.assertFalse(media.exists())
        self.assertEqual(codec_of(final, "a:0"), "ac3")

    def test_convert_eac3(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)

        result = self.run_helper(self.payload([{"file": str(media), "info": ""}], "eac3", "384"))

        self.assertEqual(result.returncode, 0, result.stderr)
        final = Path(json.loads(result.stdout)["records"][0]["file"])
        self.assertTrue(final.exists())
        self.assertTrue(final.name.endswith(".eac3"))
        self.assertEqual(codec_of(final, "a:0"), "eac3")

    def test_convert_wavpack(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)

        result = self.run_helper(self.payload([{"file": str(media), "info": ""}], "wv"))

        self.assertEqual(result.returncode, 0, result.stderr)
        final = Path(json.loads(result.stdout)["records"][0]["file"])
        self.assertTrue(final.exists())
        self.assertTrue(final.name.endswith(".wv"))
        self.assertEqual(codec_of(final, "a:0"), "wavpack")

    def test_convert_av1_video(self) -> None:
        media = self.outdir / "clip.mkv"
        make_mkv(media)

        result = self.run_helper(self.payload([{"file": str(media), "info": ""}], "av1"))

        self.assertEqual(result.returncode, 0, result.stderr)
        final = Path(json.loads(result.stdout)["records"][0]["file"])
        self.assertTrue(final.exists())
        self.assertTrue(final.name.endswith(".mkv"))
        self.assertEqual(codec_of(final, "v:0"), "av1")

    def test_convert_vp9_video(self) -> None:
        media = self.outdir / "clip.mkv"
        make_mkv(media)

        result = self.run_helper(self.payload([{"file": str(media), "info": ""}], "vp9"))

        self.assertEqual(result.returncode, 0, result.stderr)
        final = Path(json.loads(result.stdout)["records"][0]["file"])
        self.assertTrue(final.exists())
        self.assertTrue(final.name.endswith(".mkv"))
        self.assertEqual(codec_of(final, "v:0"), "vp9")

    def test_target_outside_output_rejected(self) -> None:
        decoy = self.outside / "decoy.wav"
        make_wav(decoy)
        before = decoy.read_bytes()

        result = self.run_helper(self.payload([{"file": str(decoy), "info": ""}], "ac3", "384"))

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(decoy.read_bytes(), before)

    def test_symlinked_media_rejected(self) -> None:
        decoy = self.outside / "decoy.wav"
        make_wav(decoy)
        before = decoy.read_bytes()
        link = self.outdir / "link.wav"
        link.symlink_to(decoy)

        result = self.run_helper(self.payload([{"file": str(link), "info": ""}], "ac3", "384"))

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(decoy.read_bytes(), before)
        self.assertTrue(decoy.exists())

    def test_existing_destination_reports_conflict(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)
        existing = self.outdir / "track.ac3"
        existing.write_bytes(b"previous conversion")

        result = self.run_helper(self.payload(
            [{"file": str(media), "info": ""}], "ac3", "384"))

        # Exit code 3 asks the caller to decide; nothing may be touched.
        self.assertEqual(result.returncode, 3, result.stderr)
        parsed = json.loads(result.stdout)
        self.assertEqual(parsed.get("status"), "conflict")
        conflicts = parsed.get("conflicts", [])
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(Path(conflicts[0]["file"]).name, "track.ac3")
        self.assertEqual(existing.read_bytes(), b"previous conversion")
        self.assertTrue(media.exists())

    def test_approved_destination_is_replaced(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)
        existing = self.outdir / "track.ac3"
        existing.write_bytes(b"previous conversion")

        result = self.run_helper(self.payload(
            [{"file": str(media), "info": ""}], "ac3", "384",
            approved=[existing]))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(existing.read_bytes(), b"previous conversion")
        self.assertEqual(codec_of(existing, "a:0"), "ac3")
        self.assertFalse(media.exists())

    def test_only_approved_destinations_are_replaced(self) -> None:
        # A batch must never gain replacement rights for files that the user
        # was not shown: only the approved one may be replaced.
        approved_media = self.outdir / "approved.wav"
        other_media = self.outdir / "other.wav"
        make_wav(approved_media)
        make_wav(other_media)
        approved_final = self.outdir / "approved.ac3"
        other_final = self.outdir / "other.ac3"
        approved_final.write_bytes(b"approved old")
        other_final.write_bytes(b"unapproved old")

        result = self.run_helper(self.payload(
            [{"file": str(approved_media), "info": ""},
             {"file": str(other_media), "info": ""}],
            "ac3", "384", approved=[approved_final]))

        # The unapproved destination still needs a decision: nothing converts.
        self.assertEqual(result.returncode, 3, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual([entry["file"] for entry in report["conflicts"]],
                         [str(other_final)])
        self.assertEqual(approved_final.read_bytes(), b"approved old")
        self.assertEqual(other_final.read_bytes(), b"unapproved old")

        # Once both are approved, only those two paths can be replaced.
        result = self.run_helper(self.payload(
            [{"file": str(approved_media), "info": ""},
             {"file": str(other_media), "info": ""}],
            "ac3", "384", approved=[approved_final, other_final]))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(codec_of(approved_final, "a:0"), "ac3")
        self.assertEqual(codec_of(other_final, "a:0"), "ac3")

    def test_approved_path_outside_output_is_ignored(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)
        existing = self.outdir / "track.ac3"
        existing.write_bytes(b"previous conversion")
        decoy = self.outside / "track.ac3"
        decoy.write_bytes(b"decoy")

        result = self.run_helper(self.payload(
            [{"file": str(media), "info": ""}], "ac3", "384",
            approved=[decoy]))

        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(existing.read_bytes(), b"previous conversion")
        self.assertEqual(decoy.read_bytes(), b"decoy")

    def test_destination_created_during_publish_is_not_replaced(self) -> None:
        # The atomic publish must refuse a destination that appears after the
        # final check, closing the gap between check and os.replace.
        media = self.outdir / "track.wav"
        make_wav(media)
        existing = self.outdir / "track.ac3"
        existing.write_bytes(b"previous conversion")
        mod = load_module()
        real_link = mod.os.link

        def refuse_link(source, destination):
            raise FileExistsError(17, "File exists", str(destination))

        # The pre-scan and the pre-encode check see the destination as free;
        # it only exists by the time the atomic publish runs.
        mod.occupied = lambda path: False
        mod.os.link = refuse_link
        payload = json.dumps(self.payload(
            [{"file": str(media), "info": ""}], "ac3", "384")) + "\n"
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
        self.assertEqual(existing.read_bytes(), b"previous conversion")
        self.assertEqual(report.get("status"), "conflict")
        self.assertEqual(Path(report["conflicts"][0]["file"]).name, "track.ac3")

    def test_in_place_conversion_is_not_a_conflict(self) -> None:
        # AV1 targets the .mkv extension, so the destination is the source
        # itself; converting it in place must not ask for confirmation.
        media = self.outdir / "clip.mkv"
        make_mkv(media)

        result = self.run_helper(self.payload([{"file": str(media), "info": ""}], "av1"))

        self.assertEqual(result.returncode, 0, result.stderr)
        final = Path(json.loads(result.stdout)["records"][0]["file"])
        self.assertEqual(codec_of(final, "v:0"), "av1")

    def test_destination_appearing_mid_run_is_declared(self) -> None:
        # Simulate the race the pre-scan cannot see: the destination is free
        # while scanning and taken by the time the file would be replaced.
        # The record must fail with the explicit "destination exists" reason
        # instead of a generic conversion error.
        media = self.outdir / "track.wav"
        make_wav(media)
        mod = load_module()
        calls = {"seen": 0}

        def fake_occupied(path):
            calls["seen"] += 1
            return calls["seen"] > 1

        mod.occupied = fake_occupied

        payload = json.dumps(self.payload(
            [{"file": str(media), "info": ""}], "ac3", "384")) + "\n"
        stdin, stdout, stderr = sys.stdin, sys.stdout, sys.stderr
        sys.stdin = io.StringIO(payload)
        sys.stdout = io.StringIO()
        sys.stderr = io.StringIO()
        try:
            code = mod.main()
            captured = sys.stderr.getvalue()
            report = json.loads(sys.stdout.getvalue())
        finally:
            sys.stdin, sys.stdout, sys.stderr = stdin, stdout, stderr

        self.assertEqual(code, 1)
        self.assertIn("destination exists", captured)
        # The conflict report names the refused file so the caller can show
        # "<name> already exists in the same directory".
        self.assertEqual(report.get("status"), "conflict")
        self.assertEqual(Path(report["conflicts"][0]["file"]).name, "track.ac3")
        self.assertTrue(media.exists())

    def test_unknown_target_rejected(self) -> None:
        media = self.outdir / "track.wav"
        make_wav(media)

        result = self.run_helper(self.payload([{"file": str(media), "info": ""}], "mp3", "384"))

        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
