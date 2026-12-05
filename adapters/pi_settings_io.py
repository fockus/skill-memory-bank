"""Atomic JSON I/O for the Pi settings writer and its rollback checkpoints."""

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, BinaryIO

from pi_settings_publication import sync_directory

# Settings and ownership manifests are open JSON objects.
JSONDict = dict[str, Any]


def leaf_stat(leaf: Path) -> os.stat_result | None:
    try:
        info = leaf.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"not a regular file: {leaf}")
    return info


def _unique_object(pairs: list[tuple[str, object]]) -> JSONDict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate Pi JSON key")
    return data


def _invalid_number(token: str) -> None:
    raise ValueError(f"not a JSON number: {token}")


def read_json(leaf: Path) -> tuple[JSONDict, os.stat_result | None]:
    if leaf_stat(leaf) is None:
        return {}, None
    fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"not a regular file: {leaf}")
        data = json.load(file, object_pairs_hook=_unique_object, parse_constant=_invalid_number)
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object in {leaf}")
    return data, info


def require_unchanged(dest: Path, before: os.stat_result | None) -> None:
    # Decline to replace a newly observed edit/leaf. atime may change on reads.
    def fingerprint(info: os.stat_result | None) -> tuple[int, int, int, int] | None:
        return None if info is None else (info.st_ino, info.st_dev, info.st_size, info.st_ctime_ns)
    if fingerprint(leaf_stat(dest)) != fingerprint(before):
        raise ValueError(f"file changed while editing: {dest}")


def sync_json(out: BinaryIO, before: os.stat_result | None, data: JSONDict) -> None:
    if before is not None:
        os.fchmod(out.fileno(), stat.S_IMODE(before.st_mode))
    out.write((json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))
    out.flush()
    os.fsync(out.fileno())


def publish(candidate: str | Path, dest: Path, before: os.stat_result | None) -> None:
    require_unchanged(dest, before)
    os.replace(candidate, dest)
    sync_directory(dest.parent)


def write_json(dest: Path, before: os.stat_result | None, data: JSONDict) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{dest.name}.mbtmp-", dir=dest.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            sync_json(out, before, data)
        publish(tmp, dest, before)
    finally:
        Path(tmp).unlink(missing_ok=True)
