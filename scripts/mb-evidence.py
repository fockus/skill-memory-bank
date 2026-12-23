#!/usr/bin/env python3
"""mb-evidence.py — evidence a tool records, not a claim (AGR-124/126).

  test [--full | --changed-since <ref> [--allow-full] | -- <command>...]
       [--against <ref> | --no-behavior-change "<why>"] [--fresh]
      Run the command (--full: the project's whole suite via mb-test-run.sh; --changed-since: the
      tests affected by the change since <ref>, the same runner) and record the result keyed by the
      working-tree digest and the command. A passing record for the same tree and command is reused
      instead of running again (--fresh forces a run); an affected run also accepts a passing
      full-suite record of the same tree; an affected set over half the suite runs nothing (the full
      suite runs before a release) unless --allow-full. --against reruns the same
      command on <ref> code plus this change's test files in a temporary worktree: exit 3 when no
      test fails there ("no failing test on base"). Exit: the command's own exit code.
  review            Cross-model reviewer configured → run it and record its verdict (exit 0 pass,
                    1 blocking). Otherwise write the prompt for a fresh-context mb-reviewer
                    subagent and exit 4 with its path.
  review --prompt   Write that prompt even when a cross-model reviewer exists.
  review --report <file> [--reviewer <name>]   Record the subagent's report for the current tree.
  check test [--full] | check review | check fast-track   exit 0 when the record exists for the
                    current tree (fast-track: a passing test record AND a non-blocking review).
  check publish [--rev <commit>] [--ask]   the push / PR gate for <commit> (default HEAD): exit 0
                    with a passing full-suite record of its tree; else by `publish_gate=` in
                    <bank>/.mb-config — block: exit 1; warn: exit 0 and one warning line;
                    block-without-ci: block without CI (CI_FILES), warn with CI. Unset: with --ask
                    exit 1 and the question for the agent, without it the default block (AGR-142).
  check commit      the commit gate of the current tree: exit 0 with a passing test record, or when only
                    documentation changed; else by `commit_gate=` in <bank>/.mb-config — observe (the
                    default): exit 0 and one warning line; block: exit 1; off: exit 0, silent (AGR-160).
  merge <PR number> (--merge | --rebase | --squash)
                    With merge_gate=block, require passing full-suite evidence for the current
                    GitHub PR head SHA and request a direct merge only if that SHA still matches.
  digest            Print the current tree digest.

Common: [--dir <repo>] [--mb <bank>]. Records: `git rev-parse --git-path mb-evidence`.
Limits: MB_EVIDENCE_TIMEOUT (test run, default 3600 s), MB_EVIDENCE_REVIEW_TIMEOUT (1800 s).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import mb_evidence_merge as github_merge  # noqa: E402
import mb_evidence_review as review  # noqa: E402
import mb_evidence_store as store  # noqa: E402

FULL = store.FULL_SUITE
# CI that runs the full suite, as repository-root globs: `publish_gate=block-without-ci` only
# warns when one exists (AGR-142).
CI_FILES = (
    ".github/workflows/*.yml",
    ".github/workflows/*.yaml",
    ".gitlab-ci.yml",
    ".circleci/config.yml",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
    "Jenkinsfile",
    ".buildkite",
    ".drone.yml",
    ".woodpecker.yml",
    ".woodpecker",
)
PUBLISH_MODES = ("block", "warn", "block-without-ci")  # <bank>/.mb-config publish_gate=
COMMIT_MODES = ("off", "observe", "block")  # <bank>/.mb-config commit_gate=
MERGE_MODES = ("off", "block")  # <bank>/.mb-config merge_gate=
DOC_SUFFIXES = (".md", ".rst")  # not .txt: requirements.txt and fixtures are inputs


def _ctx(args) -> tuple[str, Path, str]:
    top = store.repo_top(args.dir)
    if not top:
        raise store.EvidenceError(f"{args.dir} is not a git work tree: no evidence can be keyed")
    return top, store.store_dir(top), store.tree_digest(top, args.mb)


def _argv_for(args, root: str) -> list[str]:
    runner = ["bash", str(SCRIPTS / "mb-test-run.sh"), "--dir", root]
    if args.full:
        return [*runner, "--out", "json"]
    if args.changed_since:
        wide = ["--allow-full"] if args.allow_full else []
        return [*runner, "--changed-since", args.changed_since, *wide, "--out", "json"]
    return list(args.command)


def _passed(args, result: dict) -> bool:
    runner = args.full or args.changed_since
    return result["rc"] == 0 and (not runner or store.full_suite_verdict(result["stdout"]))


def _reusable(args, st: Path, tree: str, prior: dict | None) -> dict | None:
    """A passing record that answers this request without running anything."""
    if args.fresh:
        return None
    if prior and prior["passed"] and (not args.against or prior.get("against")):
        return prior
    if args.changed_since and not args.against:
        return _test_ok(st, tree, True)  # the full suite covers the affected tests
    return None


def cmd_test(args) -> int:
    if sum(map(bool, (args.full, args.changed_since, args.command))) != 1:
        raise store.EvidenceError("test needs one of --full, --changed-since <ref>, `-- <command>`")
    timeout = int(os.environ.get("MB_EVIDENCE_TIMEOUT", "3600"))
    top = store.repo_top(args.dir)
    cwd = os.path.abspath(args.dir)
    if not top:  # no git: run, report, record nothing
        result = store.run_command(_argv_for(args, cwd), cwd, timeout)
        sys.stdout.write(result["stdout"])
        sys.stderr.write(result["stderr"] + "[evidence] not a git work tree — nothing recorded\n")
        return result["rc"]
    top, st, tree = _ctx(args)
    if args.changed_since:
        # Keyed by the resolved commit, so `HEAD` and its sha name the same record.
        args.changed_since = store.git(
            top, "rev-parse", "--verify", f"{args.changed_since}^{{commit}}"
        )
        command = f"affected-since:{args.changed_since}"
    else:
        command = FULL if args.full else shlex.join(args.command)
    head = _merge_test_head(top, args.mb, tree) if args.full else ""
    name = (
        github_merge.head_record(tree, head)
        if head
        else f"test-{tree}-{store.cmd_key(command)}.json"
    )
    prior = store.read_record(st / name)
    wants_base = bool(args.against)
    reuse = _reusable(args, st, tree, prior)
    if reuse:
        sys.stdout.write(reuse["stdout_tail"])
        sys.stderr.write(
            f"[evidence] reused passing record for tree {tree[:12]}: {reuse['command']}\n"
        )
        return 3 if wants_base and reuse["against"]["rc"] == 0 else reuse["rc"]
    runner = args.full or args.changed_since
    result = store.run_command(_argv_for(args, top if runner else cwd), cwd, timeout)
    sys.stdout.write(result["stdout"])
    sys.stderr.write(result["stderr"])
    record = {
        "kind": "test",
        "tree": tree,
        "command": command,
        "rc": result["rc"],
        "passed": _passed(args, result),
        "timed_out": result["timed_out"],
        "duration_s": result["duration_s"],
        "stdout_tail": store.tail(result["stdout"]),
        "against": None,
        "no_behavior_change": args.no_behavior_change or None,
    }
    code = result["rc"]
    if head:
        record["head"] = head
        if store.head(top) != head or not store.code_tree_clean(top, args.mb):
            sys.stderr.write(
                "[evidence] HEAD or the code tree changed during the tests; no merge evidence.\n"
            )
            record["passed"] = False
            code = code or 1
    if wants_base and record["passed"]:
        rel_cwd = os.path.relpath(cwd, top)
        against = store.base_rerun(
            top, args.against, lambda root: _argv_for(args, root), rel_cwd, timeout, args.mb
        )
        if args.full or args.changed_since:
            against["rc"] = 0 if store.full_suite_verdict(against.pop("stdout_tail")) else 1
        record["against"] = against
        if against["rc"] == 0:
            sys.stderr.write(
                f"[evidence] --against {args.against}: no failing test on base — "
                "these tests do not detect the change\n"
            )
            code = 3
    store.write_record(st, name, record)
    return code


def cmd_review(args) -> int:
    top, st, tree = _ctx(args)
    if args.report:
        text = Path(args.report).read_text(encoding="utf-8", errors="replace")
        return _report(review.ingest(st, tree, text, args.reviewer))
    base = store.head(top)
    prompt = review.write_prompt(top, st, tree, base, bool(args.owner_ok))
    cfg = {} if args.prompt else review.external_config(SCRIPTS.parent, args.mb)
    if cfg:
        timeout = int(os.environ.get("MB_EVIDENCE_REVIEW_TIMEOUT", "1800"))
        text = review.run_external(cfg, top, prompt, timeout)
        outcome = review.ingest(st, tree, text, f"external:{cfg.get('model', '')}")
        if outcome["verdict"] != "skipped":
            return _report(outcome)
        sys.stderr.write(f"[evidence] cross-model review skipped: {outcome.get('reason', '')}\n")
    print(
        json.dumps(
            {
                "status": "dispatch_subagent",
                "agent": "mb-reviewer",
                "prompt": str(prompt),
                "next": "mb-evidence.py review --report <file with the reviewer's reply>",
            }
        )
    )
    return 4


def _report(record: dict) -> int:
    print(
        json.dumps(
            {
                k: record.get(k)
                for k in ("verdict", "round", "reviewer", "blocking", "unconfirmed", "followups")
            },
            indent=1,
        )
    )
    return 0 if record["verdict"] == "pass" else 1


def _test_ok(st: Path, tree: str, full: bool) -> dict | None:
    hits = [
        r
        for r in store.test_records(st, tree)
        if r["passed"] and (not full or r["command"] == FULL)
    ]
    return hits[-1] if hits else None


def cmd_check(args) -> int:
    if args.what == "publish":
        return _check_publish(args)
    if args.what == "commit":
        return _check_commit(args)
    if args.what == "merge-route":
        return _merge_route(args)
    top, st, tree = _ctx(args)
    test = _test_ok(st, tree, args.full) if args.what in ("test", "fast-track") else None
    rev = review.review_record(st, tree) if args.what in ("review", "fast-track") else None
    missing = []
    if args.what in ("test", "fast-track") and not test:
        missing.append("a passing `mb-evidence.py test` record for this tree")
    if args.what in ("review", "fast-track") and not (rev and rev["verdict"] == "pass"):
        missing.append(
            "a non-blocking review of this diff" + (" (last review blocks)" if rev else "")
        )
    print(
        json.dumps(
            {
                "digest": tree,
                "ok": not missing,
                "missing": missing,
                "test": test
                and {
                    "command": test["command"],
                    "against": test.get("against")
                    and {"base": test["against"]["base"], "rc": test["against"]["rc"]},
                    "no_behavior_change": test.get("no_behavior_change"),
                },
                "review": rev
                and {
                    "verdict": rev["verdict"],
                    "round": rev["round"],
                    "reviewer": rev["reviewer"],
                    "followups": len(rev["followups"]) + len(rev["unconfirmed"]),
                },
            },
            indent=1,
        )
    )
    return 0 if not missing else 1


def _has_ci(top: str) -> bool:
    root = Path(top)
    return any(next(root.glob(pattern), None) for pattern in CI_FILES)


def _gate_mode(
    top: str, bank: str, key: str, modes: tuple[str, ...], default: str
) -> tuple[str | None, Path]:
    """The project's saved mode of a gate (None = never chosen) and the .mb-config it lives in."""
    cfg = Path(bank or os.environ.get("MB_PATH") or Path(top) / ".memory-bank") / ".mb-config"
    try:
        lines = cfg.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, cfg
    values = [ln.split("=", 1)[1].strip() for ln in lines if ln.startswith(f"{key}=")]
    if not values:
        return None, cfg
    if values[-1] not in modes:
        sys.stderr.write(
            f"[evidence] invalid {key}={values[-1]!r} in {cfg} — using {default} "
            f"(allowed: {', '.join(modes)}).\n"
        )
        return default, cfg
    return values[-1], cfg


def _merge_enabled(top: str, bank: str) -> bool:
    mode, _ = _gate_mode(top, bank, "merge_gate", MERGE_MODES, "block")
    return mode == "block"


def _merge_test_head(top: str, bank: str, tree: str) -> str:
    if not _merge_enabled(top, bank):
        return ""
    head = store.git(top, "rev-parse", "--verify", "-q", "HEAD^{commit}", check=False)
    if head and store.code_tree_clean(top, bank) and store.tree_digest(top, bank, head) == tree:
        return head
    return ""


def _evidence_command(top: str, bank: str) -> str:
    command = ["python3", str(SCRIPTS / "mb-evidence.py"), "--dir", top]
    return shlex.join([*command, "--mb", bank] if bank else command)


def _merge_route(args) -> int:
    top = store.repo_top(args.dir)
    if not top or not _merge_enabled(top, args.mb):
        return 0
    sys.stderr.write(
        f"[evidence] merge_gate=block: use `{_evidence_command(top, args.mb)} merge PR_NUMBER --squash` "
        "(or --merge / --rebase) after explicit approval; direct GitHub merge was refused.\n"
    )
    return 1


def cmd_merge(args) -> int:
    top = store.repo_top(args.dir)
    if not top or not _merge_enabled(top, args.mb):
        raise store.EvidenceError("merge requires merge_gate=block in this project's Memory Bank")
    return github_merge.merge(
        top, store.store_dir(top), args.pr, args.method, _evidence_command(top, args.mb)
    )


def _check_commit(args) -> int:
    """The commit gate (AGR-160): a commit of changed code should follow a passing test of that tree."""
    top = store.repo_top(args.dir)
    if not top:
        raise store.EvidenceError(f"{args.dir} is not a git work tree")
    mode, _cfg = _gate_mode(top, args.mb, "commit_gate", COMMIT_MODES, "observe")
    mode = mode or "observe"
    if mode == "off":
        return 0
    status = store.git(top, "status", "--porcelain", "--untracked-files=all", "--no-renames")
    code = [
        p
        for p in (line[3:].strip('"') for line in status.splitlines())
        if not p.endswith(DOC_SUFFIXES) and not p.startswith(".memory-bank/")
    ]
    if not code or _test_ok(store.store_dir(top), store.tree_digest(top, args.mb), False):
        return 0
    runner = f"python3 {SCRIPTS / 'mb-evidence.py'} test --changed-since HEAD"
    sys.stderr.write(
        f"[evidence] no passing test record for this tree ({len(code)} changed code file(s), "
        f"commit_gate={mode}); run `{runner}`.\n"
    )
    return 1 if mode == "block" else 0


def _check_publish(args) -> int:
    """The push / PR gate (AGR-134, AGR-142). Exit 0: a passing full-suite record of the published
    tree, or a mode that lets it through with one warning line. Exit 1: refused — or, with --ask
    and no saved mode, the question for the agent."""
    top = store.repo_top(args.dir)
    if not top:
        raise store.EvidenceError(f"{args.dir} is not a git work tree")
    st = store.store_dir(top)  # no working-tree digest: the gate keys the published commit
    rev = store.git(top, "rev-parse", "--verify", f"{args.rev or 'HEAD'}^{{commit}}")
    tree = store.tree_digest(top, args.mb, rev)
    ok = bool(_test_ok(st, tree, True))
    ci = _has_ci(top)
    if ok:
        print(json.dumps({"rev": rev, "digest": tree, "ok": ok, "ci": ci, "mode": None}))
        return 0
    mode, cfg = _gate_mode(top, args.mb, "publish_gate", PUBLISH_MODES, "block")
    print(json.dumps({"rev": rev, "digest": tree, "ok": ok, "ci": ci, "mode": mode}))
    runner = f"python3 {SCRIPTS / 'mb-evidence.py'} test --full"
    setter = (
        f"MB_PATH={shlex.quote(str(cfg.parent))} bash {SCRIPTS / 'mb-config.sh'} set publish_gate"
    )
    if mode is None and args.ask:
        sys.stderr.write(
            "[evidence] The publish gate is not chosen for this project. Ask the user which mode it "
            "uses — block (the default): a push or PR needs a passing full-suite record of the "
            f"published tree (`{runner}`); warn: report the missing record and publish anyway; "
            "block-without-ci: block only when the project has no CI, warn otherwise. Save the "
            f"answer with `{setter} <block|warn|block-without-ci>`, then repeat this command.\n"
        )
        return 1
    if mode is None:
        sys.stderr.write(
            f"[evidence] no publish_gate chosen — applying the default block; change it with "
            f"`{setter} <block|warn|block-without-ci>`.\n"
        )
        mode = "block"
    if mode == "warn" or (mode == "block-without-ci" and ci):
        sys.stderr.write(
            f"[evidence] no full-suite record for this tree ({rev[:12]})"
            f"{', CI runs it' if ci else ''}; publishing anyway (publish_gate={mode}); "
            f"run `{runner}` before a release.\n"
        )
        return 0
    sys.stderr.write(
        f"[evidence] no passing full-suite record for commit {rev[:12]} "
        f"(publish_gate={mode}{', no CI' if not ci else ''}). Commit what you publish, then run "
        f"`{runner}` (an unchanged tree reuses its record) and publish again.\n"
    )
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mb-evidence.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--dir", default=".")
    parser.add_argument("--mb", default="")
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("test")
    t.add_argument("--full", action="store_true")
    t.add_argument("--changed-since", default="")
    t.add_argument("--fresh", action="store_true")
    t.add_argument("--allow-full", action="store_true")
    proof = t.add_mutually_exclusive_group()
    proof.add_argument("--against", default="")
    proof.add_argument("--no-behavior-change", default="")
    t.add_argument("command", nargs=argparse.REMAINDER)
    r = sub.add_parser("review")
    r.add_argument("--prompt", action="store_true")
    r.add_argument("--report", default="")
    r.add_argument("--reviewer", default="mb-reviewer")
    r.add_argument("--owner-ok", default="")
    c = sub.add_parser("check")
    c.add_argument(
        "what", choices=("test", "review", "fast-track", "publish", "commit", "merge-route")
    )
    c.add_argument("--full", action="store_true")
    c.add_argument("--rev", default="")
    c.add_argument("--ask", action="store_true")
    m = sub.add_parser("merge")
    m.add_argument("pr")
    methods = m.add_mutually_exclusive_group(required=True)
    for method in ("merge", "rebase", "squash"):
        methods.add_argument(f"--{method}", dest="method", action="store_const", const=method)
    sub.add_parser("digest")
    for p in (t, r, c, m):
        p.add_argument("--dir", default=argparse.SUPPRESS)
        p.add_argument("--mb", default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.cmd == "test" and args.command[:1] == ["--"]:
        args.command = args.command[1:]
    try:
        if args.cmd == "test":
            return cmd_test(args)
        if args.cmd == "review":
            return cmd_review(args)
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "merge":
            return cmd_merge(args)
        print(_ctx(args)[2])
        return 0
    except store.EvidenceError as exc:
        sys.stderr.write(f"[evidence] {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
