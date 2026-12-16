"""I-004 — `scripts/mb-auto-commit.sh` opt-in auto-commit of .memory-bank/ after /mb done.

Contract:
- Triggers only when MB_AUTO_COMMIT=1 OR --force flag.
- Isolates source edits and preserves user staging.
- Refuses during rebase/merge/cherry-pick.
- Refuses on detached HEAD.
- No-op when bank has no changes.
- Subject: `chore(mb): <last ### heading from progress.md>` truncated to 60 chars.
  Fallback: `chore(mb): session-end YYYY-MM-DD`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "mb-auto-commit.sh"


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=check,
    )


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@test.local")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("# init\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _init_bank(repo: Path, *, with_progress: bool = True) -> Path:
    mb = repo / ".memory-bank"
    mb.mkdir()
    (mb / "checklist.md").write_text("# Checklist\n\n- ✅ initial item\n", encoding="utf-8")
    if with_progress:
        (mb / "progress.md").write_text(
            "# Progress\n\n## 2026-04-25\n\n### Auto-commit hook landed\nDid the work.\n",
            encoding="utf-8",
        )
    _git(repo, "add", ".memory-bank")
    _git(repo, "commit", "-q", "-m", "bootstrap bank")
    return mb


def _dirty_bank(mb: Path) -> None:
    (mb / "checklist.md").write_text("# Checklist\n\n- ✅ initial\n- ✅ new task\n", encoding="utf-8")


def _run(repo: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(repo.parent)
    env.pop("MB_AUTO_COMMIT", None)  # always start from clean state
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(SCRIPT), *args, "--mb", str(repo / ".memory-bank")],
        capture_output=True, text=True, check=False, env=env, cwd=repo,
    )


def _last_commit_subject(repo: Path) -> str:
    return _git(repo, "log", "-1", "--pretty=%s").stdout.strip()


def _commits_since(repo: Path, ref: str) -> int:
    out = _git(repo, "rev-list", "--count", f"{ref}..HEAD").stdout.strip()
    return int(out) if out else 0


def test_no_op_when_disabled_by_default(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _dirty_bank(mb)
    r = _run(repo)  # MB_AUTO_COMMIT not set
    assert r.returncode == 0, r.stderr
    assert _commits_since(repo, base) == 0


def test_no_op_when_bank_clean(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _init_bank(repo)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    r = _run(repo, env_extra={"MB_AUTO_COMMIT": "1"})
    assert r.returncode == 0, r.stderr
    assert _commits_since(repo, base) == 0


def test_commit_isolates_partial_staging_and_new_notes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    _dirty_bank(mb)
    (mb / "new note.md").write_text("new")
    (mb / "session").mkdir()
    (mb / "session/.codex-abc.lock").touch()
    (mb / ".env").write_text("local")
    (repo / "README.md").write_text("prepared")
    _git(repo, "add", "README.md")
    (repo / "README.md").write_text("still editing")
    (repo / "new.py").write_text("outside")
    before = _git(repo, "diff", "--cached").stdout
    r = _run(repo, "--force")
    assert "committed" in r.stdout, r.stderr
    assert _git(repo, "diff", "--cached").stdout == before
    assert _git(repo, "diff", "HEAD^", "HEAD", "--name-only").stdout.splitlines() == [
        ".memory-bank/checklist.md", ".memory-bank/new note.md",
    ]
    assert (repo / "README.md").read_text() == "still editing"
    assert not _git(repo, "diff", "--name-only", "--", ".memory-bank").stdout


def test_staged_bank_and_rejected_commit_leave_index_untouched(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    _dirty_bank(mb)
    _git(repo, "add", ".memory-bank")
    base = _git(repo, "rev-parse", "HEAD").stdout
    assert "staged" in _run(repo, "--force").stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == base
    _git(repo, "restore", "--staged", ".memory-bank")
    (mb / "new.md").write_text("note")
    hook = repo / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    r = _run(repo, "--force")
    assert "failed" in r.stderr
    assert _git(repo, "rev-parse", "HEAD").stdout == base
    assert not _git(repo, "diff", "--cached").stdout
    assert not (repo / ".git/index.lock").exists()


def test_commits_bank_changes_when_clean_outside(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _dirty_bank(mb)
    r = _run(repo, env_extra={"MB_AUTO_COMMIT": "1"})
    assert r.returncode == 0, r.stderr
    assert _commits_since(repo, base) == 1
    subj = _last_commit_subject(repo)
    assert subj.startswith("chore(mb):")


def test_subject_uses_last_progress_heading(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    _dirty_bank(mb)
    r = _run(repo, env_extra={"MB_AUTO_COMMIT": "1"})
    assert r.returncode == 0, r.stderr
    subj = _last_commit_subject(repo)
    assert "Auto-commit hook landed" in subj


def test_subject_fallback_when_no_progress_heading(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo, with_progress=False)
    (mb / "progress.md").write_text("# Progress\n\nno headings here\n", encoding="utf-8")
    _git(repo, "add", ".memory-bank/progress.md")
    _git(repo, "commit", "-q", "-m", "add bare progress")
    _dirty_bank(mb)
    r = _run(repo, env_extra={"MB_AUTO_COMMIT": "1"})
    assert r.returncode == 0, r.stderr
    subj = _last_commit_subject(repo)
    assert "session-end" in subj


def test_skip_during_rebase(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _dirty_bank(mb)
    # Simulate in-progress rebase by creating .git/REBASE_HEAD marker.
    (repo / ".git" / "REBASE_HEAD").write_text(base, encoding="utf-8")
    r = _run(repo, env_extra={"MB_AUTO_COMMIT": "1"})
    assert r.returncode == 0
    assert _commits_since(repo, base) == 0
    assert "rebase" in (r.stdout + r.stderr).lower() or "merge" in (r.stdout + r.stderr).lower()


def test_skip_on_detached_head(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _dirty_bank(mb)
    _git(repo, "checkout", "-q", "--detach", base)
    r = _run(repo, env_extra={"MB_AUTO_COMMIT": "1"})
    assert r.returncode == 0
    assert _commits_since(repo, base) == 0
    assert "detach" in (r.stdout + r.stderr).lower()


def test_force_flag_overrides_unset_env(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _dirty_bank(mb)
    r = _run(repo, "--force")  # no env, only flag
    assert r.returncode == 0, r.stderr
    assert _commits_since(repo, base) == 1


def test_help_flag(tmp_path: Path) -> None:
    r = subprocess.run(
        ["bash", str(SCRIPT), "--help"],
        capture_output=True, text=True, check=False,
    )
    assert r.returncode == 0
    out = r.stdout + r.stderr
    assert "MB_AUTO_COMMIT" in out


def _finish(repo: Path, **options: str) -> str:
    env = dict(os.environ, HOME=str(repo.parent), **options)
    return subprocess.run(
        ["bash", str(SCRIPT.with_name("mb-freshness.sh")), "--stop-nudge", str(repo)],
        cwd=repo, env=env, text=True, capture_output=True, check=True,
    ).stdout


def test_stop_uses_user_profile_and_defers_chat_only_changes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    config = tmp_path / ".config/memory-bank/automation"
    config.parent.mkdir(parents=True)
    config.write_text("on\n")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    (mb / "session").mkdir()
    (mb / "session/note.md").write_text("chat")
    assert not _finish(repo)
    assert _commits_since(repo, base) == 0
    _dirty_bank(mb)
    assert not _finish(repo, MB_AUTO_COMMIT="0")
    assert _commits_since(repo, base) == 0
    assert not _finish(repo)
    assert _commits_since(repo, base) == 1
    assert not _finish(repo)
    assert _commits_since(repo, base) == 1


def test_stop_retries_and_warns_once_per_obstruction(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    mb = _init_bank(repo)
    _dirty_bank(mb)
    lock = repo / ".git/index.lock"
    lock.write_text("busy")
    opts = {"MB_AUTO_COMMIT": "1", "MB_DRIFT_WARN_DIRTY_LINES": "1"}
    assert "drift:" in _finish(repo, **opts)
    assert not _finish(repo, **opts)
    assert lock.read_text() == "busy"
    lock.unlink()
    assert not _finish(repo, **opts)
    assert _last_commit_subject(repo).startswith("chore(mb):")
    _dirty_bank(mb)
    (mb / "progress.md").write_text("update")
    lock.write_text("busy")
    assert "drift:" in _finish(repo, **opts)

def test_auto_checkpoint_rejects_untracked_bank_and_symlink(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    bank = repo / ".memory-bank"
    bank.mkdir()
    (bank / "status.md").write_text("no previous bank")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert "untracked bank" in _finish(repo, MB_AUTO_COMMIT="1")
    assert _commits_since(repo, base) == 0
    other = tmp_path / "other"
    other.mkdir()
    sibling = _init_repo(other)
    target = _init_bank(sibling)
    _dirty_bank(target)
    bank.rename(repo / "original")
    bank.symlink_to(target, target_is_directory=True)
    _finish(repo, MB_AUTO_COMMIT="1", MB_DRIFT_WARN_DIRTY_LINES="1")
    assert _git(sibling, "diff", "--name-only").stdout.strip() == ".memory-bank/checklist.md"

def test_stop_does_not_trigger_post_commit_capture_loop(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    bank = _init_bank(repo)
    hook = repo / ".git/hooks/post-commit"
    hook.write_text('#!/bin/sh\n[ "$MB_AUTO_CAPTURE" = off ] || echo stub >> .memory-bank/progress.md\n')
    hook.chmod(0o755)
    _dirty_bank(bank)
    assert not _finish(repo, MB_AUTO_COMMIT="1")
    assert not _git(repo, "status", "--porcelain").stdout

def test_failure_after_git_advances_head_preserves_source_index(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    bank = _init_bank(repo)
    _dirty_bank(bank)
    (repo / "README.md").write_text("staged change")
    _git(repo, "add", "README.md")
    before = _git(repo, "diff", "--cached").stdout
    binary = tmp_path / "git"
    binary.write_text(
        f'#!/bin/sh\n"{shutil.which("git")}" "$@" || exit $?\n'
        'if [ "$1" = commit ]; then exit 1; fi\n'
    )
    binary.chmod(0o755)
    _run(repo, "--force", env_extra={"PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert _last_commit_subject(repo).startswith("chore(mb):")
    assert _git(repo, "diff", "--cached").stdout == before
    assert not (repo / ".git/index.lock").exists()

def test_contract_evidence_is_not_a_runtime_lock(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    bank = _init_bank(repo)
    (bank / "contracts").mkdir()
    (bank / "contracts/test.md.lock.json").write_text('{"hash":"abc"}')
    assert not _finish(repo, MB_AUTO_COMMIT="1")
    assert _git(repo, "show", "HEAD:.memory-bank/contracts/test.md.lock.json").stdout == '{"hash":"abc"}'
