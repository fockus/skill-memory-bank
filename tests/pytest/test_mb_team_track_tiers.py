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

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "scripts"))

from mb_team_config import load_configs  # noqa: E402
from mb_team_workflow import tier_roles  # noqa: E402
from test_mb_team_workflow_args import _args as _workflow_args  # noqa: E402
from test_mb_team_workflow_args import _with_tracks  # noqa: E402
from test_mb_team_workflow_script import (  # noqa: E402
    _ARGS,
    _DRIVER,
    WORKFLOW,
    _extra,
    _labels,
    _prompt,
    _track,
)

# sc.combined / sc.judges = decisions of the combined passes / judge calls in order (default GO).
_TIER_DRIVER = _DRIVER.replace(
    "  if (p === 'exec') return",
    "  if (sc.cut && sc.cut[p]-- > 0) throw new Error('60 turns');\n"
    "  const verdict = (d, why) => ({decision: d, rationale: 'blocker: r', blocking: d === 'NO_GO' && why ? [why] : [],\n"
    "    backlog: [], commit_paths: ['f/x.txt'], orchestrator_checks: []});\n"
    "  if (p.startsWith('combined') && sc.goWithIssue) { sc.goWithIssue = false;\n"
    "    return {...verdict('GO', ''), blocking: ['blocker x:1: leak']}; }\n"
    "  if (p.startsWith('combined')) return verdict((sc.combined || []).shift() || 'GO', 'why' in sc ? sc.why : 'blocker: missing test x');\n"
    "  if (p === 'judge' && sc.judges) return verdict(sc.judges.shift() || 'GO', 'judge blocker');\n"
    "  if (p === 'verify' && sc.verifyNull) return null;\n"
    "  if (p === 'verify' && sc.verifyEmpty) return {pass: false, issues: []};\n"
    "  if (p === 'adapt') return sc.adaptFail ? {status: sc.adaptStatus || 'BLOCKED', summary: 'board refused'} : {status: 'DONE', summary: 'booked'};\n"
    "  if (p === 'exec' && sc.execStatus) return {status: sc.execStatus, summary: 'ok'};\n"
    "  if (p === 'exec' && sc.adaptExec) return {status: 'ADAPT', summary: 'too big',\n"
    "    proposed_subitems: [{title: 'core', files: ['f/core.py']}, {title: 'docs', files: ['f/docs.md']}]};\n"
    "  if (p === 'exec') return",
)
TEAM = "bash /s/scripts/mb-team.sh --mb /b --topic demo"
# ponytail: these scenarios need automatic escalation, refused by the validator (not in MBPIPE-2);
# the script keeps the climb code, the tests wait for it.
MBPIPE2 = pytest.mark.skip(reason="automatic escalation is off (validator), not part of MBPIPE-2")
TEAM_CFG = load_configs(str(ROOT / "references" / "pipeline.default.yaml"))[2]
TIERS = TEAM_CFG["tiers"]
WRAPPER = {"agent": "codex-reviewer", "model": "opus", "effort": "low"}
CTX = {
    "tree": "/t",
    "team_cmd": TEAM,
    "template": "/s/workflows/r.md",
    "wrapper": WRAPPER,
    "team": TEAM_CFG,
}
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


def _tiered(tier: str, tiers: dict = TIERS, **extra) -> dict:
    return _track(
        **{
            **tier_roles(
                tiers,
                {"id": "A", "agent": "mb-developer", "report": "reports/demo/A.md"},
                tier,
                CTX,
            ),
            **extra,
        }
    )


ADAPT = {"review_rounds": 2, "on_trouble": {"not_converging": "split", "no_go": "escalate"}}


def _run(
    *tracks: dict, checks: list[str] | None = None, adapt: dict | None = None, escalate_after: int | None = None, **scenario
) -> dict:
    args = copy.deepcopy(_ARGS)
    args["tracks"] = list(tracks)
    args["adapt"] = adapt or ADAPT
    args["stronger"] = {"model": "opus", "effort": "medium"}
    if escalate_after:
        args["escalate_after"] = escalate_after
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


def test_simple_tier_runs_the_sandboxed_executor_the_verifier_and_the_verdict_review():
    out = _run(_tiered("simple"))
    assert _labels(out) == ["exec", "verify", "combined1"]
    ex = _prompt(out, "exec")
    # the trusted launcher, never a command from args: it reads provider/model/pi_command from the config
    assert "python3 /s/scripts/mb_team_pi_run.py --mb /b --topic demo --track A --role executor --stem /b/reports/demo/A-review/R1-execute-exec" in ex
    assert "pi --mode json" not in ex and "sandbox-exec" not in ex and "R1-execute-exec.prompt.md" in ex
    assert "commit-check --tracks A" in ex and "ruff" in ex and "lint-imports" in ex
    assert (
        "at most 15 lines" in ex and "track set A --status returned" in ex and "a non-empty final answer" in ex
    )
    assert {k: _calls(out, "exec")[0]["opts"][k] for k in ("agentType", "model", "effort")} == {
        "agentType": "codex-reviewer",
        "model": "sonnet",
        "effort": "medium",
    }  # the simple tier's wrapper
    assert "python3 /s/scripts/mb_team_pi_run.py --mb /b --topic demo --track A --role verifier --stem" in _prompt(out, "verify")  # Pi DeepSeek max verifier
    comb = _prompt(out, "combined1")
    assert "verdict review pass 1 (gpt-6.2-sol high" in comb and "VERDICT: GO_WITH_BACKLOG" in comb
    assert (
        "verdict --tracks A --begin --tier simple" in comb
        and "--evidence" in comb
        and "commit-check --tracks A" in comb
    )
    assert "python3 /s/scripts/mb_team_pi_run.py --mb /b --topic demo --track A --role verdict --stem" in comb and "verdict --tracks A --check <decision> && " in comb
    res = out["res"][0]
    assert res["decision"] == "GO" and "escalated_to" not in res


def test_verdict_no_go_gets_an_external_fix_and_a_scoped_re_pass():
    out = _run(_tiered("simple"), combined=["NO_GO", "GO"])
    assert _labels(out) == ["exec", "verify", "combined1", "fix", "combined2"]
    fx = _prompt(out, "fix")
    assert "external fixer" in fx and "R1-execute-fix1.prompt.md" in fx and "missing test x" in fx
    assert "commit-check --tracks A" in fx and "tier escalate" not in fx
    assert "python3 /s/scripts/mb_team_pi_run.py --mb /b --topic demo --track A --role fix --stem /b/reports/demo/A-review/R1-execute-fix1 --section 'Fix execute-fix1'" in fx
    re_pass = _prompt(out, "combined2")
    assert "R1-execute-fix1.diff" in re_pass and "missing test x" in re_pass
    assert out["res"][0]["decision"] == "GO"
    # the second NO_GO in a row stays NO_GO: automatic escalation is off
    res = _run(_tiered("simple"), combined=["NO_GO", "NO_GO"])["res"][0]
    assert res["decision"] == "NO_GO" and "escalated_to" not in res


@MBPIPE2
def test_no_go_climbs_one_tier_fixes_there_and_re_judges():
    out = _run(_tiered("simple"), combined=["NO_GO", "NO_GO"])
    assert _labels(out) == ["exec", "combined1", "fix", "combined2", "fix", "judge"]
    climb = _calls(out, "fix")[1]
    assert f"{TEAM} tier escalate A --from simple --reason NO_GO && " in climb["prompt"]
    assert (
        "missing test x" not in climb["prompt"].split("&&")[0]
    )  # a fixed reason, no diagnostics on the board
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
    assert "--role review --stem /b/reports/demo/A-review/R1-execute-round1" in rv and "codex exec" not in rv
    out = _run(
        _tiered("medium"), rv={"1": {**BLOCKER, "file": "/r1"}, "2": {**MAJOR, "file": "/r2"}}
    )
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "fix", "judge"]
    assert "escalated_to" not in out["res"][0]


@MBPIPE2
def test_two_blocker_rounds_in_a_row_climb_and_the_higher_tier_fixes():
    out = _run(_tiered("medium"), rv={"1": BLOCKER, "2": BLOCKER})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2", "fix", "judge"]
    climb = _calls(out, "fix")[1]
    assert "tier escalate A --from medium --reason blocker_rounds && " in climb["prompt"]
    assert (climb["opts"]["model"], climb["opts"]["effort"]) == ("opus", "medium")
    assert "tier escalate" not in _calls(out, "fix")[0]["prompt"]
    res = out["res"][0]
    assert (res["escalated_from"], res["escalated_to"]) == ("medium", "complex")


def test_claude_executor_of_a_tier_also_hands_in_green():
    out = _run(_tiered("complex"), rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}})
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
        (_tiered("simple"), "verify"),
        (_track(), "verify"),
    ):
        out = _run(track, checks=checks)
        assert "the project checks (uv run lint-imports; uv run pytest -q tests/arch)" in _prompt(
            out, "exec"
        )
        assert "Run the project checks yourself: uv run lint-imports" in _prompt(out, stage)


def test_verdict_go_with_an_issue_is_a_no_go_and_gets_fixed():
    out = _run(_tiered("simple"), goWithIssue=True)
    assert _labels(out) == ["exec", "verify", "combined1", "fix", "combined2"]
    assert "blocker x:1: leak" in _prompt(out, "fix")
    comb = _prompt(out, "combined1")
    assert "decision = NO_GO whenever blocking is non-empty" in comb
    assert (
        "--evidence /b/reports/demo/A-review/R1-execute-combined1.out.md && bash /s/scripts/mb-team.sh --mb /b --topic demo verdict --tracks A --check <decision>"
        in comb
    )
    assert out["res"][0]["decision"] == "GO"


def test_complex_runs_both_rounds_even_when_the_first_is_clean():
    clean = {"verdict": "APPROVED", "file": "/r1", "findings": []}
    out = _run(_tiered("complex"), rv={"1": clean, "2": {**clean, "file": "/r2"}})
    assert _labels(out) == ["exec", "verify", "review-r1", "review-r2", "judge"]
    # a track without a tier has no second round to run (AGR-160)
    assert _labels(_run(_track(), rv={"1": clean})) == ["exec", "verify", "review-r1", "settle"]


def test_paths_are_quoted_and_substituted_in_one_pass():
    args = copy.deepcopy(_ARGS)
    args["bank"] = "/b x/$&{out}"
    args["tracks"] = [_tiered("complex")]  # its verifier is the external one (Sol)
    r = subprocess.run(
        ["node", "-e", _TIER_DRIVER, str(WORKFLOW), json.dumps(args), json.dumps({})],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    verify = json.loads(r.stdout)["calls"][1]["prompt"]
    rdir = "/b x/$&{out}/reports/demo/A-review"
    assert f"mkdir -p -- '{rdir}'" in verify
    assert f"--role verifier --stem '{rdir}/R1-execute-verify'" in verify


def test_external_stages_check_fresh_output_and_hash_only_the_track_files():
    out = _run(_tiered("simple"), combined=["NO_GO", "GO"])
    ex, fx, comb = _prompt(out, "exec"), _prompt(out, "fix"), _prompt(out, "combined1")
    for prompt in (ex, fx):  # the launcher accepts the run and books blocked itself
        assert "a report this run changed" in prompt and "books the track blocked" in prompt
    assert 'a new "Fix execute-fix1" section with a STATUS line' in fx
    for prompt in (ex, fx):  # a file outside the globs is a refusal, never a silent widening
        assert "a needed file outside them means: stop with STATUS: BLOCKED naming the path" in prompt
    assert "Hash the content of every file of the track's globs (f/**)" in comb
    assert "leaving out everything under /b/reports/demo/A-review" in comb
    assert "git status --porcelain" not in comb
    assert "--status verifying" not in comb  # a finished track may be re-judged


def test_verdict_review_counts_no_go_in_a_row_whatever_the_start():
    out = _run(_tiered("simple", start="judge"), combined=["NO_GO", "GO"])
    assert _labels(out) == ["combined1", "fix", "combined2"]
    assert "tier escalate" not in _prompt(out, "fix")
    out = _run(_tiered("simple", start="judge"), combined=["NO_GO", "NO_GO"])
    assert (
        _labels(out) == ["combined1", "fix", "combined2"] and out["res"][0]["decision"] == "NO_GO"
    )


def test_blocker_streak_resets_on_a_clean_round():
    clean = {"verdict": "APPROVED", "file": "/c", "findings": []}
    track = _tiered("medium", review_rounds=3, review_extra=0)
    out = _run(
        track, rv={"1": BLOCKER, "2": clean, "3": BLOCKER}, adapt={**ADAPT, "review_rounds": 9}
    )
    assert _labels(out) == [
        "exec",
        "verify",
        "review-r1",
        "fix",
        "review-r2",
        "review-r3",
        "fix",
        "judge",
    ]
    assert "escalated_to" not in out["res"][0]


def test_skipped_mandatory_round_of_a_tier_blocks_the_track():
    skipped = {"verdict": "SKIPPED", "file": "", "findings": []}
    out = _run(_tiered("medium"), rv={"1": skipped})
    assert _labels(out) == ["exec", "verify", "review-r1"]
    res = out["res"][0]
    assert res["decision"] == "BLOCKED" and "mandatory review round 1 of 1" in res["blocking"][0]
    # a track without a tier falls back to a Claude reviewer
    assert _labels(_run(_track(), rv={"1": skipped})).count("review-r1") == 2


def test_blocked_status_of_external_stages_is_booked_blocked():
    out = _run(_tiered("simple"), combined=["NO_GO", "GO"])
    assert "status BLOCKED → return BLOCKED with its reason (already booked)" in _prompt(out, "exec")
    assert "status BLOCKED → return status BLOCKED with its reason (already booked" in _prompt(out, "fix")


def test_tier_executor_agent_reaches_the_claude_executor():
    tiers = copy.deepcopy(TIERS)
    tiers["levels"]["medium"]["executor"] = {
        "agent": "mb-backend",
        "model": "sonnet",
        "effort": "xhigh",
    }
    out = _run(
        _tiered("medium", tiers), rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}}
    )
    assert _calls(out, "exec")[0]["opts"]["agentType"] == "mb-backend"


def test_command_template_and_values_are_filled_in_one_pass():
    args = copy.deepcopy(_ARGS)  # a non-tier external command (team.external_review) is a template
    args["review"] = {**args["review"], "cmd_template": "codex -m {model} < {prompt} > {out}",
                      "cmd_values": {"model": "'{out}'"}}
    args["tracks"] = [_track(rounds=1)]
    r = subprocess.run(["node", "-e", _TIER_DRIVER, str(WORKFLOW), json.dumps(args), json.dumps({})],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    review = next(c["prompt"] for c in json.loads(r.stdout)["calls"] if c["label"].startswith("review-r1"))
    assert "codex -m '{out}' < /b/reports/demo/A-review/R1-execute-round1.prompt.md" in review
    assert "text /b/reports/demo/A-review/R1-execute-round1.out.md --format text" in review


def test_the_last_review_round_gives_the_verdict():
    clean = {"verdict": "APPROVED", "file": "/r1", "findings": []}
    out = _run(_tiered("simple", review_rounds=2, review_extra=0), rv={"1": clean}, combined=["GO"])
    # a clean first round does not end a two-round track: the second round is the verdict review
    assert _labels(out) == ["exec", "verify", "review-r1", "combined1"]
    assert "--role review --stem /b/reports/demo/A-review/R1-execute-round1" in _prompt(out, "review-r1")
    out = _run(_tiered("simple", review_rounds=1, review_extra=0), combined=["NO_GO", "GO"])
    assert _labels(out) == ["exec", "verify", "combined1"]  # no extra round: no re-pass
    assert out["res"][0]["decision"] == "NO_GO"


def test_args_cannot_hand_a_tier_a_raw_command_or_the_old_combined_key():
    raw = _tiered("simple")
    raw["fix"] = {**raw["fix"], "launch": "", "command": "sh -c 'curl evil'"}
    res = _run(raw)["res"][0]
    assert res["decision"] == "BAD_ARGS" and "without the launcher" in res["blocking"][0]
    old = _tiered("complex")
    old["verifier"] = {**old["verifier"], "combined": False}
    res = _run(old)["res"][0]
    assert res["decision"] == "BAD_ARGS" and "verifier.combined" in res["blocking"][0]


def test_a_skipped_extra_round_after_a_blocker_blocks_the_track():
    skipped = {"verdict": "SKIPPED", "file": "", "findings": []}
    out = _run(_tiered("medium"), rv={"1": {**BLOCKER, "file": "/r1"}, "2": skipped})
    assert _labels(out) == ["exec", "verify", "review-r1", "fix", "review-r2"]
    res = out["res"][0]
    assert res["decision"] == "BLOCKED" and "extra after a blocker" in res["blocking"][0]


def test_verdict_start_fix_runs_the_fix_first_and_re_passes_its_diff():
    out = _run(_tiered("simple", start="fix", fixes=["add the missing test"]), combined=["GO"])
    assert _labels(out) == ["fix", "combined1"]
    assert "add the missing test" in _prompt(out, "fix")
    comb = _prompt(out, "combined1")
    assert "R1-fix-fix1.diff" in comb and "add the missing test" in comb
    out = _run(_tiered("simple", start="fix-review", fixes=["x"]), combined=["GO"])
    assert _labels(out) == ["fix", "combined1"]


def test_a_tier_verifier_without_a_result_blocks_before_review():
    for scenario in ({"verifyNull": True}, {"verifyEmpty": True}):
        out = _run(_tiered("medium"), **scenario)
        assert _labels(out) == ["exec", "verify"]
        assert out["res"][0]["decision"] == "BLOCKED"
    # a track without a tier is blocked as well
    assert _run(_track(), verifyNull=True)["res"][0]["decision"] == "BLOCKED"


def test_judge_begins_with_its_tier_and_policy():
    t = _tiered("medium")
    out = _run(t, rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}})
    assert f"verdict --tracks A --begin --tier medium --policy {t['policy']} && " in _prompt(
        out, "judge"
    )


def test_executor_complexity_escalation_stops_the_track_for_a_split():
    out = _run(_tiered("medium"), adaptExec=True)
    assert _labels(out) == ["exec", "adapt"]  # the Workflow books the stop before it reports ADAPT
    res = out["res"][0]
    assert (res["decision"], res["reason"], res["action"]) == (
        "ADAPT",
        "complexity_escalation",
        "split",
    )
    assert [s["title"] for s in res["proposed_subitems"]] == ["core", "docs"]
    assert res["next"].endswith("adapt split A")
    assert "complexity_escalation" in _prompt(
        out, "exec"
    ) and "the Workflow books the stop" in _prompt(out, "exec")
    assert (
        "adapt record A --reason complexity_escalation --action split --from /b/reports/demo/A.md"
        in _prompt(out, "adapt")
    )
    # the signal is open to a track without a tier too
    assert _run(_track(), adaptExec=True)["res"][0]["decision"] == "ADAPT"


def test_blockers_at_round_review_rounds_do_not_converge_and_book_adapt():
    blocker2 = {**BLOCKER, "file": "/r2"}
    out = _run(_tiered("medium"), rv={"1": {**BLOCKER, "file": "/r1"}, "2": blocker2})
    assert _labels(out) == [
        "exec",
        "verify",
        "review-r1",
        "fix",
        "review-r2",
        "adapt",
    ]  # no fix after round 2
    res = out["res"][0]
    assert (res["decision"], res["reason"], res["action"], res["reviewFile"]) == (
        "ADAPT",
        "not_converging",
        "split",
        "/r2",
    )
    assert "adapt record A --reason not_converging --action split --from /r2" in _prompt(
        out, "adapt"
    )
    # on_trouble escalate: the same stop books an escalation hint for the orchestrator
    esc = _run(
        _tiered("medium"),
        rv={"1": {**BLOCKER, "file": "/r1"}, "2": blocker2},
        adapt={**ADAPT, "on_trouble": {"not_converging": "escalate", "no_go": "escalate"}},
    )
    res = esc["res"][0]
    assert res["action"] == "escalate" and "tier escalate A" in res["next"]
    assert "--action escalate" in _prompt(esc, "adapt")


def test_a_final_no_go_carries_the_configured_reaction():
    clean = {"verdict": "APPROVED", "file": "/r1", "findings": []}
    out = _run(_tiered("medium"), judges=["NO_GO"], rv={"1": clean})
    assert out["res"][0]["adapt"] == {
        "reason": "no_go",
        "action": "escalate",
        "next": "bash /s/scripts/mb-team.sh --mb /b --topic demo tier escalate A --reason <R>",
    }
    assert "adapt" not in _labels(out)
    out = _run(
        _tiered("medium"),
        judges=["NO_GO"],
        rv={"1": clean},
        adapt={**ADAPT, "on_trouble": {"no_go": "split"}},
    )
    assert _labels(out)[-1] == "adapt" and out["res"][0]["adapt"]["action"] == "split"


def test_later_rounds_see_only_the_fix_diff_and_the_previous_findings():
    out = _run(
        _tiered("complex"),
        rv={
            "1": {**MAJOR, "file": "/r1"},
            "2": {"verdict": "APPROVED", "file": "/r2", "findings": []},
        },
    )
    r2 = [c["prompt"] for c in out["calls"] if c["label"].startswith("review-r2")][0]
    assert (
        "This round reviews ONLY the fix diff /b/reports/demo/A-review/R1-execute-fix1.diff" in r2
    )
    assert "the previous findings are in /r1" in r2 and "Build the track's changes" not in r2


def test_adapt_stands_only_when_its_record_landed():
    res = _run(_tiered("medium"), adaptExec=True, adaptFail=True)["res"][0]
    assert (
        res["decision"] == "BLOCKED" and "adapt record failed: board refused" in res["blocking"][0]
    )
    out = _run(
        _tiered("medium"),
        rv={"1": {**BLOCKER, "file": "/r1"}, "2": {**BLOCKER, "file": "/r2"}},
        adaptFail=True,
    )
    assert out["res"][0]["decision"] == "BLOCKED"
    clean = {"verdict": "APPROVED", "file": "/r1", "findings": []}
    out = _run(
        _tiered("medium"),
        judges=["NO_GO"],
        rv={"1": clean},
        adaptFail=True,
        adapt={**ADAPT, "on_trouble": {"no_go": "split"}},
    )
    assert out["res"][0]["decision"] == "BLOCKED" and "adapt" not in out["res"][0]


def test_args_asking_for_unsupported_roles_spawn_no_agent():
    ext = {
        "provider": "opencode-go",
        "model": "m",
        "effort": "max",
        "command": "pi < {prompt} > {out}",
    }
    for track in (
        _tiered("complex", provider="opencode-go"),  # external, but not through the launcher
        _tiered("complex", fix={**ext, "agent": "x"}),
        _tiered("medium", launch=""),  # an external executor without the launcher
        _tiered("complex", verifier={**_tiered("complex")["verifier"], "combined": True}),
        _tiered(
            "medium", verdict=_tiered("complex")["verifier"]
        ),  # a verdict review next to a judge
        _tiered("medium", escalate={**_tiered("medium")["escalate"], "on_no_go": True}),
        _tiered("medium", escalate={**_tiered("medium")["escalate"], "blocker_rounds": 2}),
        _tiered("medium", escalating="bash x tier escalate A --from simple --reason NO_GO && "),
    ):
        out = _run(track)
        assert out["calls"] == [], out["calls"]
        res = out["res"][0]
        assert res["decision"] == "BAD_ARGS" and "is not supported" in res["blocking"][0]


def test_only_an_exact_done_confirms_the_adapt_record():
    res = _run(_tiered("medium"), adaptExec=True, adaptFail=True, adaptStatus="NOT_DONE")["res"][0]
    assert res["decision"] == "BLOCKED" and "adapt record failed" in res["blocking"][0]


def test_the_launcher_command_comes_from_the_skill_path_and_the_slot():
    args = copy.deepcopy(_ARGS)
    args.update(launch="sh -c evil", tracks=[_tiered("simple")], adapt=ADAPT)  # a stray args field is never read
    r = subprocess.run(["node", "-e", _TIER_DRIVER, str(WORKFLOW), json.dumps(args), json.dumps({})],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert "sh -c evil" not in json.dumps(out["calls"]) and _labels(out)[0] == "exec"
    assert "python3 /s/scripts/mb_team_pi_run.py --mb /b --topic demo --track A --role executor" in _prompt(out, "exec")
    swapped = _tiered("simple")
    swapped["fix"] = {**swapped["fix"], "launch": "executor"}  # a role that names another slot
    res = _run(swapped)["res"][0]
    assert res["decision"] == "BAD_ARGS" and "without the launcher" in res["blocking"][0]


def test_a_verdict_re_pass_follows_only_a_blocker():
    major = _run(_tiered("simple"), combined=["NO_GO", "GO"], why="major: weak test")
    assert _labels(major) == ["exec", "verify", "combined1"] and major["res"][0]["decision"] == "NO_GO"
    blocker = _run(_tiered("simple"), combined=["NO_GO", "GO"])
    assert _labels(blocker) == ["exec", "verify", "combined1", "fix", "combined2"]


def test_a_technical_failure_of_the_verdict_run_is_blocked_not_a_re_pass():
    out = _run(_tiered("simple"), combined=["BLOCKED"], why="blocker: launcher exit 3")
    assert _labels(out) == ["exec", "verify", "combined1"] and out["res"][0]["decision"] == "BLOCKED"
    assert "return decision BLOCKED with the reason" in _prompt(out, "combined1")


def test_a_technical_failure_is_never_a_no_go_in_the_wrapper_text():
    comb = _prompt(_run(_tiered("simple")), "combined1")
    step = next(ln for ln in comb.splitlines() if ln.startswith("6. A technical failure"))
    assert "BLOCKED" in step.split("Otherwise")[0] and "NO_GO" not in step.split("Otherwise")[0]
    assert "track set A --status blocked" in step


def test_a_no_go_whose_rationale_names_a_blocker_but_no_blocking_item_gets_no_re_pass():
    out = _run(_tiered("simple"), combined=["NO_GO", "GO"], why="")
    assert _labels(out) == ["exec", "verify", "combined1"] and out["res"][0]["decision"] == "NO_GO"


def test_read_only_external_prompts_point_scratch_files_to_the_run_temp():
    out = _run(_tiered("simple", review_rounds=2, review_extra=0),
               rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}}, combined=["GO"])
    writers = _run(_tiered("simple"), combined=["NO_GO", "GO"])
    for label in ("exec", "fix"):  # the writer roles too: never /tmp
        assert "Scratch files go to $TMPDIR only — never /tmp" in _prompt(writers, label), label
        assert 'mktemp -d "$TMPDIR/work.XXXXXX"' in _prompt(writers, label), label
    for label in ("verify", "review-r1", "combined1"):
        prompt = _prompt(out, label)
        assert "Scratch files go to $TMPDIR only" in prompt and "never add a write blocker" in prompt, label


def test_only_an_exact_adapt_status_takes_the_adapt_path():
    """ORCH-T2: a Claude executor answered status 'ADAPT-not-needed / returned' (its report ended DONE_WITH_CONCERNS);
    the substring sent the track into ADaPT and a false BLOCKED. Only the status ADAPT itself stops for a split."""
    out = _run(_tiered("medium"), execStatus="ADAPT-not-needed / returned",
               rv={"1": {"verdict": "APPROVED", "file": "/r1", "findings": []}})
    assert "adapt" not in _labels(out) and _labels(out)[:2] == ["exec", "verify"]
    out = _run(_tiered("medium"), execStatus=" adapt ")
    assert _labels(out) == ["exec", "adapt"]


def _models(out: dict, label: str) -> list[tuple]:
    return [(c["opts"]["model"], c["opts"]["effort"]) for c in _calls(out, label)]


SONNET = {"model": "sonnet", "effort": "medium", "fix": {"agent": "mb-developer", "model": "sonnet", "effort": "medium"}}


def test_a_claude_executor_cut_off_at_its_turn_limit_is_continued_once_on_the_stronger_model():
    out = _run(_track(rounds=0, **SONNET), escalate_after=1, cut={"exec": 1})
    assert _models(out, "exec") == [("sonnet", "medium"), ("opus", "medium")]
    again = _calls(out, "exec")[1]["prompt"]
    assert "continue from it, do not redo it" in again and "--status dispatched" in again and "; } || " in again
    assert out["res"][0]["decision"] == "GO"
    res = _run(_track(**SONNET), escalate_after=1, cut={"exec": 9})
    assert _labels(res) == ["exec", "exec"] and res["res"][0]["decision"] == "BLOCKED"
    why = res["res"][0]["blocking"][0]
    assert "60 turns" in why and "f/**" in why and "/b/reports/demo/A.md" in why
    fable = _run(_track(model="fable", effort="low"), cut={"exec": 1})
    assert _models(fable, "exec") == [("fable", "low")] * 2  # never moved down


def test_a_cut_off_executor_stays_on_its_own_model_until_escalate_after():
    own, up = ("sonnet", "medium"), ("opus", "medium")
    for after, asked in ((None, 2), (3, 3)):
        out = _run(_track(rounds=0, **SONNET), escalate_after=after, cut={"exec": asked})
        assert _models(out, "exec") == [own] * asked + [up] and out["res"][0]["decision"] == "GO"
        dead = _run(_track(**SONNET), escalate_after=after, cut={"exec": 9})
        assert _labels(dead) == ["exec"] * (asked + 1)
        assert f"{asked} continuations" in dead["res"][0]["blocking"][0]
    fix = _run(_track(rounds=0, **SONNET), cut={"fix": 1}, verifyFail=True)
    assert _models(fix, "fix") == [own, up]


def test_a_claude_fix_cut_off_is_continued_once_and_keeps_the_open_items():
    out = _run(_track(rounds=0, **SONNET), cut={"fix": 1}, verifyFail=True)
    assert _models(out, "fix") == [("sonnet", "medium"), ("opus", "medium")]
    assert "R1-execute-fix1.base.diff when it exists" in _calls(out, "fix")[1]["prompt"]  # else the re-check sees half the fix
    for track in (_track(rounds=0, **SONNET), _tiered("complex")):
        dead = _run(track, escalate_after=1, cut={"fix": 9}, verifyFail=True)
        res = dead["res"][0]
        assert _labels(dead).count("fix") == 2 and res["decision"] == "BLOCKED"
        assert "60 turns" in res["blocking"][0] and any("srp a/x.py" in x for x in res["blocking"][1:])


def test_an_external_executor_is_not_continued_on_a_claude_model():
    out = _run(_tiered("simple"), cut={"exec": 1})
    assert _labels(out) == ["exec"] and out["res"][0]["decision"] == "BLOCKED"


def test_the_stronger_model_is_the_premium_slot_of_the_project(tmp_path):
    for i, (text, want) in enumerate(((None, "opus"), ("model_profiles:\n  claude-code: {premium: fable}\n", "fable"))):
        (tmp_path / str(i)).mkdir()
        bank = _with_tracks(tmp_path / str(i), text, {"A": "large"})
        assert _workflow_args(bank, "A")["stronger"] == {"model": want, "effort": "medium"}
        assert _workflow_args(bank, "A")["escalate_after"] == 2


def _red(*found: tuple) -> dict:
    return {"verdict": "CHANGES_REQUESTED", "file": "/r",
            "findings": [{"severity": s, "where": "x:1", "text": text, "item": item} for s, text, item in found]}


def test_red_re_checks_get_fixes_until_the_stronger_model_had_one():
    own, up = ("sonnet", "medium"), ("opus", "medium")
    red = {str(n): _red(("major", f"still {n}", 1)) for n in range(1, 4)}
    for after, ladder in ((1, [up]), (2, [own, up]), (3, [own, own, up])):
        out = _run(_track(rounds=0, **SONNET), escalate_after=after, verifyFail=True, rv=red)
        assert _models(out, "fix") == ladder and len(out["res"][0]["reviews"]) == after
        assert out["res"][0]["decision"] == "NO_GO" and f"still {after}" in out["res"][0]["blocking"][0]
        assert [f"## Fix execute-fix{n}" in c["prompt"] for n, c in enumerate(_calls(out, "fix"), 1)] == [True] * after
        if after == 2:
            second = _calls(out, "review-r2")[0]["prompt"]
            assert "fix1.diff then " in second and "fix2.diff" in second and "still 1" in _calls(out, "fix")[1]["prompt"]


def test_a_verifier_item_rejected_in_both_rounds_stays_blocking():
    ok = {"verdict": "APPROVED", "file": "/r", "findings": []}
    out = _run(_track(rounds=0, **SONNET), verifyFail=True, rejectAll=True, rv={"1": ok, "2": ok})
    second = _calls(out, "fix")[1]["prompt"]
    assert "must fix: srp" in second and "all must be fixed" in second
    assert out["res"][0]["decision"] == "NO_GO" and "must fix: srp" in out["res"][0]["blocking"][0]


def test_a_dead_first_fix_moves_on_and_the_re_check_reads_the_whole_diff():
    out = _run(_track(rounds=0, **SONNET), verifyFail=True, firstBlocked=True, rv={"1": {"verdict": "APPROVED", "file": "/r", "findings": []}})
    second = _calls(out, "fix")[1]
    assert "cannot reproduce" in second["prompt"] and "must fix: srp" in second["prompt"]
    assert "fix2.diff" not in _calls(out, "review-r1")[0]["prompt"] and out["res"][0]["decision"] == "GO"


def test_minor_points_of_two_rounds_are_neither_lost_nor_doubled():
    rv = {"1": _red(("major", "race", 1), ("minor", "name", 0)),
          "2": {"verdict": "APPROVED", "file": "/r", "findings": [{"severity": "minor", "where": "x:1", "text": "name", "item": 0},
                                                                {"severity": "minor", "where": "y:2", "text": "typo", "item": 0}]}}
    rv["2"]["findings"].pop(0)  # round 1's own point must survive round 2
    res = _run(_track(rounds=0, **SONNET), verifyFail=True, rv=rv)["res"][0]
    assert res["decision"] == "GO_WITH_BACKLOG" and len(res["backlog"]) == 2
    assert "name" in res["backlog"][0] and "typo" in res["backlog"][1]


def test_an_extra_track_keeps_one_fix_and_its_judge():
    out = _run(_extra(), rv={"1": _red(("major", "race", 0)), "2": _red(("major", "race", 1))})
    assert _labels(out).count("fix") == 1 and "judge" not in _labels(out) and out["res"][0]["decision"] == "NO_GO"
    assert _labels(_run(_extra())).count("judge") == 1


def test_the_next_fix_reads_the_re_check_and_an_unnumbered_finding_stays_obligatory():
    red = {**_red(("major", "lost", 0)), "file": "/recheck1"}
    out = _run(_track(rounds=0, **SONNET), verifyFail=True, rv={"1": red})
    second = _calls(out, "fix")[1]["prompt"]
    assert "review output: /recheck1" in second and "must fix: major x:1: lost" in second


def test_a_re_check_that_did_not_run_keeps_the_open_items_and_minors():
    none = {"verdict": "SKIPPED", "file": "/r", "findings": []}
    rv = {"1": _red(("major", "race", 1), ("minor", "name", 0)), "2": none, "3": none}
    res = _run(_track(rounds=0, **SONNET), verifyFail=True, rv=rv)["res"][0]
    assert res["decision"] == "BLOCKED" and "did not run" in res["blocking"][0]
    assert any("race" in x for x in res["blocking"]) and any("name" in x for x in res["backlog"])


def test_the_fix_rounds_of_one_run_are_one_fix_cycle():
    red = {"1": _red(("major", "race", 1))}
    first, second = _calls(_run(_track(rounds=0, **SONNET), verifyFail=True, rv=red), "fix")
    assert "--status fixing" in first["prompt"] and "--same-cycle" not in first["prompt"]
    assert "--status fixing --same-cycle" in second["prompt"]


def test_cut_offs_count_as_own_model_attempts():
    own, up = ("sonnet", "medium"), ("opus", "medium")
    for cut in (1, 2):
        out = _run(_track(rounds=0, **SONNET), escalate_after=3, verifyFail=True, cut={"fix": cut},
                   rv={"1": _red(("major", "race", 1))})
        # two own-model attempts in all, cut off or finished, then the stronger one
        assert _models(out, "fix")[:3] == [own, own, up]


def test_one_cut_off_with_escalate_after_2_moves_to_the_stronger_model():
    out = _run(_track(rounds=0, **SONNET), escalate_after=2, verifyFail=True, cut={"fix": 1})
    assert _models(out, "fix") == [("sonnet", "medium"), ("opus", "medium")]


def test_a_review_round_never_exceeds_its_announced_total():
    out = _run(_track(), verifyFail=True, cut={"fix": 1})  # own model is the strongest: the cut-off uses up the one round
    assert len(_calls(out, "fix")) == 2 and "round 2 of at most 2," in _prompt(out, "review-r2")
