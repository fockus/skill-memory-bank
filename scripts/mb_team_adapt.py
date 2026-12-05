#!/usr/bin/env python3
"""ADaPT for MB Team tracks (AGR-226): `mb-team.sh adapt record|split`.

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_adapt.py adapt record <ID> --reason complexity_escalation|not_converging|no_go [--action split|escalate] [--from FILE]
  mb_team_adapt.py adapt split <ID> [--from FILE] [--tier T]

record: the Workflow stops a track for a split — the executor's `complexity_escalation` block
  (its report, `--from`; validated like /mb work: 2–5 sub-items with Files), or a review loop that
  does not converge / a NO_GO. The track goes `blocked`, `track.adapt` keeps the reason, the source
  and the proposed sub-items, and a STATUS entry lands on the board.
split: the orchestrator (or planner) turns a `complexity_escalation` block — `--from FILE`, else the
  recorded one — into follow-up tracks `<ID>1`…`<ID>5`: each gets its title and Files as globs, the
  parent's task, DoD, role, deps and tier (or `--tier`); the parent is cancelled ("split into …").
Exit: 0 ok · 1 refused · 2 bad input · 3 invalid complexity_escalation block.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_state as st  # noqa: E402
from mb_team_state import TeamError  # noqa: E402
from mb_work_adapt_block import parse_escalation  # noqa: E402

REASONS = ("complexity_escalation", "not_converging", "no_go")


def _block(path: str) -> dict | None:
    """The normalized block of a report; TeamError(3) when it is invalid."""
    try:
        return parse_escalation(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise TeamError(f"--from {path}: {exc.strerror}") from exc
    except ValueError as exc:
        raise TeamError(f"invalid complexity_escalation block in {path}: {exc}", 3) from exc


def record(
    bank: str, topic: str, tid: str, reason: str, source: str, action: str = "split"
) -> dict:
    block = _block(source) if reason == "complexity_escalation" else None
    if reason == "complexity_escalation" and block is None:
        raise TeamError(f"{source}: no complexity_escalation block (references/adapt.md)", 3)
    with st.locked(bank, topic) as team:
        track = next((t for t in team["tracks"] if t["id"] == tid), None)
        if track is None:
            raise TeamError(f"unknown track '{tid}'")
        if track["status"] != "blocked":
            if not st.can_move(track["status"], "blocked"):
                raise TeamError(f"track {tid}: {track['status']} cannot stop for a split", 1)
            track["status"] = "blocked"
        track["adapt"] = {
            "reason": reason,
            "action": action,
            "source": source or None,
            "at": st.now(),
            "proposed_subitems": (block or {}).get("proposed_subitems") or [],
        }
    subs = len(track["adapt"]["proposed_subitems"])
    st.board(
        bank,
        "STATUS",
        f"{tid} ADAPT: {reason}"
        + (f", {subs} proposed sub-tracks" if subs else "")
        + (
            f" — split with `adapt split {tid}`"
            if action == "split"
            else f" — escalate with `tier escalate {tid}`"
        ),
        track=tid,
    )
    return {"id": tid, "decision": "ADAPT", **track["adapt"]}


def split(bank: str, topic: str, tid: str, source: str, tier: str) -> list[str]:
    team = st.load(bank, topic)
    parent = next((t for t in team["tracks"] if t["id"] == tid), None)
    if parent is None:
        raise TeamError(f"unknown track '{tid}'")
    if parent["status"] in st.TERMINAL:
        raise TeamError(f"track {tid} is {parent['status']}: nothing to split", 1)
    block = _block(source) if source else None
    subs = (block or {}).get("proposed_subitems") or (parent.get("adapt") or {}).get(
        "proposed_subitems"
    )
    if not subs:
        raise TeamError(
            f"track {tid}: no proposed sub-items; pass --from <file with a complexity_escalation block>",
            3,
        )
    ids = [f"{tid}{i}" for i in range(1, len(subs) + 1)]
    bad = [i for i in ids if not st.ID_RE.fullmatch(i) or any(t["id"] == i for t in team["tracks"])]
    if bad:
        raise TeamError(f"track {tid}: sub-track ids {bad} are invalid or taken", 1)
    # the parent goes terminal first, so its globs never block the sub-tracks' commits
    with st.locked(bank, topic) as locked:
        p = next(t for t in locked["tracks"] if t["id"] == tid)
        if not st.can_move(p["status"], "cancelled"):
            raise TeamError(f"track {tid}: {p['status']} cannot be split", 1)
        p["status"] = "cancelled"
        p["split_into"] = ids
    for sid, sub in zip(ids, subs, strict=True):
        argv = [
            "track",
            "add",
            sid,
            "--task",
            f"Part of {tid}: {sub['title']}\n\n{parent['task']}",
            "--title",
            sub["title"][:80],
            "--files",
            ",".join(sub["files"]),
            "--role",
            parent["role"],
            "--mb",
            bank,
            "--topic",
            topic,
        ] + (["--followup"] if team.get("closed") else [])
        argv += [x for d in parent["dod"] for x in ("--dod", d)]
        if parent.get("deps"):
            argv += ["--deps", ",".join(parent["deps"])]
        if tier or parent.get("tier"):
            argv += ["--tier", tier or parent["tier"]]
        r = st.run([sys.executable, str(st.HERE / "mb_team_tracks.py"), *argv])
        if r.returncode != 0:
            raise TeamError(f"sub-track {sid}: {r.stderr.strip()}", 1)
    st.board(bank, "STATUS", f"{tid} split into {', '.join(ids)}", track=tid)
    return ids


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_adapt.py")
    parser.add_argument("cmd", choices=("adapt",))
    parser.add_argument("action", choices=("record", "split"))
    parser.add_argument("id")
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", default="")
    parser.add_argument("--reason", choices=REASONS, default="complexity_escalation")
    parser.add_argument(
        "--action",
        dest="react",
        choices=("split", "escalate"),
        default="split",
        help="team.adapt.on_trouble",
    )
    parser.add_argument("--from", dest="source", default="")
    parser.add_argument("--tier", default="")
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        topic = st.find_topic(bank, args.topic, closed_too=True)
        if args.action == "record":
            print(
                json.dumps(
                    record(bank, topic, args.id, args.reason, args.source, args.react),
                    ensure_ascii=False,
                )
            )
        else:
            print(
                json.dumps(
                    {
                        "id": args.id,
                        "split_into": split(bank, topic, args.id, args.source, args.tier),
                    }
                )
            )
    except TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
