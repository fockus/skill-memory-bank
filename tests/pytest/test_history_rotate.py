"""Retention must preserve all history and stay inside the bank."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "mb-history-rotate.py"


def write(path: Path, text: str, days: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
    return path


def rotate(bank: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(bank), "current"],
        env={**os.environ, "MB_SESSION_AGE_DAYS": "30"},
        check=True,
        text=True,
        capture_output=True,
    )
    assert result.stdout == ""


def test_rotate_moves_only_old_completed_sessions(tmp_path: Path) -> None:
    sessions = tmp_path / "session"
    content = "---\nsession_id: previous\nsummarized: true\n---\n## Summary\nexample\n"
    old = write(sessions / "2025-01-01_1100_abcdef00.md", content, 45)
    keep = [
        write(sessions / "2025-01-01_1100_abcdef01.md", content, 4),
        write(sessions / "2025-01-01_1100_abcdef02.md", content.replace("previous", "current"), 45),
        write(sessions / "2025-01-01_1100_abcdef03.md", content.replace("true", "false"), 45),
        write(sessions / "2025-01-01_1100_abcdef04.md", content, 45),
        write(sessions / "_recent.md", "## 2025-01-01 11:00 (-) — abcdef04\n", 45),
        write(sessions / "manual.md", content, 45),
        write(sessions / "2025-01-01_1100_abcdef05.md", content, 45),
        write(sessions / "archive/2025-01-01_1100_abcdef05.md", "older", 60),
    ]
    snapshots = {f: f.read_bytes() for f in keep}

    rotate(tmp_path)
    rotate(tmp_path)

    assert not old.exists()
    assert (sessions / "archive" / old.name).read_text() == content
    assert {f: f.read_bytes() for f in keep} == snapshots


def test_rotate_keeps_ten_latest_handoffs_and_monthly_archives(tmp_path: Path) -> None:
    handoff = tmp_path / "handoff"
    latest = write(handoff / "latest.md", "live", 40)
    archive = handoff / "archive"
    files = [write(archive / f"2025-01-{i:02}T123456Z.md", str(i), 60 - i) for i in range(1, 13)]
    rotate(tmp_path)
    rotate(tmp_path)

    assert latest.read_text() == "live"
    assert sorted(archive.glob("*.md")) == files[2:]
    assert [(archive / "2025-01" / f.name).read_text() for f in files[:2]] == ["1", "2"]


@pytest.mark.parametrize("linked", ["session", "session/archive"])
def test_rotate_does_not_follow_links(tmp_path: Path, linked: str) -> None:
    bank = tmp_path / "bank"
    outside = tmp_path / "outside"
    outside.mkdir()
    link = bank / linked
    link.parent.mkdir(parents=True)
    link.symlink_to(outside, target_is_directory=True)
    old = write(
        bank / "session/2025-01-01_1100_abcdef00.md",
        "---\nsession_id: inactive\nsummarized: true\n---\n",
        90,
    )
    rotate(bank)
    assert old.exists()
    assert not (bank / "session/archive" / old.name).exists()


def test_rotate_leaves_record_alone_during_capture(tmp_path: Path) -> None:
    fcntl = pytest.importorskip("fcntl")
    sessions = tmp_path / "session"
    record = write(
        sessions / "2025-01-01_1100_abcdef0123456789.md",
        "---\nagent: codex\nsession_id: previous\nsummarized: true\n---\n",
        90,
    )
    with (sessions / ".codex-abcdef0123456789.lock").open("w") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        rotate(tmp_path)
        assert record.exists()
    rotate(tmp_path)
    assert (sessions / "archive" / record.name).exists()
