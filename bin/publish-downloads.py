#!/usr/bin/env python3
"""Publish staged downloads into the output folder without clobbering files.

Reads one JSON line on stdin:

    {
      "outdir": "/home/user/Music",
      "stagedir": "/home/user/Music/.ytdlp-stage.XXXXXXXX",
      "records": [
        {"staged": "/home/user/Music/.ytdlp-stage.X/track.opus",
         "final": "/home/user/Music/track.opus",
         "info": "/run/user/1000/track.info.json"}
      ],
      "approved": ["/home/user/Music/track.opus"]
    }

yt-dlp writes only into the private staging directory. This helper moves each
file to its final path: an approved destination may be replaced with an atomic
os.replace; every other destination is published with an atomic os.link that
fails if the file exists. A file that appears after the pre-scan is therefore
refused, not overwritten.

An occupied, unapproved destination stops the run before anything is published:
{"status": "conflict", "conflicts": [{"file": "..."}]} is printed and exit code
is 3, so the caller can ask the user. A destination that appears mid-publish is
reported the same way with exit code 1. On success the final records are
printed as {"records": [{"file": ..., "info": ...}]}.

Exit codes: 0 success, 1 a record failed, 2 invalid manifest, 3 conflict.
"""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

CONFLICT_EXIT = 3


def log(message: str) -> None:
    print(f"publish-downloads: {message}", file=sys.stderr)


def occupied(path: Path) -> bool:
    # lexists: even a dangling symlink at the destination counts as taken.
    return os.path.lexists(path)


class DestinationExists(Exception):
    """An unapproved destination appeared; never replace it."""


def absolute(raw: object, label: str) -> Path:
    if not isinstance(raw, str) or raw == "":
        raise ValueError(f"missing {label}")
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError(f"{label} must be absolute")
    return Path(os.path.abspath(path))


def approved_paths(raw: object, root_lexical: Path) -> set[str]:
    """Exact absolute destinations the user approved, confined to outdir."""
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


def staging_dir(raw: object, root_lexical: Path, root_resolved: Path) -> tuple[Path, Path]:
    """Validate the private staging directory is a fresh child of outdir."""
    stage = absolute(raw, "stagedir")
    if stage.parent != root_lexical:
        raise ValueError("staging dir is not a direct child of the output dir")
    if not stage.name.startswith(".ytdlp-stage."):
        raise ValueError("unexpected staging dir name")
    if stage.is_symlink():
        raise ValueError("staging dir is a symlink")
    if stat.S_IMODE(stage.stat().st_mode) != 0o700:
        raise ValueError("staging dir is not mode 0700")
    resolved = stage.resolve(strict=True)
    if not resolved.is_relative_to(root_resolved):
        raise ValueError("staging dir resolves outside the output dir")
    return stage, resolved


def safe_file(raw: object, root_lexical: Path, root_resolved: Path, label: str) -> Path:
    """Return a resolved regular file inside root, rejecting symlinks/escapes."""
    lexical = absolute(raw, label)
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


def final_target(raw: object, root_lexical: Path) -> Path:
    """Validate that a final destination is lexically inside the output dir."""
    lexical = absolute(raw, "final")
    if not lexical.is_relative_to(root_lexical):
        raise ValueError("final destination is outside the output dir")
    relative = lexical.relative_to(root_lexical)
    if not relative.parts:
        raise ValueError("final destination is the output dir itself")
    return lexical


def prepare_parent(final: Path, root_lexical: Path, root_resolved: Path) -> None:
    """Create missing parent directories, refusing any symlink in the path."""
    relative = final.relative_to(root_lexical)
    current = root_lexical
    for part in relative.parts[:-1]:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            current.mkdir()
            mode = current.lstat().st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise ValueError("unsafe parent directory")
    if not current.resolve(strict=True).is_relative_to(root_resolved):
        raise ValueError("parent resolves outside the output dir")


def publish(temp: Path, final: Path, replace_ok: bool) -> None:
    """Atomically put `temp` at `final`; never replace unless approved."""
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


def report_conflicts(conflicts: list[Path]) -> None:
    print(json.dumps({
        "status": "conflict",
        "conflicts": [{"file": str(path)} for path in conflicts],
    }))


def main() -> int:
    line = sys.stdin.readline()
    if line.strip() == "":
        log("missing manifest")
        return 2
    try:
        payload = json.loads(line)
        out_lexical = absolute(payload.get("outdir"), "outdir")
        stage_raw = payload.get("stagedir")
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

    try:
        stage_lexical, stage_resolved = staging_dir(stage_raw, out_lexical, out_resolved)
    except Exception:
        log("invalid staging directory")
        return 1

    approved = approved_paths(approved_raw, out_lexical)

    # Validate every record and refuse occupied unapproved destinations before
    # publishing anything. The caller can then ask the user about all of them.
    try:
        targets: list[tuple[Path, Path, str]] = []
        conflicts: list[Path] = []
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("invalid record")
            staged = safe_file(record.get("staged"), stage_lexical, stage_resolved, "staged")
            final = final_target(record.get("final"), out_lexical)
            info = record.get("info")
            info = info if isinstance(info, str) else ""
            targets.append((staged, final, info))
            if str(final) not in approved and occupied(final):
                conflicts.append(final)
    except Exception:
        log("invalid publish record")
        return 1

    if conflicts:
        report_conflicts(conflicts)
        return CONFLICT_EXIT

    published: list[dict] = []
    races: list[Path] = []
    failures = 0
    for staged, final, info in targets:
        try:
            # yt-dlp creates directories for templates with subfolders; do the
            # same here, but never follow a symlink while creating them.
            prepare_parent(final, out_lexical, out_resolved)
            publish(staged, final, str(final) in approved)
            published.append({"file": str(final), "info": info})
        except DestinationExists:
            log("destination exists")
            races.append(final)
            failures += 1
        except Exception:
            log("refused or failed a file publication")
            failures += 1

    if races:
        report_conflicts(races)
        return 1
    print(json.dumps({"records": published}))
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # Do not emit a traceback that could contain a private path or value.
        log("internal failure")
        sys.exit(1)
