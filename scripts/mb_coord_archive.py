"""Month archives of the coordination board: the write half of `mb-coord.sh compact`.

`archive` returns only when every moved entry is on disk; any OSError means the board must stay.
"""

from __future__ import annotations

import contextlib
import itertools
import os
import stat
from pathlib import Path
from typing import TextIO


def _open_month(path: Path) -> TextIO:
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags, 0o600)  # private: the board's group may not be the directory's
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        os.close(fd)
        raise OSError("%s is not a regular file with a single link" % path)
    return os.fdopen(fd, "a", encoding="utf-8", errors="surrogateescape", newline="")


def archive(bank: Path, archive_dir: Path, moved: list[dict]) -> None:
    by_month: dict[Path, list[dict]] = {}
    for e in moved:
        by_month.setdefault(archive_dir / e["date"].strftime("%Y-%m.md"), []).append(e)
    # The bank itself may be a symlink; below it a link could lead the append to any file.
    # Every path is checked before the first write, so a refused run archives nothing.
    dirs = [*itertools.takewhile(lambda p: p != bank, (archive_dir, *archive_dir.parents))]
    for path in (*dirs, *by_month):
        if path.is_symlink():
            raise OSError("%s is a symlink; replace it with a real file or directory" % path)
    grown = {p.parent for p in dirs if not p.exists()}  # directories that get a new name
    archive_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        files = {path: stack.enter_context(_open_month(path)) for path in by_month}
        for path, fh in files.items():
            if fh.tell() == 0:
                grown.add(archive_dir)
                fh.write(
                    "# COORDINATION archive %s\n\n"
                    "Moved here by `mb-coord.sh compact`; closed entries only.\n\n" % path.stem
                )
            for e in by_month[path]:
                body = "".join(e["lines"])
                fh.write(body if body.endswith("\n") else body + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    for path in grown:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
