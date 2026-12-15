"""Economic track pipeline, Python side: `workflow-args` per size, the new preset keys and `commit-check`.

The size presets decide the stages of the mb-team-track Workflow (review rounds, verifier, per-role
efforts), and the verifier runs the same rules gate as `team commit` through the read-only `commit-check`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
DEFAULT = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
sys.path.insert(0, str(SCRIPTS))

from test_mb_team_state import _bank, _cli, _team  # noqa: E402

ECONOMIC = """version: 1
team:
  max_parallel: 3
  presets:
    small:
      verifier: plan-verifier
      review: none
    standard:
      verifier: plan-verifier
      review: single
      review_rounds: 1
    large:
      review: single
      review_rounds: 2
  overrides:
    efforts:
      verifier: high
      fix: medium
      judge: high
      wrapper: low
"""


def _run(bank: Path, *args: str, script: str = "mb-team.sh") -> subprocess.CompletedProcess:
    cmd = (
        ["bash", str(SCRIPTS / script)]
        if script.endswith(".sh")
        else [sys.executable, str(SCRIPTS / script)]
    )
    return subprocess.run(
        [*cmd, "--mb", str(bank), *args], capture_output=True, text=True, cwd=bank.parent
    )


def _with_tracks(tmp_path: Path, pipeline: str | None, sizes: dict[str, str]) -> Path:
    bank = _bank(tmp_path)
    if pipeline is not None:
        (bank / "pipeline.yaml").write_text(pipeline, encoding="utf-8")
    assert _cli(bank, "init", "demo", "--no-goal", "--tree", str(bank.parent)).returncode == 0
    for tid, size in sizes.items():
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
            size,
        )
        assert r.returncode == 0, r.stderr
    return bank


def _args(bank: Path, ids: str, *extra: str) -> dict:
    r = _run(bank, "workflow-args", "--tracks", ids, *extra)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_workflow_args_size_presets_drive_review_rounds_verifier_and_efforts(tmp_path):
    bank = _with_tracks(tmp_path, ECONOMIC, {"S": "small", "M": "standard", "L": "large"})
    args = _args(bank, "S,M,L")
    by_id = {t["id"]: t for t in args["tracks"]}
    assert [by_id[i]["review_rounds"] for i in "SML"] == [0, 1, 2]
    assert [by_id[i]["size"] for i in "SML"] == ["small", "standard", "large"]
    assert by_id["S"]["verifier"]["agent"] == "plan-verifier"
    for t in by_id.values():
        assert t["verifier"]["effort"] == "high"
        assert t["fix"] == {"agent": t["agent"], "model": t["model"], "effort": "medium"}
        assert t["judge"]["agent"] == "mb-judge" and t["judge"]["effort"] == "high"
        assert t["wrapper"]["agent"] == "codex-reviewer" and t["wrapper"]["effort"] == "low"
        assert t["wrapper"]["model"] == t["judge"]["model"]
    assert args["max_parallel"] == 3
    assert "triage" not in args and "commit-check" in args["gate"]


def test_bundled_presets_review_only_large_tracks(tmp_path):
    bank = _with_tracks(tmp_path, None, {"M": "standard", "L": "large"})
    args = _args(bank, "M,L")
    assert args["bank"] == str(bank) and args["skill"] == str(REPO_ROOT) and args["topic"] == "demo"
    rv = args["review"]
    assert rv["max_rounds"] == 2 and Path(rv["template"]).is_file() and rv["model"] in rv["command"]
    assert (
        "codex exec" in rv["command"]
        and "{prompt}" in rv["command"]
        and "{model}" not in rv["command"]
    )
    by_id = {t["id"]: t for t in args["tracks"]}
    assert by_id["M"]["review_rounds"] == 0 and by_id["L"]["review_rounds"] == 2
    assert by_id["L"]["judge"]["effort"] == "high" and by_id["L"]["wrapper"]["effort"] == "low"


def test_external_max_rounds_caps_the_preset_rounds(tmp_path):
    pipeline = ECONOMIC.replace(
        "  max_parallel: 3\n", "  max_parallel: 3\n  external_review:\n    max_rounds: 1\n"
    )
    bank = _with_tracks(tmp_path, pipeline, {"L": "large"})
    assert _args(bank, "L")["tracks"][0]["review_rounds"] == 1


def test_workflow_args_accepts_verify_and_fix_review_starts(tmp_path):
    bank = _with_tracks(tmp_path, ECONOMIC, {"M": "standard"})
    verify = _args(bank, "M", "--start", "verify")["tracks"][0]
    assert verify["start"] == "verify" and verify["status"] == "planned"
    assert _args(bank, "M", "--start", "fix-review")["tracks"][0]["start"] == "fix-review"
    assert _run(bank, "workflow-args", "--tracks", "M", "--start", "triage").returncode == 2


def test_workflow_args_carry_a_run_id_so_review_files_of_two_runs_differ(tmp_path):
    bank = _with_tracks(tmp_path, ECONOMIC, {"M": "standard"})
    assert re.fullmatch(r"\d{8}T\d{6}Z", _args(bank, "M")["run"])


def test_validator_names_bad_review_rounds_and_efforts(tmp_path):
    path = tmp_path / "pipeline.yaml"
    for bad, named in (
        ("review_rounds: -1", "team.presets.small.review_rounds"),
        ("efforts:\n        judge: extreme", "team.presets.small.efforts.judge"),
        ("efforts:\n        janitor: low", "team.presets.small.efforts.janitor"),
    ):
        path.write_text(
            DEFAULT.replace("\n    small:\n", f"\n    small:\n      {bad}\n"), encoding="utf-8"
        )
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "mb_team_config.py"), "show", "--pipeline", str(path)],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 2 and named in r.stderr, (bad, r.stderr)


def _unfinished_track(tmp_path: Path, body: str) -> Path:
    bank = _with_tracks(tmp_path, None, {"A": "small"})
    for s in ("dispatched", "returned"):
        assert _cli(bank, "track", "set", "A", "--status", s).returncode == 0
    (bank.parent / "a").mkdir()
    (bank.parent / "a" / "mod.txt").write_text(body, encoding="utf-8")
    return bank


def _git(bank: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(bank.parent), *args], capture_output=True, text=True, check=True
    ).stdout


def test_commit_check_refuses_like_commit_without_sending_back_or_staging(tmp_path):
    bank = _unfinished_track(tmp_path, "x\n")
    (bank.parent / "a" / "domain").mkdir()
    (bank.parent / "a" / "domain" / "order.py").write_text("from app.infrastructure import db\n", encoding="utf-8")
    r = _run(bank, "commit-check", "--tracks", "A")
    assert r.returncode == 1
    out = r.stdout + r.stderr
    assert "clean_arch/direction" in out and "a/domain/order.py" in out
    track = _team(bank)["tracks"][0]
    assert track["status"] == "returned" and track["fix_cycle"] == 0
    assert _git(bank, "diff", "--cached", "--name-only") == ""


def test_commit_check_refuses_an_open_handover_for_the_track(tmp_path):
    bank = _unfinished_track(tmp_path, "small file\n")
    body = tmp_path / "body.md"
    body.write_text("needs the shared helper\n", encoding="utf-8")
    r = subprocess.run(
        [
            "bash",
            str(SCRIPTS / "mb-coord.sh"),
            "append",
            "--type",
            "HANDOVER",
            "--track",
            "A",
            "--title",
            "extract:helper",
            "--body-file",
            str(body),
            "--mb",
            str(bank),
        ],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )
    assert r.returncode == 0, r.stderr
    r = _run(bank, "commit-check", "--tracks", "A")
    assert r.returncode == 1 and "HANDOVER" in r.stdout + r.stderr


def test_commit_check_passes_a_clean_unfinished_track(tmp_path):
    bank = _unfinished_track(tmp_path, "small file\n")
    r = _run(bank, "commit-check", "--tracks", "A")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "a/mod.txt" in r.stdout


def test_commit_check_ignores_a_planned_dependent_but_not_a_started_one(tmp_path):
    bank = _unfinished_track(tmp_path, "small file\n")
    add = ("track", "add", "B", "--task", "t", "--dod", "d", "--files", "a/**", "--deps", "A")
    assert _cli(bank, *add).returncode == 0
    r = _run(bank, "commit-check", "--tracks", "A")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _cli(bank, "track", "set", "B", "--status", "dispatched").returncode == 0
    r = _run(bank, "commit-check", "--tracks", "A")
    assert r.returncode == 1 and "also owned by unfinished track B" in r.stdout + r.stderr
    for s in ("blocked", "planned"):  # back to planned after it ran: its edits may be in the tree
        assert _cli(bank, "track", "set", "B", "--status", s).returncode == 0
    r = _run(bank, "commit-check", "--tracks", "A")
    assert r.returncode == 1 and "also owned by unfinished track B" in r.stdout + r.stderr


def test_commit_check_refuses_when_the_board_cannot_be_read(tmp_path, monkeypatch, capsys):
    import mb_team_ops as ops

    bank = _unfinished_track(tmp_path, "small file\n")
    real = ops.st.run

    def failing_board(cmd, **kw):
        if any(str(c).endswith("mb-coord.sh") for c in cmd):
            return subprocess.CompletedProcess(cmd, 1, "", "board locked")
        return real(cmd, **kw)

    monkeypatch.setattr(ops.st, "run", failing_board)
    monkeypatch.chdir(bank.parent)
    assert ops.main(["commit-check", "--mb", str(bank), "--tracks", "A"]) == 1
    assert "board" in capsys.readouterr().err
