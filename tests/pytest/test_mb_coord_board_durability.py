"""mb_coord_board.compact: the archive is on disk before the board loses the entries."""

from __future__ import annotations

import os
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
