"""Token usage per track (AGR-251/253 calibration): one `usage` field in team.json, filled by
`track usage` (adds) and `track usage-collect` (from a Workflow run's journal and agent transcripts)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402
from test_mb_team_workflow_args import _run  # noqa: E402


def _usage(bank: Path, tid: str = "S") -> dict:
    return next(t for t in _team(bank)["tracks"] if t["id"] == tid)["usage"]


def test_track_usage_adds_per_stage_and_keeps_one_field(tmp_path):
    bank = _tiered(tmp_path, S="medium")
    for args in (
        ["--stage", "executor", "--tokens", "100", "--wall", "30"],
        ["--stage", "executor", "--tokens", "50", "--wall", "10"],
        ["--stage", "review", "--round", "2", "--tokens", "7"],
        ["--stage", "fix", "--tokens", "3"],
        ["--estimate", "400"],
    ):
        r = _run(bank, "track", "usage", "S", *args)
        assert r.returncode == 0, r.stderr
    u = _usage(bank)
    assert u["tokens_total"] == 160 and u["wall_seconds"] == 40 and u["estimate_tokens"] == 400
    assert u["by_stage"] == {"executor": 150, "review_r2": 7, "fix": 3} and u["rounds"] == 2
    bad = _run(bank, "track", "usage", "S", "--stage", "lunch", "--tokens", "1")
    assert bad.returncode == 2
    neg = _run(bank, "track", "usage", "S", "--stage", "judge", "--tokens", "-5")
    assert neg.returncode == 2 and _usage(bank)["tokens_total"] == 160


def test_status_shows_the_track_usage(tmp_path):
    bank = _tiered(tmp_path, S="medium")
    assert _run(bank, "track", "usage", "S", "--stage", "judge", "--tokens", "1234").returncode == 0
    out = _run(bank, "status", "--json")
    assert out.returncode == 0, out.stderr
    track = json.loads(out.stdout)["tracks"][0]
    assert track["usage"]["tokens_total"] == 1234
    assert "1234" in _run(bank, "status").stdout


def _transcript(path: Path, turns: list[tuple[str, int, str]]) -> None:
    """turns: (message id, output tokens, timestamp); every turn is logged twice, as streaming does."""
    lines = []
    for mid, out, ts in turns:
        usage = {
            "input_tokens": 2,
            "cache_creation_input_tokens": 10,
            "cache_read_input_tokens": 100,
            "output_tokens": out,
        }
        entry = {"timestamp": ts, "message": {"id": mid, "usage": usage}}
        lines += [json.dumps(entry), json.dumps(entry)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_usage_collect_reads_the_run_once(tmp_path):
    bank = _tiered(tmp_path, S="medium")
    run = tmp_path / "wf_1"
    run.mkdir()
    journal = [
        {"type": "started", "agentId": "a1", "label": "exec:S"},
        {"type": "started", "agentId": "a2", "label": "review-r1:S"},
        {"type": "started", "agentId": "a3", "label": "fix:S"},
        {"type": "started", "agentId": "a4", "label": "exec:OTHER"},
    ]
    (run / "journal.jsonl").write_text(
        "\n".join(json.dumps(x) for x in journal) + "\n", encoding="utf-8"
    )
    _transcript(
        run / "agent-a1.jsonl",
        [("m1", 40, "2026-12-06T10:00:00Z"), ("m2", 60, "2026-12-06T10:05:00Z")],
    )
    _transcript(run / "agent-a2.jsonl", [("m3", 8, "2026-12-06T10:06:00Z")])
    # a3: no transcript left — reported, never guessed
    r = _run(bank, "track", "usage-collect", "--workflow-dir", str(run))
    assert r.returncode == 0, r.stderr
    report = json.loads(r.stdout)
    assert report["missing"] == [{"label": "fix:S", "agent": "a3"}] and report[
        "unknown_tracks"
    ] == ["OTHER"]
    u = _usage(bank)
    # per turn: 2 + 10 + 100 + output, each streamed line counted once
    assert u["by_stage"] == {"executor": 2 * 112 + 100, "review_r1": 112 + 8}
    assert u["tokens_total"] == 324 + 120 and u["rounds"] == 1 and u["wall_seconds"] == 300
    assert u["kinds"] == {"input": 6, "cache_creation": 30, "cache_read": 300, "output": 108}
    again = _run(bank, "track", "usage-collect", "--workflow-dir", str(run))
    assert (
        again.returncode == 0 and _usage(bank)["tokens_total"] == 444
    )  # agents already counted are skipped


def test_workflow_result_reports_usage_only_when_agent_results_carry_it():
    import copy
    import subprocess

    from test_mb_team_workflow_script import _ARGS, _DRIVER, WORKFLOW, _labels, _track

    driver = _DRIVER.replace(
        "const parallel =",
        "const agentU = async (p, o) => { const r = await agent(p, o);\n"
        "  return sc.withUsage && r ? {...r, usage: {input_tokens: 10, output_tokens: 5}} : r };\n"
        "const parallel =",
    ).replace("src)(args, agent, parallel", "src)(args, agentU, parallel")
    assert "agentU, parallel" in driver

    def run(**scenario):
        args = copy.deepcopy(_ARGS)
        args["tracks"] = [_track(rounds=0, size="small")]
        r = subprocess.run(
            ["node", "-e", driver, str(WORKFLOW), json.dumps(args), json.dumps(scenario)],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    bare = run()["res"][0]
    assert bare["usage"] is None and "track usage-collect" in bare["usage_note"]
    assert "wall_seconds" not in bare  # wall time: track usage-collect, from the transcripts
    out = run(withUsage=True)
    assert _labels(out) == ["exec", "verify", "settle"]
    u = out["res"][0]["usage"]
    assert u == {"tokens_total": 45, "by_stage": {"executor": 15, "verifier": 15, "settle": 15}}


def test_workflow_script_uses_no_clock():
    """Workflow refuses Date.now() / new Date() (they break resume): wall time comes from usage-collect."""
    import re

    from test_mb_team_workflow_script import WORKFLOW

    code = "\n".join(
        ln
        for ln in WORKFLOW.read_text(encoding="utf-8").splitlines()
        if not ln.lstrip().startswith("//")
    )
    assert not re.search(r"\bDate\s*\.\s*now\b|\bnew\s+Date\b", code)
