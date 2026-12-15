#!/usr/bin/env python3
"""Grade pilot patches with the published Longtail-SWE verifier, outside the agent container.

    grade.py empty     --tasks tasks.json --out DIR                   # control: must score 0
    grade.py reference --tasks tasks.json --out DIR                   # control: must score 1
    grade.py results   --tasks tasks.json --out DIR                   # DIR/results.graded.jsonl

Each patch is applied to the task's pinned image (linux/amd64, emulated on arm64 hosts)
and the task's verifier runs there with ``--network=none``, all capabilities dropped
and no host path mounted except the read-only verifier files and patch plus a log dir.
No Docker socket goes into any container. Verifier files come from the task's
Harbor record and are cached under ``DIR/fixtures``, outside the agent's reach.

Trust boundary: the agent container mounts only ``DIR/agent``. Everything read from
there (``results.jsonl``, patches) is untrusted: rows are validated, a patch must
resolve inside ``DIR/agent/work`` with no symlink on its path and is opened with
O_NOFOLLOW. Fixtures, grades and controls live in ``DIR`` outside ``agent/``, so the
agent cannot plant or alter them.

The verify script and test-path exclusions follow ``scripts/grade-longtail.py`` of
rhiever/superpowers-benchmark (MIT, (c) 2026 Randal S. Olson).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ARMS = ("none", "baseline", "head")
GRADER_FILES = ("tests/test.sh", "tests/test.patch", "tests/grade.py", "tests/config.json")
HARBOR = "https://hub.harborframework.com/api/tasks/longtail-swe/{id}/{rev}/files/{file}"
# Agent edits to test paths are not graded: the verifier brings its own tests.
EXCLUDES = (
    "test/**", "tests/**", "spec/**", "ci/**", "**/test/**", "**/tests/**",
    "**/__tests__/**", "**/*.test.*", "**/*.spec.*", "**/test_*", "**/*_test.*",
    "**/*Test.*", ".agents/**", ".claude/**", ".memory-bank/**",
)  # fmt: skip
VERIFY = r"""
set -euo pipefail
git -c safe.directory="$PWD" rev-parse --verify HEAD | grep -Fx -- "$EXPECTED_BASE"
git config --global --add safe.directory "$PWD"
git restore --source="$EXPECTED_BASE" --staged --worktree -- .
if [ -s /candidate.patch ]; then
    git apply --check "$@" /candidate.patch
    git apply --numstat "$@" /candidate.patch > /logs/verifier/applied-paths.txt
    git apply "$@" /candidate.patch
fi
touch /logs/verifier/applied-paths.txt
timeout 3600 bash /tests/test.sh
test -s /logs/verifier/report.json
"""


def fetch_fixtures(task: dict, cache: Path, files: tuple[str, ...] = GRADER_FILES) -> Path:
    """Download the task's verifier files once into ``cache/<task id>``."""
    root = cache / task["id"]
    for file in files:
        target = root / file
        if target.is_file():
            continue
        url = HARBOR.format(id=task["id"], rev=task["grader"]["harbor_task_revision"], file=file)
        request = urllib.request.Request(url, headers={"User-Agent": "skill-benchmark"})
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https host
            payload = response.read()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return root


def patch_paths(patch_text: str) -> list[str]:
    headers = re.findall(r"^(?:--- a/|\+\+\+ b/)(.+)$", patch_text, flags=re.M)
    return sorted({name.split("\t", 1)[0] for name in headers})


def docker_command(task: dict, tests: Path, patch: Path, logs: Path) -> list[str]:
    """The grader container: pinned image, no network, no capabilities, read-only inputs."""
    grader = task["grader"]
    excludes = [*EXCLUDES, *patch_paths((tests / "test.patch").read_text(encoding="utf-8"))]
    rules = [*(f"--exclude={p}" for p in excludes), "--include=*"]
    return [
        "docker", "run", "--rm", "--pull=missing", "--platform=linux/amd64", "--network=none",
        "--memory=8g", "--cpus=2", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--mount", f"type=bind,src={tests},dst=/tests,readonly",
        "--mount", f"type=bind,src={patch},dst=/candidate.patch,readonly",
        "--mount", f"type=bind,src={logs},dst=/logs/verifier",
        "--env", f"EXPECTED_BASE={task['base_commit']}", "--workdir", grader["workdir"],
        "--entrypoint", "/bin/bash", grader["image"], "-c", VERIFY, "verify", *rules,
    ]  # fmt: skip


def grade(task: dict, patch: Path, out: Path, cache: Path) -> str:
    """Run the verifier on one patch: "1", "0", or "error" when it produced no score."""
    fixtures = fetch_fixtures(task, cache)
    out.mkdir(parents=True, exist_ok=True)
    # Bind sources must be visible to the Docker VM (Colima/Docker Desktop share $HOME,
    # not the macOS temp dir), so scratch space lives next to the output.
    (cache.parent / "tmp").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pilot-grade-", dir=cache.parent / "tmp") as tmp:
        scratch = Path(tmp)
        tests, logs = scratch / "tests", scratch / "logs"
        shutil.copytree(fixtures / "tests", tests)
        logs.mkdir()
        logs.chmod(0o777)
        candidate = scratch / "candidate.patch"
        candidate.write_bytes(read_nofollow(patch))
        with (out / "console.log").open("wb") as log:
            proc = subprocess.run(docker_command(task, tests, candidate, logs),
                                  stdout=log, stderr=subprocess.STDOUT)  # fmt: skip
        # The verifier ran task code with this dir mounted: read its outputs without following links.
        reward = _verifier_output(logs / "reward.txt").decode("utf-8", "replace").strip() or "error"
        report = _verifier_output(logs / "report.json")
        if report:
            (out / "report.json").write_bytes(report)
    (out / "reward.txt").write_text(f"{reward}\n")
    (out / "exit.txt").write_text(f"{proc.returncode}\n")
    return reward if reward in ("0", "1") else "error"  # no score: the verifier did not finish


def _verifier_output(path: Path) -> bytes:
    try:
        return read_nofollow(path)[:1_000_000]
    except OSError:
        return b""


def graded_row(row: dict, reward: str) -> dict:
    check = {"name": "longtail-verifier", "required": True, "exit": 0 if reward == "1" else 1}
    return {**row, "checks": [check], "solved": reward == "1", "grader_error": reward == "error"}


def _controls(mode: str, tasks: dict, out: Path, cache: Path) -> int:
    """Empty patch must score 0, the published reference patch 1: proves the grading path."""
    want, failures = ("0" if mode == "empty" else "1"), 0
    for task in tasks.values():
        if mode == "empty":
            patch = out / "controls" / f"{task['id']}.empty.patch"
            patch.parent.mkdir(parents=True, exist_ok=True)
            patch.write_text("")
        else:
            patch = fetch_fixtures(task, cache, ("solution/gold.patch",)) / "solution" / "gold.patch"
        target = out / "controls" / (task["id"] if mode == "empty" else f"{task['id']}.reference")
        reward = grade(task, patch, target, cache)
        verdict = "ok" if reward == want else "CONTROL FAILED"
        print(f"{task['id']}: {mode} patch reward={reward} ({verdict})")
        failures += reward != want
    return 1 if failures else 0


def read_nofollow(path: Path) -> bytes:
    """Read a file without following a symlink at its last component."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as fh:
        return fh.read()


def _host_path(container_path: str, agent_dir: Path, prefix: str) -> Path:
    """Map an untrusted container path to a real file inside ``agent_dir/work``, or raise ValueError."""
    rel = Path(container_path).relative_to(prefix)  # ValueError when outside the mount
    candidate = agent_dir / rel
    for part in [candidate, *candidate.parents]:
        if part == agent_dir.parent:
            break
        if part.is_symlink():
            raise ValueError(f"symlink on the patch path: {part}")
    work = (agent_dir / "work").resolve(strict=True)
    real = candidate.resolve(strict=True)
    if not real.is_relative_to(work) or not real.is_file():
        raise ValueError(f"patch outside {work}: {container_path}")
    return real


def validate_row(row, tasks: dict) -> str:
    """Empty string for a usable row, else why it is refused."""
    if not isinstance(row, dict):
        return "row is not an object"
    if row.get("arm") not in ARMS:
        return f"unknown arm {row.get('arm')!r}"
    if not isinstance(row.get("task"), str) or row["task"] not in tasks:
        return f"unknown task {row.get('task')!r}"
    try:
        int(str(row.get("draw")))
    except ValueError:
        return f"draw is not an integer: {row.get('draw')!r}"
    return "" if isinstance(row.get("patch"), str) else "patch path missing"


def refused_row(row, reason: str) -> dict:
    """A refused row keeps no untrusted field except a truncated task label; it counts as unsolved."""
    task = str(row.get("task"))[:100] if isinstance(row, dict) else "?"
    return {"task": task, "arm": "refused", "draw": 0, "solved": False, "cost_usd": None,
            "wall_sec": None, "checks": [], "grader_error": True, "refused": reason[:300]}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="grade.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("mode", choices=("empty", "reference", "results"))
    parser.add_argument("--tasks", required=True)
    parser.add_argument(
        "--out", required=True, help="host output dir (mounted as /out in the agent container)"
    )
    parser.add_argument("--results", help="default: DIR/agent/results.jsonl")
    parser.add_argument("--container-prefix", default="/out")
    args = parser.parse_args(argv)
    tasks = {t["id"]: t for t in json.loads(Path(args.tasks).read_text(encoding="utf-8"))["tasks"]}
    out, cache = Path(args.out).resolve(), Path(args.out).resolve() / "fixtures"
    if args.mode in ("empty", "reference"):
        return _controls(args.mode, tasks, out, cache)
    agent_dir = out / "agent"
    results = Path(args.results) if args.results else agent_dir / "results.jsonl"
    graded = out / "results.graded.jsonl"
    refused = 0
    with graded.open("w", encoding="utf-8") as fh:
        for line in read_nofollow(results).decode("utf-8", "replace").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = line
            reason = validate_row(row, tasks)
            if not reason:
                try:
                    patch = _host_path(row["patch"], agent_dir, args.container_prefix)
                except (ValueError, OSError) as exc:
                    reason = f"patch refused: {exc}"
            if reason:
                refused += 1
                print(f"REFUSED: {reason}", file=sys.stderr)
                fh.write(json.dumps(refused_row(row, reason)) + "\n")
                continue
            draw = int(str(row["draw"]))
            target = out / "grades" / row["arm"] / f"{row['task']}-d{draw}"
            reward = grade(tasks[row["task"]], patch, target, cache)
            fh.write(json.dumps(graded_row(row, reward)) + "\n")
            print(f"{row['arm']} {row['task']} d{draw}: reward={reward}")
    print(f"graded results: {graded} ({refused} refused)")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
