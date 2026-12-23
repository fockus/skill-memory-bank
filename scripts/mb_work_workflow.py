#!/usr/bin/env python3
"""The native `/mb work` run on Claude Code (workflows/mb-work.js, AGR-159): its args and the commands it runs.

Usage:
  mb_work_workflow.py args --mb <bank> [--target T]... [--range R] [--size S] [--tier T] [--workflow NAME]
                           [--resume] [--files a,b] [--budget TOK] [--notes TEXT]
      One JSON object for the Workflow tool's `args`. Each target is a lane (its own plan or spec); lanes run
      side by side, so their declared files must not overlap. Pending items only, grouped into waves.
      The steps come from pipeline.yaml (mb-workflow.sh, AGR-161): `--tier` and `--workflow` are what the user
      typed and win; `--size` is the caller's estimate and counts only while the project chose no pipeline of
      its own. `--files`: what a stopped run had changed, for the checks of this one. `route` says who runs them: `main` (the main session) or `workflow`.
  mb_work_workflow.py begin --mb <bank> [--tree DIR] --kind plan|spec --source <path> --item N --run-id ID [--topic T]
      Claim the item (mb-work-state.sh init under MB_WORK_PARALLEL).
  mb_work_workflow.py close --mb <bank> [--tree DIR] --item N --run-id ID --files a,b [--allow-protected] [--unchecked]
      mb-work-state.sh close under one lock: parallel items of a plan flip boxes of the same file. `--unchecked`
      remembers the files for the final checks, so a run that stops before them does not lose them.
  mb_work_workflow.py gate --mb <bank> [--tree DIR] --files a,b [--allow-protected]
      Protected paths, the rules check, the tests of the files and `team.checks`. `note:` lines are no refusal.
  mb_work_workflow.py settle --mb <bank> [--tree DIR] --item N --run-id ID --files a,b [--allow-protected]
      The gate, and only when it is green the close of the last item. Prints SETTLED GO | NO_GO | CLOSE_REFUSED.
  mb_work_workflow.py confirm --mb <bank> --run-id ID...
      Exit 0 when the bank holds every one of these items as closed: a GO is this record, not an agent's word.

A workflow script has no file or shell access, so `args` resolves everything and the agents run the rest. The main
session types `args` into the Workflow call, so the JSON stays small: the script builds the commands from it.
Exit: 0 ok · 1 refused (red gate, nothing pending, overlapping lanes) · 2 usage ·
3 the plan needs the script-driven loop (references/work-loop-reference.md) · 4 an item is open in another run.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_gate as rules_gate  # noqa: E402
import mb_touched_tests as touched_tests  # noqa: E402
import mb_work_items as items_mod  # noqa: E402
from mb_team_config import ConfigError, load_configs  # noqa: E402
from mb_work_args import build, csv_paths, ledger, parallel_env, tree_root, unchecked  # noqa: E402
from mb_work_stages import SIZES, Refused, proc, sh  # noqa: E402


def cmd_begin(args) -> int:
    source = os.path.abspath(args.source)
    # The category, not a path, makes the claim cover this item only (mb_work_claims.py).
    r = sh("mb-work-state.sh", "init", args.kind, str(args.item), "--run-id", args.run_id,
            "--source-path", source, "--source-topic", args.topic, "--mb", args.mb, env=parallel_env())
    sys.stderr.write(r.stderr)
    print(f"item {args.item} open in run {args.run_id}" if r.returncode == 0 else f"begin refused (exit {r.returncode})")
    return r.returncode


def _source_of(bank: str, run_id: str) -> str:
    state = json.loads((Path(bank) / ".work-state" / f"{run_id}.json").read_text(encoding="utf-8"))
    return os.path.realpath(state["source_path"])


def cmd_close(args, checked: bool = False) -> int:
    files = csv_paths(args.files)
    if not files:
        raise Refused("close needs the files this item touched", 2)
    if any(" " in f for f in files):
        raise Refused("a file name with a space cannot be passed to mb-work-state.sh close: close it by hand", 2)
    lock = Path(args.mb) / ".locks" / "work-close.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["close", str(args.item), "--run-id", args.run_id, "--files", " ".join(files), "--mb", args.mb]
    cmd += ["--allow-protected"] if args.allow_protected else []
    with lock.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        r = sh("mb-work-state.sh", *cmd, env=parallel_env())
        if r.returncode == 0 and (args.unchecked or checked):
            source = _source_of(args.mb, args.run_id)
            # A settle clears what it checked; a row another session added since its args stays for the next run.
            rows = [x for x in unchecked(args.mb) if not (checked and x["source"] == source and (
                x["item"] == args.item or set(x["files"]) <= set(files)))]
            rows += [] if checked else [{"source": source, "item": args.item, "files": files,
                                           "head": proc(["git", "rev-parse", "HEAD"]).stdout.strip()}]
            ledger(args.mb).write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    return r.returncode


def _notes(bank: str, run_id: str) -> Path:
    return Path(bank) / ".work-state" / f"{run_id}.notes"


def cmd_settle(args) -> int:
    """Gate and close in one process: the last item cannot be closed past a red gate."""
    red, notes = _gate(args)
    if _report(red, notes):
        print("SETTLED NO_GO")
        return 1
    rc = cmd_close(args, checked=True)
    if not rc:  # `confirm` repeats them: "no test ran" must not depend on the agent that relays this output
        _notes(args.mb, args.run_id).write_text("".join(f"note: {x}\n" for x in notes), encoding="utf-8")
    print("SETTLED CLOSE_REFUSED" if rc else "SETTLED GO")
    return rc


def cmd_confirm(args) -> int:
    still_open = []
    for run_id in args.run_id:
        try:
            state = json.loads((Path(args.mb) / ".work-state" / f"{run_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        if state.get("phase") != "done":
            still_open.append(run_id)
        elif _notes(args.mb, run_id).is_file():
            print(_notes(args.mb, run_id).read_text(encoding="utf-8"), end="")
    print(f"not closed in the bank: {', '.join(still_open)}" if still_open else "confirmed: every item is closed")
    return 1 if still_open else 0


def _gate(args) -> tuple[list[str], list[str]]:
    bank, tree, files = os.path.abspath(args.mb), tree_root(), csv_paths(args.files)
    if not files:
        raise Refused("gate: no files: an empty change is not a finished one")
    red: list[str] = []
    notes: list[str] = []
    protected = sh("mb-work-protected-check.sh", *files, "--mb", bank, cwd=tree)
    if protected.returncode:
        (notes if args.allow_protected else red).extend(
            f"protected: {x}" for x in protected.stderr.strip().splitlines() or ["check failed"])
    present = rules_gate._checked(tree, files)
    if present:
        head = proc(["git", "rev-parse", "HEAD"], cwd=tree).stdout.strip() or None
        found, advisory = rules_gate._rules_check({"tree": tree}, bank, present, head)
        red += [f"rules: {x}" for x in found]
        notes += [f"rules: {x}" for x in advisory]
    failed, quiet = touched_tests.run(tree, files)
    red, notes = red + failed, notes + quiet
    for check in load_configs(bank=bank)[2]["checks"]:
        r = proc(["bash", "-c", check], cwd=tree)
        if r.returncode:
            lines = (r.stdout + r.stderr).strip().splitlines()[-10:] or ["no output"]
            red += [f"check `{check}` exit {r.returncode}: {x}" for x in lines]
    return red, notes


def _report(red: list[str], notes: list[str]) -> int:
    for x in notes:
        print(f"note: {x}")
    for x in red:
        print(f"red: {x}")
    print("gate: red" if red else "gate: ok")
    return 1 if red else 0


def cmd_gate(args) -> int:
    return _report(*_gate(args))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("args")
    a.add_argument("--target", action="append", default=[])
    a.add_argument("--range", default="")
    a.add_argument("--size", choices=SIZES, default="")
    a.add_argument("--tier", choices=SIZES, default="")
    a.add_argument("--workflow", default="")
    a.add_argument("--resume", action="store_true")
    a.add_argument("--budget", type=int, default=0)
    a.add_argument("--notes", default="")
    a.add_argument("--files", default="")
    pause = a.add_mutually_exclusive_group()
    pause.add_argument("--step", action="store_true")
    pause.add_argument("--auto", action="store_true")
    b = sub.add_parser("begin")
    b.add_argument("--kind", choices=("plan", "spec"), required=True)
    b.add_argument("--source", required=True)
    b.add_argument("--topic", default="")
    c = sub.add_parser("close")
    c.add_argument("--unchecked", action="store_true")
    s = sub.add_parser("settle")
    s.set_defaults(unchecked=False)
    k = sub.add_parser("confirm")
    k.add_argument("--run-id", action="append", required=True)
    for p in (b, c, s):
        p.add_argument("--item", type=int, required=True)
        p.add_argument("--run-id", required=True)
    g = sub.add_parser("gate")
    for p in (c, g, s):
        p.add_argument("--files", required=True)
    for p in (a, c, g, s):
        p.add_argument("--allow-protected", action="store_true")
    for p in (a, b, c, g, s, k):
        p.add_argument("--mb", required=True)
        p.add_argument("--tree", default="")
    args = parser.parse_args(argv)
    args.mb = os.path.abspath(args.mb)
    try:
        if args.tree:  # an agent's shell may stand in another repository
            os.chdir(args.tree)
        if args.cmd == "args":
            print(json.dumps(build(args), ensure_ascii=False, separators=(",", ":")))
            return 0
        return {"begin": cmd_begin, "close": cmd_close, "gate": cmd_gate, "settle": cmd_settle,
                "confirm": cmd_confirm}[args.cmd](args)
    except (Refused, ConfigError, items_mod.MalformedTaskField) as exc:
        print(f"[mb-work] {exc}", file=sys.stderr)
        return getattr(exc, "code", 1)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
