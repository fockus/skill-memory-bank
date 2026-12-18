"""tools/workflow_stats.py over a small fake ~/.claude/projects tree."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "workflow_stats.py"


def _run_record(root: Path, rid: str, day: str, name: str = "mb-team-track") -> None:
    session = root / "proj" / "sess"
    agents = [("a1", "exec:A", 300), ("a2", "review-r1:A", 100), ("a3", "settle:A", 100)]
    record = {"runId": rid, "workflowName": name, "timestamp": f"{day}T00:00:00Z", "totalTokens": 500,
              "durationMs": 120000, "agentCount": 3,
              "workflowProgress": [{"type": "workflow_phase"}, *(
                  {"type": "workflow_agent", "agentId": a, "label": lb, "tokens": t} for a, lb, t in agents)]}
    (session / "workflows").mkdir(parents=True, exist_ok=True)
    (session / "workflows" / f"wf_{rid}.json").write_text(json.dumps(record), encoding="utf-8")
    journal = session / "subagents" / "workflows" / rid
    journal.mkdir(parents=True)
    events = [{"agentId": "a2", "result": {"verdict": "CHANGES_REQUESTED", "findings": [{"severity": "major"}]}},
              {"agentId": "a3", "result": {"settled": "GO", "lines": []}}]
    (journal / "journal.jsonl").write_text("\n".join(map(json.dumps, events)) + "\nnot json\n", encoding="utf-8")


def _stats(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), "--projects", str(root), *args], capture_output=True, text=True)


def test_stats_report_shares_and_gate_yield_and_respect_the_dates(tmp_path):
    _run_record(tmp_path, "r1", "2026-12-01")
    _run_record(tmp_path, "r2", "2026-12-20")
    _run_record(tmp_path, "r3", "2026-12-20", name="other")
    data = json.loads(_stats(tmp_path, "--json").stdout)
    assert (data["runs"], data["median_tokens"], data["median_minutes"]) == (2, 500, 2)
    assert data["stages"]["exec"]["share"] == 60 and data["gates"] == {"settle_GO": 2}
    assert data["review_rounds_with_blocker_or_major"] == {"review-r1": "2/2"}
    assert json.loads(_stats(tmp_path, "--json", "--since", "2026-12-10").stdout)["runs"] == 1
    assert _stats(tmp_path, "--since", "2027-01-01").returncode == 1
