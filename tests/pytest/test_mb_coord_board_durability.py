"""mb_coord_board.compact: the archive is checked and on disk before the board loses the entries."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import mb_coord_board  # noqa: E402

BOARD = "# C\n\n## STATUS · 2020-01-08 · A: old\nx\n\n## STATUS · 2020-02-08 · A: newer\ny\n"


@pytest.fixture
def board(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(mb_coord_board, "KEEP_LAST", 0)
    path = tmp_path / "COORDINATION.md"
    path.write_text(BOARD, encoding="utf-8")
    return path


def _compact(board: Path) -> int:
    return mb_coord_board.compact(str(board), str(board.parent / "archive/coordination"), 1, False)


def test_compact_syncs_archives_and_directories_before_replacing_the_board(board, monkeypatch):
    synced: set[int] = set()
    before_replace: set[int] = set()
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        synced.add(os.fstat(fd).st_ino)
        real_fsync(fd)

    def replace(src, dst):
        before_replace.update(synced)
        real_replace(src, dst)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    assert _compact(board) == 0
    archive = board.parent / "archive/coordination"
    for path in (
        archive / "2020-01.md",
        archive / "2020-02.md",
        archive,
        archive.parent,
        board.parent,
    ):
        assert path.stat().st_ino in before_replace, path


@pytest.mark.parametrize("name", ["2020-02.md", "."])
def test_compact_keeps_the_board_when_the_archive_cannot_be_synced(
    board, monkeypatch, capsys, name
):
    broken = board.parent / "archive/coordination" / name
    real_fsync = os.fsync

    def fsync(fd):
        if os.path.samestat(os.fstat(fd), broken.stat()):
            raise OSError("disk error")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    assert _compact(board) == 1
    assert board.read_text(encoding="utf-8") == BOARD
    assert "board is unchanged: disk error" in capsys.readouterr().err


def test_compact_syncs_no_directory_when_every_month_file_exists(board, monkeypatch):
    archive = board.parent / "archive/coordination"
    archive.mkdir(parents=True)
    for month in ("2020-01.md", "2020-02.md"):
        (archive / month).write_text("# month\n", encoding="utf-8")
    synced: set[int] = set()
    monkeypatch.setattr(os, "fsync", lambda fd: synced.add(os.fstat(fd).st_ino))
    assert _compact(board) == 0
    assert (archive / "2020-01.md").stat().st_ino in synced
    assert not synced & {p.stat().st_ino for p in (archive, archive.parent, board.parent)}


@pytest.mark.parametrize("kind", ["hard link", "fifo"])
def test_compact_refuses_an_irregular_month_before_writing_the_valid_one(board, tmp_path, kind):
    archive = board.parent / "archive/coordination"
    archive.mkdir(parents=True)
    outside, bad = tmp_path / "outside", archive / "2020-02.md"
    outside.write_text("precious", encoding="utf-8")
    valid = archive / "2020-01.md"  # first in board order
    valid.write_text("# month\n", encoding="utf-8")
    if kind == "fifo":
        os.mkfifo(bad)
    else:
        os.link(outside, bad)
    # A subprocess: an open that blocks on the FIFO ends in TimeoutExpired, not in a hung suite.
    result = subprocess.run(
        [sys.executable, mb_coord_board.__file__, "compact", str(board), str(archive), "1"],
        env={**os.environ, "MB_COORD_KEEP_LAST": "0"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1
    assert "board is unchanged" in result.stderr
    assert board.read_text(encoding="utf-8") == BOARD
    assert valid.read_text(encoding="utf-8") == "# month\n"
    assert outside.read_text(encoding="utf-8") == "precious"
