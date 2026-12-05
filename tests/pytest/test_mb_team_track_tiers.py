"""The mb-team-track Workflow with pipeline tiers (AGR-223) under the fake runtime of
test_mb_team_workflow_script: external executor and fixer through a Pi command, the combined pass,
the blocker-only extra review round and automatic escalation. Track fields come from the bundled
`team.tiers` through workflow-args' own tier_roles — no live model is called."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "scripts"))

from mb_team_config import load_configs  # noqa: E402
from mb_team_workflow import tier_roles  # noqa: E402
from test_mb_team_workflow_script import (  # noqa: E402
    _ARGS,
    _DRIVER,
    WORKFLOW,
    _labels,
    _prompt,
    _track,
)

# sc.combined / sc.judges = decisions of the combined passes / judge calls in order (default GO).
_TIER_DRIVER = _DRIVER.replace(
    "  if (p === 'exec') return",
    "  const verdict = (d, why) => ({decision: d, rationale: 'r', blocking: d === 'NO_GO' ? [why] : [],\n"
    "    backlog: [], commit_paths: ['f/x.txt'], orchestrator_checks: []});\n"
    "  if (p.startsWith('combined')) return verdict((sc.combined || []).shift() || 'GO', 'missing test x');\n"
    "  if (p === 'judge' && sc.judges) return verdict(sc.judges.shift() || 'GO', 'judge blocker');\n"
    "  if (p === 'exec') return",
)
TEAM = "bash /s/scripts/mb-team.sh --mb /b --topic demo"
TIERS = load_configs(str(ROOT / "references" / "pipeline.default.yaml"))[2]["tiers"]
WRAPPER = {"agent": "codex-reviewer", "model": "opus", "effort": "low"}
CTX = {"tree": "/t", "team_cmd": TEAM, "template": "/s/workflows/r.md", "wrapper": WRAPPER}
MAJOR = {
    "verdict": "CHANGES_REQUESTED",
    "file": "/r1",
    "findings": [{"severity": "major", "text": "bug"}],
}
BLOCKER = {
    "verdict": "CHANGES_REQUESTED",
    "file": "/r",
    "findings": [{"severity": "blocker", "text": "race"}],
}


def _tiered(tier: str) -> dict:
    return _track(**tier_roles(TIERS, {"id": "A", "agent": "mb-developer"}, tier, CTX))


def _run(*tracks: dict, checks: list[str] | None = None, **scenario) -> dict:
    args = copy.deepcopy(_ARGS)
    args["tracks"] = list(tracks)
    if checks is not None:
        args["checks"] = checks
    r = subprocess.run(
        ["node", "-e", _TIER_DRIVER, str(WORKFLOW), json.dumps(args), json.dumps(scenario)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _calls(out: dict, label: str) -> list[dict]:
    return [c for c in out["calls"] if c["label"].split(":")[0] == label]


def test_simple_tier_runs_external_executor_and_one_combined_pass():
    out = _run(_tiered("simple"))
    assert _labels(out) == ["exec", "combined1"]
    ex = _prompt(out, "exec")
    assert "env -u OPENAI_API_KEY pi -p --provider opencode-go" in ex
    assert "--tools read,bash,edit,write,grep,find,ls" in ex and "R1-execute-exec.prompt.md" in ex
    assert "commit-check --tracks A" in ex and "ruff" in ex and "lint-imports" in ex
    assert "at most 15 lines" in ex and "track set A --status returned" in ex
    assert _calls(out, "exec")[0]["opts"] == {
        **_calls(out, "exec")[0]["opts"],
        "agentType": "codex-reviewer",
        "model": "opus",
    }
    comb = _prompt(out, "combined1")
    assert "verdict --tracks A --decision" in comb and "VERDICT: GO_WITH_BACKLOG" in comb
    assert "gpt-6.2-sol" in comb and "commit-check --tracks A" in comb
    res = out["res"][0]
    assert res["decision"] == "GO" and "escalated_to" not in res


def test_combined_no_go_gets_an_external_fix_and_a_scoped_re_pass():
    out = _run(_tiered("simple"), combined=["NO_GO", "GO"])
    assert _labels(out) == ["exec", "combined1", "fix", "combined2"]
    fx = _prompt(out, "fix")
    assert "external fixer" in fx and "R1-execute-fix1.prompt.md" in fx and "missing test x" in fx
    assert "commit-check --tracks A" in fx and "tier escalate" not in fx
    re_pass = _prompt(out, "combined2")
    assert "R1-execute-fix1.diff" in re_pass and "missing test x" in re_pass
    assert out["res"][0]["decision"] == "GO"


def test_no_go_climbs_one_tier_fixes_there_and_re_judges():
    out = _run(_tiered("simple"), combined=["NO_GO", "NO_GO"])
    assert _labels(out) == ["exec", "combined1", "fix", "combined2", "fix", "judge"]
    climb = _calls(out, "fix")[1]
    assert f"{TEAM} tier escalate A --reason 'NO_GO: missing test x' && " in climb["prompt"]
    assert "You are the executor fixing" in climb["prompt"]  # medium fixes with a Claude agent
    assert (climb["opts"]["model"], climb["opts"]["effort"]) == ("sonnet", "xhigh")
    judge = _prompt(out, "judge")
    assert "re-judge after a fix" in judge and "R1-execute-fix2.diff" in judge
    res = out["res"][0]
    assert (res["decision"], res["escalated_from"], res["escalated_to"]) == (
        "GO",
        "simple",
        "medium",
    )


def test_top_tier_no_go_stays_no_go():
    res = _run(
        _tiered("complex"),
        judges=["NO_GO"],
        rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}},
    )["res"][0]
    assert res["decision"] == "NO_GO" and "escalated_to" not in res


def test_medium_second_round_runs_only_after_a_blocker():
    out = _run(_tiered("medium"), rv={"1": MAJOR})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "judge"]
    rv = _prompt(out, "review-r1")
    assert "gpt-6.2-astra" in rv and "--tools read,grep,find,ls " in rv and "codex exec" not in rv
    out = _run(
        _tiered("medium"), rv={"1": {**BLOCKER, "file": "/r1"}, "2": {**MAJOR, "file": "/r2"}}
    )
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "fix", "judge"]
    assert "escalated_to" not in out["res"][0]


def test_two_blocker_rounds_in_a_row_climb_and_the_higher_tier_fixes():
    out = _run(_tiered("medium"), rv={"1": BLOCKER, "2": BLOCKER})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "fix", "judge"]
    climb = _calls(out, "fix")[1]
    assert (
        "tier escalate A --reason '2 review rounds in a row with a blocker' && " in climb["prompt"]
    )
    assert (climb["opts"]["model"], climb["opts"]["effort"]) == ("opus", "medium")
    assert "tier escalate" not in _calls(out, "fix")[0]["prompt"]
    res = out["res"][0]
    assert (res["escalated_from"], res["escalated_to"]) == ("medium", "complex")


def test_claude_executor_of_a_tier_also_hands_in_green():
    out = _run(_tiered("medium"), rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}})
    ex = _prompt(out, "exec")
    assert (
        "You are the executor" in ex
        and "commit-check --tracks A" in ex
        and "at most 15 lines" in ex
    )
    assert _calls(out, "exec")[0]["opts"]["model"] == "sonnet"


def test_project_checks_bind_the_executor_and_every_verifier():
    checks = ["uv run lint-imports", "uv run pytest -q tests/arch"]
    for track, stage in (
        (_tiered("medium"), "verify"),
        (_tiered("simple"), "combined1"),
        (_track(), "verify"),
    ):
        out = _run(track, checks=checks)
        assert "the project checks (uv run lint-imports; uv run pytest -q tests/arch)" in _prompt(
            out, "exec"
        )
        assert "Run the project checks yourself: uv run lint-imports" in _prompt(out, stage)
