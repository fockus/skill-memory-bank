"""The mb-team-track Workflow script under a fake runtime: stages per size, fix with built-in triage,
the rules gate in the verifier, start modes, the scoped re-judge and the max_parallel cap."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / "workflows" / "mb-team-track.js"
sys.path.insert(0, str(ROOT / "scripts"))
from mb_team_script_sha import digest  # noqa: E402

# Fake runtime. Scenario flags: strict (every review requests changes), verifyFail, rejectAll (fix keeps nothing),
# fixBlocked / fixSilent (fix returns BLOCKED / nothing), approvedMinor (round 1 approves with a minor finding),
# rv {"<round>": review result} overrides one review round.
_DRIVER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta');
const AsyncFunction = (async () => {}).constructor;
const sc = JSON.parse(process.argv[3]);
const calls = [];
const rounds = {};
let inFlight = 0, peak = 0;
const agent = async (prompt, opts) => {
  inFlight++; peak = Math.max(peak, inFlight);
  await new Promise((r) => setTimeout(r, 5));
  inFlight--;
  calls.push({label: opts.label, prompt, opts});
  const [p, id] = opts.label.split(':');
  if (p === 'exec') return {status: 'DONE', summary: 'ok'};
  if (p === 'fix' && sc.fixSilent) return null;
  if (p === 'fix' && sc.fixBlocked) return {status: 'BLOCKED', summary: 'cannot reproduce', kept: [], rejected: []};
  if (p.startsWith('review')) { rounds[id] = (rounds[id] || 0) + 1; if (sc.rv && sc.rv[rounds[id]]) return sc.rv[rounds[id]]; }
  if (p.startsWith('review') && sc.approvedMinor)
    return {verdict: 'APPROVED', file: '/r1', findings: [{severity: 'minor', where: 'y:2', text: 'nit'}]};
  if (p === 'fix') return sc.rejectAll ? {status: 'DONE', summary: 'none kept', kept: [], rejected: ['bug: not real']}
                                       : {status: 'DONE', summary: 'ok', kept: ['bug'], rejected: []};
  if (p === 'verify') return sc.verifyFail ? {pass: false, issues: ['srp a/x.py 320 lines']} : {pass: true, issues: []};
  if (p.startsWith('review')) {
    return rounds[id] === 1 || sc.strict
      ? {verdict: 'CHANGES_REQUESTED', file: '/r' + rounds[id], findings: [{severity: 'major', where: 'x:1', text: 'bug'}]}
      : {verdict: 'APPROVED', file: '/r2', findings: []}; }
  if (p === 'judge') return {decision: 'GO', rationale: 'ok', blocking: [], backlog: ['b1'], commit_paths: ['f/x.txt'],
                             orchestrator_checks: ['count rows in the live db']};
  throw new Error('unexpected agent ' + opts.label);
};
const parallel = async (thunks) => Promise.all(thunks.map((t) => t()));
const args = JSON.parse(process.argv[2]);
new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'log', 'phase', src)(args, agent, parallel, null, () => {}, () => {})
  .then((res) => console.log(JSON.stringify({res, calls, peak})));
"""


def _track(tid: str = "A", rounds: int = 2, start: str = "execute", **extra) -> dict:
    t = {
        "id": tid,
        "start": start,
        "size": "large",
        "agent": "mb-developer",
        "model": "opus",
        "effort": "medium",
        "review_rounds": rounds,
        "verifier": {"agent": "plan-verifier", "model": "opus", "effort": "high"},
        "fix": {"agent": "mb-developer", "model": "opus", "effort": "medium"},
        "judge": {"agent": "mb-judge", "model": "opus", "effort": "high"},
        "wrapper": {"agent": "codex-reviewer", "model": "opus", "effort": "low"},
        "prompt": f"/b/reports/demo/tracks/{tid}.prompt.md",
        "report": f"/b/reports/demo/{tid}.md",
        "files": ["f/**"],
    }
    t.update(extra)
    return t


_ARGS = {
    "topic": "demo",
    "run": "R1",
    "bank": "/b",
    "tree": "/t",
    "skill": "/s",
    "max_parallel": 6,
    "script_sha": digest(WORKFLOW.read_text(encoding="utf-8")),
    "team": "bash /s/scripts/mb-team.sh --mb /b --topic demo",
    "gate": "bash /s/scripts/mb-team.sh --mb /b --topic demo commit-check --tracks",
    "launch": "python3 /s/scripts/mb_team_pi_run.py --mb /b --topic demo",
    "review": {
        "command": "codex exec -C /t < {prompt} > {out}",
        "max_rounds": 2,
        "template": "/s/workflows/r.md",
        "model": "m-x",
        "effort": "high",
    },
}


def _run(*tracks: dict, max_parallel: int = 6, **scenario) -> dict:
    assert shutil.which("node"), (
        "node runs the workflow script (CI installs it for the OpenCode tests)"
    )
    args = copy.deepcopy(_ARGS)
    args["tracks"], args["max_parallel"] = list(tracks or [_track()]), max_parallel
    r = subprocess.run(
        ["node", "-e", _DRIVER, str(WORKFLOW), json.dumps(args), json.dumps(scenario)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _labels(out: dict) -> list[str]:
    return [c["label"].split(":")[0] for c in out["calls"]]


def _prompt(out: dict, label: str) -> str:
    return next(c["prompt"] for c in out["calls"] if c["label"].split(":")[0] == label)


def test_workflow_script_is_portable_and_books_every_stage():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "/Users/" not in text and "hermes" not in text and "gpt-" not in text
    out = _run()
    joined = "\n".join(c["prompt"] for c in out["calls"])
    assert "bash /s/scripts/mb-team.sh --mb /b --topic demo track set A" in joined
    assert (
        "codex exec -C /t < /b/reports/demo/A-review/R1-execute-round1.prompt.md > "
        "/b/reports/demo/A-review/R1-execute-round1.out.md"
    ) in joined


def test_small_track_runs_executor_verifier_judge_only():
    out = _run(_track(rounds=0, size="small"))
    assert _labels(out) == ["exec", "verify", "judge"]
    assert out["res"][0]["reviews"] == [] and out["res"][0]["unreviewed_fix"] is False


def test_standard_track_runs_one_review_round_and_the_judge_reviews_the_fix():
    out = _run(_track(rounds=1, size="standard"))
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "judge"]
    judge = _prompt(out, "judge")
    assert "unreviewed" in judge and "A-review/R1-execute-fix1.diff" in judge
    assert out["res"][0]["unreviewed_fix"] is True


def test_large_track_round_two_reviews_only_the_fix_diff():
    out = _run()
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "judge"]
    r2 = _prompt(out, "review-r2")
    assert "A-review/R1-execute-fix1.diff" in r2 and "git diff --no-index" not in r2
    assert out["res"] == [
        {
            "id": "A",
            "decision": "GO",
            "commit_paths": ["f/x.txt"],
            "blocking": [],
            "backlog": ["b1"],
            "orchestrator_checks": ["count rows in the live db"],
            "reviews": ["CHANGES_REQUESTED", "APPROVED"],
            "unreviewed_fix": False,
            "usage": None,  # the fake agent() reports no usage: test_mb_team_usage covers both cases
            "usage_note": out["res"][0]["usage_note"],
        }
    ]
    assert "orchestrator_checks" in out["calls"][-1]["opts"]["schema"]["required"]


def test_standard_track_fix_after_the_last_round_is_left_to_the_judge():
    out = _run(_track(size="standard"), strict=True)
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "fix", "judge"]
    assert "execute-fix2.diff" in _prompt(out, "judge") and out["res"][0]["unreviewed_fix"] is True


def test_fix_agent_triages_the_findings_itself():
    out = _run()
    assert "triage" not in _labels(out)
    fix = next(c for c in out["calls"] if c["label"].startswith("fix"))
    assert "severity" in fix["prompt"] and "kept" in fix["prompt"] and "rejected" in fix["prompt"]
    assert "x:1" in fix["prompt"] and {"kept", "rejected"} <= set(fix["opts"]["schema"]["required"])
    assert fix["opts"]["effort"] == "medium"


def test_fix_that_keeps_nothing_ends_the_rounds():
    out = _run(rejectAll=True)
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "judge"]
    assert out["res"][0]["unreviewed_fix"] is False


def test_verifier_and_judge_run_the_commit_rules_gate():
    out = _run(_track(rounds=0), verifyFail=True)
    gate = "commit-check --tracks A"
    assert gate in _prompt(out, "verify") and gate in _prompt(out, "judge")
    assert _labels(out) == ["exec", "verify", "fix", "judge"]
    assert "srp a/x.py 320 lines" in _prompt(out, "fix")


def test_role_efforts_and_agents_come_from_the_track():
    out = _run()
    by = {c["label"].split(":")[0]: c["opts"] for c in out["calls"]}
    assert by["verify"]["effort"] == "high" and by["judge"]["effort"] == "high"
    assert by["review-r1"]["agentType"] == "codex-reviewer" and by["review-r1"]["effort"] == "low"
    assert by["exec"]["effort"] == "medium" and by["judge"]["agentType"] == "mb-judge"


def test_verify_start_skips_the_executor():
    out = _run(_track(rounds=1, size="standard", start="verify"))
    assert _labels(out) == ["verify", "review-r1", "fix", "judge"]


def test_fix_start_rejudges_only_the_fix_diff_and_its_previous_blocking_items():
    out = _run(_track(start="fix", blocking=["race in save() at a.py:9"]))
    assert _labels(out) == ["fix", "judge"]
    assert "race in save() at a.py:9" in _prompt(out, "fix")
    judge = _prompt(out, "judge")
    assert (
        "re-judge" in judge
        and "A-review/R1-fix-fix1.diff" in judge
        and "race in save() at a.py:9" in judge
    )


def test_fix_review_start_reviews_the_fix_diff_before_the_judge():
    out = _run(_track(rounds=1, size="standard", start="fix-review", blocking=["race in save()"]))
    assert _labels(out) == ["fix", "review-r1", "fix", "judge"]
    r1 = _prompt(out, "review-r1")
    assert "A-review/R1-fix-review-fix1.diff" in r1 and "git diff --no-index" not in r1
    judge = _prompt(out, "judge")
    assert "re-judge" in judge and "fix-review-fix2.diff" in judge


def test_unknown_start_is_refused_without_agents():
    out = _run(_track(start="triage"))
    assert out["calls"] == [] and out["res"][0]["decision"] == "BAD_ARGS"


def test_max_parallel_caps_concurrent_tracks():
    tracks = [_track(t, rounds=0) for t in "ABC"]
    capped = _run(*tracks, max_parallel=2)
    assert capped["peak"] <= 2 and [r["id"] for r in capped["res"]] == ["A", "B", "C"]
    assert _run(*tracks, max_parallel=6)["peak"] == 3


def test_fix_review_start_without_review_rounds_runs_no_review():
    out = _run(_track(rounds=0, start="fix-review", blocking=["race in save()"]))
    assert _labels(out) == ["fix", "judge"]


def test_later_start_on_a_planned_track_books_its_earlier_work_once_in_the_first_stage():
    book = "track set A --status "
    out = _run(_track(rounds=0, start="verify", status="planned"))
    first, judge = _prompt(out, "verify"), _prompt(out, "judge")
    assert first.index(book + "dispatched") < first.index(book + "returned") < first.index(book + "verifying")
    assert book + "dispatched" not in judge
    assert book + "dispatched" not in _prompt(_run(_track(rounds=0, start="verify", status="returned")), "verify")
    fixed = _prompt(_run(_track(start="fix", status="planned", blocking=["b"])), "fix")
    assert fixed.index(book + "returned") < fixed.index(book + "fixing")


def test_team_command_runs_the_track_loop_through_the_workflow_script():
    text = (ROOT / "commands" / "team.md").read_text(encoding="utf-8")
    assert "workflows/mb-team-track.js" in text and "Workflow" in text and "workflow-args" in text
    install = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert "workflows/mb-team-track.js" in install and ".claude/workflows" in install


def test_blocked_or_silent_fix_blocks_the_track_without_review_or_judge():
    for flag in ("fixBlocked", "fixSilent"):
        out = _run(_track(rounds=1, start="fix-review", blocking=["race in save()"]), **{flag: True})
        assert _labels(out) == ["fix"] and out["res"][0]["decision"] == "BLOCKED"
    assert "cannot reproduce" in _run(_track(), fixBlocked=True)["res"][0]["blocking"][0]
    assert _labels(_run(_track(), verifyFail=True, fixBlocked=True)) == ["exec", "verify", "fix"]


def test_track_diff_includes_staged_changes():
    out = _run()
    assert "git diff HEAD -- <the track globs>" in _prompt(out, "review-r1")
    assert "git diff HEAD -- <the track globs>" in _prompt(out, "fix")


def test_approved_review_with_minor_findings_still_gets_triage_and_no_extra_round():
    out = _run(approvedMinor=True)
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "judge"]
    assert "y:2" in _prompt(out, "fix") and out["res"][0]["unreviewed_fix"] is True
