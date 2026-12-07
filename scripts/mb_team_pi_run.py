#!/usr/bin/env python3
"""Trusted launcher of an external (Pi) role of a tiered MB Team track (MBPIPE-2).

Usage (the Workflow wrapper runs it; args carry no command):
  mb_team_pi_run.py --mb BANK --topic T --track ID --role executor|fix|verifier|review|verdict
                    --stem <reports/T/ID-review/…> [--section "Fix <start>-<tag>"]

The role comes from the bank's config (team.tiers of the track's tier), never from the caller: provider,
model, thinking, tools and `pi_command`, which must be ONE command (mb_pipeline_validate_tiers.pi_argv).
It runs as argv inside macOS sandbox-exec (mb_team_sandbox) with a private temp as TMPDIR; the launcher
opens STEM.prompt.md (stdin) and STEM.out.md (stdout) itself. A writer (executor/fix) needs the sandbox and
the track's globs; without either it is refused. A read-only role (verifier/review/verdict) runs confined
where the sandbox exists, else as before (the wrapper's tree-hash guard checks it).
A sandbox refusal the output reports (`denied`: a path outside the globs) ends a writer's run BLOCKED with
the paths appended to its report; the globs are never widened here. Otherwise a writer's run is accepted here (`accept`): exit 0, a non-empty final answer, a report changed by this run
whose new part ends in a STATUS line (fix: a new "<section>" heading with a STATUS line after it).
Anything else — and STATUS: BLOCKED — is booked `blocked` on the track by this command.
Every run leaves STEM.out.md.run.json {track, role, attempt, exit_code, sha256, format}: `verdict
--evidence` accepts an output only with a record of this track and the current `--begin` attempt.
Last stdout line: JSON {status, reason, exit_code}. Exit: 0 accepted / ran · 1 blocked or failed ·
2 bad input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_ext_usage as ext_usage  # noqa: E402
import mb_team_pi_login as pi_login  # noqa: E402
import mb_team_sandbox as sandbox  # noqa: E402
import mb_team_state as st  # noqa: E402
from mb_pipeline_validate_tiers import dropped, pi_argv  # noqa: E402
from mb_team_pi_accept import _refused, accept, denied  # noqa: E402,F401
from mb_team_state import TeamError  # noqa: E402
from mb_team_tiers import fill  # noqa: E402

ROLES = ("executor", "fix", "verifier", "review", "verdict")
WRITERS = ("executor", "fix")


def _role_spec(cfg: dict, track: dict, role: str) -> tuple[dict, str]:
    tier = track.get("tier")
    tiers = cfg.get("tiers") or {}
    level = (tiers.get("levels") or {}).get(tier) if tier else None
    if not isinstance(level, dict):
        raise TeamError(
            f"track {track['id']}: no tier; an external role runs only for a tiered track", 2
        )
    spec = level.get("review" if role == "verdict" else role)
    if dropped(spec) or not isinstance(spec, dict) or not spec.get("provider"):
        raise TeamError(f"track {track['id']}: the {role} of tier {tier} is not an external run", 2)
    if role == "verdict" and spec.get("verdict") is not True:
        raise TeamError(
            f"track {track['id']}: tier {tier} has a judge; its review gives no verdict", 2
        )
    return spec, str(tiers.get("pi_command") or "")


def _argv(template: str, spec: dict, tree: str) -> tuple[list[str], str]:
    try:
        head, _merge = pi_argv(template)  # stderr is always kept apart (_exec)
    except ValueError as exc:
        raise TeamError(f"team.tiers.pi_command: {exc}", 2) from exc
    if any(t.startswith("--agent-dir") for t in head):  # the launcher owns Pi's dir (PI_CODING_AGENT_DIR)
        raise TeamError("team.tiers.pi_command: --agent-dir is not supported; Pi's dir comes from the launcher", 2)
    tools = ",".join(str(spec.get("tools") or "").replace(",", " ").split())
    values = {
        "provider": spec["provider"],
        "model": spec["model"],
        "tree": tree,
        "thinking": spec.get("thinking") or "high",
        "tools": tools,
    }
    argv: list[str] = []
    for tok in head:
        argv += (["--tools", tools] if tools else []) if tok == "{tools}" else [fill(tok, values)]
    json_out = "--json" in argv or any(
        a == "--mode" and b == "json" for a, b in zip(argv, argv[1:], strict=False)
    )
    return argv, "json" if json_out else "text"


def _read(path: str | None) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace") if path else None
    except OSError:
        return None


def _review_dir(bank: str, topic: str, tid: str, stem: str) -> tuple[int, str]:
    """(fd of the track's review dir, the stem's base name). The dir is no symlink and lies in the bank; its
    artifacts are opened relative to this fd, so a link swapped in afterwards changes nothing."""
    rdir = os.path.join(bank, "reports", topic, f"{tid}-review")
    root = os.path.realpath(bank) + "/"
    real = os.path.realpath(rdir)
    linked = os.path.realpath(os.path.join(bank, "reports")) != root + "reports"  # reports/ itself a link
    if linked or os.path.islink(rdir) or not real.startswith(root) or os.path.realpath(os.path.dirname(stem)) != real:
        raise TeamError(f"--stem must lie in the track's review dir {rdir} (no symlink, inside the bank)", 2)
    try:
        fd = os.open(real, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise TeamError(f"{rdir}: {exc}", 2) from exc
    return fd, os.path.basename(stem)


def _new(dfd: int, name: str) -> int:
    """A fresh artifact in the review dir: O_EXCL|O_NOFOLLOW — an existing name (file or link) stops the run."""
    try:
        return os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dfd)
    except FileExistsError as exc:
        raise TeamError(f"{name} exists in the review dir: a run never reuses an artifact", 2) from exc


def _book_blocked(bank: str, topic: str, tid: str, reason: str) -> None:
    r = st.run(
        [
            "bash",
            st.script("mb-team.sh"),
            "--mb",
            bank,
            "--topic",
            topic,
            "track",
            "set",
            tid,
            "--status",
            "blocked",
            "--note",
            f"external run failed: {reason}"[:300],
        ]
    )
    if r.returncode != 0:
        raise TeamError(f"booking blocked failed: {r.stderr.strip()}", 1)


def run(bank: str, topic: str, tid: str, role: str, stem: str, section: str = "") -> dict:
    team = st.load(bank, topic)
    track = next((t for t in team["tracks"] if t["id"] == tid), None)
    if track is None:
        raise TeamError(f"unknown track '{tid}'", 2)
    spec, template = _role_spec(st.configs(bank)[2], track, role)
    tree = os.path.realpath(team["tree"])
    argv, fmt = _argv(template, spec, tree)
    dfd, base = _review_dir(bank, topic, tid, stem)
    try:
        try:
            fin = os.open(f"{base}.prompt.md", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=dfd)
        except OSError as exc:
            raise TeamError(f"{base}.prompt.md: no prompt file ({exc.strerror})", 2) from exc
        if not stat.S_ISREG(os.fstat(fin).st_mode):  # a FIFO or device would hang or feed the model anything
            os.close(fin)
            raise TeamError(f"{base}.prompt.md: not a regular file", 2)
        os.set_blocking(fin, True)
        with os.fdopen(fin, "rb") as prompt_f:
            return _launch(dfd, base, prompt_f, bank, track, role, section, tree, argv, fmt, spec)
    finally:
        os.close(dfd)


def _launch(dfd: int, base: str, prompt_f, bank: str, track: dict, role: str, section: str,
            tree: str, argv: list[str], fmt: str, spec: dict) -> dict:
    writer = role in WRITERS
    report = os.path.join(bank, track["report"]) if writer else None
    tool = sandbox.BACKEND if sys.platform == "darwin" and os.access(sandbox.BACKEND, os.X_OK) else None
    if writer and not tool:
        return _blocked("no sandbox here (macOS sandbox-exec): an external writer never runs unconfined")
    if writer and not track.get("files"):
        return _blocked("the track has no globs: a sandboxed writer needs Files")
    pi = sandbox.agent_dir()  # resolved ONCE: the profile, the login check and Pi get the very same path
    tmp = tempfile.mkdtemp(prefix="mb-pi-")
    try:
        try:  # one launch plan: Pi as one absolute path, one environment for the login check and the run
            argv, at, env, wait = pi_login.plan(argv, {**os.environ, **_private(tmp), "PI_CODING_AGENT_DIR": pi})
            pre = (sandbox.command(tree, track["files"] if writer else [], report, bank, tmp, pi_dir=pi)
                   if tool else [])
        except ValueError as exc:  # a command shape or path the plan cannot carry: never run it
            return _blocked(str(exc))
        why = pi_login.ensure(argv[at], spec["provider"], spec["model"], env, tree, wait)  # outside the sandbox
        if why:
            return _blocked(why)
        before = _read(report)
        fds: list[int] = []
        try:  # the process's own stderr goes to its own artifact, never into the model's answer
            for name in (f"{base}.out.md", f"{base}.out.md.run.json", f"{base}.err.txt"):
                fds.append(_new(dfd, name))
        except TeamError:
            for fd in fds:
                os.close(fd)
            raise
        out_fd, rec_fd, err_fd = fds
        code, data, err = _exec([*pre, *argv], prompt_f, out_fd, err_fd, tree, env)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    start = track.get("judge_start") or {}
    with os.fdopen(rec_fd, "w", encoding="utf-8") as rec:
        rec.write(json.dumps({
            "track": track["id"], "role": role,
            "attempt": start.get("attempt") if role == "verdict" else None,
            "exit_code": code, "sha256": hashlib.sha256(data).hexdigest(), "format": fmt}))
    text = data.decode("utf-8", errors="replace")
    stale = pi_login.inside_refresh(text, err)
    if stale:
        return {"status": "BLOCKED", "reason": stale, "exit_code": code}
    if not writer:
        return {"status": "RAN", "reason": "" if code == 0 else f"exit code {code}", "exit_code": code}
    # decisive: the exit code and what the PROCESS reported on stderr; a match in the model's own text
    # (a quoted test message, a tool result it read) is only a diagnostic
    refused = denied(err, tmp, tree)
    if refused:
        return {"status": "BLOCKED", "reason": _refused(report, refused), "exit_code": code}
    status, reason = accept(role, before, _read(report), code, ext_usage.final_text(text, fmt), section)
    return {"status": status, "reason": reason, "exit_code": code, "diagnostic": denied(text, tmp, tree)}


def _private(tmp: str) -> dict:
    """The run's temp (TMPDIR, TMP, TEMP) and the caches tools keep in HOME or the tree, which the sandbox
    closes: uv's cache moves under the private temp (removed after the run) and uv runs offline on the ready
    .venv without syncing (never the network, never a write to the tree or its lock file); pytest's cache
    plugin is off (the caller's options kept). The same for every role, writers included."""
    addopts = " ".join(filter(None, [os.environ.get("PYTEST_ADDOPTS", ""), "-p no:cacheprovider"]))
    return {"TMPDIR": tmp + "/", "TMP": tmp, "TEMP": tmp, "UV_CACHE_DIR": os.path.join(tmp, "uv-cache"),
            "UV_OFFLINE": "1", "UV_NO_SYNC": "1", "PYTEST_ADDOPTS": addopts}


def _blocked(reason: str) -> dict:
    return {"status": "BLOCKED", "reason": reason, "exit_code": None}


def _exec(cmd: list[str], prompt_f, out_fd: int, err_fd: int, tree: str, env: dict) -> tuple[int, bytes, str]:
    """(exit code, stdout bytes, stderr text) of one run into the fresh out/err artifacts. A template's
    `2>&1` is not honoured: stderr always stays apart from the model's answer."""
    with os.fdopen(out_fd, "w+b") as fout, os.fdopen(err_fd, "w+b") as ferr:
        try:
            code = subprocess.run(cmd, stdin=prompt_f, stdout=fout, stderr=ferr, cwd=tree, env=env).returncode
        except OSError as exc:  # the command itself is missing
            ferr.write(f"{exc}\n".encode())
            code = 127
        fout.seek(0)
        ferr.seek(0)
        data, err = fout.read(), ferr.read().decode("utf-8", errors="replace")
    sys.stderr.write(err)
    return code, data, err


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_pi_run.py")
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--track", required=True)
    parser.add_argument("--role", required=True, choices=ROLES)
    parser.add_argument("--stem", required=True)
    parser.add_argument("--section", default="", help="fix: the heading of its new report section")
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        if args.role == "fix" and not args.section:
            raise TeamError("--section is required for a fix", 2)
        res = run(bank, args.topic, args.track, args.role, args.stem, args.section)
        if res["status"] == "BLOCKED":
            _book_blocked(bank, args.topic, args.track, res["reason"])
    except TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code
    print(json.dumps(res))
    return 1 if res["status"] == "BLOCKED" or res["exit_code"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
