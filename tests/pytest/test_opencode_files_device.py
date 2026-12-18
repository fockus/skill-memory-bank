"""A reboot can renumber the disk (st_dev): the installer must still know its own OpenCode link and backup."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))
import opencode_files as oc  # noqa: E402


@pytest.fixture
def link(tmp_path):
    path = tmp_path / "memory-bank"
    path.symlink_to(tmp_path / "skill")
    return path


def renumbered(path: Path) -> int:
    device = path.lstat().st_dev
    return device ^ 4


def test_link_recorded_under_another_device_number_is_recognized(link):
    recorded = oc.fingerprint(link, alias=True, device=renumbered(link))
    assert recorded != oc.fingerprint(link, alias=True)
    assert oc.same_identity(recorded, link, alias=True)


def test_replaced_link_is_not_recognized(link):
    recorded = oc.fingerprint(link, alias=True, device=renumbered(link))
    info = link.lstat()
    keep = link.with_name("keep")
    link.rename(keep)  # the old inode stays in use
    link.symlink_to(os.readlink(keep))
    assert not oc.same_identity(recorded, link, alias=True)
    foreign = hashlib.sha256(f"{info.st_dev}:{info.st_ino}:/elsewhere".encode()).hexdigest()
    assert not oc.same_identity("symlink:" + foreign, keep, alias=True)


def test_backup_is_recognized_until_its_content_changes(tmp_path):
    backup = tmp_path / "backup"
    (backup / "sub").mkdir(parents=True)
    (backup / "sub" / "SKILL.md").write_text("mine")
    recorded = oc.members_hash(oc.backup_members(backup), renumbered(backup))
    assert oc.same_identity(recorded, backup, directory=True)
    (backup / "sub" / "SKILL.md").write_text("edited")
    assert not oc.same_identity(recorded, backup, directory=True)
