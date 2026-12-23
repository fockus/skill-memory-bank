#!/usr/bin/env python3
"""Grade pilot patches with the published Longtail-SWE verifier, outside the agent container.

    grade.py empty     --tasks tasks.json --out DIR                   # control: must score 0
    grade.py reference --tasks tasks.json --out DIR                   # control: must score 1
    grade.py admit     --tasks tasks.json --out DIR                   # both, one image at a time
    grade.py ids       --tasks tasks.json --out DIR                   # the admitted ids, for --only
    grade.py results   --tasks tasks.json --out DIR                   # DIR/results.graded.jsonl

``--jobs N`` grades N patches at a time (default 4); ``--only a,b`` grades a subset.
A control writes ``DIR/controls/<mode>.json``: the reward of every task it ran, and nothing else —
``grade.py ids`` reads the admitted ids back out of it for ``--only``/``PILOT_TASKS``.
``--resume`` keeps the verdicts already in that file and grades only the tasks it does not hold,
so an interrupted sweep is not a sweep lost. ``--backend`` names the host's amd64 emulation
backend; it is stored with every verdict and two backends never share one record.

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
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

ARMS = ("none", "baseline", "head")
SUITE = "longtail-swe"  # the only published verifier this grader runs
WANT = {"empty": "0", "reference": "1"}  # the reward each control patch must score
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
if ! command -v python3 >/dev/null && [ -x /opt/benchmark/py/bin/python3 ]; then
    PATH="$PATH:/opt/benchmark/py/bin"
fi
command -v python3 >/dev/null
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


def hold_output(out: Path):
    """Exclusive claim on the output dir for this process's lifetime.

    Controls write their verdict and their evidence (console.log, report.json, reward.txt) into
    ``controls/<task>``. Two graders on one dir overwrite each other there, and the recorded
    reward can end up disagreeing with the log beside it — a wrong verdict that reads like a
    result. The lock is an open file descriptor, so it dies with the process; no stale lock.
    """
    out.mkdir(parents=True, exist_ok=True)
    handle = (out / ".grade.lock").open("w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise SystemExit(
            f"another grader already owns {out}; give this run its own PILOT_RUN/--out"
        ) from None
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle  # kept open on purpose: closing it would release the lock


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "skill-benchmark"})
    with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310 - fixed https host
        return response.read()


def portable_python(spec: dict, root: Path) -> Path:
    """The standalone CPython three R images need, verified against the pinned digest."""
    target = root / "python"
    if (target / "bin/python3").is_file():
        return target
    root.mkdir(parents=True, exist_ok=True)
    archive = root / "cpython.tar.gz"
    if (
        not archive.is_file()
        or hashlib.sha256(archive.read_bytes()).hexdigest() != spec["archive_sha256"]
    ):
        archive.write_bytes(_fetch(spec["url"]))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != spec["archive_sha256"]:
        raise ValueError(f"portable python digest {digest}, pinned {spec['archive_sha256']}")
    # tarfile's own filters resolve every member with realpath and trip over the runtime's
    # terminfo symlink loops; tar(1) strips leading "/" and refuses "..", and the digest above
    # is what makes the archive trusted in the first place.
    subprocess.run(["tar", "-xzf", str(archive), "-C", str(root), "--no-same-owner"], check=True)
    if not (target / "bin/python3").is_file():
        raise ValueError(f"{archive} holds no python/bin/python3")
    return target


def fetch_fixtures(task: dict, cache: Path, files: tuple[str, ...] = GRADER_FILES) -> Path:
    """Download the task's verifier files once into ``cache/<task id>``."""
    root = cache / task["id"]
    for file in files:
        target = root / file
        if target.is_file():
            continue
        url = HARBOR.format(id=task["id"], rev=task["grader"]["harbor_task_revision"], file=file)
        payload = _fetch(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return root


def patch_paths(patch_text: str) -> list[str]:
    headers = re.findall(r"^(?:--- a/|\+\+\+ b/)(.+)$", patch_text, flags=re.M)
    return sorted({name.split("\t", 1)[0] for name in headers})


def docker_command(task: dict, tests: Path, patch: Path, logs: Path, portable: Path | None = None,
                   swift_excludes: tuple[str, ...] = ()) -> list[str]:  # fmt: skip
    """The grader container: pinned image, no network, no capabilities, read-only inputs."""
    grader = task["grader"]
    excludes = [*EXCLUDES, *patch_paths((tests / "test.patch").read_text(encoding="utf-8"))]
    if task.get("language") == "Swift":
        excludes.extend(swift_excludes)  # acceptance fixtures the suite excludes for Swift only
    rules = [*(f"--exclude={p}" for p in excludes), "--include=*"]
    runtime = (
        ["--mount", f"type=bind,src={portable},dst=/opt/benchmark/py,readonly"] if portable else []
    )
    return [
        "docker", "run", "--rm", "--pull=missing", "--platform=linux/amd64", "--network=none",
        "--memory=8g", "--cpus=2", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--mount", f"type=bind,src={tests},dst=/tests,readonly",
        "--mount", f"type=bind,src={patch},dst=/candidate.patch,readonly",
        "--mount", f"type=bind,src={logs},dst=/logs/verifier", *runtime,
        "--env", f"EXPECTED_BASE={task['base_commit']}", "--workdir", grader["workdir"],
        "--entrypoint", "/bin/bash", grader["image"], "-c", VERIFY, "verify", *rules,
    ]  # fmt: skip


def grade(task: dict, patch: Path, out: Path, cache: Path, portable: Path | None = None,
          swift_excludes: tuple[str, ...] = ()) -> str:  # fmt: skip
    """Run the verifier on one patch: "1", "0", or "error" when it produced no score."""
    if task["grader"].get("suite", SUITE) != SUITE:
        raise ValueError(f"{task['id']}: no grader here for suite {task['grader']['suite']!r}")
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
            proc = subprocess.run(
                docker_command(task, tests, candidate, logs, portable, swift_excludes),
                stdout=log, stderr=subprocess.STDOUT)  # fmt: skip
        # The verifier ran task code with this dir mounted: read its outputs without following links.
        reward = _verifier_output(logs / "reward.txt").decode("utf-8", "replace").strip() or "error"
        # report.json says which required tests passed; applied-paths.txt which of the patch's
        # files the exclusion rules let through — a 0 is only trustworthy with both.
        for name in ("report.json", "applied-paths.txt"):
            payload = _verifier_output(logs / name)
            if payload:
                (out / name).write_bytes(payload)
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


def pool(jobs: int, items: list, work) -> list:
    """``work`` over ``items``, at most ``jobs`` at a time, results in the items' order."""
    if jobs <= 1 or len(items) <= 1:
        return [work(item) for item in items]
    with ThreadPoolExecutor(max_workers=jobs) as executor:
        return [future.result() for future in [executor.submit(work, item) for item in items]]


def _control_patch(mode: str, task: dict, out: Path, cache: Path) -> Path:
    if mode == "empty":
        patch = out / "controls" / f"{task['id']}.empty.patch"
        patch.parent.mkdir(parents=True, exist_ok=True)
        patch.write_text("")
        return patch
    return fetch_fixtures(task, cache, ("solution/gold.patch",)) / "solution" / "gold.patch"


def source_available(task: dict, timeout: int = 60) -> str:
    """Empty when the agent can still fetch the task's base tree, else why it cannot.

    A control is graded inside the pinned image, where the sources already are, but the agent
    clones the public repository in ``run.py --phase prepare``. A task whose repository has been
    deleted therefore passes both controls and then kills the run, so admission asks the remote
    too. ``GIT_TERMINAL_PROMPT=0`` keeps a private repository from waiting on credentials.
    """
    try:
        proc = subprocess.run(
            ["git", "ls-remote", "--exit-code", task["repo"], "HEAD"],
            capture_output=True, text=True, timeout=timeout,
            env={"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0"},
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"source unreachable: {exc}"
    if proc.returncode == 0:
        return ""
    last = (proc.stderr.strip().splitlines() or ["no output"])[-1]
    return f"source unreachable: {last[:200]}"


def _image_present(image: str) -> bool:
    return (
        subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0
    )


def _write_atomic(path: Path, text: str) -> None:
    """Replace ``path`` in one step, so no reader ever sees a half-written record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def admitted_ids(results: dict) -> list[str]:
    return [name for name, verdict in results.items() if verdict.get("admitted")]


def write_record(record: Path, results: dict) -> list[str]:
    """Replace the record with this snapshot; returns the admitted ids.

    One file, replaced in one step: the verdicts are the only stored state, and the admitted
    list and the run's own count are read back out of them (``grade.py ids``). A second file
    holding the same answer could not be replaced in the same step, so a reader between the two
    writes would see the two disagree — which is how a run once printed one count while the
    list beside it held another.
    """
    _write_atomic(record, json.dumps(results, indent=2) + "\n")
    return admitted_ids(results)


def _recorded(record: Path, resume: bool) -> dict:
    """Verdicts an earlier sweep really proved, when resuming; otherwise nothing.

    A control that scored neither 0 nor 1 ("error": the verifier never finished, the Docker
    daemon was gone) proves nothing, so it is not carried over — otherwise one infrastructure
    failure would freeze into the record and the task would never be graded again. Neither is a
    verdict with no control result at all, such as one blocked by an unreachable source: the
    repository may come back, and re-asking costs a second.
    """
    if not resume or not record.is_file():
        return {}
    try:
        stored = json.loads(record.read_text(encoding="utf-8"))
    except ValueError as exc:  # proven verdicts are never dropped quietly
        raise SystemExit(f"{record} does not parse ({exc}); fix or move it, or drop --resume "
                         "to grade every task again") from None  # fmt: skip
    return {
        name: verdict
        for name, verdict in stored.items()
        if isinstance(verdict, dict) and "admitted" in verdict
        and any(mode in verdict for mode in WANT)  # no control result proves nothing
        and all(str(verdict.get(mode, "")) in WANT.values() for mode in WANT if mode in verdict)
    }


def check_backend(record: Path, backend: str, assume: str = "") -> None:
    """Refuse a record measured on another emulation backend, resuming or not.

    A control measures the host's amd64 backend as much as it measures the task, in both
    directions: Rosetta admits tasks QEMU rejects (Swift ``tuikit-53``) and rejects tasks QEMU
    admits (Julia ``flexichains.jl-229``). So two backends must never land in one record — not by
    a resume merging them, and not by a fresh sweep overwriting the other backend's record, which
    would destroy it just as quietly. ``assume`` declares what unlabelled verdicts were measured
    on, for a record written before the label existed.
    """
    if not record.is_file():
        return
    try:
        stored = json.loads(record.read_text(encoding="utf-8"))
    except ValueError:
        return  # unreadable: the sweep rewrites it, there is nothing to mix
    # A missing label and an empty --backend are the same thing: nobody declared one.
    labels = {
        (verdict.get("backend") or assume or "")
        for verdict in stored.values()
        if isinstance(verdict, dict)
    }
    other = labels - {backend}
    if other:
        names = ", ".join(sorted(name or "an unlabelled backend" for name in other))
        raise SystemExit(
            f"{record} holds verdicts measured on {names}, this run measures "
            f"{backend or 'an unlabelled backend'}: give this run its own PILOT_RUN, or pass "
            "--assume-backend for a record written before the label existed"
        )


def carried_over(record: Path, resume: bool, backend: str, assume: str = "") -> dict:
    """Verdicts an earlier sweep proved, once the record's backend is known to match."""
    check_backend(record, backend, assume)
    stored = _recorded(record, resume)
    if assume:
        stored = {
            name: {**verdict, "backend": verdict.get("backend") or assume}
            for name, verdict in stored.items()
        }
    return stored


def _controls(mode: str, doc: dict, tasks: dict, out: Path, cache: Path, jobs: int,
              keep_images: bool = True, resume: bool = False, backend: str = "",
              assume_backend: str = "") -> int:  # fmt: skip
    """Admit a task by its controls: the empty patch must score 0, the reference patch 1.

    ``admit`` runs both on one pull, so a 30-task sweep needs one image at a time rather
    than all of them at once. Fixtures and the standalone runtime are fetched before the
    pool starts: two threads writing one cache entry would race, and a half-written
    verifier file grades nothing.
    """
    modes = ("empty", "reference") if mode == "admit" else (mode,)
    record = out / "controls" / f"{mode}.json"
    done = carried_over(record, resume, backend, assume_backend)
    order = [task for task in tasks.values() if task["id"] not in done]
    if done:
        print(f"{mode}: {len(done)} task(s) already recorded in {record}, {len(order)} to go"
              + (f" on {backend}" if backend else ""),
              flush=True)  # fmt: skip
    for task in order:
        fetch_fixtures(task, cache)
        if "reference" in modes:
            fetch_fixtures(task, cache, ("solution/gold.patch",))
    runtime = (
        portable_python(doc["portable_python"], cache.parent / "portable-python")
        if any(t["grader"].get("needs_portable_python") for t in order)
        else None
    )
    swift = tuple(doc.get("swift_test_exclusions", ()))
    results, written = dict(done), Lock()

    def record_verdict(task_id: str, verdict: dict) -> None:
        """Record each verdict as it lands, so an interrupted sweep stays resumable."""
        with written:
            results[task_id] = verdict
            write_record(record, results)

    def control(task: dict) -> dict:
        # Cheapest control first, and the only one the pinned image cannot answer.
        unreachable = source_available(task)
        if unreachable:
            verdict = {"source": unreachable, "admitted": False}
            if backend:
                verdict["backend"] = backend
            record_verdict(task["id"], verdict)
            print(f"{task['id']}: {unreachable}  CONTROL FAILED", flush=True)
            return verdict
        runner = runtime if task["grader"].get("needs_portable_python") else None
        # Only an image this sweep pulled is dropped again; one the host already had stays.
        pulled = not keep_images and not _image_present(task["grader"]["image"])
        rewards = {}
        for one in modes:
            target = (
                out / "controls" / (task["id"] if one == "empty" else f"{task['id']}.reference")
            )
            try:
                rewards[one] = grade(task, _control_patch(one, task, out, cache), target, cache,
                                     runner, swift)  # fmt: skip
            except (OSError, ValueError) as exc:
                rewards[one] = f"error: {exc}"
        if pulled:
            subprocess.run(["docker", "image", "rm", task["grader"]["image"]], capture_output=True)
        rewards["admitted"] = all(rewards[one] == WANT[one] for one in modes)
        if backend:  # which amd64 backend measured this verdict; absent means it was not declared
            rewards["backend"] = backend
        record_verdict(task["id"], rewards)
        print(f"{task['id']}: " + " ".join(f"{one}={rewards[one]}" for one in modes)
              + f" admitted={rewards['admitted']}"
              + ("" if rewards["admitted"] else "  CONTROL FAILED"), flush=True)  # fmt: skip
        return rewards

    pool(jobs, order, control)
    with written:  # the count the run prints is the list it wrote, not a second derivation
        admitted = write_record(record, results)
    failed = [name for name in results if name not in set(admitted)]
    print(f"{mode}: {len(admitted)}/{len(results)} as expected"
          + (f"; CONTROL FAILED: {', '.join(failed)}" if failed else ""))  # fmt: skip
    return 1 if failed else 0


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


def select(tasks: list[dict], only: str | None) -> list[dict]:
    """``only`` is a comma-separated id list; an id the task file does not hold is an error."""
    if not only:
        return tasks
    wanted = [name for name in only.split(",") if name]
    known = {task["id"] for task in tasks}
    missing = sorted(set(wanted) - known)
    if missing:
        raise SystemExit(f"--only: no such task in the task file: {', '.join(missing)}")
    return [task for task in tasks if task["id"] in set(wanted)]


def _result_jobs(results: Path, tasks: dict, agent_dir: Path, prefix: str) -> list[tuple]:
    """One (row, reason, patch) per result line; a refused row carries its reason and no patch."""
    jobs = []
    for line in read_nofollow(results).decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = line
        reason, patch = validate_row(row, tasks), None
        if not reason:
            try:
                patch = _host_path(row["patch"], agent_dir, prefix)
            except (ValueError, OSError) as exc:
                reason = f"patch refused: {exc}"
        jobs.append((row, reason, patch))
    return jobs


def _grade_results(args, doc: dict, tasks: dict, out: Path, cache: Path) -> int:
    agent_dir = out / "agent"
    results = Path(args.results) if args.results else agent_dir / "results.jsonl"
    jobs = _result_jobs(results, tasks, agent_dir, args.container_prefix)
    runnable = [job for job in jobs if not job[1]]
    for row, _, _ in runnable:  # serial: one cache entry per task, the pool must not race on it
        fetch_fixtures(tasks[row["task"]], cache)
    runtime = (
        portable_python(doc["portable_python"], cache.parent / "portable-python")
        if any(tasks[r["task"]]["grader"].get("needs_portable_python") for r, _, _ in runnable)
        else None
    )
    swift = tuple(doc.get("swift_test_exclusions", ()))

    def one(job: tuple) -> str:
        row, _, patch = job
        task, draw = tasks[row["task"]], int(str(row["draw"]))
        target = out / "grades" / row["arm"] / f"{row['task']}-d{draw}"
        runner = runtime if task["grader"].get("needs_portable_python") else None
        reward = grade(task, patch, target, cache, runner, swift)
        print(f"{row['arm']} {row['task']} d{draw}: reward={reward}", flush=True)
        return reward

    rewards = pool(args.jobs, runnable, one)
    graded, refused, index = out / "results.graded.jsonl", 0, 0
    with graded.open("w", encoding="utf-8") as fh:
        for row, reason, _ in jobs:
            if reason:
                refused += 1
                print(f"REFUSED: {reason}", file=sys.stderr)
                fh.write(json.dumps(refused_row(row, reason)) + "\n")
                continue
            fh.write(json.dumps(graded_row(row, rewards[index])) + "\n")
            index += 1
    print(f"graded results: {graded} ({refused} refused)")
    return 1 if refused else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="grade.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("mode", choices=("empty", "reference", "admit", "results", "ids"))
    parser.add_argument("--tasks", required=True)
    parser.add_argument(
        "--out", required=True, help="host output dir (mounted as /out in the agent container)"
    )
    parser.add_argument("--results", help="default: DIR/agent/results.jsonl")
    parser.add_argument("--container-prefix", default="/out")
    parser.add_argument("--jobs", type=int, default=4, help="patches graded at a time")
    parser.add_argument("--only", help="comma-separated task ids (default: every task in the file)")
    parser.add_argument("--backend", default="",
                        help="the host's amd64 emulation backend (rosetta, qemu, native); stored "
                             "with every verdict, and two of them never share one record")  # fmt: skip
    parser.add_argument("--assume-backend", default="",
                        help="what the record's unlabelled verdicts were measured on")  # fmt: skip
    parser.add_argument("--resume", action="store_true",
                        help="skip tasks the mode's record already holds a verdict for")  # fmt: skip
    parser.add_argument("--keep-images", action="store_true",
                        help="admit: keep the task images it pulled (default: drop them again)")  # fmt: skip
    args = parser.parse_args(argv)
    doc = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
    tasks = {t["id"]: t for t in select(doc["tasks"], args.only)}
    out, cache = Path(args.out).resolve(), Path(args.out).resolve() / "fixtures"
    if args.mode == "ids":  # read-only: no lock, no docker, no network
        if args.only:  # the run is started from this list; a narrowed one would shrink the run
            raise SystemExit("--only does not apply to ids: it prints the whole record")
        record = out / "controls" / "admit.json"
        stored = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}
        ids = admitted_ids(stored)
        missing = [name for name in ids if name not in tasks]
        if missing:
            raise SystemExit(f"{record} admits tasks the task file does not hold: {missing}")
        print(",".join(ids))
        return 0
    _lock = hold_output(out)  # noqa: F841 - held until the process exits
    if args.mode != "results":
        # Only the two-control sweep drops an image again: a single control is usually the
        # re-check of one task, and the next command would have to pull it a second time.
        keep = args.keep_images or args.mode != "admit"
        return _controls(args.mode, doc, tasks, out, cache, args.jobs, keep, args.resume,
                         args.backend, args.assume_backend)  # fmt: skip
    return _grade_results(args, doc, tasks, out, cache)


if __name__ == "__main__":
    sys.exit(main())
