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

The output tree is pinned with directory file descriptors. Every path component
is opened with O_DIRECTORY|O_NOFOLLOW once, and the final write uses those
descriptors (linkat/renameat via dir_fd). A parent directory swapped after
validation cannot redirect an approved replacement outside the selected folder.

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
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def log(message: str) -> None:
    print(f"publish-downloads: {message}", file=sys.stderr)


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


def parts_under(path: Path, root: Path, label: str) -> list[str]:
    """Return the path components below root, rejecting escapes."""
    if not path.is_relative_to(root):
        raise ValueError(f"{label} is outside its root")
    relative = path.relative_to(root)
    if not relative.parts:
        raise ValueError(f"{label} is its root")
    return list(relative.parts)


def close_all(fds: list[int]) -> None:
    for fd in fds:
        try:
            os.close(fd)
        except OSError:
            pass


def open_parent(base_fd: int, parts: list[str], create: bool) -> tuple[int, list[int]]:
    """Pin the directory holding parts[-1]; return it and all fds opened."""
    opened: list[int] = []
    current = base_fd
    try:
        for part in parts[:-1]:
            try:
                fd = os.open(part, DIR_FLAGS, dir_fd=current)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o700, dir_fd=current)
                fd = os.open(part, DIR_FLAGS, dir_fd=current)
            opened.append(fd)
            current = fd
        return current, opened
    except Exception:
        close_all(opened)
        raise


def entry_info(dir_fd: int, name: str) -> os.stat_result | None:
    """Stat a name relative to a pinned dir, without following symlinks."""
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def validate_source(dir_fd: int, name: str) -> None:
    info = entry_info(dir_fd, name)
    if info is None:
        raise ValueError("staged file is missing")
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("staged file is a symlink")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("staged file is not regular")
    if info.st_nlink != 1:
        raise ValueError("staged file has multiple hard links")


def publish(pinned_source_fd: int, source_name: str,
            pinned_final_fd: int, final_name: str, replace_ok: bool) -> None:
    """Atomically publish the pinned source; never replace without approval."""
    if replace_ok:
        os.replace(source_name, final_name,
                   src_dir_fd=pinned_source_fd, dst_dir_fd=pinned_final_fd)
        return
    try:
        os.link(source_name, final_name,
                src_dir_fd=pinned_source_fd, dst_dir_fd=pinned_final_fd,
                follow_symlinks=False)
    except FileExistsError:
        raise DestinationExists
    try:
        os.unlink(source_name, dir_fd=pinned_source_fd)
    except FileNotFoundError:
        pass


def report_conflicts(conflicts: list[str]) -> None:
    print(json.dumps({
        "status": "conflict",
        "conflicts": [{"file": path} for path in conflicts],
    }))


def main() -> int:
    line = sys.stdin.readline()
    if line.strip() == "":
        log("missing manifest")
        return 2
    try:
        payload = json.loads(line)
        out_lexical = absolute(payload.get("outdir"), "outdir")
        stage_lexical = absolute(payload.get("stagedir"), "stagedir")
        approved_raw = payload.get("approved", [])
        if not isinstance(approved_raw, list):
            raise ValueError("invalid approved")
        records = payload.get("records")
        if not isinstance(records, list) or not records:
            raise ValueError("missing records")
    except Exception:
        log("invalid manifest")
        return 2

    approved = approved_paths(approved_raw, out_lexical)
    if stage_lexical.parent != out_lexical:
        log("invalid staging directory")
        return 1
    if not stage_lexical.name.startswith(".ytdlp-stage."):
        log("invalid staging directory")
        return 1

    # Pin the output root and staging directory by descriptor. O_NOFOLLOW
    # rejects a symlink root and prevents a late redirect of the whole tree.
    fds: list[int] = []
    try:
        root_fd = os.open(out_lexical, DIR_FLAGS)
    except OSError:
        log("output directory is missing or not a directory")
        return 1
    fds.append(root_fd)

    try:
        stage_info = entry_info(root_fd, stage_lexical.name)
        if (stage_info is None or stat.S_ISLNK(stage_info.st_mode)
                or not stat.S_ISDIR(stage_info.st_mode)
                or stat.S_IMODE(stage_info.st_mode) != 0o700):
            log("invalid staging directory")
            return 1
        try:
            stage_fd = os.open(stage_lexical.name, DIR_FLAGS, dir_fd=root_fd)
        except OSError:
            log("invalid staging directory")
            return 1
        fds.append(stage_fd)

        # Validate every record and pin both directories before touching any
        # destination. Missing parents of final paths are created once, through
        # the pinned output root.
        targets: list[tuple[int, str, int, str, str, str]] = []
        conflicts: list[str] = []
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("invalid record")
            staged = absolute(record.get("staged"), "staged")
            final = absolute(record.get("final"), "final")
            staged_parts = parts_under(staged, stage_lexical, "staged")
            final_parts = parts_under(final, out_lexical, "final")

            source_parent_fd, source_opened = open_parent(stage_fd, staged_parts, False)
            fds.extend(source_opened)
            validate_source(source_parent_fd, staged_parts[-1])

            final_parent_fd, final_opened = open_parent(root_fd, final_parts, True)
            fds.extend(final_opened)

            info = record.get("info")
            info = info if isinstance(info, str) else ""
            targets.append((source_parent_fd, staged_parts[-1],
                            final_parent_fd, final_parts[-1], str(final), info))
            if str(final) not in approved and entry_info(final_parent_fd, final_parts[-1]) is not None:
                conflicts.append(str(final))
    except Exception:
        log("invalid publish record")
        close_all(fds)
        return 1

    if conflicts:
        report_conflicts(conflicts)
        close_all(fds)
        return CONFLICT_EXIT

    published: list[dict] = []
    races: list[str] = []
    failures = 0
    for source_fd, source_name, final_fd, final_name, final_path, info in targets:
        try:
            publish(source_fd, source_name, final_fd, final_name,
                    final_path in approved)
            published.append({"file": final_path, "info": info})
        except DestinationExists:
            log("destination exists")
            races.append(final_path)
            failures += 1
        except Exception:
            log("refused or failed a file publication")
            failures += 1

    close_all(fds)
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
