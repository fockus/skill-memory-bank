#!/usr/bin/env python3
"""ADaPT for MB Team tracks (AGR-226): `mb-team.sh adapt record|split`.

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_adapt.py adapt record <ID> --reason complexity_escalation|not_converging|no_go [--action split|escalate] [--from FILE]
  mb_team_adapt.py adapt split <ID> [--from FILE] [--tier T]
  mb_team_adapt.py adapt clear <ID> --note N                     # resolved without a split (e.g. escalated)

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
import copy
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
        # an ADaPT stop voids any started or recorded acceptance: no verdict or commit until it is resolved
        track.pop("judge_start", None)
        track.pop("verdict", None)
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


def clear(bank: str, topic: str, tid: str, note: str) -> dict:
    """Resolve a stop without a split (e.g. after `tier escalate`): the track goes back to planned."""
    if not note.strip():
        raise TeamError("adapt clear: --note is required (how the stop was resolved)")
    with st.locked(bank, topic) as team:
        track = next((t for t in team["tracks"] if t["id"] == tid), None)
        if track is None or not track.get("adapt"):
            raise TeamError(f"track {tid}: no active ADaPT stop", 1)
        if track.get("split_into") or track["status"] in st.TERMINAL:
            raise TeamError(
                f"track {tid} is {track['status']} (split into {track.get('split_into')}): nothing to clear",
                1,
            )
        track.setdefault("adapt_history", []).append(
            {**track.pop("adapt"), "cleared": note, "cleared_at": st.now()}
        )
        track["status"] = "planned"
    st.board(bank, "STATUS", f"{tid} ADAPT cleared: {note}", track=tid)
    return {"id": tid, "status": "planned"}


# Fields a sub-track never inherits: its own run, acceptance and ADaPT state start fresh.
_FRESH = {
    "status": "planned",
    "run_id": None,
    "fix_cycle": 0,
    "collected": False,
    "dispatched_at": None,
    "returned_at": None,
    "summary": None,
}
_DROP = ("adapt", "split_into", "verdict", "judge_start", "escalations")


def split(bank: str, topic: str, tid: str, source: str, tier: str) -> list[str]:
    """Parent cancelled + every sub-track + re-pointed deps in ONE team.json write: any error writes nothing."""
    block = _block(source) if source else None
    tiers = st.configs(bank)[2]["tiers"]
    if tier and tier not in (tiers.get("order") or []):
        raise TeamError(f"--tier '{tier}' is not in team.tiers.order {tiers.get('order')}")
    with st.locked(bank, topic) as team:
        parent = next((t for t in team["tracks"] if t["id"] == tid), None)
        if parent is None:
            raise TeamError(f"unknown track '{tid}'")
        if not st.can_move(parent["status"], "cancelled"):
            raise TeamError(f"track {tid} is {parent['status']}: nothing to split", 1)
        subs = (block or {}).get("proposed_subitems") or (parent.get("adapt") or {}).get(
            "proposed_subitems"
        )
        if not subs:
            raise TeamError(
                f"track {tid}: no proposed sub-items; pass --from <file with a complexity_escalation block>",
                3,
            )
        ids = [f"{tid}{i}" for i in range(1, len(subs) + 1)]
        bad = [
            i for i in ids if not st.ID_RE.fullmatch(i) or any(t["id"] == i for t in team["tracks"])
        ]
        if bad:
            raise TeamError(f"track {tid}: sub-track ids {bad} are invalid or taken", 1)
        base = f"reports/{topic}"
        children = []
        for sid, sub in zip(ids, subs, strict=True):
            child = {k: copy.deepcopy(v) for k, v in parent.items() if k not in _DROP}
            child.update(
                _FRESH,
                id=sid,
                title=sub["title"][:80],
                files=list(sub["files"]),
                task=f"Part of {tid}: {sub['title']}\n\n{parent['task']}",
                source=f"{base}/tracks/{sid}.prompt.md",
                prompt=f"{base}/tracks/{sid}.prompt.md",
                report=f"{base}/{sid}.md",
                tier=tier or parent.get("tier"),
            )
            st.resolve_track(bank, team, child)  # raises before anything is written
            children.append(child)
        parent["status"], parent["split_into"] = "cancelled", ids
        if parent.get("adapt"):  # the split resolves the stop
            parent.setdefault("adapt_history", []).append(
                {**parent.pop("adapt"), "resolved": "split", "resolved_at": st.now()}
            )
        for t in team["tracks"]:  # a track that waited for the parent now waits for all its parts
            if tid in (t.get("deps") or []) and t["id"] not in ids:
                t["deps"] = [d for d in t["deps"] if d != tid] + ids
        team["tracks"] += children
        team["closed"] = False
        for sid in ids:
            st.render_prompt(bank, team, sid)
        st.refresh_brief(bank, team)
    st.board(bank, "STATUS", f"{tid} split into {', '.join(ids)}", track=tid)
    return ids


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_adapt.py")
    parser.add_argument("cmd", choices=("adapt",))
    parser.add_argument("action", choices=("record", "split", "clear"))
    parser.add_argument("--note", default="", help="with clear: how the stop was resolved")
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
        if args.action == "clear":
            print(json.dumps(clear(bank, topic, args.id, args.note), ensure_ascii=False))
        elif args.action == "record":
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
