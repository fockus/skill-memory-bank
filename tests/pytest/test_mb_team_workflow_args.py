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
        assert t["judge"] is None  # only size extra has one (AGR-160)
        assert t["wrapper"]["agent"] == "codex-reviewer" and t["wrapper"]["effort"] == "low"
    assert args["max_parallel"] == 3
    assert "triage" not in args and "commit-check" in args["gate"]


def test_bundled_presets_review_only_large_tracks(tmp_path):
    bank = _with_tracks(tmp_path, None, {"M": "standard", "L": "large", "X": "extra"})
    args = _args(bank, "M,L,X")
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
    assert by_id["X"]["judge"]["agent"] == "mb-judge" and by_id["X"]["judge"]["effort"] == "high"
    assert by_id["X"]["wrapper"]["model"] == by_id["X"]["judge"]["model"]
    assert by_id["L"]["judge"] is None and by_id["L"]["wrapper"]["effort"] == "low"


def test_small_track_without_any_check_gets_the_verifier_unless_the_user_refused_it(tmp_path):
    bank = _with_tracks(tmp_path, None, {"S": "small", "T": "trivial"})
    by_id = {t["id"]: t for t in _args(bank, "S,T")["tracks"]}
    assert by_id["S"]["verifier"]["agent"] == "plan-verifier" and by_id["T"]["verifier"] is None
    assert _cli(bank, "track", "set", "S", "--verifier", "none", "--layer", "prompt").returncode == 0
    assert _args(bank, "S")["tracks"][0]["verifier"] is None


def test_a_project_turns_any_check_on_for_trivial_tracks(tmp_path):
    """AGR-161: the bundled trivial track has no check; each stage of the preset really reaches the Workflow."""
    from test_mb_team_workflow_script import _run as play

    plain = _args(_with_tracks(tmp_path / "plain", None, {"T": "trivial"}), "T")["tracks"][0]
    assert (plain["verifier"], plain["review_rounds"], plain["judge"]) == (None, 0, None)
    preset = "version: 1\nteam:\n  presets:\n    trivial:\n      verifier: plan-verifier\n      review: single\n      judge: mb-judge\n"
    bank = _with_tracks(tmp_path / "full", preset, {"T": "trivial"})
    full = _args(bank, "T")["tracks"][0]
    assert full["verifier"]["agent"] == "plan-verifier" and full["review_rounds"] == 2
    assert full["judge"]["agent"] == "mb-judge"
    labels = [c["label"].split(":")[0] for c in play(full)["calls"]]
    assert {"verify", "judge"} <= set(labels) and any(x.startswith("review") for x in labels)
    assert _cli(bank, "track", "set", "T", "--judge", "none").returncode == 0
    assert _args(bank, "T")["tracks"][0]["judge"] is None


def test_the_settle_command_records_a_go_and_turns_a_red_gate_into_no_go(tmp_path):
    """The one command that replaces the judge, run by a real shell on a real team."""
    from test_mb_team_workflow_script import _DRIVER, WORKFLOW

    def settle(bank: Path) -> str:
        args = json.dumps(_args(bank, "A", "--start", "verify"))
        out = subprocess.run(["node", "-e", _DRIVER, str(WORKFLOW), args, "{}"], capture_output=True, text=True)
        prompt = next(c["prompt"] for c in json.loads(out.stdout)["calls"] if c["label"] == "settle:A")
        cmd = next(line for line in prompt.splitlines() if "commit-check" in line)
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, cwd=bank.parent)
        return [x for x in r.stdout.splitlines() if x.startswith("SETTLED")][-1]

    bank = _with_tracks(tmp_path, None, {"A": "standard"})
    tree = bank.parent
    for status in ("dispatched", "returned", "verifying"):
        assert _cli(bank, "track", "set", "A", "--status", status).returncode == 0
    (tree / "a").mkdir()
    (tree / "a" / "x.txt").write_text("one\n", encoding="utf-8")
    begin = ("verdict", "--tracks", "A", "--begin")
    assert _run(bank, *begin).returncode == 0
    assert settle(bank) == "SETTLED GO"
    track = _team(bank)["tracks"][0]
    assert track["verdict"]["decision"] == "GO" and track["status"] == "done"

    (tree / "a" / "x.txt").write_text("two\n", encoding="utf-8")  # edited after the verdict
    refused = _run(bank, "commit", "--tracks", "A", "-m", "m", "--yes")
    assert refused.returncode == 1 and "diff changed" in refused.stdout + refused.stderr

    assert _run(bank, *begin).returncode == 0
    pipeline = bank / "pipeline.yaml"
    pipeline.write_text("version: 1\nteam:\n  rules_gate: 'echo a/x.txt:1 bad; exit 1'\n", encoding="utf-8")
    assert settle(bank) == "SETTLED NO_GO"
    assert _team(bank)["tracks"][0]["verdict"]["decision"] == "NO_GO"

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


def test_launched_tracks_run_side_by_side_and_next_fills_the_place_of_the_first_that_ends(tmp_path):
    bank = _with_tracks(tmp_path, None, {t: "standard" for t in "ABC"})
    team_json = bank / "reports" / "demo" / "team.json"
    team = json.loads(team_json.read_text(encoding="utf-8"))
    team["max_parallel"] = 2
    team_json.write_text(json.dumps(team), encoding="utf-8")
    brief = bank / "reports" / "demo" / "brief.md"
    brief.write_text("# Brief\n\nfilled\n", encoding="utf-8")

    def actions() -> list[str]:
        return _run(bank, "next").stdout.split("\n")[:-1]

    assert actions() == ["dispatch A", "dispatch B"]
    for tid in "AB":
        assert [t["id"] for t in _args(bank, tid, "--launch")["tracks"]] == [tid]
    assert actions() == ["wait"]  # no second dispatch before the executors book themselves
    (bank / "reports" / "demo" / "A.md").write_text("STATUS: DONE\n", encoding="utf-8")
    assert _cli(bank, "track", "set", "A", "--status", "returned").returncode == 0
    assert actions() == ["wait"]  # its Workflow still checks A
    for status in ("verifying", "done"):
        assert _cli(bank, "track", "set", "A", "--status", status).returncode == 0
    assert actions() == ["dispatch C", "collect"]  # B still runs


def test_commit_check_with_tests_is_red_on_a_failing_test_of_the_track(tmp_path):
    bank = _unfinished_track(tmp_path, "x\n")
    tree = bank.parent
    (tree / "a").mkdir(exist_ok=True)
    (tree / "pyproject.toml").write_text("[project]\nname = 'x'\nversion = '0'\n", encoding="utf-8")
    test = tree / "a" / "test_a.py"
    for value, code in ((2, 1), (1, 0)):
        test.write_text(f"def test_value_is_one():\n    assert {value} == 1\n", encoding="utf-8")
        r = _run(bank, "commit-check", "--tracks", "A", "--tests")
        assert r.returncode == code, r.stdout + r.stderr
    test.write_text("def test_value_is_one():\n    assert 2 == 1\n", encoding="utf-8")
    assert _cli(bank, "known-red", "add", "a/test_a.py::test_value_is_one", "--reason", "old").returncode == 0
    assert _run(bank, "commit-check", "--tracks", "A", "--tests").returncode == 0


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
