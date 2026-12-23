#!/usr/bin/env python3
"""Run one task with an external model and accept it by facts, not by its report (AGR-190).

  mb-exec.py --model openai/gpt-6.3-astra --brief task.md --files 'src/a/**,test/a.test.ts' --check 'npm test -- a'
  mb-exec.py --model openai/gpt-6.3-astra --brief review.md --read-only

  --host pi|codex   default pi; pi takes provider/model, codex the bare model
  --thinking L      default high
  --dir TREE        working tree of the task, default the current one; use a worktree of its own: a file that a
                    neighbour changes meanwhile counts as this run's
  --files GLOBS     what the run may change, comma-separated, relative to TREE
  --check CMD       run by this command after the model, outside its sandbox
  --out DIR         keeps prompt.md, run.log, answer.md, check.log; default a new directory under TMPDIR
  --timeout SEC     default 3600

The level of the model (mb-guard-level.sh) decides what is required: light nothing, bounded --files, strict
--files, --check and a small task (brief up to 8 KB, up to 8 globs); strict also gets the build rules in its prompt.
Pi runs inside the macOS sandbox of `/mb team`: writes outside --files, to .git and to the bank fail in the
kernel. Codex runs in its own workspace sandbox. Afterwards the tree is compared with its state before the run.

Last stdout line, JSON: {verdict, level, changed, outside, check, status, answer, seconds}. verdict: OK, or the
first of FAILED (the run itself), COMMITTED (HEAD moved), OUTSIDE (a file off the list), NOTHING (a writer changed
nothing), CHECK_FAILED. Nothing is reverted here. Exit: 0 OK · 1 any other verdict · 2 bad input.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import mb_team_pi_login as pi_login  # noqa: E402
import mb_team_sandbox as sandbox  # noqa: E402
from mb_team_ext_usage import final_text  # noqa: E402
from mb_team_state import glob_match  # noqa: E402

STRICT_BRIEF = 8000  # characters
STRICT_GLOBS = 8
CHECK_TIMEOUT = 1800
READ_TOOLS = "read,grep,find,ls"
WRITE_TOOLS = "read,bash,edit,write,grep,find,ls"


class BadInput(Exception):
    pass


def git(tree: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", tree, *args], capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise BadInput(f"git {args[0]} in {tree}: {done.stderr.strip()}")
    return done.stdout


def _print(path: Path) -> str:
    """Identity of a file: mode and content; of a directory (a nested repository): its files' size and time."""
    try:
        if path.is_symlink():
            return "link " + os.readlink(path)
        if path.is_dir():
            files = sorted(p for p in path.rglob("*") if p.is_file())
            stats = [f"{p} {p.stat().st_size} {p.stat().st_mtime_ns}" for p in files]
            return hashlib.sha1("\n".join(stats).encode()).hexdigest()
        return f"{path.stat().st_mode:o} {hashlib.sha1(path.read_bytes()).hexdigest()}"
    except OSError:
        return "gone"


def _git_file(tree: str, name: str) -> str:
    return _print(Path(tree, git(tree, "rev-parse", "--git-path", name).strip()))


def snapshot(tree: str) -> dict:
    """HEAD, the trace of commits and switches, {path: identity} of every file that differs from HEAD, the same
    for ignored files (`.env`; ignored directories are caches and stay out), and what hides files from git."""
    state, ignored = {}, {}
    listing = git(
        tree, "status", "--porcelain=v1", "-z", "-uall", "--no-renames", "--ignored=matching"
    )
    for entry in filter(None, listing.split("\0")):
        path = entry[3:]
        if entry.startswith("!!"):
            if not path.endswith("/"):
                ignored[path] = _print(Path(tree, path))
        else:
            state[path] = _print(Path(tree, path))
    hidden = [
        ln for ln in git(tree, "ls-files", "-v").splitlines() if ln[:1].islower() or ln[:1] == "S"
    ]
    return {
        "head": git(tree, "rev-parse", "HEAD").strip(),
        "log": _git_file(tree, "logs/HEAD"),
        "files": state,
        "ignored": ignored,
        "hiding": (hidden, _git_file(tree, "info/exclude")),
    }


def touched(tree: str, before: dict, after: dict) -> list[str]:
    old, new = before["files"], after["files"]
    paths = {p for p in old.keys() | new.keys() if old.get(p) != new.get(p)}
    # An ignored file that was there before; a new one is a tool's cache.
    paths |= {p for p, was in before["ignored"].items() if after["ignored"].get(p) != was}
    if before["head"] != after["head"]:
        names = git(
            tree, "diff", "--name-only", "-z", "--no-renames", before["head"], after["head"]
        )
        paths |= set(filter(None, names.split("\0")))
    if before["hiding"] != after["hiding"]:
        paths.add(".git (files hidden from git)")
    return sorted(paths)


def level_of(model: str, bank: str) -> str:
    cmd = ["bash", str(SCRIPTS / "mb-guard-level.sh"), model, bank]
    return subprocess.run(
        cmd, capture_output=True, text=True, check=True, timeout=30
    ).stdout.strip()


def requirements(args, level: str, brief: str) -> None:
    if args.read_only:
        return
    if level != "light" and not args.files:
        raise BadInput(f"{args.model} is {level}: name the files it may change (--files)")
    if level != "strict":
        return
    if not args.check:
        raise BadInput(f"{args.model} is strict: give a check command (--check)")
    if len(brief) > STRICT_BRIEF or len(args.files) > STRICT_GLOBS:
        raise BadInput(
            f"{args.model} is strict: split the task (brief {len(brief)} of {STRICT_BRIEF} characters, "
            f"{len(args.files)} of {STRICT_GLOBS} globs)"
        )


def prompt(args, level: str, brief: str) -> str:
    if args.read_only:
        return f"{brief.rstrip()}\n\n## Limits\nRead only: change no file and run nothing that writes.\n"
    text = (
        f"{brief.rstrip()}\n\n## Limits\n"
        f"- Change only these files: {', '.join(args.files)}. A write elsewhere fails and the task is refused.\n"
        "- Do exactly this task. Put anything else you notice in the answer, do not fix it.\n"
        "- Do not commit, push, stash or switch branches.\n"
        "- Blocked or the task needs another file: stop and say which one and why.\n"
        "- End the answer with one line: STATUS: DONE or STATUS: BLOCKED — <reason>.\n"
    )
    if args.check:
        text += f"- After you finish, this check decides: `{args.check}`. Local services may be out of reach for you.\n"
    if level == "strict":
        text += "\n" + (SCRIPTS.parent / "rules" / "phases" / "build.md").read_text(
            encoding="utf-8"
        )
    return text


def launch_plan(args, tree: str, bank: str, tmp: str) -> tuple[list[str], dict]:
    env = {
        k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"
    }  # a login never turns into paid calls
    env |= {"TMPDIR": tmp + "/", "TMP": tmp, "TEMP": tmp}
    if args.host == "codex":
        mode = "read-only" if args.read_only else "workspace-write"
        effort = f"model_reasoning_effort={json.dumps(args.thinking)}"
        return ["codex", "exec", "--json", "-m", args.model.rsplit("/", 1)[-1], "-c", effort, "-C", tree,
                "-s", mode, "-"], env  # fmt: skip
    provider, _, model = args.model.partition("/")
    if not model:
        raise BadInput("pi needs --model provider/model")
    env["PI_CODING_AGENT_DIR"] = sandbox.agent_dir()
    argv = ["pi", "--mode", "json", "-p", "--provider", provider, "--model", model, "--thinking", args.thinking,
            "--tools", READ_TOOLS if args.read_only else WRITE_TOOLS, "--no-session", "--no-extensions", "--no-mcp",
            "--no-skills", "--no-prompt-templates"]  # fmt: skip
    confine: list[str] = []
    if sys.platform == "darwin" and os.access(sandbox.BACKEND, os.X_OK) and not args.no_sandbox:
        files = [] if args.read_only else args.files or ["**"]
        confine = sandbox.command(tree, files, None, bank or tree + "/.memory-bank", tmp)
    elif not args.read_only and not args.no_sandbox:
        raise BadInput(
            "no sandbox on this system: repeat with --no-sandbox to rely on the check after the run"
        )
    argv, at, env, wait = pi_login.plan(argv, env)
    if why := pi_login.ensure(argv[at], provider, model, env, tree, wait):
        raise BadInput(why)
    return [*confine, *argv], env


def execute(cmd: list[str], env: dict, tree: str, stdin: Path, log: Path, timeout: float) -> str:
    """Why the run failed, or ''. The whole process group ends with the time limit."""
    with stdin.open("rb") as fin, log.open("wb") as fout:
        try:
            proc = subprocess.Popen(
                cmd, stdin=fin, stdout=fout, stderr=subprocess.STDOUT, cwd=tree, env=env, start_new_session=True
            )  # fmt: skip
        except OSError as exc:
            return str(exc)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = f"time limit of {timeout:g} s"
        finally:
            with contextlib.suppress(OSError):  # helpers it left behind must not go on writing
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
    return "" if code == 0 else f"exit: {code}"


def run(args) -> dict:
    tree = os.path.realpath(git(args.dir, "rev-parse", "--show-toplevel").strip())
    bank = tree + "/.memory-bank" if os.path.isdir(tree + "/.memory-bank") else ""
    brief = Path(args.brief).read_text(encoding="utf-8")
    level = level_of(args.model, bank)
    requirements(args, level, brief)
    out = Path(args.out or tempfile.mkdtemp(prefix="mb-exec-"))
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    (out / "prompt.md").write_text(prompt(args, level, brief), encoding="utf-8")
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="mb-run-"))
    started = time.monotonic()
    try:
        cmd, env = launch_plan(args, tree, bank, tmp)
        before = snapshot(tree)
        failed = execute(cmd, env, tree, out / "prompt.md", out / "run.log", args.timeout)
        after = snapshot(tree)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log = (out / "run.log").read_text(encoding="utf-8", errors="replace")
    answer = final_text(log)
    (out / "answer.md").write_text(answer + "\n", encoding="utf-8")
    own = {out / name for name in ("prompt.md", "run.log", "answer.md", "check.log")}
    changed = [p for p in touched(tree, before, after) if Path(tree, p) not in own]
    globs = [] if args.read_only else args.files or ["**"]
    outside = [p for p in changed if not any(glob_match(g, p) for g in globs)]
    lines = [ln.strip().strip("*_`# ") for ln in answer.splitlines()]
    status = next((ln for ln in reversed(lines) if ln.upper().startswith("STATUS:")), "")[:300]
    if not failed and not answer:
        # The provider's own words (a used-up limit, a wrong key) instead of a bare "no answer".
        reasons = re.findall(r'"(?:errorMessage|message)":\s*("(?:[^"\\]|\\.)*")', log)
        failed = ("no answer: " + json.loads(reasons[-1]) if reasons else "no answer")[:300]
    if not failed and re.match(r"STATUS:\W*BLOCKED", status, re.I):
        failed = status
    if not failed and level == "strict" and not args.read_only and not status:
        failed = "no STATUS line in the answer"
    check = None
    if failed:
        verdict = "FAILED"
    elif (before["head"], before["log"]) != (after["head"], after["log"]):
        verdict = "COMMITTED"
    elif outside:
        verdict = "OUTSIDE"
    elif not changed and not args.read_only:
        verdict = "NOTHING"
    else:
        verdict = "OK"
        if args.check:
            why = execute(
                ["bash", "-o", "pipefail", "-c", args.check],
                dict(os.environ),
                tree,
                Path(os.devnull),
                out / "check.log",
                CHECK_TIMEOUT,
            )
            tail = (out / "check.log").read_text(encoding="utf-8", errors="replace")[-600:]
            check = {"command": args.check, "failed": why, "tail": tail}
            # The check runs the model's code outside the sandbox: look at the tree once more.
            late = [p for p in touched(tree, after, snapshot(tree)) if Path(tree, p) not in own]
            outside = [p for p in late if not any(glob_match(g, p) for g in globs)]
            verdict = "CHECK_FAILED" if why else "OUTSIDE" if outside else "OK"
    return {
        "verdict": verdict, "level": level, "changed": changed, "outside": outside, "check": check,
        "status": failed or status, "answer": str(out / "answer.md"), "seconds": round(time.monotonic() - started),
    }  # fmt: skip


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mb-exec.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--brief", required=True)
    parser.add_argument("--host", choices=("pi", "codex"), default="pi")
    parser.add_argument("--thinking", default="high")
    parser.add_argument("--dir", default=".")
    parser.add_argument(
        "--files", default="", type=lambda s: [g.strip() for g in s.split(",") if g.strip()]
    )
    parser.add_argument("--check", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--no-sandbox", action="store_true")
    args = parser.parse_args(argv)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"  # __pycache__ of the run or its check is nobody's edit
    args.files = args.files or []
    try:
        result = run(args)
    except (BadInput, ValueError, OSError) as exc:
        print(f"[mb-exec] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["verdict"] == "OK" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
