#!/usr/bin/env python3
"""Cost and gate yield of saved Workflow runs, read from Claude Code's own run records.

Usage: workflow_stats.py [--workflow mb-team-track] [--since YYYY-MM-DD] [--until YYYY-MM-DD]
                         [--projects ~/.claude/projects] [--json]

Reads <project>/<session>/workflows/wf_*.json (tokens, time, agents) and the run's journal.jsonl (stage results).
Token numbers are the Workflow's own counter: an external reviewer's tokens are not in it. Read-only.
Exit: 0 ok · 1 no matching run.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import statistics
import sys
from pathlib import Path


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _stage(label: str) -> str:
    return re.sub(r"(-r)?\d+$", "", label.split(":")[0]) or "?"


def _results(session: Path, run_id: str) -> list[dict]:
    path = session / "subagents" / "workflows" / run_id / "journal.jsonl"
    out = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and isinstance(event.get("result"), dict):
                out.append(event)
    return out


def collect(projects: Path, workflow: str, since: str, until: str) -> dict:
    runs, stages = [], collections.defaultdict(list)
    gates: collections.Counter = collections.Counter()
    rounds: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for path in projects.glob("*/*/workflows/wf_*.json"):
        run = _load(path)
        day = str(run.get("timestamp", ""))[:10]
        if run.get("workflowName") != workflow or (since and day < since) or (until and day > until):
            continue
        runs.append(run)
        labels = {}
        for agent in run.get("workflowProgress") or []:
            if agent.get("type") == "workflow_phase":
                continue
            label = agent.get("label") or "?"
            labels[agent.get("agentId")] = label.split(":")[0]
            stages[_stage(label)].append(agent.get("tokens") or 0)
        for event in _results(path.parent.parent, str(run.get("runId"))):
            result, label = event["result"], labels.get(event.get("agentId"), "")
            if "pass" in result:
                gates["verify_pass" if result["pass"] else "verify_fail"] += 1
            elif "findings" in result:
                rounds[label][0] += 1
                rounds[label][1] += any(
                    str(f.get("severity")).lower() in ("blocker", "major") for f in result["findings"]
                )
            elif "decision" in result:
                gates[f"judge_{result['decision']}"] += 1
            elif "settled" in result:
                gates[f"settle_{result['settled']}"] += 1
    total = sum(map(sum, stages.values())) or 1

    def median(key: str, scale: float = 1) -> float:
        return round(statistics.median([(r.get(key) or 0) / scale for r in runs]), 1) if runs else 0

    return {
        "workflow": workflow,
        "runs": len(runs),
        "median_tokens": median("totalTokens"),
        "median_minutes": median("durationMs", 60000),
        "median_agents": median("agentCount"),
        "stages": {
            name: {"agents": len(v), "share": round(100 * sum(v) / total, 1), "median_tokens": statistics.median(v)}
            for name, v in sorted(stages.items(), key=lambda kv: -sum(kv[1]))
        },
        "gates": dict(sorted(gates.items())),
        "review_rounds_with_blocker_or_major": {k: f"{v[1]}/{v[0]}" for k, v in sorted(rounds.items())},
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workflow", default="mb-team-track")
    parser.add_argument("--since", default="")
    parser.add_argument("--until", default="")
    parser.add_argument("--projects", type=Path, default=Path.home() / ".claude" / "projects")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    data = collect(args.projects, args.workflow, args.since, args.until)
    if not data["runs"]:
        print(f"no {args.workflow} run in {args.projects}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    print(f"{data['workflow']}: {data['runs']} runs · median {data['median_tokens']:.0f} tokens · "
          f"{data['median_minutes']} min · {data['median_agents']} agents")
    for name, s in data["stages"].items():
        print(f"  {name:<10} {s['share']:>5}%  {s['agents']:>4} agents  median {s['median_tokens']:.0f}")
    print("  gates: " + ", ".join(f"{k} {v}" for k, v in data["gates"].items()))
    print("  rounds with blocker/major: "
          + ", ".join(f"{k} {v}" for k, v in data["review_rounds_with_blocker_or_major"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
