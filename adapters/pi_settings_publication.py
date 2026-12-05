"""Private hardlink receipt for one atomic Pi settings publication.

Only a live leaf on the retained inode can prove publication. This module
never reads the witness contents or sweeps unrecorded rollback paths.
"""

import errno
import os
import re
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

NAMES = ("candidate", "witness")


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def identity(info):
    return None if info is None else [info.st_dev, info.st_ino]


def info_or_missing(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _inode_pair(value):
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int and n >= 0 for n in value)


def inspect(root, receipt):
    """Return the validated namespace and its matching regular leaves, if present."""
    if (not isinstance(receipt, dict) or set(receipt) != {"dir", "directory_inode", "inode"}
            or not isinstance(receipt["dir"], str)
            or not re.fullmatch(r"settings-[a-z0-9_]{8}", receipt["dir"])
            or not all(_inode_pair(receipt[key]) for key in ("directory_inode", "inode"))):
        raise ValueError("invalid Tintin publication receipt")
    # The ledger preflight validates every ancestor through the rollback root.
    directory = root / receipt["dir"]
    observed = info_or_missing(directory)
    if observed is None:
        return None, {}
    if (not stat.S_ISDIR(observed.st_mode) or observed.st_uid != os.geteuid()
            or stat.S_IMODE(observed.st_mode) != 0o700):
        raise ValueError(f"unsafe Tintin publication directory: {directory}")
    if identity(observed) != receipt["directory_inode"]:
        return None, {}
    leaves = {}
    for name in NAMES:
        path = directory / name
        info = info_or_missing(path)
        if info is not None:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"unsafe Tintin publication leaf: {path}")
            if identity(info) == receipt["inode"]:
                leaves[name] = path
    return directory, leaves


def was_published(root, receipt, live):
    directory, leaves = inspect(root, receipt)
    # The retained link prevents a removed live inode from being recycled.
    return (directory is not None and "witness" in leaves
            and info_or_missing(directory / "candidate") is None and identity(live) == receipt["inode"])


def stage(
    root: Path,
    write: Callable[[BinaryIO], None],
    *,
    before_write: Callable[[dict], None] | None = None,
) -> tuple[Path, dict]:
    """Stage a candidate and witness; the optional recorder sees only empty leaves."""
    root.mkdir(mode=0o700, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="settings-", dir=root))
    candidate, witness = (directory / name for name in NAMES)
    receipt = None
    try:
        fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as output:
            receipt = {"dir": directory.name, "directory_inode": identity(directory.lstat()),
                       "inode": identity(os.fstat(output.fileno()))}
            if before_write is None:
                write(output)
            os.link(candidate, witness, follow_symlinks=False)
            for parent in (directory, root, root.parent):
                sync_directory(parent)
            if before_write is not None:
                before_write(receipt)
                write(output)
        return candidate, receipt
    except BaseException:
        if receipt is not None:
            discard(root, receipt)
        else:
            directory.rmdir()
        raise


def discard(root, receipt):
    directory, leaves = inspect(root, receipt)
    for path in leaves.values():
        path.unlink()
    # Do not remove a replacement or unrelated contents inside the namespace.
    if directory is not None:
        try:
            directory.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                raise
        sync_directory(root)
