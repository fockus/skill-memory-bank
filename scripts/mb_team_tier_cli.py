#!/usr/bin/env python3
"""`mb-team.sh tier …`: the CLI of pipeline tiers (mb_team_tiers.py, AGR-223).

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_tier_cli.py tier show                                  # effective team.tiers (JSON)
  mb_team_tier_cli.py tier suggest <ID> [--lines N]              # proposed tier + reasons + split hint
  mb_team_tier_cli.py tier escalate <ID> --reason R [--from T]   # one tier up, booked on the board
Exit: 0 ok · 1 refused · 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_state as st  # noqa: E402
from mb_team_tiers import next_tier, suggest  # noqa: E402


def _post(bank: str, tid: str, event: dict) -> None:
    """Board entry of one escalation; its stable id makes a repeated post a no-op."""
    board = Path(bank) / "COORDINATION.md"
    if board.is_file() and f"[{event['id']}]" in board.read_text(encoding="utf-8"):
        return
    title = (
        f"{tid} escalated: tier {event['from']} -> {event['to']}: {event['reason']} [{event['id']}]"
    )
    r = st.run(
        [
            "bash",
            st.script("mb-coord.sh"),
            "append",
            "--type",
            "STATUS",
            "--title",
            title,
            "--track",
            tid,
            "--mb",
            bank,
        ]
    )
    if r.returncode != 0:
        raise st.TeamError(
            f"board entry not posted ({r.stderr.strip()}); rerun the same command", 1
        )


def escalate(bank: str, topic: str, tiers: dict, args) -> dict:
    """One step up `order`, all under the team lock: the tier, the event and its board entry land together
    (a failed post writes nothing). Idempotent with --from; the event id dedups the board entry."""
    reason = " ".join(args.reason.split())[:200]
    if not reason:
        raise st.TeamError("tier escalate: --reason is required (e.g. 'NO_GO', 'blocker_rounds')")
    with st.locked(bank, topic) as team:
        track = next((t for t in team["tracks"] if t["id"] == args.id), None)
        if track is None:
            raise st.TeamError(f"unknown track '{args.id}'")
        cur, events = track.get("tier"), track.setdefault("escalations", [])
        done = [e for e in events if args.src and e["from"] == args.src and e["to"] == cur]
        if args.src and cur != args.src and not done:
            raise st.TeamError(f"track {args.id}: tier is {cur}, not {args.src}", 1)
        if done:
            event = done[-1]
        else:
            new = next_tier(tiers, cur) if cur else None
            if not new:
                raise st.TeamError(
                    f"track {args.id}: tier {cur or '<none>'} has no next tier in {tiers.get('order')}",
                    1,
                )
            event = {
                "id": f"{args.id}-esc{len(events) + 1}",
                "from": cur,
                "to": new,
                "reason": reason,
                "at": st.now(),
            }
            events.append(event)
            track["tier"] = new
            drop_acceptance(track)
        _post(bank, args.id, event)
    return {
        "id": args.id,
        "from": event["from"],
        "to": event["to"],
        "event": event["id"],
        "next": f"workflow-args --tracks {args.id} --start fix",
    }


def drop_acceptance(track: dict) -> None:
    """A new tier needs its own review and verdict: the old ones no longer allow a commit."""
    track.pop("verdict", None)
    track.pop("judge_start", None)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_tier_cli.py")
    parser.add_argument("cmd", choices=("tier",))
    parser.add_argument("action", choices=("show", "suggest", "escalate"))
    parser.add_argument("id", nargs="?", default="")
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", default="")
    parser.add_argument("--lines", type=int, default=None)
    parser.add_argument("--reason", default="")
    parser.add_argument(
        "--from", dest="src", default="", help="expected current tier: a retry never climbs twice"
    )
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        tiers = st.configs(bank)[2]["tiers"]
        if args.action == "show":
            print(json.dumps(tiers, ensure_ascii=False, indent=2))
            return 0
        if not args.id:
            raise st.TeamError(f"tier {args.action}: track id required")
        topic = st.find_topic(bank, args.topic, closed_too=True)
        if args.action == "suggest":
            track = next((t for t in st.load(bank, topic)["tracks"] if t["id"] == args.id), None)
            if track is None:
                raise st.TeamError(f"unknown track '{args.id}'")
            print(json.dumps(suggest(tiers, track, args.lines), ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(escalate(bank, topic, tiers, args), ensure_ascii=False))
    except ValueError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return 2
    except st.TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
