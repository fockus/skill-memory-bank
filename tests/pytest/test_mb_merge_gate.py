"""Exact-head merge evidence: real git and hooks, with GitHub at the process boundary."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def invoke(cwd, *argv, input=None, env=None):
    return subprocess.run(
        argv, cwd=cwd, input=input, env=env, text=True, capture_output=True, timeout=30
    )


def git(repo, *args):
    result = invoke(repo, "git", *args)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def evidence(repo, *args, env=None):
    return invoke(repo, sys.executable, str(ROOT / "scripts/mb-evidence.py"), *args, env=env)


def hook(repo, command):
    event = json.dumps({"cwd": str(repo), "tool_input": {"command": command}})
    return invoke(repo, "bash", str(ROOT / "hooks/mb-publish-gate.sh"), input=event)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.delenv("MB_PATH", raising=False)
    monkeypatch.delenv("MB_ROOT", raising=False)
    root = tmp_path / "repo"
    (root / ".memory-bank").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".gitignore").write_text(".memory-bank/.mb-config\n")
    (root / ".memory-bank/status.md").write_text("# Test bank\n")
    (root / "tests/test_merge.bats").write_text('@test "pass" { true; }\n')
    git(root, "init", "-q")
    git(root, "config", "user.name", "Merge Test")
    git(root, "config", "user.email", "merge@test.example")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    return root


@pytest.fixture
def github(repo, tmp_path):
    """The fake responds to a PR read and logs merge requests instead of using credentials."""
    cli = tmp_path / "gh"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:2] == ['pr', 'view']:\n"
        "    if os.environ.get('MB_TEST_GH_UNAVAILABLE'):\n"
        "        sys.exit(1)\n"
        "    print(json.dumps({'headRefOid': os.environ['MB_TEST_PR_HEAD'],\n"
        "                      'url': 'https://github.com/acme/demo/pull/42'}))\n"
        "elif a[0] == 'api':\n"
        "    with open(os.environ['MB_TEST_MERGE_LOG'], 'a') as log:\n"
        "        print(json.dumps(a), file=log)\n"
        "    if 'sha=' + os.environ.get('MB_TEST_SERVER_HEAD', os.environ['MB_TEST_PR_HEAD']) not in a:\n"
        "        print('Head changed (HTTP 409)', file=sys.stderr)\n"
        "        sys.exit(1)\n"
        "    print(json.dumps({'merged': True}))\n"
        "else:\n"
        "    sys.exit(2)\n"
    )
    cli.chmod(0o755)
    log = tmp_path / "merge.jsonl"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "MB_TEST_PR_HEAD": git(repo, "rev-parse", "HEAD"),
        "MB_TEST_MERGE_LOG": str(log),
    }
    return env, log


def enable(repo):
    (repo / ".memory-bank/.mb-config").write_text("merge_gate=block\npublish_gate=warn\n")


def test_merge_gate_is_project_opt_in_and_refuses_direct_cli(repo, github):
    env, log = github
    assert hook(repo, "gh pr merge 42").returncode == 0
    assert evidence(repo, "merge", "42", "--squash", env=env).returncode != 0
    assert not log.exists()
    enable(repo)
    assert hook(repo, "gh pr view 42").returncode == 0
    assert hook(repo, "echo 'gh pr merge 42'").returncode == 0
    auto = "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'"
    assert hook(repo, auto).returncode == 2
    assert hook(repo, "gh api graphql --input body.json").returncode == 2
    denied = hook(repo, "gh pr merge 42")
    assert denied.returncode == 2 and "mb-evidence.py" in denied.stderr
    denied = hook(repo, "gh api repos/acme/demo/pulls/42/merge -X PUT -f sha=x")
    assert denied.returncode == 2 and "mb-evidence.py" in denied.stderr


def test_pr_head_needs_full_suite_record_even_if_push_gate_warns(repo, github):
    enable(repo)
    env, log = github
    assert evidence(repo, "test", "--", "true").returncode == 0
    refused = evidence(repo, "merge", "42", "--squash", env=env)
    assert refused.returncode == 1
    assert "test --full" in refused.stderr
    assert not log.exists()


def test_unavailable_pr_head_never_attempts_merge(repo, github):
    enable(repo)
    env, log = github
    result = evidence(repo, "merge", "42", "--squash", env={**env, "MB_TEST_GH_UNAVAILABLE": "1"})
    assert result.returncode != 0 and "PR #42" in result.stderr
    assert not log.exists()


def test_merge_uses_the_verified_sha_and_rejects_a_concurrent_remote_update(repo, github):
    if not shutil.which("bats"):
        pytest.skip("bats required")
    enable(repo)
    env, log = github
    tests = evidence(repo, "test", "--full")
    assert tests.returncode == 0, tests.stderr
    reused = evidence(repo, "test", "--full")
    assert "reused passing record" in reused.stderr
    merged = evidence(repo, "merge", "42", "--squash", env=env)
    assert merged.returncode == 0, merged.stderr
    request = json.loads(log.read_text().splitlines()[0])
    assert request == [
        "api",
        "--hostname",
        "github.com",
        "--method",
        "PUT",
        "repos/acme/demo/pulls/42/merge",
        "-f",
        f"sha={env['MB_TEST_PR_HEAD']}",
        "-f",
        "merge_method=squash",
    ]
    raced = evidence(repo, "merge", "42", "--squash", env={**env, "MB_TEST_SERVER_HEAD": "f" * 40})
    assert raced.returncode != 0 and "HTTP 409" in raced.stderr


def test_new_pr_commit_with_unchanged_tree_cannot_reuse_old_sha_receipt(repo, github):
    if not shutil.which("bats"):
        pytest.skip("bats required")
    enable(repo)
    env, log = github
    assert evidence(repo, "test", "--full").returncode == 0
    git(repo, "commit", "--allow-empty", "-qm", "new head, same tree")
    new_head = git(repo, "rev-parse", "HEAD")
    denied = evidence(repo, "merge", "42", "--squash", env={**env, "MB_TEST_PR_HEAD": new_head})
    assert denied.returncode == 1 and new_head[:12] in denied.stderr
    assert not log.exists()


def test_test_run_on_dirty_tree_cannot_certify_pr_head(repo, github):
    if not shutil.which("bats"):
        pytest.skip("bats required")
    enable(repo)
    env, log = github
    (repo / "uncommitted.txt").write_text("not in the PR\n")
    tests = evidence(repo, "test", "--full")
    assert tests.returncode == 0, tests.stderr
    result = evidence(repo, "merge", "42", "--squash", env=env)
    assert result.returncode == 1 and not log.exists()


def test_merge_hook_follows_literal_cd_and_leaves_help_available(repo):
    enable(repo)
    assert hook(repo, "gh pr merge -h").returncode == 0
    denied = hook(repo.parent, f"cd {shlex.quote(str(repo))} && gh pr merge 42")
    assert denied.returncode == 2 and "mb-evidence.py" in denied.stderr


def test_dirty_submodule_cannot_certify_pr_head(repo, github):
    if not shutil.which("bats"):
        pytest.skip("bats required")
    enable(repo)
    env, log = github
    source = repo.parent / "dependency"
    git(repo, "clone", "-q", str(repo), str(source))
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "dep")
    git(repo, "commit", "-qm", "add dependency at a fixed commit")
    (repo / "dep/tests/test_merge.bats").write_text('@test "uncommitted" { true; }\n')
    tests = evidence(repo, "test", "--full")
    assert tests.returncode == 0, tests.stderr
    result = evidence(
        repo,
        "merge",
        "42",
        "--squash",
        env={**env, "MB_TEST_PR_HEAD": git(repo, "rev-parse", "HEAD")},
    )
    assert result.returncode == 1 and not log.exists()


def test_config_can_opt_in_and_back_out_without_touching_publish_gate(repo):
    config = ROOT / "scripts/mb-config.sh"
    assert invoke(repo, "bash", str(config), "get", "merge_gate").stdout.strip() == "off"
    assert invoke(repo, "bash", str(config), "set", "merge_gate", "block").returncode == 0
    assert hook(repo, "gh pr merge 42").returncode == 2
    assert invoke(repo, "bash", str(config), "set", "merge_gate", "unknown").returncode == 2
    assert invoke(repo, "bash", str(config), "set", "merge_gate", "off").returncode == 0
    assert hook(repo, "gh pr merge 42").returncode == 0
