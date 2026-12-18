#!/usr/bin/env python3
"""Token usage per track (calibration of estimates): the one `usage` field of a track in team.json.

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_usage.py track usage <ID> [--stage S [--round N] --tokens N] [--wall SEC] [--estimate N]
  mb_team_usage.py track usage-collect [--workflow-dir DIR] [--external]

usage = {tokens_total, by_stage {executor, verifier, review_r<N>, fix, judge, settle, combined, adapt},
         rounds, wall_seconds, estimate_tokens, kinds {input, cache_creation, cache_read, output},
         agents [agent ids already collected]}
`track usage` ADDS tokens and wall seconds (a repeated stage accumulates); --estimate SETS the estimate.
`usage-collect` reads a Workflow run: journal.jsonl maps agentId → label (`exec:ID`, `review-r2:ID`…),
and each agent-<id>.jsonl transcript holds message.usage per turn (a streamed turn is logged several
times: counted once per message id). tokens = input + cache_creation + cache_read + output; wall = last
minus first timestamp of the agent. An agent without a transcript is reported in `missing`, never
guessed; an agent already in `usage.agents` is skipped, so a second collect adds nothing.
`--external` adds the external models (Pi `--mode json`, codex `exec --json`, AGR-254) from each
track's reports/<topic>/<ID>-review/*.out.md: kinds, tokens and `cost_usd` (Pi reports it); each file
once (`usage.sources`); an output without usage (text mode) is listed in `no_usage`.
Exit: 0 ok · 2 bad input.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_ext_usage as ext_usage  # noqa: E402
import mb_team_state as st  # noqa: E402
from mb_team_state import TeamError  # noqa: E402

STAGES = ("executor", "verifier", "review", "fix", "judge", "settle", "combined", "adapt")
# Workflow agent label prefix → stage (mb-team-track.js opts labels)
LABELS = {
    "exec": "executor",
    "verify": "verifier",
    "fix": "fix",
    "judge": "judge",
    "settle": "settle",
    "adapt": "adapt",
}
KINDS = {
    "input_tokens": "input",
    "cache_creation_input_tokens": "cache_creation",
    "cache_read_input_tokens": "cache_read",
    "output_tokens": "output",
}


def stage_key(stage: str, round_no: int | None) -> str:
    if stage not in STAGES:
        raise TeamError(f"--stage '{stage}' not in {list(STAGES)}")
    return f"review_r{round_no}" if stage == "review" and round_no else stage


def add(
    track: dict,
    key: str | None,
    tokens: int,
    wall: float = 0,
    kinds: dict | None = None,
    agent: str | None = None,
    cost: float | None = None,
    source: str | None = None,
) -> None:
    """Accumulate into track['usage']; the one place that shapes the field."""
    u = track.setdefault(
        "usage", {"tokens_total": 0, "by_stage": {}, "rounds": 0, "wall_seconds": 0}
    )
    if key:
        u["by_stage"][key] = u["by_stage"].get(key, 0) + tokens
        u["tokens_total"] += tokens
        if key.startswith("review_r"):
            u["rounds"] = max(u["rounds"], int(key[len("review_r") :]))
    u["wall_seconds"] = round(u["wall_seconds"] + wall, 3)
    for k, v in (kinds or {}).items():
        u.setdefault("kinds", {})[k] = u.get("kinds", {}).get(k, 0) + v
    if agent:
        u.setdefault("agents", []).append(agent)
    if cost is not None:
        u["cost_usd"] = round(u.get("cost_usd", 0) + cost, 6)
    if source:
        u.setdefault("sources", []).append(source)


def _label_key(label: str) -> tuple[str, str | None]:
    """'review-r2:ID' → ('ID', 'review_r2'); unknown prefixes → (ID, None)."""
    prefix, _, tid = label.partition(":")
    if prefix.startswith("review-r") and prefix[len("review-r") :].isdigit():
        return tid, f"review_r{prefix[len('review-r') :]}"
    if prefix.startswith("combined"):
        return tid, "combined"
    return tid, LABELS.get(prefix)


def _ts(value: str) -> float | None:
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def transcript_usage(path: Path) -> tuple[dict, float]:
    """(kinds totals, wall seconds) of one agent transcript; each message id counted once."""
    kinds: dict[str, int] = {}
    seen: set[str] = set()
    stamps: list[float] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        ts = _ts(entry.get("timestamp")) if isinstance(entry, dict) else None
        if ts is not None:
            stamps.append(ts)
        msg = entry.get("message") if isinstance(entry, dict) else None
        usage = msg.get("usage") if isinstance(msg, dict) else None
        mid = msg.get("id") if isinstance(msg, dict) else None
        if not isinstance(usage, dict) or (mid and mid in seen):
            continue
        if mid:
            seen.add(mid)
        for src, kind in KINDS.items():
            if isinstance(usage.get(src), int):
                kinds[kind] = kinds.get(kind, 0) + usage[src]
    return kinds, (max(stamps) - min(stamps)) if stamps else 0.0


def collect(bank: str, topic: str, run_dir: Path) -> dict:
    journal = run_dir / "journal.jsonl"
    if not journal.is_file():
        raise TeamError(f"{run_dir}: no journal.jsonl (pass the Workflow run directory)")
    started = {}
    for line in journal.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(e, dict)
            and e.get("type") == "started"
            and e.get("agentId")
            and e.get("label")
        ):
            started[e["agentId"]] = e["label"]
    report: dict = {"added": {}, "missing": [], "unknown_tracks": [], "unknown_stages": []}
    with st.locked(bank, topic) as team:
        by_id = {t["id"]: t for t in team["tracks"]}
        for agent, label in started.items():
            tid, key = _label_key(label)
            if tid not in by_id:
                if tid not in report["unknown_tracks"]:
                    report["unknown_tracks"].append(tid)
                continue
            if key is None:
                report["unknown_stages"].append(label)
                continue
            if agent in (by_id[tid].get("usage") or {}).get("agents", []):
                continue
            path = run_dir / f"agent-{agent}.jsonl"
            if not path.is_file():
                report["missing"].append({"label": label, "agent": agent})
                continue
            kinds, wall = transcript_usage(path)
            tokens = sum(kinds.values())
            add(by_id[tid], key, tokens, wall, kinds, agent)
            report["added"][label] = tokens
    return report


# Workflow output names (mb-team-track.js stems): <run>-<start>-<step>.out.md
_OUT = re.compile(
    r"-(?:round(?P<round>\d+)|(?P<verify>verify)|(?P<combined>combined)\d+|(?P<exec>exec)|(?P<fix>fix)\d+)\.out\.md$"
)


def collect_external(bank: str, topic: str) -> dict:
    """External model outputs (Pi --mode json, codex --json) under reports/<topic>/<ID>-review, once each."""
    report: dict = {"added": {}, "no_usage": []}
    base = Path(bank) / "reports" / topic
    with st.locked(bank, topic) as team:
        for track in team["tracks"]:
            rdir = base / f"{track['id']}-review"
            if not rdir.is_dir():
                continue
            done = set((track.get("usage") or {}).get("sources", []))
            for path in sorted(rdir.glob("*.out.md")):
                rel = f"{rdir.name}/{path.name}"
                m = _OUT.search(path.name)
                if rel in done or not m:
                    continue
                usage = ext_usage.parse(path.read_text(encoding="utf-8", errors="replace"))
                if usage is None:
                    report["no_usage"].append(rel)
                    continue
                key = (
                    f"review_r{m['round']}"
                    if m["round"]
                    else "verifier"
                    if m["verify"]
                    else "combined"
                    if m["combined"]
                    else "executor"
                    if m["exec"]
                    else "fix"
                )
                add(
                    track,
                    key,
                    usage["tokens"],
                    kinds=usage["kinds"],
                    cost=usage["cost_usd"],
                    source=rel,
                )
                report["added"][rel] = usage["tokens"]
    return report


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_usage.py")
    parser.add_argument("cmd", choices=("track",))
    parser.add_argument("action", choices=("usage", "usage-collect"))
    parser.add_argument("id", nargs="?", default="")
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", default="")
    parser.add_argument("--stage", default="")
    parser.add_argument("--round", type=int, default=None)
    parser.add_argument("--tokens", type=int, default=None)
    parser.add_argument("--wall", type=float, default=0.0)
    parser.add_argument("--estimate", type=int, default=None)
    parser.add_argument("--workflow-dir", default="")
    parser.add_argument(
        "--external", action="store_true", help="also read Pi/codex outputs of the tracks"
    )
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        topic = st.find_topic(bank, args.topic, closed_too=True)
        if args.action == "usage-collect":
            if not (args.workflow_dir or args.external):
                raise TeamError("usage-collect: pass --workflow-dir DIR and/or --external")
            out = collect(bank, topic, Path(args.workflow_dir)) if args.workflow_dir else {}
            if args.external:
                ext = collect_external(bank, topic)
                out = {**out, "external": ext} if args.workflow_dir else ext
            print(json.dumps(out, ensure_ascii=False))
            return 0
        if not args.id:
            raise TeamError("track usage: track id required")
        if any(v is not None and v < 0 for v in (args.tokens, args.estimate)) or args.wall < 0:
            raise TeamError("track usage: --tokens, --wall and --estimate must be >= 0")
        if bool(args.stage) != (args.tokens is not None):
            raise TeamError("track usage: --stage and --tokens go together")
        key = stage_key(args.stage, args.round) if args.stage else None
        with st.locked(bank, topic) as team:
            track = next((t for t in team["tracks"] if t["id"] == args.id), None)
            if track is None:
                raise TeamError(f"unknown track '{args.id}'")
            add(track, key, args.tokens or 0, args.wall)
            if args.estimate is not None:
                track["usage"]["estimate_tokens"] = args.estimate
            print(json.dumps(track["usage"], ensure_ascii=False))
    except TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
