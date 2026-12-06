"""ADaPT for MB Team tracks (AGR-226) through the real CLI: `adapt record` stops a track for a split,
`adapt split` turns the executor's complexity_escalation block into follow-up tracks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402
from test_mb_team_workflow_args import _run  # noqa: E402

BLOCK = """Files: s/a.py
complexity_escalation:
  reason: "needs a token refresh subsystem"
  estimate: "~3x: refresh module, client wiring, 2 test files"
  proposed_subitems:
    - title: "Token refresh module"
      Files: s/refresh.py, tests/test_refresh.py
    - title: "Wire refresh into the client"
      Files: s/client.py
STATUS: BLOCKED
"""


def _report(bank: Path, text: str) -> Path:
    path = bank / "reports" / "demo" / "S.md"
    path.write_text(text, encoding="utf-8")
    return path


def _dispatched(tmp_path: Path) -> Path:
    bank = _tiered(tmp_path, S="medium")
    assert _run(bank, "track", "set", "S", "--status", "dispatched").returncode == 0
    return bank


def test_record_and_split_a_complexity_escalation(tmp_path):
    bank = _dispatched(tmp_path)
    report = _report(bank, BLOCK)
    r = _run(
        bank, "adapt", "record", "S", "--reason", "complexity_escalation", "--from", str(report)
    )
    assert r.returncode == 0, r.stderr
    track = _team(bank)["tracks"][0]
    assert track["status"] == "blocked" and track["adapt"]["reason"] == "complexity_escalation"
    assert [s["files"] for s in track["adapt"]["proposed_subitems"]] == [
        ["s/refresh.py", "tests/test_refresh.py"],
        ["s/client.py"],
    ]
    assert "S ADAPT: complexity_escalation, 2 proposed sub-tracks" in (
        bank / "COORDINATION.md"
    ).read_text(encoding="utf-8")

    r = _run(bank, "adapt", "split", "S")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["split_into"] == ["S1", "S2"]
    by_id = {t["id"]: t for t in _team(bank)["tracks"]}
    assert by_id["S"]["status"] == "cancelled" and by_id["S"]["split_into"] == ["S1", "S2"]
    assert (
        by_id["S1"]["files"] == ["s/refresh.py", "tests/test_refresh.py"]
        and by_id["S1"]["tier"] == "medium"
    )
    assert (
        by_id["S2"]["title"] == "Wire refresh into the client"
        and by_id["S2"]["dod"] == by_id["S"]["dod"]
    )
    assert by_id["S1"]["task"].startswith("Part of S: Token refresh module")
    assert "S split into S1, S2" in (bank / "COORDINATION.md").read_text(encoding="utf-8")


def test_an_invalid_block_is_refused_and_nothing_changes(tmp_path):
    bank = _dispatched(tmp_path)
    one = BLOCK.split('    - title: "Wire')[0] + "STATUS: BLOCKED\n"
    r = _run(bank, "adapt", "record", "S", "--from", str(_report(bank, one)))
    assert r.returncode == 3 and "2-5 sub-items" in r.stderr
    assert (
        _team(bank)["tracks"][0]["status"] == "dispatched"
        and "adapt" not in _team(bank)["tracks"][0]
    )


def test_not_converging_is_recorded_and_split_from_a_planner_block(tmp_path):
    bank = _dispatched(tmp_path)
    r = _run(
        bank,
        "adapt",
        "record",
        "S",
        "--reason",
        "not_converging",
        "--action",
        "escalate",
        "--from",
        "/r2",
    )
    assert r.returncode == 0, r.stderr
    track = _team(bank)["tracks"][0]
    assert track["adapt"]["action"] == "escalate" and track["adapt"]["proposed_subitems"] == []
    assert "escalate with `tier escalate S`" in (bank / "COORDINATION.md").read_text(
        encoding="utf-8"
    )
    no_block = _run(bank, "adapt", "split", "S")
    assert no_block.returncode == 3 and "no proposed sub-items" in no_block.stderr
    plan = tmp_path / "planner-block.md"
    plan.write_text(BLOCK, encoding="utf-8")
    r = _run(bank, "adapt", "split", "S", "--from", str(plan), "--tier", "complex")
    assert r.returncode == 0, r.stderr
    assert {t["id"]: t.get("tier") for t in _team(bank)["tracks"]} == {
        "S": "medium",
        "S1": "complex",
        "S2": "complex",
    }


def test_team_adapt_config_is_validated(tmp_path):
    from test_mb_team_tiers import _bank

    bank = _bank(tmp_path)
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  adapt:\n    review_rounds: 0\n    on_trouble:\n      not_converging: retry\n      boom: split\n",
        encoding="utf-8",
    )
    r = _run(bank, "show", script="mb_team_config.py")
    assert r.returncode == 2
    for msg in (
        "team.adapt.review_rounds: must be int >= 1",
        "team.adapt.on_trouble.not_converging: 'retry' not in ['split', 'escalate']",
        "team.adapt.on_trouble.boom: unknown trouble",
    ):
        assert msg in r.stderr


def _begun(tmp_path: Path) -> Path:
    from test_mb_team_workflow_args import _args

    bank = _dispatched(tmp_path)
    (bank.parent / "s").mkdir()
    (bank.parent / "s" / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert _run(bank, "track", "set", "S", "--status", "returned").returncode == 0
    t = _args(bank, "S")["tracks"][0]
    assert (
        _run(
            bank,
            "verdict",
            "--tracks",
            "S",
            "--begin",
            "--tier",
            t["tier"],
            "--policy",
            t["policy"],
        ).returncode
        == 0
    )
    return bank


def test_an_adapt_stop_voids_a_started_judge_and_refuses_go(tmp_path):
    bank = _begun(tmp_path)
    r = _run(bank, "adapt", "record", "S", "--from", str(_report(bank, BLOCK)))
    assert r.returncode == 0, r.stderr
    assert "judge_start" not in _team(bank)["tracks"][0]
    go = _run(bank, "verdict", "--tracks", "S", "--decision", "GO")
    assert go.returncode == 1 and "stopped for ADaPT" in go.stderr
    assert "verdict" not in _team(bank)["tracks"][0]
    commit = _run(bank, "commit", "--tracks", "S", "-m", "x")
    assert commit.returncode != 0
    assert _run(bank, "adapt", "clear", "S", "--note", "escalated to complex").returncode == 0
    track = _team(bank)["tracks"][0]
    assert (
        track["status"] == "planned"
        and "adapt" not in track
        and track["adapt_history"][0]["cleared"]
    )


def test_the_policy_covers_adapt_and_checks(tmp_path):
    bank = _begun(tmp_path)
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  adapt:\n    review_rounds: 1\n", encoding="utf-8"
    )
    r = _run(bank, "verdict", "--tracks", "S", "--decision", "GO")
    assert r.returncode == 1 and "re-run the judge" in r.stderr


def test_split_is_atomic_and_moves_dependents_to_all_parts(tmp_path):
    bank = _dispatched(tmp_path)
    assert (
        _run(
            bank,
            "track",
            "add",
            "D",
            "--task",
            "after S",
            "--dod",
            "x",
            "--files",
            "d/**",
            "--deps",
            "S",
        ).returncode
        == 0
    )
    assert _run(bank, "adapt", "record", "S", "--from", str(_report(bank, BLOCK))).returncode == 0
    before = (bank / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
    bad_tier = _run(bank, "adapt", "split", "S", "--tier", "ghost")
    assert bad_tier.returncode == 2 and "not in team.tiers.order" in bad_tier.stderr
    assert (
        _run(
            bank, "track", "add", "S2", "--task", "taken", "--dod", "x", "--files", "z/**"
        ).returncode
        == 0
    )
    taken_before = (bank / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
    taken = _run(bank, "adapt", "split", "S")
    assert taken.returncode == 1 and "invalid or taken" in taken.stderr
    assert (
        (bank / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
        == taken_before
        != before
    )
    assert {t["id"]: t["status"] for t in _team(bank)["tracks"]}["S"] == "blocked"


def test_dependents_wait_for_every_part(tmp_path):
    bank = _dispatched(tmp_path)
    assert (
        _run(
            bank,
            "track",
            "add",
            "D",
            "--task",
            "after S",
            "--dod",
            "x",
            "--files",
            "d/**",
            "--deps",
            "S",
        ).returncode
        == 0
    )
    assert _run(bank, "adapt", "record", "S", "--from", str(_report(bank, BLOCK))).returncode == 0
    assert _run(bank, "adapt", "split", "S").returncode == 0
    by_id = {t["id"]: t for t in _team(bank)["tracks"]}
    assert by_id["D"]["deps"] == ["S1", "S2"] and by_id["S1"]["deps"] == []


def test_a_reports_link_to_another_bank_is_refused(tmp_path):
    two = _tiered(tmp_path / "two", S="simple")
    one = _tiered(tmp_path / "one", S="simple")
    reports = one / "reports"
    reports.rename(one / "reports.own")
    reports.symlink_to(two / "reports")
    before = (two / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
    for args in (
        ["tier", "escalate", "S", "--reason", "NO_GO"],
        ["tier", "escalate", "S", "--topic", "demo", "--reason", "NO_GO"],
    ):
        r = _run(one, *args)
        assert r.returncode == 2 and "link out of the bank" in r.stderr
    assert (two / "reports" / "demo" / "team.json").read_text(encoding="utf-8") == before


def test_split_resolves_the_stop_and_clear_refuses_the_split_parent(tmp_path):
    bank = _dispatched(tmp_path)
    assert _run(bank, "adapt", "record", "S", "--from", str(_report(bank, BLOCK))).returncode == 0
    assert _run(bank, "adapt", "split", "S").returncode == 0
    parent = _team(bank)["tracks"][0]
    assert "adapt" not in parent and parent["adapt_history"][0]["resolved"] == "split"
    r = _run(bank, "adapt", "clear", "S", "--note", "x")
    assert r.returncode == 1 and "no active ADaPT stop" in r.stderr
    assert _team(bank)["tracks"][0]["status"] == "cancelled"
