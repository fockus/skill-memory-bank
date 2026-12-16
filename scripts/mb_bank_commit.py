"""Commit a local bank using Git's partial commit and an isolated index."""

from __future__ import annotations

import os
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path


def git(*args: str, index: Path | None = None) -> str:
    env = dict(os.environ, MB_AUTO_CAPTURE="off")
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(
        ["git", *args],
        env=env,
        stdin=subprocess.DEVNULL,
        check=True,
        text=True,
        capture_output=True,
        timeout=10,
    ).stdout.strip()


def refresh(bank: Path) -> None:
    scripts = Path(__file__).parent
    if any((bank / name).is_symlink() for name in ("notes", "lessons.md", "session", "index.json")):
        raise OSError("unexpected link in bank metadata")
    subprocess.run(
        [
            sys.executable,
            str(scripts / "mb-history-rotate.py"),
            str(bank),
            os.environ.get("MB_SESSION_ID", ""),
        ],
        check=True,
        timeout=4,
    )
    if (bank / "session").is_dir():
        subprocess.run(
            ["bash", str(scripts / "mb-session-recent-rebuild.sh"), str(bank)],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=4,
        )
    if git("status", "--porcelain", "--", str(bank / "notes"), str(bank / "lessons.md")):
        if any(note.is_symlink() for note in (bank / "notes").rglob("*.md")):
            raise OSError("unexpected note link")
        subprocess.run(
            [sys.executable, str(scripts / "mb-index-json.py"), str(bank)],
            check=True,
            timeout=5,
        )


def checkpoint(subject: str, paths: list[str]) -> None:
    # Reserve the real index before checking staging. Git commits only the
    # requested paths from a copy, so a failed hook cannot leave new files staged.
    index = Path(git("rev-parse", "--git-path", "index"))
    lock = index.with_name(index.name + ".lock")
    try:
        stream = lock.open("xb")
    except FileExistsError:
        print("[mb-auto-commit] skip: Git index busy", file=sys.stderr)
        return
    published = False
    try:
        with stream, index.open("rb") as source:
            shutil.copyfileobj(source, stream)
            os.fchmod(stream.fileno(), stat.S_IMODE(os.fstat(source.fileno()).st_mode))
        if git("ls-files", "-u") or git("diff", "--cached", "--name-only", "--", paths[0]):
            print("[mb-auto-commit] skip: staged bank changes or conflicts", file=sys.stderr)
            return
        if os.environ.get("MB_CHECKPOINT_STOP") == "1":
            refresh(Path(paths[0]))
        if not git("status", "--porcelain", "--untracked-files=all", "--", *paths):
            return
        git("add", "-A", "--", *paths, index=lock)
        before = git("rev-parse", "HEAD")
        try:
            git("commit", "--only", "-q", "-m", subject, "--", *paths, index=lock)
        finally:
            # A post-commit hook can time out after Git has advanced HEAD.
            if git("rev-parse", "HEAD") != before:
                os.replace(lock, index)
                published = True
    finally:
        if not published:
            lock.unlink(missing_ok=True)
    print(f"[mb-auto-commit] committed {git('rev-parse', '--short', 'HEAD')} — {subject}")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        checkpoint(sys.argv[1], sys.argv[2:])
    except (OSError, subprocess.SubprocessError) as error:
        print(f"[mb-auto-commit] failed: {getattr(error, 'stderr', '') or error}", file=sys.stderr)
        sys.exit(1)
