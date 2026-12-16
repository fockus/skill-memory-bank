"""Rotate generated history only. Unlike manual compaction, never prune plans or notes."""

import os
import re
import stat
import sys
import time
from pathlib import Path

# Same windows as mb-compact.sh and mb-handoff.sh --rotate, without deletion.
KEEP_HANDOFFS = 10
HANDOFF = re.compile(r"\d{4}-\d{2}-\d{2}T\d{6}(?:-\d+)?Z\.md")
SESSION = re.compile(r"\d{4}-\d{2}-\d{2}_\d{4}_([0-9a-f]{8,24})\.md")


def move_once(source: Path, folder: Path, original: os.stat_result) -> None:
    if folder.is_symlink():
        return
    folder.mkdir(exist_ok=True)
    target = folder / source.name
    # Link first so simultaneous runs cannot overwrite an existing archive.
    try:
        os.link(source, target, follow_symlinks=False)
    except FileExistsError:
        return
    current = source.lstat()
    if os.path.samestat(original, current) and original.st_mtime_ns == current.st_mtime_ns:
        source.unlink()


def rotate_handoffs(directory: Path) -> None:
    archive = directory / "archive"
    if directory.is_symlink() or archive.is_symlink() or not archive.is_dir():
        return
    files = [p for p in archive.iterdir() if HANDOFF.fullmatch(p.name) and not p.is_symlink()]
    files.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    for path in files[KEEP_HANDOFFS:]:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            move_once(path, archive / path.name[:7], info)


def archive_session(path: Path, info: os.stat_result, identity: str) -> None:
    # Codex rewrites even summarized records while resuming an old conversation.
    lock = path.parent / f".codex-{identity[:16]}.lock"
    target = path.parent / "archive"
    if lock.is_symlink():
        return
    if not lock.exists():
        move_once(path, target, info)
        return
    if not lock.is_file():
        return
    try:
        import fcntl

        with lock.open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            move_once(path, target, info)
    except (ImportError, BlockingIOError):
        return


def rotate_sessions(directory: Path, current: str) -> None:
    if directory.is_symlink() or not directory.is_dir():
        return
    days = int(os.environ.get("MB_SESSION_AGE_DAYS", "30"))
    cutoff = time.time() - max(days, 1) * 86400
    recent = directory / "_recent.md"
    if recent.is_symlink():
        return
    summaries = recent.read_text(encoding="utf-8") if recent.is_file() else ""
    active = {current, os.getenv("MB_SESSION_ID"), os.getenv("CLAUDE_CODE_SESSION_ID")}
    for path in directory.iterdir():
        match = SESSION.fullmatch(path.name)
        if not match or match[1] in summaries:
            continue
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mtime >= cutoff:
            continue
        with path.open("rb") as stream:
            header = stream.read(4096).split(b"\n---\n", 1)[0].decode("utf-8", "ignore")
        session = re.search(r"^session_id: (\S+)$", header, re.MULTILINE)
        if not session or session[1] in active or "summarized: true" not in header.splitlines():
            continue
        archive_session(path, info, match[1])


def main(bank: Path, current: str = "") -> None:
    if bank.is_symlink() or not bank.is_dir():
        return
    rotate_sessions(bank / "session", current)
    rotate_handoffs(bank / "handoff")


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]), *sys.argv[2:])
    except (OSError, ValueError) as exc:
        sys.exit(f"[mb-history] rotation skipped: {exc}")
