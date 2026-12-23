#!/usr/bin/env python3
"""Three-arm benchmark of the Memory Bank skill on coding tasks with machine checks.

    run.py estimate --tasks 3 --draws 1 --arms none,baseline,head          # no model calls
    run.py run --tasks tasks.json --arm none --model <id> --out r.jsonl --dry-run
    run.py run ... --sandbox container --yes                                # paid, inside a sandbox
    run.py run ... --phase prepare|agent                                    # split: seed online, agent offline
    run.py run ... --only a,b | --shard 2/4                                 # a subset of the task file
    run.py score r.jsonl [--json]

Arms (none / baseline / head) share model and prompt, each with its own HOME and
CLAUDE_CONFIG_DIR. A task is solved only when every required check ran and exited 0.
Task code is untrusted: tool allowlist instead of a permission bypass, a minimal
environment, and a real run only with --sandbox container|vm and --yes. The Pi backend holds no
credential: --model-proxy points the provider at a host proxy that adds it. Details: README.md.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scoring import ARMS, estimate, summarize  # noqa: E402

from agents import (  # noqa: E402
    BACKENDS,
    arm_env,
    claude_command,
    parse_report,
    pi_command,
    write_proxy_models,
)

SANDBOXES = ("container", "vm")
PROMPT_SUFFIX = (
    "\n\nResolve the task above in this repository. Work without asking questions and stop"
    " when the change is complete and its tests pass."
)


def select_tasks(tasks: list[dict], only: str | None, shard: str | None) -> list[dict]:
    """The subset this run owns: named ids, or every Nth task so shards cover the file exactly."""
    if only:
        wanted = {name for name in only.split(",") if name}
        missing = sorted(wanted - {task["id"] for task in tasks})
        if missing:
            raise SystemExit(f"--only: no such task in the task file: {', '.join(missing)}")
        tasks = [task for task in tasks if task["id"] in wanted]
    if shard:
        index, _, count = shard.partition("/")
        if not index.isdigit() or not count.isdigit() or not 1 <= int(index) <= int(count):
            raise SystemExit(f"--shard wants I/N with 1 <= I <= N, got {shard!r}")
        tasks = tasks[int(index) - 1 :: int(count)]
    return tasks


def is_solved(task: dict, results: list[dict]) -> bool:
    """True only if the task has required checks and each of them ran and exited 0."""
    required = [c["name"] for c in task.get("checks", []) if c.get("required", True)]
    passed = {r["name"] for r in results if r.get("exit") == 0}
    return bool(required) and all(name in passed for name in required)


def _sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def install_arm(arm: str, root: Path, skill_repo: Path, ref: str, backend: str = "claude") -> dict:
    """Create the arm's isolated home; for skill arms export `ref` and run install.sh into it."""
    home = root / arm / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = arm_env(home, backend=backend)
    if arm == "none":
        return env
    skill = root / arm / "skill"
    skill.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(
        ["git", "-C", str(skill_repo), "archive", ref], check=True, capture_output=True
    )
    subprocess.run(["tar", "-x", "-C", str(skill)], input=archive.stdout, check=True)
    client = ["--clients", "pi", "--with-extensions=pi"] if backend == "pi" else ["--clients", "claude-code"]
    _sh(["bash", str(skill / "install.sh"), "--non-interactive", *client], cwd=skill,
        env=arm_env(home, credential=False, backend=backend))  # fmt: skip
    return env


def _checkout(task: dict, tasks_dir: Path, workdir: Path, env: dict) -> str:
    """Base tree in a fresh one-commit repo: no remote and no later commit holding the answer."""
    repo = task["repo"]
    source = str((tasks_dir / repo).resolve()) if (tasks_dir / repo).exists() else repo
    git = ["git", "-C", str(workdir)]
    workdir.mkdir(parents=True)
    _sh([*git, "init", "--quiet"])
    _sh([*git, "fetch", "--quiet", "--depth", "1", source, task["base_commit"]])
    _sh([*git, "checkout", "--quiet", "--detach", "FETCH_HEAD"])
    shutil.rmtree(workdir / ".git")
    ident = ["-c", "user.name=benchmark", "-c", "user.email=benchmark@localhost"]
    _sh([*git, "init", "--quiet"])
    _sh([*git, "add", "-A"])
    _sh([*git, *ident, "commit", "--quiet", "--allow-empty", "-m", f"base {task['base_commit']}"])
    for cmd in task.get("setup", []):
        _sh(["bash", "-c", cmd], cwd=workdir, env=env)
    return _sh([*git, "rev-parse", "HEAD"]).stdout.strip()


def _run_checks(task: dict, workdir: Path, patch: Path, env: dict) -> list[dict]:
    results = []
    for check in task.get("checks", []):
        if "cmd" not in check:  # graded outside the agent's machine (pilot/grade.py)
            results.append({"name": check["name"], "required": check.get("required", True),
                            "exit": None, "external": True})  # fmt: skip
            continue
        cmd = check["cmd"].format(workdir=workdir, patch=patch, task=task["id"])
        try:
            proc = subprocess.run(["bash", "-c", cmd], cwd=workdir, env=env, capture_output=True,
                                  timeout=check.get("timeout", 1800))  # fmt: skip
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = None
        results.append(
            {"name": check["name"], "required": check.get("required", True), "exit": code}
        )
    return results


def _workdir(args, task: dict, draw: int) -> Path:
    return Path(args.work_root) / args.arm / f"{task['id']}-d{draw}"


def prepare_arm(args, tasks: list[dict], tasks_dir: Path) -> dict:
    """Install the arm and seed every checkout; no model call. Returns {"<task>-d<draw>": seed}.

    A task whose repository has gone is reported and left out rather than ending the run: one
    dead link used to cost a full restart of every arm. The agent phase skips what has no seed,
    so every arm skips the same tasks and the comparison stays on the ones that ran.
    """
    ref = {"baseline": args.baseline_ref, "head": args.head_ref}.get(args.arm, "")
    env = install_arm(args.arm, Path(args.work_root), Path(args.skill_repo), ref, args.backend)
    home = Path(env["HOME"])
    tool_env = arm_env(home, base=env, credential=False, backend=args.backend)  # no credential
    if args.backend == "pi":
        write_proxy_models(home, args.provider, args.model, args.model_proxy)
        # Pi installs the skill's packages (npm) at startup; do it now, the agent phase is offline.
        # Listing models also proves the provider resolves through the proxy models.json.
        online = {k: v for k, v in tool_env.items() if k != "PI_OFFLINE"}
        listed = _sh(["pi", "--list-models", args.model], env=online, cwd=home).stdout
        if args.model not in listed:
            raise SystemExit(f"pi does not list {args.model} with the proxy models.json:\n{listed}")
    seeds = {}
    for draw in range(1, args.draws + 1):
        for task in tasks:
            workdir = _workdir(args, task, draw)
            try:
                seeds[f"{task['id']}-d{draw}"] = _checkout(task, tasks_dir, workdir, tool_env)
            except subprocess.CalledProcessError as exc:
                shutil.rmtree(workdir, ignore_errors=True)  # a half-made clone blocks a retry
                why = (exc.stderr or exc.stdout or "").strip().splitlines()
                print(f"UNSEEDABLE {task['id']} d{draw} from {task['repo']}: "
                      f"{why[-1][:200] if why else 'git failed'}", file=sys.stderr)  # fmt: skip
    (Path(args.work_root) / args.arm / "prepared.json").write_text(json.dumps(seeds, indent=2))
    return seeds


def run_task(task: dict, args, env: dict, tasks_dir: Path, draw: int, seed: str) -> dict:
    workdir = _workdir(args, task, draw)
    home = Path(env["HOME"])
    tool_env = arm_env(home, base=env, credential=False, backend=args.backend)  # no credential
    prompt = (tasks_dir / task["statement"]).read_text(encoding="utf-8") + PROMPT_SUFFIX
    cmd, stdin = agent_invocation(args, task, home, prompt)
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=workdir, env=env, input=stdin, capture_output=True,
                              text=True, timeout=args.deadline_sec)  # fmt: skip
        stdout = proc.stdout
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
    wall = time.monotonic() - started
    (workdir.parent / f"{task['id']}-d{draw}.{args.backend}.out").write_text(stdout)
    report = parse_report(args.backend, stdout)
    patch = workdir.parent / f"{task['id']}-d{draw}.patch"
    _sh(["git", "-C", str(workdir), "add", "-A"])
    patch.write_text(
        _sh(["git", "-C", str(workdir), "diff", "--cached", seed]).stdout
    )
    checks = _run_checks(task, workdir, patch, tool_env)
    return {
        "task": task["id"], "arm": args.arm, "draw": draw, "model": args.model,
        "solved": is_solved(task, checks), "checks": checks, "wall_sec": round(wall, 1),
        "backend": args.backend, "cost_usd": report["cost_usd"], "tokens": report["tokens"],
        "turns": report["turns"], "agent_error": report["is_error"], "patch": str(patch),
    }  # fmt: skip


def agent_invocation(args, task: dict, home: Path, prompt: str) -> tuple[list[str], str | None]:
    """(argv, stdin): claude takes the prompt as an argument, pi on stdin."""
    if args.backend == "pi":
        sessions = Path(args.work_root) / args.arm / "sessions"
        return pi_command(args.arm, home, args.provider, args.model, args.thinking, sessions), prompt
    return claude_command(prompt, args.model, args.budget_usd, task.get("bash_allow", [])), None


def _cmd_run(args) -> int:
    tasks_path = Path(args.tasks)
    tasks = select_tasks(
        json.loads(tasks_path.read_text(encoding="utf-8"))["tasks"], args.only, args.shard
    )
    if args.dry_run:
        return _dry_run(args, tasks)
    if args.sandbox not in SANDBOXES:
        print("refusing to run: the agent executes third-party task code; run inside a container"
              " or VM and declare it with --sandbox container|vm (or use --dry-run)",
              file=sys.stderr)  # fmt: skip
        return 2
    if args.phase != "prepare" and not args.yes:
        print("run calls a model (API spend or subscription usage); pass --yes to start", file=sys.stderr)
        return 2
    if args.phase != "agent":
        if args.backend == "pi" and not args.model_proxy:
            print("the pi backend needs --model-proxy <base URL of the host model proxy>", file=sys.stderr)
            return 2
        if args.arm == "baseline" and not args.baseline_ref:
            print("the baseline arm needs --baseline-ref", file=sys.stderr)
            return 2
        seeds = prepare_arm(args, tasks, tasks_path.parent)
        if not seeds:
            print("no task could be seeded: every repository failed, see UNSEEDABLE above",
                  file=sys.stderr)  # fmt: skip
            return 2
        if args.phase == "prepare":
            return 0
    else:
        prepared = Path(args.work_root) / args.arm / "prepared.json"
        if not prepared.is_file():
            print(f"--phase agent needs {prepared}; run --phase prepare first", file=sys.stderr)
            return 2
        seeds = json.loads(prepared.read_text(encoding="utf-8"))
    env = arm_env(Path(args.work_root) / args.arm / "home", backend=args.backend)
    with open(args.out, "a", encoding="utf-8") as out:
        for draw in range(1, args.draws + 1):
            for task in tasks:
                seed = seeds.get(f"{task['id']}-d{draw}")
                if seed is None:  # prepare could not fetch its base tree; no row, loudly skipped
                    print(f"{args.arm} d{draw} {task['id']}: SKIPPED, never seeded", file=sys.stderr)
                    continue
                row = run_task(task, args, env, tasks_path.parent, draw, seed)
                out.write(json.dumps(row) + "\n")
                out.flush()
                print(f"{args.arm} d{draw} {task['id']}: solved={row['solved']} cost={row['cost_usd']} "
                      f"wall={row['wall_sec']}s")  # fmt: skip
    return 0


def _dry_run(args, tasks: list[dict]) -> int:
    home = Path(args.work_root) / args.arm / "home"
    print(f"# arm {args.arm} ({args.backend}): HOME={home} env keys: "
          f"{sorted(arm_env(home, backend=args.backend))}")  # fmt: skip
    if args.backend == "pi":
        print(f"# models.json: provider {args.provider} -> {args.model_proxy or '<--model-proxy>'}"
              " (placeholder key; the host proxy adds the credential)")  # fmt: skip
    for task in tasks:
        cmd, stdin = agent_invocation(args, task, home, f"<{task['statement']}>")
        print(f"# {task['id']}: seed {task['repo']} @ {task['base_commit']} as a one-commit repo")
        print(" ".join(cmd) + (f" < {task['statement']}" if stdin else ""))
        for check in task.get("checks", []):
            print(f"#   check {check['name']}: {check.get('cmd', '(external grader)')}")
    return 0


def _cmd_score(args) -> int:
    rows = [
        json.loads(line)
        for line in Path(args.results).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    summary = summarize(rows)
    if args.json:
        print(json.dumps(summary, indent=2))
        return 0
    print(
        f"{'arm':<9} {'tasks':>5} {'runs':>5} {'solved':>7} {'med $':>7} {'med min':>8} {'spread':>7}"
    )
    for s in summary:
        cost = "-" if s["median_cost_usd"] is None else f"{s['median_cost_usd']:.2f}"
        print(f"{s['arm']:<9} {s['tasks']:>5} {s['runs']:>5} {s['solve_rate']:>7.1%} {cost:>7} "
              f"{'-' if s['median_wall_sec'] is None else round(s['median_wall_sec'] / 60, 1):>8} "
              f"{s['draw_spread']:>7.1%}")  # fmt: skip
    return 0


def _cmd_estimate(args) -> int:
    arms = args.arms.split(",")
    est = estimate(args.tasks, args.draws, arms, {"none": args.cost_none, "skill": args.cost_skill},
                   {"none": args.sec_none, "skill": args.sec_skill})  # fmt: skip
    print(json.dumps({"tasks": args.tasks, "draws": args.draws, "arms": arms, **est}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run one arm (paid; needs --sandbox and --yes)")
    run.add_argument("--tasks", required=True)
    run.add_argument("--arm", choices=ARMS, required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--backend", choices=BACKENDS, default="claude")
    run.add_argument("--provider", default="openai", help="pi backend")
    run.add_argument("--thinking", default="high", help="pi backend")
    run.add_argument("--model-proxy", help="pi backend: base URL of the host model proxy")
    run.add_argument("--phase", choices=("all", "prepare", "agent"), default="all",
                     help="prepare: install and seed (no model call); agent: run the prepared arm")
    run.add_argument("--out", required=True)
    run.add_argument("--draws", type=int, default=1)
    run.add_argument("--only", help="comma-separated task ids (default: every task in the file)")
    run.add_argument("--shard", help="I/N: this run takes every Nth task starting at I")
    run.add_argument("--work-root", default="bench-work")
    run.add_argument("--skill-repo", default=str(Path(__file__).resolve().parents[2]))
    run.add_argument("--baseline-ref", default="")
    run.add_argument("--head-ref", default="HEAD")
    run.add_argument("--budget-usd", type=float, default=10.0)
    run.add_argument("--deadline-sec", type=int, default=3600)
    run.add_argument("--sandbox", choices=SANDBOXES, help="where the run is isolated (required)")
    run.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    run.add_argument("--yes", action="store_true")
    score = sub.add_parser("score", help="summarize a results file")
    score.add_argument("results")
    score.add_argument("--json", action="store_true")
    est = sub.add_parser("estimate", help="cost and time of a run plan (no model calls)")
    est.add_argument("--tasks", type=int, required=True)
    est.add_argument("--draws", type=int, default=1)
    est.add_argument("--arms", default=",".join(ARMS))
    est.add_argument("--cost-none", type=float, default=0.75)
    est.add_argument("--cost-skill", type=float, default=2.19)
    est.add_argument("--sec-none", type=float, default=417)
    est.add_argument("--sec-skill", type=float, default=887)
    args = parser.parse_args(argv)
    return {"run": _cmd_run, "score": _cmd_score, "estimate": _cmd_estimate}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
