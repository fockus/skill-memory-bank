"""The sandbox of an external (Pi) executor/fix (MBPIPE-2): it writes only into the track's tree and its
report, reaches only HTTPS (the model provider), and nothing runs where no sandbox exists."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import mb_team_sandbox as sandbox  # noqa: E402

REAL = shutil.which("sandbox-exec") if sys.platform == "darwin" else None


def _layout(tmp_path: Path) -> tuple[Path, Path]:
    tree, bank = tmp_path / "tree", tmp_path / "bank"
    tree.mkdir()
    bank.mkdir()
    return tree, bank


def _sandboxed(
    tree: Path, report: Path, script: str, bank: Path | None = None, home: Path | None = None
) -> subprocess.CompletedProcess:
    tmp = (
        tree.parent / "tmp"
    )  # the sandbox's own temp; pytest's tmp_path lives under the system one
    tmp.mkdir(exist_ok=True)
    argv = [
        *sandbox.prefix_args(
            str(tree),
            str(report),
            tool=REAL,
            tmp=str(tmp),
            bank=str(bank or report.parent),
            home=str(home) if home else None,
        ),
        "sh",
        "-c",
        script,
    ]
    return subprocess.run(argv, capture_output=True, text=True, cwd=tree)


def test_writes_land_only_in_the_tree_and_the_report(tmp_path, monkeypatch):
    if not REAL:  # no sandbox here: resolution refuses, nothing runs unconfined
        monkeypatch.delenv("MB_TEAM_SANDBOX_EXEC", raising=False)
        assert sandbox.tool() is None
        return
    tree, bank = _layout(tmp_path)
    ok = _sandboxed(
        tree,
        bank / "T.md",
        "echo ok > a.txt && echo rep > ../bank/T.md && mkdir -p sub && echo x > sub/b",
    )
    assert ok.returncode == 0, ok.stderr
    assert (tree / "a.txt").read_text() == "ok\n" and (bank / "T.md").read_text() == "rep\n"
    leak = _sandboxed(tree, bank / "T.md", "echo leak > ../bank/other.md")
    assert leak.returncode != 0 and not (bank / "other.md").exists()
    home = Path(os.environ["HOME"]) / "mb-sandbox-probe.txt"
    assert (
        _sandboxed(tree, bank / "T.md", f"echo x > '{home}'").returncode != 0 and not home.exists()
    )


def test_tool_resolution_refuses_where_there_is_no_sandbox(monkeypatch):
    monkeypatch.delenv("MB_TEAM_SANDBOX_EXEC", raising=False)
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    assert sandbox.tool() is None
    monkeypatch.setenv("MB_TEAM_SANDBOX_EXEC", "/opt/fake-sandbox")
    assert sandbox.tool() == "/opt/fake-sandbox"


def test_prefix_quotes_every_path():
    p = sandbox.prefix("/t x", "/b y/T.md", tool="sandbox-exec")
    assert (
        p.startswith("sandbox-exec -f ") and "-D 'TREE=/t x'" in p and "-D 'REPORT=/b y/T.md'" in p
    )
    assert str(ROOT / "references" / "sandbox" / "pi-writer.sb") in p


def test_git_internals_the_bank_and_pi_settings_stay_closed(tmp_path, monkeypatch):
    if not REAL:
        monkeypatch.delenv("MB_TEAM_SANDBOX_EXEC", raising=False)
        assert sandbox.tool() is None
        return
    tree = tmp_path / "tree"
    bank = tree / ".memory-bank"  # a bank inside the tree: still closed but for the report
    (tree / ".git" / "hooks").mkdir(parents=True)
    bank.mkdir()
    report = bank / "reports" / "T.md"
    report.parent.mkdir()
    home = tmp_path / "home"
    pi = home / ".pi" / "agent"
    pi.mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id").write_text("secret", encoding="utf-8")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi))

    def run(script: str) -> int:
        return _sandboxed(tree, report, script, bank=bank, home=home).returncode

    assert (
        run("echo hook > .git/hooks/pre-commit") != 0
        and not (tree / ".git" / "hooks" / "pre-commit").exists()
    )
    assert run("echo forged > .memory-bank/team.json") != 0 and not (bank / "team.json").exists()
    assert run("echo rep > .memory-bank/reports/T.md") == 0
    assert run(f"echo tok > '{pi}/auth.json'") == 0
    assert run(f"echo evil > '{pi}/settings.json'") != 0 and not (pi / "settings.json").exists()
    assert run(f"cat '{home}/.ssh/id'") != 0
    assert run("echo code > src.py") == 0
