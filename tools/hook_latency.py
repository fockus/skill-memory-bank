#!/usr/bin/env python3
"""Latency of the Memory Bank hooks of settings/hooks.json, measured in a throwaway project and HOME.

Usage: hook_latency.py [--event PreToolUse|Stop] [--tool Bash] [--command "ls -la"] [--runs 15]

Each hook runs alone (median, p90), then all hooks of the event start together, the way Claude Code starts them:
that wall time is what one tool call or one stop waits for. The HOME is temporary (its hooks are a link to this
repository), so nothing is written to the real one. Run it on an idle machine.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def hooks(event: str, tool: str) -> list[str]:
    config = json.loads((ROOT / "settings" / "hooks.json").read_text(encoding="utf-8"))
    groups = config.get("hooks", config)[event]
    return [h["command"] for g in groups if not g.get("matcher") or re.fullmatch(g["matcher"], tool) for h in g["hooks"]]


def _name(command: str) -> str:
    found = re.findall(r"([\w-]+\.(?:sh|py))", command)
    return found[-1] if found else command[:40]


def _sandbox(tmp: Path) -> tuple[Path, dict]:
    home, repo = tmp / "home", tmp / "repo"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "hooks").symlink_to(ROOT / "hooks")  # the version in this tree, not the installed copies
    (home / ".claude" / "skills").symlink_to(Path.home() / ".claude" / "skills")
    (repo / ".memory-bank" / "plans").mkdir(parents=True)
    for name in ("status.md", "checklist.md", "roadmap.md", "progress.md"):
        (repo / ".memory-bank" / name).write_text(f"# {name}\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run([*git, *args], cwd=repo, check=True, capture_output=True)
    transcript = tmp / "transcript.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "hi"}}) + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MB_", "CLAUDE"))}
    env.update(HOME=str(home), CLAUDE_PROJECT_DIR=str(repo))
    return repo, env


def _start(command: str, repo: Path, env: dict) -> subprocess.Popen:
    return subprocess.Popen(["bash", "-c", command], cwd=repo, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _ms(samples: list[float]) -> str:
    ordered = sorted(samples)
    p90 = ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))]
    return f"{statistics.median(ordered) * 1000:6.0f} ms  p90 {p90 * 1000:6.0f} ms"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--event", default="PreToolUse")
    parser.add_argument("--tool", default="Bash")
    parser.add_argument("--command", default="ls -la")
    parser.add_argument("--runs", type=int, default=15)
    args = parser.parse_args(argv)
    commands = hooks(args.event, args.tool if args.event.endswith("ToolUse") else "")
    tmp = Path(tempfile.mkdtemp(prefix="mb-hook-latency-"))
    try:
        repo, env = _sandbox(tmp)
        payload = json.dumps({"hook_event_name": args.event, "session_id": "latency", "cwd": str(repo),
                              "transcript_path": str(tmp / "transcript.jsonl"), "tool_name": args.tool,
                              "tool_input": {"command": args.command}}).encode()
        for command in commands:
            samples = []
            for _ in range(args.runs):
                begin = time.perf_counter()
                _start(command, repo, env).communicate(payload)
                samples.append(time.perf_counter() - begin)
            print(f"{_name(command):<34} {_ms(samples)}")
        together = []
        for _ in range(args.runs):
            begin = time.perf_counter()
            running = [_start(command, repo, env) for command in commands]
            for process in running:
                with contextlib.suppress(BrokenPipeError):  # a hook may exit without reading its input
                    process.stdin.write(payload)
                    process.stdin.close()
            for process in running:
                process.wait()
            together.append(time.perf_counter() - begin)
        print(f"{f'all {len(commands)} started together':<34} {_ms(together)}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
