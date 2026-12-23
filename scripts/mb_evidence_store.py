"""Evidence store for mb-evidence.py: tree digest, bounded command runs, records, base rerun.

A record is written only by this module after it ran the command itself. Records live under
`git rev-parse --git-path mb-evidence` — per worktree, never tracked, never part of the digest.
The `seal` field is a checksum of the record body: it catches a hand-edited record, it is not
tamper-proof (the same grade as the eval proof, AGR-026).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

GIT_TIMEOUT = 120
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
TAIL = 20000
RETAIN_DAYS = 14
FULL_SUITE = "full-suite"
TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs"}


class EvidenceError(Exception):
    pass


def git(top: str, *args: str, env: dict | None = None, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", "-C", top, *args], capture_output=True, text=True, env=env, timeout=GIT_TIMEOUT
    )
    if check and proc.returncode != 0:
        raise EvidenceError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def repo_top(directory: str) -> str | None:
    try:
        return git(directory, "rev-parse", "--show-toplevel") or None
    except (EvidenceError, OSError, subprocess.TimeoutExpired):
        return None


def bank_rel(top: str, bank: str) -> str:
    """Bank path relative to the repo when the bank lives inside it, else ''."""
    if not bank:
        candidate = Path(os.environ.get("MB_PATH") or Path(top) / ".memory-bank")
    else:
        candidate = Path(bank)
    try:
        rel = candidate.resolve().relative_to(Path(top).resolve())
    except ValueError:
        return ""
    return "" if str(rel) == "." or not candidate.is_dir() else rel.as_posix()


def code_tree_clean(top: str, bank: str) -> bool:
    """Check edits the tree hash cannot see, including dirty submodules."""
    rel = bank_rel(top, bank)
    paths = ["--", "."] + ([f":(exclude,literal){rel}"] if rel else [])
    return not git(
        top, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none", *paths
    )


def store_dir(top: str) -> Path:
    path = Path(git(top, "rev-parse", "--path-format=absolute", "--git-path", "mb-evidence"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def head(top: str) -> str:
    return git(top, "rev-parse", "--verify", "-q", "HEAD", check=False) or EMPTY_TREE


def tree_digest(top: str, bank: str, rev: str = "") -> str:
    """Git tree hash of the working tree (tracked edits + untracked, non-ignored files).

    Built in a throwaway index, so the real index and the working tree stay untouched; the bank
    is memory, not code, and is left out (its checkbox flips must not invalidate a test record).
    With `rev`, the tree of that commit instead — what a push publishes — keyed the same way, so
    a record made on a clean working tree matches the commit it was made on.
    """
    real_index = Path(git(top, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    fd, tmp_index = tempfile.mkstemp(prefix=".index-", dir=store_dir(top))
    os.close(fd)
    try:
        if real_index.is_file() and not rev:
            # copy2 keeps the index mtime, so git's racy-clean check still rehashes files
            # edited in the same second the index was written.
            shutil.copy2(real_index, tmp_index)
        else:
            os.unlink(tmp_index)
        env = {**os.environ, "GIT_INDEX_FILE": tmp_index}
        rel = bank_rel(top, bank)
        spec = ["--", "."] + ([f":(exclude){rel}"] if rel else [])
        if rev:
            git(top, "read-tree", f"{rev}^{{tree}}", env=env)
        else:
            git(top, "add", "-A", *spec, env=env)
        if rel:
            # -f: a bank file staged and then edited again must not stop the digest; only the
            # throwaway index changes.
            git(top, "rm", "-rf", "--cached", "-q", "--ignore-unmatch", "--", rel, env=env)
        return git(top, "write-tree", env=env)
    finally:
        if os.path.exists(tmp_index):
            os.unlink(tmp_index)


def run_command(argv: list[str], cwd: str, timeout: int) -> dict:
    """Run argv in its own process group; kill the group on timeout (rc 124)."""
    started = time.monotonic()
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
        rc, timed_out = proc.returncode, False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate(timeout=30)
        rc, timed_out = 124, True
    return {
        "rc": rc,
        "stdout": out or "",
        "stderr": err or "",
        "timed_out": timed_out,
        "duration_s": round(time.monotonic() - started, 2),
    }


def full_suite_verdict(stdout: str) -> bool:
    """mb-test-run.sh exits 0 even on failures; the verdict is its JSON line."""
    verdict = False
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if "tests_pass" in data:
            verdict = (
                data.get("tests_pass") is True
                and not data.get("not_applicable")
                and not data.get("not_run")
            )
    return verdict


def cmd_key(command: str) -> str:
    return hashlib.sha256(command.encode()).hexdigest()[:16]


def _seal(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "seal"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat()


def write_record(store: Path, name: str, record: dict) -> Path:
    record = {**record, "tool": "mb-evidence.py", "at": now()}
    record["seal"] = _seal(record)
    path = store / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    _prune(store)
    return path


def read_record(path: Path) -> dict | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get("seal") == _seal(record) else None


def test_records(store: Path, tree: str) -> list[dict]:
    found = (read_record(p) for p in sorted(store.glob(f"test-{tree}-*.json")))
    return [r for r in found if r]


def _prune(store: Path) -> None:
    cutoff = time.time() - RETAIN_DAYS * 86400
    for path in store.glob("*"):
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)


def tail(text: str) -> str:
    return text[-TAIL:]


def is_test_path(path: str) -> bool:
    parts = Path(path).parts
    name = parts[-1] if parts else ""
    return (
        bool(TEST_DIRS.intersection(parts[:-1]))
        or name.startswith("test_")
        or name == "conftest.py"
        or name.endswith(".bats")
        or any(mark in name for mark in ("_test.", ".test.", ".spec."))
    )


def base_rerun(top: str, base: str, build_argv, rel_cwd: str, timeout: int, bank: str) -> dict:
    """Run the same command on <base> code plus this change's test files, in a temporary worktree.

    The worktree lives outside the repository and is removed afterwards; the working tree and the
    real index are never touched. `build_argv(root)` returns the command for a given checkout root.
    """
    base_sha = git(top, "rev-parse", "--verify", f"{base}^{{commit}}")
    rel = bank_rel(top, bank)
    changed = set(git(top, "diff", "--name-only", base_sha).splitlines())
    changed |= set(git(top, "ls-files", "--others", "--exclude-standard").splitlines())
    overlay = sorted(
        p
        for p in changed
        if p and is_test_path(p) and not (rel and (p == rel or p.startswith(rel + "/")))
    )
    scratch = tempfile.mkdtemp(prefix="mb-evidence-base-")
    tree = os.path.join(scratch, "tree")
    try:
        git(top, "worktree", "add", "--detach", "--quiet", tree, base_sha)
        for path in overlay:
            src, dst = Path(top) / path, Path(tree) / path
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            elif dst.exists():
                dst.unlink()
        cwd = os.path.join(tree, rel_cwd) if rel_cwd not in ("", ".") else tree
        result = run_command(build_argv(tree), cwd, timeout)
    finally:
        git(top, "worktree", "remove", "--force", tree, check=False)
        shutil.rmtree(scratch, ignore_errors=True)
        git(top, "worktree", "prune", check=False)
    return {
        "base": base_sha,
        "rc": result["rc"],
        "timed_out": result["timed_out"],
        "overlay": overlay,
        "stdout_tail": tail(result["stdout"])[-4000:],
        "duration_s": result["duration_s"],
    }
