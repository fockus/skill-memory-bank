"""Pipeline tiers by track complexity (AGR-223), Python side: config, `--tier`, workflow-args roles,
`tier suggest` and `tier escalate`."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mb_pipeline_minimal_yaml import minimal_pipeline_load  # noqa: E402
from test_mb_team_state import _bank, _cli, _team  # noqa: E402
from test_mb_team_workflow_args import _args, _run  # noqa: E402

MBPIPE2 = "MBPIPE-2: the combined pass, an external executor/fix and automatic escalation are off (refused by the validator)"
DEFAULT = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")


def _tiered(tmp_path: Path, pipeline: str | None = None, **tracks: str) -> Path:
    """tracks: id → tier ('' = none); each track carries a plain task without complexity markers."""
    bank = _bank(tmp_path)
    if pipeline is not None:
        (bank / "pipeline.yaml").write_text(pipeline, encoding="utf-8")
    assert _cli(bank, "init", "demo", "--no-goal", "--tree", str(bank.parent)).returncode == 0
    for tid, tier in tracks.items():
        extra = ["--tier", tier] if tier else []
        r = _cli(
            bank,
            "track",
            "add",
            tid,
            "--task",
            f"task {tid}",
            "--dod",
            "a test proves it",
            "--files",
            f"{tid.lower()}/**",
            "--size",
            "standard",
            *extra,
        )
        assert r.returncode == 0, r.stderr
    return bank


def test_bundled_tiers_parse_alike_in_both_parsers_and_match_agr_223():
    import yaml

    loaded, fallback = (
        yaml.safe_load(DEFAULT)["team"]["tiers"],
        minimal_pipeline_load(DEFAULT)["team"]["tiers"],
    )
    assert loaded["order"] == fallback["order"] == ["simple", "medium", "complex"]
    assert loaded["levels"]["medium"] == fallback["levels"]["medium"]
    assert loaded["levels"]["simple"] == fallback["levels"]["simple"] | {"review": "none"}
    assert fallback["levels"]["simple"]["review"] is None
    # MBPIPE-1: simple runs a Claude executor and a judge; no automatic escalation
    assert loaded["levels"]["simple"]["executor"] == {"model": "sonnet", "effort": "medium"}
    assert loaded["escalate"] == {"on_no_go": False, "blocker_rounds": 0}


def test_workflow_args_give_each_tier_its_roles(tmp_path):
    bank = _tiered(tmp_path, S="simple", M="medium", C="complex")
    by_id = {t["id"]: t for t in _args(bank, "S,M,C")["tracks"]}
    s, m, c = by_id["S"], by_id["M"], by_id["C"]
    assert (s["tier"], s["model"], s["effort"], s["command"], s["provider"]) == (
        "simple",
        "sonnet",
        "medium",
        "",
        "",
    )
    assert s["verifier"]["combined"] is False and "gpt-6.2-sol" in s["verifier"]["command"]
    assert s["review"] is None and s["review_rounds"] == 0 and s["judge"]["model"] == "opus"
    assert (m["model"], m["effort"], m["command"]) == ("sonnet", "xhigh", "")
    assert m["fix"] == {
        "agent": "mb-developer",
        "model": "sonnet",
        "effort": "xhigh",
        "provider": "",
        "command": "",
    }
    assert m["verifier"]["combined"] is False and "--thinking high" in m["verifier"]["command"]
    assert (m["review_rounds"], m["review_extra"]) == (1, 1) and "gpt-6.2-astra" in m["review"][
        "command"
    ]
    assert (
        "--tools read,grep,find,ls " in m["review"]["command"]
        and Path(m["review"]["template"]).is_file()
    )
    assert m["judge"] == {
        "agent": "mb-judge",
        "model": "opus",
        "effort": "high",
        "provider": "",
        "command": "",
    }
    assert (c["model"], c["effort"], c["review_rounds"], c["review_extra"]) == (
        "opus",
        "medium",
        2,
        0,
    )
    assert [t["escalate"]["to"] for t in (s, m, c)] == ["medium", "complex", None]
    assert not s["escalate"]["on_no_go"]
    assert (
        s["escalate"]["next"]["tier"] == "medium"
        and s["escalate"]["next"]["escalate"]["next"]["tier"] == "complex"
    )
    assert c["escalate"]["next"] is None
    assert {k: m["escalate"]["next"][k] for k in ("model", "effort", "review_rounds")} == {
        "model": "opus",
        "effort": "medium",
        "review_rounds": 2,
    }
    assert "env -u OPENAI_API_KEY pi --mode json -p" in s["verifier"]["command"]
    assert "--tools read,grep,find,ls,bash" in m["verifier"]["command"]
    # wrapper: the tier judge's model, effort low
    assert (
        m["wrapper"]["model"] == s["wrapper"]["model"] == "opus" and m["wrapper"]["effort"] == "low"
    )
    assert (
        s["escalate"]["command"].endswith("tier escalate S")
        and s["escalate"]["blocker_rounds"] == 0
    )


def test_track_without_tier_keeps_its_size_preset_args(tmp_path):
    bank = _tiered(tmp_path, P="")
    t = _args(bank, "P")["tracks"][0]
    assert "tier" not in t and "command" not in t and "escalate" not in t
    assert t["fix"] == {"agent": t["agent"], "model": t["model"], "effort": "medium"}


def test_tier_names_and_count_are_data(tmp_path):
    pipeline = DEFAULT.replace(
        "    order: [simple, medium, complex]", "    order: [cheap, complex]"
    ).replace("      simple:\n", "      cheap:\n")
    bank = _tiered(tmp_path, pipeline, A="cheap")
    t = _args(bank, "A")["tracks"][0]
    assert t["tier"] == "cheap" and t["escalate"]["to"] == "complex"
    r = _cli(bank, "track", "set", "A", "--tier", "medium")
    assert r.returncode == 2 and "not in team.tiers.order" in r.stderr


def test_invalid_tier_config_names_the_field(tmp_path):
    bad = "version: 1\nteam:\n  tiers:\n    levels:\n      medium:\n        review: {model: x}\n        boss: {model: y}\n"
    bank = _bank(tmp_path)
    (bank / "pipeline.yaml").write_text(bad, encoding="utf-8")
    r = _run(bank, "show", script="mb_team_config.py")
    assert r.returncode == 2
    assert "team.tiers.levels.medium.review: review runs an external model" in r.stderr
    assert "team.tiers.levels.medium.boss: unknown role" in r.stderr


def test_judge_none_without_combined_verifier_is_refused(tmp_path):
    pipeline = DEFAULT.replace(
        "        judge: {model: opus, effort: high}\n      complex:",
        "        judge: none\n      complex:",
    )
    bank = _tiered(tmp_path, pipeline, M="medium")
    r = _run(bank, "workflow-args", "--tracks", "M")
    assert r.returncode == 2 and "judge none needs a combined verifier" in r.stderr


def test_escalate_moves_up_one_tier_and_books_the_board(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    r = _run(bank, "tier", "escalate", "S", "--reason", "NO_GO: missing test")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["to"] == "medium" and _team(bank)["tracks"][0]["tier"] == "medium"
    assert "S escalated: tier simple -> medium: NO_GO: missing test" in (
        bank / "COORDINATION.md"
    ).read_text(encoding="utf-8")
    assert _run(bank, "tier", "escalate", "S", "--reason", "x").returncode == 0
    top = _run(bank, "tier", "escalate", "S", "--reason", "x")
    assert top.returncode == 1 and "no next tier" in top.stderr


def _suggest(bank: Path, tid: str, *extra: str) -> dict:
    r = _run(bank, "tier", "suggest", tid, *extra)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_suggest_reads_markers_size_and_files(tmp_path):
    bank = _tiered(tmp_path)
    for tid, task, files in (
        ("D", "describe the flags", "docs/**"),
        ("B", "add nightly backup of the database", "src/**"),
        ("P", "plain handler change", "src/**"),
    ):
        r = _cli(
            bank, "track", "add", tid, "--task", task, "--dod", "a test proves it", "--files", files
        )
        assert r.returncode == 0, r.stderr
    docs = _suggest(bank, "D", "--lines", "120")
    assert docs["tier"] == "simple" and docs["split"] is None
    backup = _suggest(bank, "B", "--lines", "200")
    assert backup["tier"] == "complex" and "complex marker data: backup" in backup["reasons"][0]
    assert "core (complex)" in backup["split"] or "complex core" in backup["split"]
    assert _suggest(bank, "P", "--lines", "500")["tier"] == "medium"
    assert _suggest(bank, "P")["tier"] == "medium"
    big = _suggest(bank, "P", "--lines", "2000")
    assert big["tier"] == "complex" and "above split_lines 1500" in big["split"]
    assert _suggest(bank, "D", "--lines", "400")["tier"] == "medium"


def test_project_checks_reach_workflow_args_for_every_track(tmp_path):
    pipeline = "version: 1\nteam:\n  checks: [uv run lint-imports, uv run pytest -q tests/arch]\n"
    bank = _tiered(tmp_path, pipeline, P="")
    assert _args(bank, "P")["checks"] == ["uv run lint-imports", "uv run pytest -q tests/arch"]
    assert _args(_tiered(tmp_path / "b", None, Q=""), "Q")["checks"] == []


def _show_errors(tmp_path: Path, tiers_yaml: str) -> str:
    bank = _bank(tmp_path)
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  tiers:\n" + tiers_yaml, encoding="utf-8"
    )
    r = _run(bank, "show", script="mb_team_config.py")
    assert r.returncode == 2
    return r.stderr


def test_strict_types_and_placeholders_are_enforced(tmp_path):
    err = _show_errors(
        tmp_path,
        "    order: [simple, medium, simple]\n"
        "    pi_command: pi -p < {prompt}\n"
        "    escalate:\n      on_no_go: 'false'\n"
        "    suggest: [x]\n"
        "    levels:\n      medium:\n"
        "        judge: {provider: openai, model: m}\n"
        "        verifier: {provider: openai, model: m, combined: 'yes'}\n",
    )
    for msg in (
        "team.tiers.order: duplicate tier names",
        "team.tiers.pi_command: must contain {prompt} and {out}",
        "team.tiers.escalate.on_no_go: must be true or false",
        "team.tiers.suggest: must be a mapping",
        "team.tiers.levels.medium.judge.provider: the judge is a Claude agent",
        "team.tiers.levels.medium.verifier.combined: must be true or false",
    ):
        assert msg in err


def test_empty_pi_command_is_refused(tmp_path):
    assert "team.tiers.pi_command: must be a non-empty command" in _show_errors(
        tmp_path, "    pi_command: ''\n"
    )


def test_workflow_args_refuse_a_bad_track_id_and_paths_outside_the_bank(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    r = _run(bank, "workflow-args", "--tracks", "S;rm")
    assert r.returncode == 2 and "invalid track ids" in r.stderr
    team_json = bank / "reports" / "demo" / "team.json"
    data = json.loads(team_json.read_text(encoding="utf-8"))
    data["tracks"][0]["report"] = "../../outside.md"
    team_json.write_text(json.dumps(data), encoding="utf-8")
    r = _run(bank, "workflow-args", "--tracks", "S")
    assert r.returncode == 2 and "leaves the bank" in r.stderr


def test_escalate_from_is_idempotent_and_retries_the_board(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    board = bank / "COORDINATION.md"
    assert (
        _run(bank, "tier", "escalate", "S", "--from", "simple", "--reason", "NO_GO").returncode == 0
    )
    again = _run(bank, "tier", "escalate", "S", "--from", "simple", "--reason", "NO_GO")
    assert again.returncode == 0 and json.loads(again.stdout)["to"] == "medium"
    assert _team(bank)["tracks"][0]["tier"] == "medium"
    assert board.read_text(encoding="utf-8").count("S escalated: tier simple -> medium") == 1
    wrong = _run(bank, "tier", "escalate", "S", "--from", "complex", "--reason", "NO_GO")
    assert wrong.returncode == 1 and "tier is medium, not complex" in wrong.stderr


def test_escalate_fails_loudly_when_the_board_refuses_and_a_retry_posts(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    board = bank / "COORDINATION.md"
    board.write_text("# board\n", encoding="utf-8")
    board.chmod(0o444)
    try:
        r = _run(bank, "tier", "escalate", "S", "--from", "simple", "--reason", "NO_GO")
    finally:
        board.chmod(0o644)
    assert r.returncode == 1 and "rerun the same command" in r.stderr
    # all or nothing: a failed post leaves the tier and the event unwritten
    assert _team(bank)["tracks"][0]["tier"] == "simple" and not _team(bank)["tracks"][0].get(
        "escalations"
    )
    assert (
        _run(bank, "tier", "escalate", "S", "--from", "simple", "--reason", "NO_GO").returncode == 0
    )
    assert _team(bank)["tracks"][0]["tier"] == "medium"
    assert board.read_text(encoding="utf-8").count("S escalated: tier simple -> medium") == 1
    assert "[S-esc1]" in board.read_text(encoding="utf-8")


def test_a_posted_event_is_never_posted_twice(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    board = bank / "COORDINATION.md"
    # the board already has the entry (a crash after the post, before team.json was written)
    board.write_text(
        "# board\n\n## STATUS · S escalated: tier simple -> medium: NO_GO [S-esc1]\n",
        encoding="utf-8",
    )
    assert (
        _run(bank, "tier", "escalate", "S", "--from", "simple", "--reason", "NO_GO").returncode == 0
    )
    assert board.read_text(encoding="utf-8").count("[S-esc1]") == 1
    assert _team(bank)["tracks"][0]["tier"] == "medium"


def test_order_naming_an_undefined_level_is_refused(tmp_path):
    err = _show_errors(tmp_path, "    order: [simple, ghost]\n")
    assert "team.tiers.order: ['ghost'] have no team.tiers.levels entry" in err


def test_changing_the_tier_drops_the_verdict_and_commit_refuses(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    (bank.parent / "s").mkdir()
    (bank.parent / "s" / "a.py").write_text("x = 1\n", encoding="utf-8")
    for step in (
        ["track", "set", "S", "--status", "dispatched"],
        ["track", "set", "S", "--status", "returned"],
        ["verdict", "--tracks", "S", "--begin", *_begin_args(bank)],
        ["verdict", "--tracks", "S", "--decision", "GO"],
        ["track", "set", "S", "--status", "done"],
        ["track", "set", "S", "--tier", "simple"],
    ):
        assert _run(bank, *step).returncode == 0, step
    assert _team(bank)["tracks"][0]["verdict"]["decision"] == "GO"  # same tier: acceptance stays
    assert _run(bank, "track", "set", "S", "--tier", "complex").returncode == 0
    assert (
        "verdict" not in _team(bank)["tracks"][0] and "judge_start" not in _team(bank)["tracks"][0]
    )
    r = _run(bank, "commit", "--tracks", "S", "-m", "x")
    assert r.returncode != 0 and "verdict" in r.stderr


@pytest.mark.skip(reason=MBPIPE2)
def test_verdict_refuses_go_against_its_evidence(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    out = tmp_path / "out.md"
    for step in (
        ["track", "set", "S", "--status", "dispatched"],
        ["track", "set", "S", "--status", "returned"],
        ["verdict", "--tracks", "S", "--begin", *_begin_args(bank)],
    ):
        assert _run(bank, *step).returncode == 0
    go = ["verdict", "--tracks", "S", "--decision", "GO", "--evidence", str(out)]
    out.write_text("ISSUES:\nmajor x:1 leak\nVERDICT: GO\n", encoding="utf-8")
    r = _run(bank, *go, "--exit-code", "0")
    assert r.returncode == 1 and "ISSUES lists 1 item" in r.stderr
    out.write_text("ISSUES:\nnone\nVERDICT: GO\n", encoding="utf-8")
    r = _run(bank, *go, "--exit-code", "2")
    assert r.returncode == 1 and "exited 2" in r.stderr
    assert _run(bank, *go, "--exit-code", "0").returncode == 0


def test_workflow_args_refuse_a_review_dir_symlinked_out_of_the_bank(tmp_path):
    bank = _tiered(tmp_path, S="simple")
    (tmp_path / "elsewhere").mkdir()
    (bank / "reports" / "demo" / "S-review").symlink_to(tmp_path / "elsewhere")
    r = _run(bank, "workflow-args", "--tracks", "S")
    assert r.returncode == 2 and "review dir" in r.stderr and "leaves the bank" in r.stderr


def test_fill_substitutes_once_and_split_top_tier_is_data():
    from mb_team_tiers import fill, suggest

    assert fill("a {model} {out}", {"model": "'{out}$&'", "out": "o"}) == "a '{out}$&' o"
    tiers = {
        "order": ["simple", "complex"],
        "suggest": {"split_top_tier": False, "complex_markers": {"data": ["backup"]}},
    }
    track = {"id": "B", "task": "nightly backup", "files": ["src/**"]}
    assert suggest(tiers, track, 100)["split"] is None
    tiers["suggest"]["split_top_tier"] = True
    assert "core" in suggest(tiers, track, 100)["split"]


def _begin_args(bank: Path) -> list[str]:
    t = _args(bank, "S")["tracks"][0]
    return ["--tier", t["tier"], "--policy", t["policy"]]


def _go_out(tmp_path: Path) -> Path:
    out = tmp_path / "go.out.md"
    out.write_text("ISSUES:\nnone\nVERDICT: GO\n", encoding="utf-8")
    return out


def test_mbpipe2_features_are_refused_with_a_clear_message(tmp_path):
    err = _show_errors(
        tmp_path,
        "    escalate:\n      on_no_go: true\n      blocker_rounds: 2\n"
        "    levels:\n      medium:\n"
        "        executor: {provider: opencode-go, model: m}\n"
        "        fix: {provider: opencode-go, model: m}\n"
        "        verifier: {provider: openai, model: m, combined: true}\n",
    )
    for msg in (
        "team.tiers.levels.medium.executor.provider: an external executor (Pi) comes in MBPIPE-2",
        "team.tiers.levels.medium.fix.provider: an external fix (Pi) comes in MBPIPE-2",
        "team.tiers.levels.medium.verifier.combined: the combined pass comes in MBPIPE-2",
        "team.tiers.escalate.on_no_go: automatic escalation comes in MBPIPE-2",
        "team.tiers.escalate.blocker_rounds: automatic escalation comes in MBPIPE-2",
    ):
        assert msg in err
