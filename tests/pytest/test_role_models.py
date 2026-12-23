"""Who implements an item, and where it goes when that fails: the shipped table and the ladder of mb-work.js."""

from __future__ import annotations

import sys

from test_mb_work_workflow import (
    MAJOR,  # noqa: F401
    ROOT,
    _args,
    _labels,
    _pipeline,
    _play,
    _prompt,
    _tool,
    repo,  # noqa: F401 — the fixture
)

sys.path.insert(0, str(ROOT / "scripts"))
import mb_work_models as models  # noqa: E402

IMPLEMENTERS = ("developer", "backend", "frontend", "ios", "android", "devops", "qa", "debugger", "analyst")
BLOCKED = {"status": "BLOCKED", "summary": "no such table", "files": ["one/half.txt"]}
DONE = {"status": "DONE", "summary": "ok", "files": []}
SUBS = {"items": [{"title": t, "files": ["one/a.txt"], "done_when": "green"} for t in ("half", "rest")]}


def _items(args: dict) -> list[tuple]:
    return [(i["model"], i.get("effort")) for w in args["lanes"][0]["waves"] for i in w]


def _calls(out: dict, prefix: str) -> list[tuple]:
    return [(c["opts"]["model"], c["opts"].get("effort")) for c in out["calls"] if c["label"].startswith(prefix)]


def test_the_shipped_table(repo):  # noqa: F811
    default = models.load_default()

    def model(role):
        return models.resolve_model(role, {}, default, "claude-code", "optimal")[0]

    assert {model(r) for r in IMPLEMENTERS} == {"sonnet"}
    assert (model("verifier"), model("reviewer"), model("judge"), model("architect")) == ("sonnet", "opus", "opus", "opus")
    for role in IMPLEMENTERS:
        head = (ROOT / "agents" / f"mb-{role}.md").read_text(encoding="utf-8").split("\n---\n")[0]
        assert "\neffort: medium" in head and "\nmaxTurns: 100" in head, role
    normal = _args(repo)
    assert set(_items(normal)) == {("sonnet", None)}  # effort medium comes from the agent file
    assert normal["escalate"] == {"model": "opus", "effort": "medium"}
    assert normal["split"] == {"agent": "mb-architect", "model": "opus", "effort": "high"}
    assert set(_items(_args(repo, "--size", "extra"))) == {("opus", "medium")}
    for pin, extra in (("haiku", "opus"), ("sonnet", "opus"), ("opus", "opus"), ("fable", "fable")):
        _pipeline(repo, f"roles:\n  developer:\n    agent: mb-developer\n    model: {pin}\n")
        assert {m for m, _ in _items(_args(repo, "--size", "extra"))} == {extra}, pin  # never below premium
        assert {m for m, _ in _items(_args(repo))} == {pin}


def test_no_implementer_is_dispatched_without_a_named_model(repo):  # noqa: F811
    args = _args(repo)
    args["lanes"][0]["waves"][0][0]["model"] = "inherit"
    out = _play(args)
    assert out["calls"] == [] and "no named model" in out["res"][0]["blocking"][0]
    _pipeline(repo, "roles:\n  developer:\n    agent: mb-developer\n    model: inherit\n")
    r = _tool(repo, "args", "--mb", ".memory-bank", "--target", ".memory-bank/plans/2026-12-18_feature_one.md")
    assert r.returncode == 1 and "no named model" in r.stderr


def test_a_blocked_or_cut_off_attempt_moves_up_once_with_the_evidence(repo):  # noqa: F811
    for first, evidence, decision in ((BLOCKED, "no such table", "GO"), (None, "turn limit", "GO_WITH_BACKLOG"),
                                      ("THROW", "60 turns", "GO_WITH_BACKLOG")):
        out = _play({**_args(repo), "escalate_after": 1}, **{"item-3#1": first})
        assert _calls(out, "item-3") == [("sonnet", None), ("opus", "medium")]
        retry = [c["prompt"] for c in out["calls"] if c["label"].startswith("item-3")][1]
        assert evidence in retry and "continue from it" in retry
        assert out["res"][0]["decision"] == decision and "split-3" not in _labels(out)


def test_an_item_owned_by_another_run_is_not_escalated(repo):  # noqa: F811
    out = _play(_args(repo), **{"item-3": {"status": "OWNED", "summary": "exit 4", "files": []}})
    assert len(_calls(out, "item-3")) == 1 and "split-3" not in _labels(out)
    assert out["res"][0]["decision"] == "BLOCKED" and "another run" in out["res"][0]["blocking"][0]


def test_a_second_failure_or_adapt_splits_the_item_and_then_closes_it(repo):  # noqa: F811
    adapt = {"status": "ADAPT", "summary": "two parts", "files": []}
    for first, attempts in (({"item-1": BLOCKED}, 3), ({"item-1": adapt}, 1)):
        out = _play(_args(repo), **first, **{"split-1": SUBS, "sub-1.1": DONE, "sub-1.2": DONE, "close-1": DONE})
        assert len(_calls(out, "item-1")) == attempts
        assert _calls(out, "split-1") == [("opus", "high")]
        assert _calls(out, "sub-1") == [("sonnet", None)] * 2
        assert "--unchecked" not in _prompt(out, "sub-1.1") and "--unchecked" in _prompt(out, "close-1")
        assert out["res"][0]["decision"] == "GO"


def test_a_failed_sub_item_goes_to_the_owner(repo):  # noqa: F811
    out = _play(_args(repo, "--size", "extra"), **{"item-1": BLOCKED, "split-1": SUBS, "sub-1.1": BLOCKED})
    assert len(_calls(out, "item-1")) == 1  # already on the escalation model: straight to the split
    assert "sub-1.2" not in _labels(out) and "close-1" not in _labels(out)
    assert out["res"][0]["decision"] == "BLOCKED" and "no such table" in out["res"][0]["blocking"][0]


def test_the_fix_of_a_failed_check_runs_on_the_stronger_model(repo):  # noqa: F811
    out = _play(_args(repo), verify={"pass": False, "issues": ["no test"]})
    assert _calls(out, "fix") == [("sonnet", None)] and _labels(out).count("recheck") == 1


SONNET, OPUS = ("sonnet", None), ("opus", "medium")
RED = {"pass": False, "issues": ["no test"]}
LADDERS = ((1, [OPUS]), (2, [SONNET, OPUS]), (3, [SONNET, SONNET, OPUS]))


def test_an_item_moves_up_after_escalate_after_failed_attempts(repo):  # noqa: F811
    assert _args(repo)["escalate_after"] == 2
    for after, fixes in LADDERS:
        blocked = {f"item-3#{k}": BLOCKED for k in range(1, after + 1)}
        out = _play({**_args(repo), "escalate_after": after}, **blocked)
        assert _calls(out, "item-3") == [SONNET, *fixes[:-1], OPUS] and "split-3" not in _labels(out)
        assert "no such table" in [c["prompt"] for c in out["calls"] if c["label"].startswith("item-3")][-1]
    _pipeline(repo, "adapt: {escalate_after: 3}\n")
    assert _args(repo)["escalate_after"] == 3


def test_red_final_checks_get_a_fix_and_a_re_check_until_the_stronger_model_had_one(repo):  # noqa: F811
    for after, fixes in LADDERS:
        out = _play({**_args(repo), "escalate_after": after}, verify=RED, recheck=MAJOR)
        assert _calls(out, "fix") == fixes and _labels(out).count("recheck") == after
        assert out["res"][0]["decision"] == "NO_GO" and "race" in out["res"][0]["blocking"][0]
        last = [c["prompt"] for c in out["calls"] if c["label"].startswith("fix")][-1]
        assert ("race" in last) == (after > 1) and ("no test" in last) == (after == 1)  # what is still open
    _pipeline(repo, "roles:\n  developer:\n    agent: mb-developer\n    model: opus\n")
    out = _play(_args(repo), verify=RED, recheck=MAJOR)
    assert _calls(out, "fix") == [("opus", None)] and out["res"][0]["decision"] == "NO_GO"


def test_a_failed_fix_moves_on_and_loses_nothing(repo):  # noqa: F811
    stuck = {"status": "BLOCKED", "summary": "stuck here", "files": ["one/half.txt"], "kept": [], "rejected": []}
    for first, evidence in ((stuck, "stuck here"), (None, "turn limit")):
        out = _play(_args(repo), verify=RED, **{"fix#1": first})
        second = [c["prompt"] for c in out["calls"] if c["label"].startswith("fix")][1]
        assert evidence in second and "must fix: no test" in second
        assert out["res"][0]["decision"].startswith("GO")
        assert ("one/half.txt" in out["res"][0]["files"]) == (first is stuck)
    out = _play(_args(repo), verify=RED, fix=stuck)
    assert _labels(out).count("fix") == 2 and out["res"][0]["decision"] == "BLOCKED"
    assert any("must fix: no test" in x for x in out["res"][0]["blocking"])


def test_files_of_a_cut_off_attempt_reach_every_check_and_the_backlog(repo):  # noqa: F811
    args = _args(repo)
    out = _play(args, **{"item-1#1": "THROW"})
    assert ":(top)one/a.txt" in [c["prompt"] for c in out["calls"] if c["label"].startswith("item-1")][1]  # its close
    for label in ("verify", "review", "settle"):
        assert ":(top)one/a.txt" in _prompt(out, label) and ":(top)one/b.txt" not in _prompt(out, label)
    res = out["res"][0]
    assert res["decision"] == "GO_WITH_BACKLOG" and "item 1: an attempt stopped" in res["backlog"][0]
    del args["lanes"][0]["waves"][0][0]["files"]
    assert "declares none" in _play(args, **{"item-1#1": "THROW"})["res"][0]["backlog"][0]
    split = _play(_args(repo), **{"item-1": BLOCKED, "split-1": SUBS, "sub-1.1": DONE, "sub-1.2": DONE, "close-1": DONE})
    assert "the partial work you found" in _prompt(split, "sub-1.1")
    assert "earlier attempts and sub-items included" in _prompt(split, "close-1")


def test_the_first_sub_item_records_the_red_of_an_eval(repo):  # noqa: F811
    args = _args(repo)
    args["lanes"][0]["waves"][0][0]["eval"] = True
    adapt = {"status": "ADAPT", "summary": "two parts", "files": []}
    out = _play(args, **{"item-1": adapt, "split-1": SUBS, "sub-1.1": DONE, "sub-1.2": DONE, "close-1": DONE})
    assert "eval-red" in _prompt(out, "sub-1.1") and "eval-red" not in _prompt(out, "sub-1.2")


def test_the_ladder_never_moves_an_item_down(repo):  # noqa: F811
    _pipeline(repo, "roles:\n  developer:\n    agent: mb-developer\n    model: fable\n")
    out = _play(_args(repo), verify={"pass": False, "issues": ["no test"]}, **{"item-1": BLOCKED, "split-1": SUBS, "sub-1.1": DONE,
                "sub-1.2": DONE, "close-1": DONE})
    assert _calls(out, "item-1") == [("fable", None)] and _calls(out, "fix") == [("fable", None)]


def test_extra_keeps_a_pinned_thinking_without_a_model(repo):  # noqa: F811
    _pipeline(repo, "roles:\n  developer:\n    agent: mb-developer\n    thinking: high\n")
    assert set(_items(_args(repo, "--size", "extra"))) == {("opus", "high")}


def test_a_missing_premium_model_stops_only_the_workflow_route(repo):  # noqa: F811
    _pipeline(repo, "model_profiles:\n  claude-code: {premium: gpt-6-astra, mid: sonnet}\n")
    target = ("args", "--mb", ".memory-bank", "--target", ".memory-bank/plans/2026-12-18_feature_one.md", "--size")
    assert _args(repo, "--size", "small")["route"] == "main"
    large = _tool(repo, *target, "large")
    assert large.returncode == 1 and "nowhere to escalate" in large.stderr


def test_a_spent_budget_stops_the_ladder_before_each_step(repo):  # noqa: F811
    args = {**_args(repo), "budget": 10}
    args["lanes"][0]["waves"] = [args["lanes"][0]["waves"][0][:1]]  # one item, so calls come in one order
    steps = {"item-1": BLOCKED, "split-1": SUBS, "sub-1.1": DONE, "sub-1.2": DONE, "close-1": DONE}
    full = ["item-1", "item-1", "item-1", "split-1", "sub-1.1", "sub-1.2", "close-1"]
    for done in range(1, len(full)):
        out = _play(args, **steps, spent=10, spentAfter=done)
        assert _labels(out) == full[:done] and out["res"][0]["decision"] == "BUDGET", done


def _rejected(n):
    return {"status": "DONE", "summary": "", "kept": [], "rejected": [{"item": n, "reason": "not real"}], "files": []}


def _open(item, severity="major", text="still broken"):
    return {"verdict": "CHANGES_REQUESTED", "findings": [{"severity": severity, "text": text, "item": item}]}


def _fixes(out):
    return [c["prompt"] for c in out["calls"] if c["label"].startswith("fix")]


def test_a_verifier_item_is_held_by_its_number_not_by_its_wording(repo):  # noqa: F811
    one = {**_args(repo), "escalate_after": 1}
    out = _play(one, verify=RED, fix=_rejected(1))
    assert out["res"][0]["decision"] == "NO_GO" and "must fix: no test" in out["res"][0]["blocking"][0]
    # the re-check names item 1 without the prefix and as minor: still a verifier item, the second fix cannot reject it
    out = _play(_args(repo), verify=RED, recheck=_open(1, "minor"), **{"fix#2": _rejected(1)})
    assert "must fix: no test" in _fixes(out)[1] and out["res"][0]["decision"] == "NO_GO"
    out = _play(_args(repo), verify=RED, recheck=_open(7, "minor"), **{"fix#2": _rejected(1)})
    assert "must fix: minor: still broken" in _fixes(out)[1] and out["res"][0]["decision"] == "NO_GO"

    # no number at all on a hard finding: the list held a verifier item, so it counts as one
    out = _play(_args(repo), verify=RED, **{"recheck#1": _open(0, "blocker"), "fix#2": _rejected(1)})
    assert out["res"][0]["decision"] == "NO_GO"


def test_a_rejection_of_an_unknown_item_is_reported(repo):  # noqa: F811
    res = _play(_args(repo), review=MAJOR, fix=_rejected(9))["res"][0]
    assert res["decision"] == "GO_WITH_BACKLOG" and any("unknown item 9: not real" in x for x in res["backlog"])


def test_a_rejected_finding_fixed_later_leaves_the_backlog_and_reaches_the_fix_once(repo):  # noqa: F811
    out = _play(_args(repo), review=MAJOR, **{"fix#1": _rejected(1), "recheck#1": _open(1, text="race stays")})
    assert _fixes(out)[1].count("race") == 1
    assert out["res"][0]["decision"] == "GO" and not any("race" in x for x in out["res"][0]["backlog"])


def test_a_dead_fix_leaves_the_declared_files_in_the_checks(repo):  # noqa: F811
    out = _play(_args(repo), verify=RED, **{"fix#1": None})
    assert "earlier fix attempts" in _fixes(out)[1]
    for label in ("recheck", "settle"):
        assert ":(top)one/a.txt" in _prompt(out, label), label


def test_a_retry_keeps_the_recorded_red(repo):  # noqa: F811
    args = _args(repo)
    args["lanes"][0]["waves"][0][0]["eval"] = True
    out = _play(args, **{"item-1#1": BLOCKED})
    first, second = [c["prompt"] for c in out["calls"] if c["label"].startswith("item-1")]
    assert "do not run eval-red again" in second and "do not run eval-red again" not in first
