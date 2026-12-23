"""The mb-team-track Workflow script under a fake runtime, tracks without a tier (AGR-160): verifier and
review side by side, one fix over both, one re-check of that fix, the decision taken in code and recorded
by one command, the judge only for size extra; start modes and the max_parallel cap."""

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
# rv {"<round>": review result} overrides one review round; gateRed: the settle command finds a red rules gate;
# verifySilent: the verifier returns nothing.
_DRIVER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta');
const AsyncFunction = (async () => {}).constructor;
const sc = JSON.parse(process.argv[3]);
const calls = [];
const rounds = {};
let inFlight = 0, peak = 0;
const running = new Set(), together = [];
const agent = async (prompt, opts) => {
  inFlight++; peak = Math.max(peak, inFlight);
  for (const l of running) together.push([l, opts.label]);
  running.add(opts.label);
  await new Promise((r) => setTimeout(r, 5));
  inFlight--; running.delete(opts.label);
  calls.push({label: opts.label, prompt, opts});
  const [p, id] = opts.label.split(':');
  if (p === 'settle') return {settled: sc.gateRed ? 'NO_GO' : /SETTLED GO_WITH_BACKLOG/.test(prompt) ? 'GO_WITH_BACKLOG' : /SETTLED GO/.test(prompt) ? 'GO' : 'NO_GO',
                              lines: sc.gateRed ? ['open HANDOVER for A'] : [], commit_paths: ['f/x.txt']};
  if (p === 'verify' && sc.verifySilent) return null;
  if (p === 'verify' && sc.verifyOutside) return {pass: true, issues: [], outside: ['lib/shared.py'], checks: ['look at the live db']};
  if (p === 'verify' && sc.verifyOdd) return {pass: true, issues: ['test_x fails']};
  if (p === 'exec') return {status: 'DONE', summary: 'ok'};
  if (p === 'fix' && sc.fixSilent) return null;
  if (p === 'fix' && sc.firstBlocked) { sc.firstBlocked = false; return {status: 'BLOCKED', summary: 'cannot reproduce', kept: [], rejected: []}; }
  if (p === 'fix' && sc.fixBlocked) return {status: 'BLOCKED', summary: 'cannot reproduce', kept: [], rejected: []};
  if (p.startsWith('review')) { rounds[id] = (rounds[id] || 0) + 1; if (sc.rv && sc.rv[rounds[id]]) return sc.rv[rounds[id]]; }
  if (p.startsWith('review') && sc.approvedMinor)
    return {verdict: 'APPROVED', file: '/r1', findings: [{severity: 'minor', where: 'y:2', text: 'nit'}]};
  if (p === 'fix') return sc.rejectAll ? {status: 'DONE', summary: 'none kept', kept: [], rejected: [{item: 1, reason: 'not real'}]}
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
  .then((res) => console.log(JSON.stringify({res, calls, peak, together})));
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
        "judge": None,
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


JUDGE = {"agent": "mb-judge", "model": "opus", "effort": "high"}
MAJOR = {"severity": "major", "where": "x:1", "text": "bug"}


def _extra(**extra) -> dict:
    return _track(size="extra", judge=JUDGE, **extra)


def test_verifier_only_track_is_settled_by_code_without_a_judge():
    out = _run(_track(rounds=0, size="standard"))
    assert _labels(out) == ["exec", "verify", "settle"]
    assert out["res"][0]["decision"] == "GO" and out["res"][0]["commit_paths"] == ["f/x.txt"]
    settle = _prompt(out, "settle")
    assert settle.index("commit-check --tracks A") < settle.index("--decision GO")
    assert "--decision NO_GO" in settle  # the red branch of the same command


def test_large_track_checks_in_parallel_then_one_fix_and_one_recheck():
    out = _run()
    assert sorted(_labels(out)[1:3]) == ["review-r1", "verify"]
    assert sorted(["verify:A", "review-r1:A"]) in [sorted(pair) for pair in out["together"]]
    assert _labels(out)[3:] == ["fix", "review-r2", "settle"]
    r2 = _prompt(out, "review-r2")
    assert "A-review/R1-execute-fix1.diff" in r2 and "git diff --no-index" not in r2
    assert out["res"][0]["decision"] == "GO"
    assert out["res"][0]["reviews"] == ["CHANGES_REQUESTED", "APPROVED"]


def test_one_fix_takes_verifier_issues_and_review_findings_together():
    out = _run(verifyFail=True)
    assert _labels(out).count("fix") == 1
    fix = _prompt(out, "fix")
    assert "must fix: srp a/x.py 320 lines" in fix and "x:1: bug" in fix
    assert "never rejected" in fix


def test_a_defect_left_after_the_recheck_is_no_go_without_another_round():
    out = _run(strict=True)
    assert _labels(out).count("fix") == 1 and "review-r3" not in _labels(out)
    assert out["res"][0]["decision"] == "NO_GO" and "x:1: bug" in out["res"][0]["blocking"][0]
    assert "--decision GO" not in _prompt(out, "settle")


def test_red_rules_gate_is_no_go_with_its_lines_and_no_judge():
    out = _run(_track(rounds=0), gateRed=True)
    assert _labels(out) == ["exec", "verify", "settle"]
    assert out["res"][0]["decision"] == "NO_GO"
    assert out["res"][0]["blocking"] == ["open HANDOVER for A"]
    red = {"verdict": "CHANGES_REQUESTED", "file": "/r", "findings": [{"severity": "blocker", "text": "rules gate: srp"}]}
    extra = _run(_extra(), rv={"2": red})  # the re-check reruns the gate, so the judge never sees a red one
    assert "judge" not in _labels(extra) and extra["res"][0]["decision"] == "NO_GO"
    assert "commit-check --tracks A" in _prompt(extra, "review-r2")


def test_minor_findings_go_to_the_backlog_without_a_fix():
    out = _run(approvedMinor=True)
    assert "fix" not in _labels(out) and "review-r2" not in _labels(out)
    assert out["res"][0]["decision"] == "GO_WITH_BACKLOG"
    assert "y:2" in out["res"][0]["backlog"][0]


def test_rejected_findings_are_checked_by_the_reviewer_not_taken_on_trust():
    out = _run(rejectAll=True)
    assert _labels(out)[3:] == ["fix", "review-r2", "settle"]
    assert "item 1: not real" in _prompt(out, "review-r2")


def test_verifier_rechecks_the_fix_of_a_track_without_review():
    out = _run(_track(rounds=0), verifyFail=True)
    assert _labels(out) == ["exec", "verify", "fix", "review-r1", "settle"]
    again = next(c for c in out["calls"] if c["label"].startswith("review-r1"))
    assert again["opts"]["agentType"] == "plan-verifier"
    assert "A-review/R1-execute-fix1.diff" in again["prompt"]


def test_skipped_external_review_falls_back_to_a_claude_reviewer():
    skipped = {"verdict": "SKIPPED", "file": "", "findings": []}
    out = _run(rv={"1": skipped})
    reviews = [c for c in out["calls"] if c["label"].startswith("review-r1")]
    assert [c["opts"]["agentType"] for c in reviews] == ["codex-reviewer", "mb-reviewer"]


def test_a_check_that_returns_nothing_blocks_the_track():
    out = _run(_track(rounds=0), verifySilent=True)
    assert out["res"][0]["decision"] == "BLOCKED" and "settle" not in _labels(out)
    skipped = {"verdict": "SKIPPED", "file": "", "findings": []}
    lost = _run(rv={"1": skipped, "2": skipped})
    assert lost["res"][0]["decision"] == "BLOCKED" and "settle" not in _labels(lost)


def test_the_judge_runs_for_extra_only_and_after_the_recheck():
    out = _run(_extra())
    assert _labels(out)[3:] == ["fix", "review-r2", "judge"]
    assert "judge" not in _labels(_run())


def test_the_digest_the_verdict_binds_to_starts_with_the_last_check():
    begin = "verdict --tracks A --begin"
    clean = _run(_track(rounds=0))
    assert begin in _prompt(clean, "verify") and begin not in _prompt(clean, "settle")
    assert begin in _prompt(_run(), "review-r2")
    bare = _run(_track(rounds=0, size="trivial", verifier=None))
    assert _labels(bare) == ["exec", "settle"] and begin in _prompt(bare, "settle")


def test_fix_agent_triages_the_findings_itself():
    out = _run()
    fix = next(c for c in out["calls"] if c["label"].startswith("fix"))
    assert "severity" in fix["prompt"] and "kept" in fix["prompt"] and "rejected" in fix["prompt"]
    assert {"kept", "rejected"} <= set(fix["opts"]["schema"]["required"])
    assert fix["opts"]["effort"] == "medium"


def test_role_efforts_and_agents_come_from_the_track():
    by = {c["label"].split(":")[0]: c["opts"] for c in _run(_extra())["calls"]}
    assert by["verify"]["effort"] == "high" and by["judge"]["effort"] == "high"
    assert by["review-r1"]["agentType"] == "codex-reviewer" and by["review-r1"]["effort"] == "low"
    assert by["exec"]["effort"] == "medium" and by["judge"]["agentType"] == "mb-judge"


def test_verify_start_skips_the_executor():
    out = _run(_track(rounds=0, start="verify"))
    assert _labels(out) == ["verify", "settle"]


def test_fix_starts_recheck_exactly_the_fix_and_its_items():
    for start in ("fix", "fix-review"):
        out = _run(_track(start=start, blocking=["race in save() at a.py:9"]), rv={"1": {"verdict": "APPROVED", "file": "/r", "findings": []}})
        assert _labels(out) == ["fix", "review-r1", "settle"]
        assert "race in save() at a.py:9" in _prompt(out, "fix")
        again = _prompt(out, "review-r1")
        assert f"A-review/R1-{start}-fix1.diff" in again and "race in save() at a.py:9" in again


def test_a_fix_start_without_items_is_refused_instead_of_recorded_as_go():
    for start in ("fix", "fix-review"):
        out = _run(_track(start=start))
        assert out["calls"] == [] and out["res"][0]["decision"] == "BAD_ARGS"


def test_issues_next_to_a_pass_and_a_review_without_its_findings_never_give_go():
    out = _run(_track(rounds=0), verifyOdd=True)
    assert _labels(out)[1:3] == ["verify", "fix"] and "test_x fails" in _prompt(out, "fix")
    for verdict in ("CHANGES_REQUESTED", "ERROR"):
        lost = {"verdict": verdict, "file": "/r", "findings": []}
        out = _run(rv={"1": lost, "2": lost})
        assert out["res"][0]["decision"] == "BLOCKED" and "settle" not in _labels(out)


def test_a_file_outside_the_globs_and_orchestrator_checks_survive_without_a_judge():
    out = _run(_track(rounds=0), verifyOutside=True)
    res = out["res"][0]
    assert res["decision"] == "GO" and "lib/shared.py" in res["commit_paths"]
    assert res["orchestrator_checks"] == ["widen: track set A --add-files lib/shared.py", "look at the live db"]
    assert "--paths lib/shared.py" in _prompt(out, "settle") and "--tests" in _prompt(out, "settle")


def test_judge_start_re_verifies_a_judgeless_track_and_judges_an_extra_one():
    assert _labels(_run(_track(start="judge"))) == ["verify", "settle"]
    assert _labels(_run(_extra(start="judge"))) == ["judge"]


def test_unknown_start_is_refused_without_agents():
    out = _run(_track(start="triage"))
    assert out["calls"] == [] and out["res"][0]["decision"] == "BAD_ARGS"


def test_a_track_whose_agent_throws_does_not_lose_the_others():
    bad = {"verdict": "APPROVED"}  # `findings` missing: the script throws inside track A
    out = _run(_track("A", rounds=1), _track("B", rounds=0), rv={"1": bad})
    assert [(r["id"], r["decision"]) for r in out["res"]] == [("A", "BLOCKED"), ("B", "GO")]
    assert "the track stopped" in out["res"][0]["blocking"][0]


def test_max_parallel_caps_concurrent_tracks():
    tracks = [_track(t, rounds=0) for t in "ABC"]
    capped = _run(*tracks, max_parallel=2)
    assert capped["peak"] <= 2 and [r["id"] for r in capped["res"]] == ["A", "B", "C"]
    assert _run(*tracks, max_parallel=6)["peak"] == 3


def test_later_start_on_a_planned_track_books_its_earlier_work_once_in_the_first_stage():
    book = "track set A --status "
    out = _run(_track(rounds=0, start="verify", status="planned"))
    first, last = _prompt(out, "verify"), _prompt(out, "settle")
    assert first.index(book + "dispatched") < first.index(book + "returned") < first.index(book + "verifying")
    assert book + "dispatched" not in last
    assert book + "dispatched" not in _prompt(_run(_track(rounds=0, start="verify", status="returned")), "verify")
    fixed = _prompt(_run(_track(start="fix", status="planned", blocking=["b"])), "fix")
    assert fixed.index(book + "returned") < fixed.index(book + "fixing")


def test_team_command_runs_the_track_loop_through_the_workflow_script():
    text = (ROOT / "commands" / "team.md").read_text(encoding="utf-8")
    assert "workflows/mb-team-track.js" in text and "Workflow" in text and "workflow-args" in text
    install = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert "for wf in mb-team-track mb-work" in install and ".claude/workflows" in install


def test_blocked_or_silent_fix_blocks_the_track_without_review_or_judge():
    for flag in ("fixBlocked", "fixSilent"):
        out = _run(_track(rounds=1, start="fix-review", blocking=["race in save()"]), **{flag: True})
        # a silent fix is continued once (its turn limit), a BLOCKED one is an answer
        assert _labels(out) == ["fix"] * (2 if flag == "fixSilent" else 1) and out["res"][0]["decision"] == "BLOCKED"
    assert "cannot reproduce" in _run(_track(), fixBlocked=True)["res"][0]["blocking"][0]
    assert _labels(_run(_track(rounds=0), verifyFail=True, fixBlocked=True)) == ["exec", "verify", "fix"]


def test_track_diff_includes_staged_changes():
    out = _run()
    assert "git diff HEAD -- <the track globs>" in _prompt(out, "review-r1")
    assert "git diff HEAD -- <the track globs>" in _prompt(out, "fix")
