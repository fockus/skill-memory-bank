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
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_ext_usage as ext_usage  # noqa: E402
import mb_team_sandbox as sandbox  # noqa: E402
import mb_team_state as st  # noqa: E402
from mb_pipeline_validate_tiers import dropped, pi_argv  # noqa: E402
from mb_team_state import TeamError  # noqa: E402
from mb_team_tiers import fill  # noqa: E402

ROLES = ("executor", "fix", "verifier", "review", "verdict")
WRITERS = ("executor", "fix")
_STATUS = re.compile(r"^STATUS:\s*(DONE_WITH_CONCERNS|DONE|BLOCKED)\s*$")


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


def _argv(template: str, spec: dict, tree: str) -> tuple[list[str], bool, str]:
    try:
        head, merge = pi_argv(template)
    except ValueError as exc:
        raise TeamError(f"team.tiers.pi_command: {exc}", 2) from exc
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
    return argv, merge, "json" if json_out else "text"


def _read(path: str | None) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace") if path else None
    except OSError:
        return None


def accept(
    role: str, before: str | None, after: str | None, code: int, answer: str, section: str
) -> tuple[str, str]:
    """(DONE | DONE_WITH_CONCERNS | BLOCKED, reason) of a writer's run; reason "" when accepted."""
    if code != 0:
        return "BLOCKED", f"exit code {code}"
    if not answer.strip():
        return "BLOCKED", "empty answer"
    if after is None or after == before:
        return "BLOCKED", "no fresh report (missing or unchanged by this run)"
    new = after[len(before) :] if before and after.startswith(before) else after
    if role == "fix":
        heads = [i for i, ln in enumerate(new.splitlines()) if section and section in ln]
        if not heads:
            return "BLOCKED", f"no new '{section}' section in the report"
        new = "\n".join(new.splitlines()[heads[-1] :])
    found = [m.group(1) for ln in new.splitlines() if (m := _STATUS.match(ln.strip()))]
    if not found:
        return "BLOCKED", "no STATUS line in the new part of the report"
    return ("BLOCKED", f"{role} BLOCKED") if found[-1] == "BLOCKED" else (found[-1], "")


_DENIED = re.compile(
    r"EPERM: operation not permitted, \w+ '([^']+)'|^(?:.*?: )?([^:\n]+): Operation not permitted",
    re.M,
)


def denied(output: str, tmp: str, tree: str = "/") -> list[str]:
    """Paths the sandbox refused, as the run's output reports them (shell and Node errors; a relative one
    resolved against the tree); the temp is the run's own and never counts."""
    own = (tmp.rstrip("/") + "/", os.path.realpath(tmp).rstrip("/") + "/")
    out: list[str] = []
    for m in _DENIED.finditer(output):
        path = os.path.normpath(os.path.join(tree, (m.group(1) or m.group(2)).strip()))
        if path and not path.startswith(own) and path not in out:
            out.append(path)
    return out


def _refused(report: str, paths: list[str]) -> str:
    """A sandbox refusal ends the run BLOCKED, with the paths in the report; globs are never widened here."""
    reason = "sandbox refused access outside the track globs: " + ", ".join(paths)
    with open(report, "a", encoding="utf-8") as f:
        f.write(f"\n\n## Sandbox refusal\n{reason}\n(the orchestrator decides: `track set --add-files` "
                "or another track)\nSTATUS: BLOCKED\n")
    return reason


def _stem(bank: str, topic: str, tid: str, stem: str) -> str:
    rdir = os.path.realpath(os.path.join(bank, "reports", topic, f"{tid}-review"))
    if os.path.realpath(os.path.dirname(stem)) != rdir:
        raise TeamError(f"--stem must lie in the track's review dir {rdir}", 2)
    return os.path.join(rdir, os.path.basename(stem))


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
    argv, merge, fmt = _argv(template, spec, tree)
    stem = _stem(bank, topic, tid, stem)
    prompt, out = f"{stem}.prompt.md", f"{stem}.out.md"
    if not os.path.isfile(prompt):
        raise TeamError(f"{prompt}: no prompt file", 2)
    writer = role in WRITERS
    report = os.path.join(bank, track["report"]) if writer else None
    tool = (
        sandbox.BACKEND
        if sys.platform == "darwin" and os.access(sandbox.BACKEND, os.X_OK)
        else None
    )
    if writer and not tool:
        return {
            "status": "BLOCKED",
            "reason": "no sandbox here (macOS sandbox-exec): an external writer "
            "never runs unconfined",
            "exit_code": None,
        }
    if writer and not track.get("files"):
        return {
            "status": "BLOCKED",
            "reason": "the track has no globs: a sandboxed writer needs Files",
            "exit_code": None,
        }
    before = _read(report)
    tmp = tempfile.mkdtemp(prefix="mb-pi-")
    err = ""
    try:
        try:
            pre = sandbox.command(tree, track["files"] if writer else [], report, bank, tmp) if tool else []
        except ValueError as exc:  # a glob or path the profile cannot carry: never run without it
            return {"status": "BLOCKED", "reason": str(exc), "exit_code": None}
        with open(prompt, "rb") as fin, open(out, "wb") as fout:
            proc = subprocess.run(
                [*pre, *argv],
                stdin=fin,
                stdout=fout,
                cwd=tree,
                stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                env={**os.environ, "TMPDIR": tmp + "/"},
            )
        code = proc.returncode
        err = (proc.stderr or b"").decode("utf-8", errors="replace")
        sys.stderr.write(err)
    except OSError as exc:  # the command itself is missing
        code = 127
        Path(out).write_text(f"{exc}\n", encoding="utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    data = Path(out).read_bytes()
    start = track.get("judge_start") or {}
    Path(f"{out}.run.json").write_text(
        json.dumps(
            {
                "track": tid,
                "role": role,
                "attempt": start.get("attempt") if role == "verdict" else None,
                "exit_code": code,
                "sha256": hashlib.sha256(data).hexdigest(),
                "format": fmt,
            }
        ),
        encoding="utf-8",
    )
    if not writer:
        return {
            "status": "RAN",
            "reason": "" if code == 0 else f"exit code {code}",
            "exit_code": code,
        }
    text = data.decode("utf-8", errors="replace")
    refused = denied(text + "\n" + err, tmp, tree) if tool else []
    if refused:
        return {"status": "BLOCKED", "reason": _refused(report, refused), "exit_code": code}
    answer = ext_usage.final_text(text, fmt)
    status, reason = accept(role, before, _read(report), code, answer, section)
    return {"status": status, "reason": reason, "exit_code": code}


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
