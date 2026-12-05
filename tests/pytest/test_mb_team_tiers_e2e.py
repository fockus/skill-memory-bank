"""Tiers end to end without models: a temporary bank, a local stub in place of Pi (through the project's
`team.tiers.pi_command`) and the real mb-team.sh. Runs the exact commands workflow-args hands to the
Workflow wrappers: a GO track, a failing executor, a re-judge of a finished track and an escalation
posted on the board."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest  # noqa: E402

# ponytail: both scenarios run a simple track through the external Pi executor and the combined pass,
# refused by the validator until MBPIPE-2.
pytestmark = pytest.mark.skip(
    reason="MBPIPE-2: external executor/fix and the combined pass are off"
)

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from mb_team_tiers import fill  # noqa: E402
from test_mb_team_state import _bank, _team  # noqa: E402

# The stub reads the prompt and acts by STUB_MODE: exec writes a fresh report, verdict prints a GO, fail exits 3.
STUB = """#!/bin/sh
cat > /dev/null
case "$STUB_MODE" in
  exec) printf 'Files: src/a.py\\nSTATUS: DONE\\n' > "$STUB_REPORT"; echo executed ;;
  verdict) printf 'ISSUES:\\nnone\\nBACKLOG:\\nnone\\nCOMMIT_PATHS:\\nsrc/a.py\\nVERDICT: GO\\n' ;;
  *) echo 'provider down' >&2; exit 3 ;;
esac
"""


def _team_sh(bank: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "mb-team.sh"), "--mb", str(bank), *args],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )


def _ok(r: subprocess.CompletedProcess) -> str:
    assert r.returncode == 0, r.stderr
    return r.stdout


def _setup(tmp_path: Path) -> tuple[Path, dict]:
    bank = _bank(tmp_path)
    stub = tmp_path / "pi-stub.sh"
    stub.write_text(STUB, encoding="utf-8")
    stub.chmod(0o755)
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  tiers:\n"
        f"    pi_command: sh {shlex.quote(str(stub))} {{provider}} {{model}} < {{prompt}} > {{out}}\n",
        encoding="utf-8",
    )
    tree = bank.parent
    (tree / "src").mkdir()
    (tree / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _ok(_team_sh(bank, "init", "demo", "--no-goal", "--tree", str(tree)))
    for tid in ("A", "B"):
        _ok(
            _team_sh(
                bank,
                "track",
                "add",
                tid,
                "--task",
                f"wire {tid}",
                "--dod",
                "a test proves it",
                "--files",
                "src/**",
                "--tier",
                "simple",
            )
        )
    args = json.loads(_ok(_team_sh(bank, "workflow-args", "--tracks", "A,B")))
    return bank, {t["id"]: t for t in args["tracks"]}


def _pi(
    role_cmd: str, stem: Path, mode: str, report: Path | None = None
) -> subprocess.CompletedProcess:
    stem.parent.mkdir(parents=True, exist_ok=True)
    prompt = stem.with_name(stem.name + ".prompt.md")
    prompt.write_text("task\n", encoding="utf-8")
    cmd = fill(
        role_cmd, {"prompt": shlex.quote(str(prompt)), "out": shlex.quote(str(stem) + ".out.md")}
    )
    env = {**os.environ, "STUB_MODE": mode, "STUB_REPORT": str(report or "")}
    return subprocess.run(
        ["sh", "-c", cmd], capture_output=True, text=True, env=env, cwd=stem.parent
    )


def test_tiered_track_runs_end_to_end_with_a_stub_pi(tmp_path):
    bank, tracks = _setup(tmp_path)
    a = tracks["A"]
    rdir = bank / "reports" / "demo" / "A-review"
    report = Path(a["report"])

    # GO: external executor → fresh report → combined pass → verdict recorded and booked
    _ok(
        _team_sh(
            bank,
            "track",
            "set",
            "A",
            "--status",
            "dispatched",
            "--note",
            "external executor started",
        )
    )
    assert _pi(a["command"], rdir / "R-exec", "exec", report).returncode == 0
    assert "STATUS: DONE" in report.read_text(encoding="utf-8")
    _ok(
        _team_sh(
            bank,
            "track",
            "set",
            "A",
            "--status",
            "returned",
            "--note",
            "done",
            "--summary-file",
            str(report),
        )
    )
    _ok(_team_sh(bank, "verdict", "--tracks", "A", "--begin"))
    assert _pi(a["verifier"]["command"], rdir / "R-combined1", "verdict").returncode == 0
    assert (rdir / "R-combined1.out.md").read_text(encoding="utf-8").strip().endswith("VERDICT: GO")
    _ok(_team_sh(bank, "verdict", "--tracks", "A", "--decision", "GO", "--paths", "src/a.py"))
    _ok(_team_sh(bank, "track", "set", "A", "--status", "done", "--note", "combined GO"))
    track = _team(bank)["tracks"][0]
    assert track["status"] == "done" and track["verdict"]["decision"] == "GO"

    # re-judge of a finished track: the pass books a note, never a status the machine refuses
    _ok(_team_sh(bank, "verdict", "--tracks", "A", "--begin"))
    _ok(_team_sh(bank, "track", "set", "A", "--note", "combined pass 2 started"))
    _ok(_team_sh(bank, "verdict", "--tracks", "A", "--decision", "GO", "--paths", "src/a.py"))
    assert _team(bank)["tracks"][0]["verdict"]["decision"] == "GO"

    # a failing executor is booked blocked, without a summary file it never wrote
    b = tracks["B"]
    _ok(
        _team_sh(
            bank,
            "track",
            "set",
            "B",
            "--status",
            "dispatched",
            "--note",
            "external executor started",
        )
    )
    failed = _pi(
        b["command"],
        bank / "reports" / "demo" / "B-review" / "R-exec",
        "fail",
        tmp_path / "none.md",
    )
    assert failed.returncode != 0 and not (tmp_path / "none.md").exists()
    _ok(
        _team_sh(
            bank,
            "track",
            "set",
            "B",
            "--status",
            "blocked",
            "--note",
            "external executor failed: exit 3",
        )
    )
    assert _team(bank)["tracks"][1]["status"] == "blocked"

    # escalation: the exact command the next fix runs first; a retry never climbs twice
    climb = f"{b['escalate']['command']} --from simple --reason NO_GO"
    for _ in range(2):
        assert (
            subprocess.run(
                ["bash", "-c", climb], capture_output=True, text=True, cwd=bank.parent
            ).returncode
            == 0
        )
    assert _team(bank)["tracks"][1]["tier"] == "medium"
    board = (bank / "COORDINATION.md").read_text(encoding="utf-8")
    assert board.count("B escalated: tier simple -> medium: NO_GO") == 1
