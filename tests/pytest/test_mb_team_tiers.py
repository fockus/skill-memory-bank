"""Pipeline tiers by track complexity (AGR-223), Python side: config, `--tier`, workflow-args roles,
`tier suggest` and `tier escalate`."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mb_pipeline_minimal_yaml import minimal_pipeline_load  # noqa: E402
from test_mb_team_state import _bank, _cli, _team  # noqa: E402
from test_mb_team_workflow_args import _args, _run  # noqa: E402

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
    assert loaded["levels"]["simple"]["verifier"]["combined"] is True
    assert (
        fallback["levels"]["simple"]["judge"] is None
        and loaded["levels"]["simple"]["judge"] == "none"
    )


def test_workflow_args_give_each_tier_its_roles(tmp_path):
    bank = _tiered(tmp_path, S="simple", M="medium", C="complex")
    by_id = {t["id"]: t for t in _args(bank, "S,M,C")["tracks"]}
    s, m, c = by_id["S"], by_id["M"], by_id["C"]
    assert (
        s["tier"] == "simple"
        and "--provider opencode-go --model deepseek-v4.1-flash --thinking max" in s["command"]
    )
    assert (
        s["fix"]["command"] == s["command"]
        and "{prompt}" in s["command"]
        and "{out}" in s["command"]
    )
    assert s["verifier"]["combined"] is True and "gpt-6.2-sol" in s["verifier"]["command"]
    assert s["judge"] is None and s["review"] is None and s["review_rounds"] == 0
    assert (m["model"], m["effort"], m["command"]) == ("sonnet", "xhigh", "")
    assert m["fix"] == {
        "agent": "mb-developer",
        "model": "sonnet",
        "effort": "xhigh",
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
    assert m["judge"] == {"agent": "mb-judge", "model": "opus", "effort": "high", "command": ""}
    assert (c["model"], c["effort"], c["review_rounds"], c["review_extra"]) == (
        "opus",
        "medium",
        2,
        0,
    )
    assert [t["escalate"]["to"] for t in (s, m, c)] == ["medium", "complex", None]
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
    assert (
        "env -u OPENAI_API_KEY pi -p" in s["command"]
        and "--tools read,bash,edit,write,grep,find,ls" in s["command"]
    )
    assert "--tools read,grep,find,ls,bash" in m["verifier"]["command"]
    # wrapper: the tier judge's model; no judge and an external verifier → the team default
    assert m["wrapper"]["model"] == "opus" and m["wrapper"]["effort"] == "low"
    assert s["wrapper"] == _args(_tiered(tmp_path / "plain", P=""), "P")["tracks"][0]["wrapper"]
    assert (
        "tier escalate S --reason" in s["escalate"]["command"]
        and s["escalate"]["blocker_rounds"] == 2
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
