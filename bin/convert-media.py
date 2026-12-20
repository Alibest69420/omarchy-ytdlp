#!/usr/bin/env python3
"""Private ffmpeg conversion for codecs yt-dlp cannot produce directly.

The QML engine sends one JSON line on stdin:

    {
      "outdir": "/home/user/Music",
      "records": [
        {"file": "/home/user/Music/id.wav", "info": "/run/user/1000/id.info.json"}
      ],
      "target": "ac3",          # ac3 | eac3 | wv | av1 | vp9
      "bitrate": "640",         # kbps for ac3/eac3, "" otherwise
      "approved": ["/home/user/Music/track.ac3"]  # destinations the user confirmed
    }

Only the AC-3, E-AC-3, WavPack, AV1 and VP9 targets are accepted; every other
format is handled by yt-dlp itself. The helper converts each allow-listed
file, renames the result into place, removes the intermediate, and prints the
converted records on stdout so bin/embed-metadata.py tags the final files.

"approved" holds the exact destinations the user confirmed for replacement.
Before anything is converted every destination is checked: if a converted file
would replace an existing file that the user did NOT approve, nothing is
converted, the conflicts are printed as

    {"status": "conflict", "conflicts": [{"file": "/home/user/Music/x.ac3"}]}

and the helper exits with code 3 so the caller can ask the user. Approved
destinations are excluded from that report and are the only ones the helper
may replace. All other outputs are published with an atomic link that fails
if the destination exists.

A destination that appears while the helper is running (after the pre-scan,
or between the final check and the publish) is refused rather than replaced:
the record fails with "destination exists" on stderr, and the refused
destinations are printed as a conflict report on stdout (exit 1) so the caller
can name the file. Exit codes: 0 success, 1 a record failed, 2 invalid
manifest, 3 destination conflict.

Security matches bin/embed-metadata.py: each file must resolve inside
`outdir`, be a regular file with one hard link and no symlinks in its path.
Codec flags are fixed strings; titles and remote IDs never enter a child
process command line.
"""
from __future__ import annotations

import json
import os
import secrets
import stat
import subprocess
import sys
from pathlib import Path

TARGETS = {
    "ac3": {"ext": ".ac3", "audio": True},
    "eac3": {"ext": ".eac3", "audio": True},
    "wv": {"ext": ".wv", "audio": True},
    "av1": {"ext": ".mkv", "audio": False},
    "vp9": {"ext": ".mkv", "audio": False},
}

CONFLICT_EXIT = 3


def destination_for(source: Path, ext: str) -> Path:
    return source if source.suffix.lower() == ext else source.with_suffix(ext)


def occupied(path: Path) -> bool:
    # lexists: even a dangling symlink at the destination counts as taken.
    return os.path.lexists(path)


def approved_paths(raw: object, root_lexical: Path) -> set[str]:
    """Exact absolute destinations the user approved, confined to the outdir.

    An approval is only honoured for a path inside the selected output
    directory; anything else is ignored so a malformed manifest cannot widen
    the set of files the helper is allowed to replace.
    """
    if not isinstance(raw, list):
        return set()
    approved: set[str] = set()
    for value in raw:
        try:
            path = absolute(value, "approved")
        except ValueError:
            continue
        if path.is_relative_to(root_lexical):
            approved.add(str(path))
    return approved


def publish(temp: Path, final: Path, replace_ok: bool) -> None:
    """Atomically put `temp` at `final`; never replace unless approved.

    os.link is an atomic "create only if absent" operation, so no file can
    appear in the gap between a check and the final write. Approved (or
    in-place) destinations use os.replace, which is also atomic.
    """
    if replace_ok:
        os.replace(temp, final)
        return
    try:
        os.link(temp, final)
    except FileExistsError:
        raise DestinationExists
    try:
        temp.unlink()
    except FileNotFoundError:
        pass


class DestinationExists(Exception):
    """The destination appeared after the pre-scan; never replace it."""


def log(message: str) -> None:
    print(f"convert-media: {message}", file=sys.stderr)


def absolute(raw: object, label: str) -> Path:
    if not isinstance(raw, str) or raw == "":
        raise ValueError(f"missing {label}")
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError(f"{label} must be absolute")
    return Path(os.path.abspath(path))


def safe_file(raw: object, root_lexical: Path, root_resolved: Path, label: str) -> Path:
    """Return a resolved regular file inside root, rejecting symlinks/escapes."""
    lexical = absolute(raw, label)
    root_lexical = Path(os.path.abspath(root_lexical))
    if not lexical.is_relative_to(root_lexical):
        raise ValueError(f"{label} is outside its root")
    relative = lexical.relative_to(root_lexical)
    if not relative.parts:
        raise ValueError(f"{label} is the root itself")

    current = root_lexical
    for part in relative.parts:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            raise ValueError(f"{label} is missing")
        if stat.S_ISLNK(mode):
            raise ValueError(f"{label} uses a symlink")

    resolved = lexical.resolve(strict=True)
    if not resolved.is_relative_to(root_resolved):
        raise ValueError(f"{label} resolves outside its root")
    info = resolved.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{label} is not a regular file")
    if info.st_nlink != 1:
        raise ValueError(f"{label} has multiple hard links")
    return resolved


def command_for(target: str, source: Path, destination: Path, bitrate: str) -> list[str]:
    common = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if target == "ac3":
        return [*common, "-vn", "-c:a", "ac3", "-b:a", f"{bitrate}k", str(destination)]
    if target == "eac3":
        # FFmpeg's E-AC-3 encoder is still flagged experimental.
        return [*common, "-vn", "-strict", "-2", "-c:a", "eac3", "-b:a", f"{bitrate}k", str(destination)]
    if target == "wv":
        return [*common, "-vn", "-c:a", "wavpack", str(destination)]
    if target == "av1":
        return [*common, "-map", "0:v", "-map", "0:a?",
                "-c:v", "libsvtav1", "-preset", "6", "-crf", "30", "-c:a", "copy",
                str(destination)]
    if target == "vp9":
        return [*common, "-map", "0:v", "-map", "0:a?",
                "-c:v", "libvpx-vp9", "-crf", "31", "-b:v", "0", "-row-mt", "1", "-c:a", "copy",
                str(destination)]
    raise ValueError("unknown target")


def main() -> int:
    line = sys.stdin.readline()
    if line.strip() == "":
        log("missing manifest")
        return 2
    try:
        payload = json.loads(line)
        target = payload.get("target")
        if target not in TARGETS:
            raise ValueError("unknown target")
        bitrate = payload.get("bitrate", "")
        if target in ("ac3", "eac3"):
            if not (isinstance(bitrate, str) and bitrate.isdigit() and 32 <= int(bitrate) <= 1536):
                raise ValueError("invalid bitrate")
        else:
            bitrate = ""
        out_lexical = absolute(payload.get("outdir"), "outdir")
        approved_raw = payload.get("approved", [])
        if not isinstance(approved_raw, list):
            raise ValueError("invalid approved")
        records = payload.get("records")
        if not isinstance(records, list) or not records:
            raise ValueError("missing records")
    except Exception:
        log("invalid manifest")
        return 2

    try:
        out_resolved = out_lexical.resolve(strict=True)
    except OSError:
        log("output directory is missing")
        return 1
    if not out_resolved.is_dir():
        log("output directory is missing")
        return 1

    approved = approved_paths(approved_raw, out_lexical)
    conflicts: list[Path] = []
    for record in records:
        try:
            if not isinstance(record, dict):
                continue
            scan_source = safe_file(record.get("file"), out_lexical, out_resolved, "file")
            scan_final = destination_for(scan_source, TARGETS[target]["ext"])
            # An approved destination is the one thing the user did decide to
            # replace; every other existing destination needs a new decision.
            if (scan_final != scan_source and occupied(scan_final)
                    and str(scan_final) not in approved):
                conflicts.append(scan_final)
        except Exception:
            # Invalid records are reported by the conversion pass.
            continue
    if conflicts:
        # Convert nothing until the caller's user has decided about these.
        print(json.dumps({
            "status": "conflict",
            "conflicts": [{"file": str(path)} for path in conflicts],
        }))
        return CONFLICT_EXIT

    converted_records: list[dict] = []
    race_conflicts: list[Path] = []
    failures = 0
    for record in records:
        temp: Path | None = None
        source: Path | None = None
        final: Path | None = None
        try:
            if not isinstance(record, dict):
                raise ValueError("invalid record")
            source = safe_file(record.get("file"), out_lexical, out_resolved, "file")
            info = record.get("info")
            if not isinstance(info, str):
                info = ""

            specification = TARGETS[target]
            ext = specification["ext"]
            final = destination_for(source, ext)
            # In-place conversions replace their own source by definition;
            # otherwise only paths the user approved may be replaced.
            replace_ok = final == source or str(final) in approved
            if not replace_ok and final != source and occupied(final):
                # The destination appeared after the pre-scan; never replace a
                # file without the caller's approval.
                raise DestinationExists
            temp = final.parent / f".{final.stem}.conv-{secrets.token_hex(6)}{final.suffix}"

            result = subprocess.run(
                command_for(target, source, temp, bitrate),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            if result.returncode != 0:
                raise RuntimeError("ffmpeg could not convert the file")
            # Publish atomically. For an unapproved destination os.link fails
            # if anything was created during the encode, so no file can be
            # replaced in the gap between the check and the final write.
            publish(temp, final, replace_ok)
            temp = None
            if final != source:
                os.remove(source)
            converted_records.append({"file": str(final), "info": info})
        except DestinationExists:
            log("destination exists")
            if final is not None:
                race_conflicts.append(final)
            failures += 1
        except Exception:
            # Never include a path in this diagnostic.
            log("refused or failed a media conversion")
            failures += 1
        finally:
            if temp is not None:
                try:
                    temp.unlink()
                except FileNotFoundError:
                    pass

    if race_conflicts:
        # Name the refused destinations so the caller can show which file
        # already exists; exit stays 1 because other records may have failed
        # for unrelated reasons.
        print(json.dumps({
            "status": "conflict",
            "conflicts": [{"file": str(path)} for path in race_conflicts],
        }))
        return 1
    print(json.dumps({"records": converted_records}))
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # Do not emit a traceback that could contain private paths or values.
        log("internal failure")
        sys.exit(1)
