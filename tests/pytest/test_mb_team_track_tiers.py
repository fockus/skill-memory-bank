"""The mb-team-track Workflow with pipeline tiers (AGR-223) under the fake runtime of
test_mb_team_workflow_script: external executor and fixer through a Pi command, the combined pass,
the blocker-only extra review round and escalation — no live model is called."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mb_team_workflow_script import (  # noqa: E402
    _ARGS,
    _DRIVER,
    WORKFLOW,
    _labels,
    _prompt,
    _track,
)

# combined passes: sc.combined = [decision of pass 1, decision of pass 2, …]
_TIER_DRIVER = _DRIVER.replace(
    "  if (p === 'exec') return",
    "  if (p.startsWith('combined')) { const d = (sc.combined || ['GO'])[Number(p.slice(8)) - 1] || 'GO';\n"
    "    return {decision: d, rationale: 'r', blocking: d === 'NO_GO' ? ['missing test x'] : [], backlog: [],\n"
    "            commit_paths: ['f/x.txt'], orchestrator_checks: []}; }\n"
    "  if (p === 'exec') return",
)
PI = "pi -p --provider opencode-go --model deepseek-v4.1-flash --thinking max < {prompt} > {out}"
ESC = {
    "to": "medium",
    "on_no_go": True,
    "blocker_rounds": 2,
    "command": "bash /s/scripts/mb-team.sh --mb /b --topic demo tier escalate A --reason",
}
REVIEW = {
    "command": "pi -p --model gpt-6.2-astra < {prompt} > {out}",
    "model": "gpt-6.2-astra",
    "effort": "medium",
    "template": "/s/workflows/r.md",
    "rounds": 1,
    "extra_on_blocker": 1,
}


def _simple(**extra) -> dict:
    ext = {
        "provider": "opencode-go",
        "model": "deepseek-v4.1-flash",
        "effort": "max",
        "command": PI,
    }
    return _track(
        tier="simple",
        size="standard",
        rounds=0,
        model="deepseek-v4.1-flash",
        effort="max",
        command=PI,
        fix=ext,
        judge=None,
        escalate=ESC,
        verifier={
            "provider": "openai",
            "model": "gpt-6.2-sol",
            "effort": "high",
            "combined": True,
            "command": "pi -p --model gpt-6.2-sol < {prompt} > {out}",
        },
        **extra,
    )


def _medium(**extra) -> dict:
    return _track(
        tier="medium",
        size="standard",
        rounds=1,
        review_extra=1,
        review=REVIEW,
        escalate={**ESC, "to": "complex"},
        **extra,
    )


def _run(*tracks: dict, **scenario) -> dict:
    args = copy.deepcopy(_ARGS)
    args["tracks"] = list(tracks)
    r = subprocess.run(
        ["node", "-e", _TIER_DRIVER, str(WORKFLOW), json.dumps(args), json.dumps(scenario)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _opts(out: dict, label: str) -> dict:
    return next(c["opts"] for c in out["calls"] if c["label"].split(":")[0] == label)


def test_simple_tier_runs_external_executor_and_one_combined_pass():
    out = _run(_simple())
    assert _labels(out) == ["exec", "combined1"]
    ex = _prompt(out, "exec")
    assert (
        "pi -p --provider opencode-go" in ex
        and "/b/reports/demo/A-review/R1-execute-exec.prompt.md" in ex
    )
    assert "commit-check --tracks A" in ex and "ruff" in ex and "lint-imports" in ex
    assert "at most 15 lines" in ex and "track set A --status returned" in ex
    assert _opts(out, "exec")["agentType"] == "codex-reviewer"
    comb = _prompt(out, "combined1")
    assert "verdict --tracks A --decision" in comb and "VERDICT: GO_WITH_BACKLOG" in comb
    assert "pi -p --model gpt-6.2-sol" in comb and "commit-check --tracks A" in comb
    res = out["res"][0]
    assert res["decision"] == "GO" and "escalate" not in res


def test_combined_no_go_gets_an_external_fix_and_a_scoped_re_pass():
    out = _run(_simple(), combined=["NO_GO", "GO"])
    assert _labels(out) == ["exec", "combined1", "fix", "combined2"]
    fx = _prompt(out, "fix")
    assert "external fixer" in fx and "R1-execute-fix1.prompt.md" in fx and "missing test x" in fx
    assert "commit-check --tracks A" in fx
    re_pass = _prompt(out, "combined2")
    assert "R1-execute-fix1.diff" in re_pass and "missing test x" in re_pass
    assert out["res"][0]["decision"] == "GO"


def test_no_go_after_the_re_pass_proposes_the_next_tier():
    res = _run(_simple(), combined=["NO_GO", "NO_GO"])["res"][0]
    assert res["decision"] == "NO_GO" and res["escalate"]["to"] == "medium"
    assert res["escalate"]["command"].startswith(ESC["command"] + " 'NO_GO: missing test x'")


def test_medium_second_round_runs_only_after_a_blocker():
    major = {
        "verdict": "CHANGES_REQUESTED",
        "file": "/r1",
        "findings": [{"severity": "major", "text": "bug"}],
    }
    out = _run(_medium(), rv={"1": major})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "judge"]
    assert "gpt-6.2-astra" in _prompt(out, "review-r1") and "codex exec" not in _prompt(
        out, "review-r1"
    )
    blocker = {**major, "findings": [{"severity": "blocker", "text": "data loss"}]}
    out = _run(_medium(), rv={"1": blocker, "2": {**major, "file": "/r2"}})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "fix", "judge"]


def test_two_blocker_rounds_in_a_row_escalate_before_another_fix():
    blocker = {
        "verdict": "CHANGES_REQUESTED",
        "file": "/r",
        "findings": [{"severity": "blocker", "text": "race"}],
    }
    out = _run(_medium(), rv={"1": blocker, "2": blocker})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2"]
    res = out["res"][0]
    assert res["decision"] == "ESCALATE" and res["escalate"]["to"] == "complex"
    assert res["escalate"]["reviewFile"] == "/r" and res["blocking"] == ["blocker: race"]


def test_claude_executor_of_a_tier_also_hands_in_green():
    out = _run(
        _medium(),
        approvedMinor=False,
        rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}},
    )
    ex = _prompt(out, "exec")
    assert (
        "You are the executor" in ex
        and "commit-check --tracks A" in ex
        and "at most 15 lines" in ex
    )
    assert _opts(out, "exec")["model"] == "opus"


def test_project_checks_bind_the_executor_and_every_verifier():
    args_checks = ["uv run lint-imports", "uv run pytest -q tests/arch"]
    for track, stage in ((_medium(), "verify"), (_simple(), "combined1"), (_track(), "verify")):
        out = _run_checks(track, args_checks)
        assert "the project checks (uv run lint-imports; uv run pytest -q tests/arch)" in _prompt(
            out, "exec"
        )
        assert "Run the project checks yourself: uv run lint-imports" in _prompt(out, stage)


def _run_checks(track: dict, checks: list[str]) -> dict:
    args = copy.deepcopy(_ARGS)
    args["tracks"], args["checks"] = [track], checks
    r = subprocess.run(
        ["node", "-e", _TIER_DRIVER, str(WORKFLOW), json.dumps(args), json.dumps({})],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)
