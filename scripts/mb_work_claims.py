"""Atomic parallel admission. Only the short claim transaction holds the lock."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from mb_work_items import parse_work_items
from mb_work_waves import conflicts, declared_files, dependencies

_PLAN_BOX_RE = re.compile(r"^\s*-\s+(?:([⬜✅])|\[([ xX])\])", re.M)


def _identity(state: dict) -> str:
    return state.get("source_path") or state["source"]


def _key(state: dict) -> str:
    # Preserve the source hash for opaque legacy callers and old live slots.
    key = state["source"]
    if "claim" in state:
        key = f"{_identity(state)}#{state['item_no']}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _snapshot(state: dict) -> None:
    if state["source"] not in ("plan", "spec") or not state["source_path"]:
        return
    path = Path(state["source_path"])
    if not path.is_file():
        return
    items = [asdict(it) for it in parse_work_items(path) if it.item_no == state["item_no"]]
    if len(items) == 1:
        item = items[0]
        state["claim"] = {
            "files": sorted(declared_files(item)),
            "deps": sorted(dependencies(item)),
            "topic": item["topic"],
        }


def _unfinished_prereqs(state: dict) -> list[str]:
    """Same-source prerequisites of the claimed item that are not done yet."""
    deps = set(state.get("claim", {}).get("deps", ()))
    if not deps:
        return []
    items = parse_work_items(Path(state["source_path"]))
    return sorted(str(it.item_no) for it in items if str(it.item_no) in deps and not _done(it))


def _done(item) -> bool:
    # Plan stages also tick DoD with emoji, which the item parser does not read.
    if item.source != "plan":
        return item.status == "done"
    marks = _PLAN_BOX_RE.findall(item.body)
    return bool(marks) and all(emoji == "✅" or box.lower() == "x" for emoji, box in marks)


def _conflict(a: dict, b: dict) -> bool:
    same = _identity(a) == _identity(b)
    if "claim" not in a or "claim" not in b:
        # Legacy runs hold a whole source. A category without a locator cannot
        # safely be reduced to a single stage.
        return same or a["source"] == b["source"]
    x, y = a["claim"], b["claim"]
    an, bn = str(a["item_no"]), str(b["item_no"])
    if same and (an == bn or an in y["deps"] or bn in x["deps"]):
        return True
    if f"{x['topic']}#{an}" in y["deps"] or f"{y['topic']}#{bn}" in x["deps"]:
        return True
    return conflicts(x["files"], y["files"])


def _live(index: Path):
    for entry in index.iterdir():
        if len(entry.name) != 16 or not entry.is_file():
            continue
        owner = entry.read_text().strip()
        if not owner or Path(owner).name != owner:
            continue
        slot = index.parent / f"{owner}.json"
        if not slot.is_file():
            continue
        state = json.loads(slot.read_text())
        if state["phase"] != "done" and _key(state) == entry.name:
            yield state


def _publish(index: Path, slot: Path, tmp: Path, takeover: bool) -> int:
    candidate = json.loads(tmp.read_text())
    owner = candidate["run_id"]
    if Path(owner).name != owner or not owner or slot.name != owner + ".json":
        raise ValueError("invalid run id")
    _snapshot(candidate)
    for live in _live(index):
        if live["run_id"] == owner:
            if _identity(live) != _identity(candidate) or live["item_no"] != candidate["item_no"]:
                raise ValueError("run already owns another live item")
            # A resume must retain the original declaration, budget and proof.
            scope_changed = "claim" in live and live["claim"] != candidate.get("claim")
            if scope_changed or live.get("decl") != candidate.get("decl"):
                raise ValueError("live declaration changed; clear the abandoned run first")
            return 0
        if _conflict(candidate, live) and not (takeover and _key(candidate) == _key(live)):
            print(
                f"[work-state] source '{candidate['source']}' already claimed by run {live['run_id']}; pass --takeover to override the same item",
                file=sys.stderr,
            )
            return 4

    unfinished = _unfinished_prereqs(candidate)
    if unfinished:
        print(
            f"[work-state] item {candidate['item_no']} waits for unfinished prerequisite(s) {', '.join(unfinished)}",
            file=sys.stderr,
        )
        return 4

    # Install the index first. If interrupted before publishing the slot the
    # dangling index is ignored, and no new worker has been admitted.
    tmp.write_text(json.dumps(candidate) + "\n")
    with tempfile.NamedTemporaryFile(dir=index, mode="w", delete=False) as handle:
        handle.write(owner + "\n")
    os.replace(handle.name, index / _key(candidate))
    tmp.replace(slot)
    return 0


def main(args: list[str]) -> int:
    op, bank, *rest = args
    index = Path(bank) / ".work-state" / "by-source"
    if op == "lookup" and not index.is_dir():
        return 0
    index.mkdir(parents=True, exist_ok=True)
    with (index / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if op == "lookup":
            path, own = rest
            for state in _live(index):
                if state["run_id"] != own and path in (state["source"], _identity(state)):
                    print(state["run_id"])
                    break
            return 0
        slot = Path(rest[0])
        if op == "release":
            state = json.loads(slot.read_text())
            entry = index / _key(state)
            if entry.is_file() and entry.read_text().strip() == state["run_id"]:
                entry.unlink()
            return 0
        if op != "publish":
            raise ValueError("unknown claim operation")
        tmp = Path(rest[1])
        try:
            return _publish(index, slot, tmp, rest[2] == "1")
        finally:
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit(f"[work-state] cannot update claim: {exc}")
