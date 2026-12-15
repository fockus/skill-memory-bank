"""Parallel wave assignment for `/mb work` items (AGR-073).

Items are scanned in order. An item joins the current wave when it declares a
non-empty file set that is disjoint from every member of that wave and it does
not depend on any of them; otherwise it opens the next wave. An item without
declared files always gets a wave of its own, so plans without ``Files:``
lines run strictly one item per wave, exactly as before waves existed.

File sets: plan stages declare ``**Files:** a, b`` (backticks tolerated, HTML
comments ignored); spec tasks use their C1 ``**Scope:**`` (the ``**`` default
counts as undeclared). Dependencies: spec tasks use the parsed ``blocked_by``
(C1 default = previous task); plan stages only an explicit ``**Blocked-by:**``.
Callers put items in dependency order first (:func:`topo_order`).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Collection

_FILES_RE = re.compile(r"^\s*\*\*Files:\*\*(.*)$", re.M | re.I)
_BLOCKED_RE = re.compile(r"^\s*\*\*Blocked-by:\*\*", re.M | re.I)
_COMMENT_RE = re.compile(r"<!--.*?-->")


def declared_files(item: dict) -> set[str]:
    """Return the item's declared file set (empty = undeclared)."""
    files: set[str] = set()
    for raw in _FILES_RE.findall(item.get("body", "")):
        for part in _COMMENT_RE.sub("", raw).split(","):
            path = part.strip().strip("`").strip()
            path = path[2:] if path.startswith("./") else path
            if path:
                files.add(path)
    if item.get("source") == "spec":
        files |= {s for s in item.get("scope") or [] if s != "**"}
    return files


def dependencies(item: dict) -> set[str]:
    if item.get("source") == "spec" or _BLOCKED_RE.search(item.get("body", "")):
        return {str(ref) for ref in item.get("blocked_by") or []}
    return set()


def _overlap(a: str, b: str) -> bool:
    """Conservative path/glob overlap: equal, directory prefix, or glob prefix."""
    a, b = posixpath.normpath(a), posixpath.normpath(b)
    if a == "." or b == ".":
        return True
    pa, pb = (re.split(r"[*?\[{]", path, maxsplit=1)[0] for path in (a, b))
    if pa != a or pb != b:
        return pa.startswith(pb) or pb.startswith(pa)
    da, db = a.rstrip("/") + "/", b.rstrip("/") + "/"
    return da.startswith(db) or db.startswith(da)


def conflicts(left: Collection[str], right: Collection[str]) -> bool:
    """Admission and the planner must agree, including unknown scopes."""
    return not left or not right or any(_overlap(f, g) for f in left for g in right)


class DependencyCycle(ValueError):
    """The ``Blocked-by`` graph of the items has a cycle."""


def topo_order(items: list[dict]) -> list[dict]:
    """Order items so each comes after its prerequisites.

    Stable: the earliest ready item in input order goes next, so an already
    ordered list is returned unchanged. A prerequisite outside ``items``
    imposes nothing, and an ``in-progress`` item keeps its recorded position:
    a started run is not reordered under it. Raises :class:`DependencyCycle`
    instead of guessing an order.
    """
    by_no = {str(item["item_no"]): item for item in items}
    waiting = {
        str(item["item_no"]): {dep for dep in dependencies(item) if dep in by_no}
        if item.get("status") != "in-progress"
        else set()
        for item in items
    }
    ordered: list[dict] = []
    remaining = list(items)
    while remaining:
        ready = next((it for it in remaining if not waiting[str(it["item_no"])]), None)
        if ready is None:
            cycle = ", ".join(str(it["item_no"]) for it in remaining)
            raise DependencyCycle(f"Blocked-by cycle among items {cycle}")
        remaining.remove(ready)
        ordered.append(ready)
        for deps in waiting.values():
            deps.discard(str(ready["item_no"]))
    return ordered


def assign_waves(items: list[dict]) -> list[int]:
    """Return a 1-based wave number per item, in input order (topological input expected)."""
    waves: list[int] = []
    wave = 0
    members: list[tuple[int, set[str]]] = []
    for item in items:
        files = declared_files(item)
        joins = (
            bool(files)
            and bool(members)
            and not any(
                str(no) in dependencies(item) or conflicts(files, mfiles) for no, mfiles in members
            )
        )
        if not joins:
            wave, members = wave + 1, []
        members.append((item["item_no"], files or {"*"}))
        waves.append(wave)
    return waves
