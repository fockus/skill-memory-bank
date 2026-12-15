"""Fast-track review evidence: prompt for a fresh-context reviewer, report ingestion, the record.

The record is keyed by the diff digest (the tree digest of mb_evidence_store) so a later gate —
the fast-track check, or the full-track review policy — can reuse it for exactly this diff.
Blocking: severity blocker or major AND evidence (a run or a quoted code path). Unconfirmed
blocker/major findings and minor ones are reported as follow-ups.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

from mb_evidence_store import (
    EvidenceError,
    git,
    read_record,
    run_command,
    test_records,
    write_record,
)

MAX_ROUNDS = 2
BLOCKING = ("blocker", "major")

PROMPT = """# Independent review — fast track (round {round})

You review a change you did not write, in a fresh context. Judge the diff, not the author's intent.

- Repository: {top}
- Diff to review: {diff_file} ({scope})
- Tests recorded for this exact tree: {tests}
- Red proof: {red}

Read the diff, open the touched files, run what you need. Report only real defects in ordinary use.
Review correctness, not architecture: a small change follows the code around it (AGR-138).
A finding blocks only when its severity is `blocker` or `major` AND it carries `evidence`: either
`run: <command> -> <observed output>` or `code: <file>:<line> <quoted line>`. Anything else is a
follow-up. End your reply with exactly one JSON object:

{{"verdict": "APPROVED" | "CHANGES_REQUESTED",
  "issues": [{{"severity": "blocker|major|minor", "file": "<path>", "line": <n>,
              "message": "<what breaks and when>", "evidence": "<run: ... | code: ...>"}}]}}
"""


def _records(store: Path, prefix: str) -> list[dict]:
    found = (read_record(p) for p in store.glob(f"{prefix}-*.json"))
    return sorted((r for r in found if r), key=lambda r: r.get("at", ""))


def review_record(store: Path, digest: str) -> dict | None:
    return read_record(store / f"review-{digest}.json")


def _red_line(records: list[dict]) -> str:
    for rec in records:
        if rec.get("no_behavior_change"):
            return f"declared no behavior change: {rec['no_behavior_change']}"
        against = rec.get("against")
        if against:
            return (
                f"tests fail on base {against['base'][:12]} (rc={against['rc']})"
                if against["rc"] != 0
                else f"none: tests also pass on base {against['base'][:12]}"
            )
    return "none recorded"


def write_prompt(top: str, store: Path, digest: str, base: str, owner_ok: bool) -> Path:
    """Write the reviewer prompt for the current digest and mark the review pending."""
    earlier = [
        r
        for r in _records(store, "review")
        if r.get("base") == base and r["digest"] != digest and r.get("track") != "full"
    ]
    prev = earlier[-1] if earlier else None
    rnd = prev["round"] + 1 if prev else 1
    if rnd > MAX_ROUNDS and not owner_ok:
        raise EvidenceError(
            f"review round {rnd}: a third round needs the owner — ask them, then "
            'rerun with --owner-ok "<their words>"'
        )
    since = prev["digest"] if prev else base
    diff = git(top, "diff", since, digest)
    diff_file = store / f"review-{digest}.diff"
    diff_file.write_text(diff + "\n", encoding="utf-8")
    tests = [r for r in test_records(store, digest) if r.get("passed")]
    scope = (
        f"changes since round {prev['round']} (tree {since[:12]})"
        if prev
        else f"whole change vs {base[:12]}"
    )
    text = PROMPT.format(
        round=rnd,
        top=top,
        diff_file=diff_file,
        scope=scope,
        tests=", ".join(r["command"] for r in tests) or "none",
        red=_red_line(test_records(store, digest)),
    )
    prompt = store / f"review-{digest}.prompt.md"
    prompt.write_text(text, encoding="utf-8")
    write_record(
        store,
        f"pending-{digest}.json",
        {"kind": "pending", "digest": digest, "base": base, "round": rnd, "since": since},
    )
    return prompt


def _candidates(text: str):
    """Every JSON object in the text, including ones embedded in JSONL event strings."""
    decoder = json.JSONDecoder()
    stack = [text]
    while stack:
        chunk = stack.pop()
        i = chunk.find("{")
        while i != -1:
            try:
                obj, end = decoder.raw_decode(chunk, i)
            except ValueError:
                i = chunk.find("{", i + 1)
                continue
            if isinstance(obj, dict):
                yield obj
                stack.extend(v for v in obj.values() if isinstance(v, str) and "{" in v)
            i = chunk.find("{", end)


def parse_report(text: str) -> dict:
    found = None
    for obj in _candidates(text):
        if "verdict" in obj or "issues" in obj or obj.get("status") == "SKIPPED":
            found = obj
    if found is None:
        raise EvidenceError("reviewer report holds no JSON object with a verdict or issues")
    return found


def classify(report: dict) -> dict:
    if report.get("status") == "SKIPPED":
        return {"verdict": "skipped", "reason": str(report.get("reason", ""))}
    blocking, unconfirmed, followups = [], [], []
    for raw in report.get("issues") or []:
        if not isinstance(raw, dict):
            continue
        issue = {
            "severity": str(raw.get("severity", "minor")).lower(),
            "file": str(raw.get("file", "")),
            "line": raw.get("line") or 0,
            "message": str(raw.get("message") or raw.get("description") or ""),
            "evidence": str(raw.get("evidence") or "").strip(),
        }
        if issue["severity"] not in BLOCKING:
            followups.append(issue)
        elif issue["evidence"]:
            blocking.append(issue)
        else:
            unconfirmed.append(issue)
    return {
        "verdict": "blocking" if blocking else "pass",
        "blocking": blocking,
        "unconfirmed": unconfirmed,
        "followups": followups,
    }


def ingest(store: Path, digest: str, text: str, reviewer: str) -> dict:
    pending = read_record(store / f"pending-{digest}.json")
    if not pending:
        raise EvidenceError(
            "no review prompt for the current tree: the tree changed after "
            "`review --prompt`, or it was never run — run it again"
        )
    result = classify(parse_report(text))
    if result["verdict"] == "skipped":
        return result
    record = {
        "kind": "review",
        "digest": digest,
        "base": pending["base"],
        "round": pending["round"],
        "since": pending["since"],
        "reviewer": reviewer,
        **result,
    }
    write_record(store, f"review-{digest}.json", record)
    (store / f"pending-{digest}.json").unlink(missing_ok=True)
    return record


def external_config(skill_dir: Path, bank: str) -> dict:
    args = ["bash", str(skill_dir / "scripts" / "mb-reviewer-resolve.sh"), "--external"]
    proc = subprocess.run(
        args + (["--mb", bank] if bank else []), capture_output=True, text=True, timeout=60
    )
    try:
        cfg = json.loads(proc.stdout or "{}")
    except ValueError:
        return {}
    if proc.returncode != 0 or not cfg.get("command") or not cfg.get("max_rounds", 1):
        return {}
    if "codex" in cfg["command"]:  # the bundled default: usable only with a working codex CLI
        probe = subprocess.run(
            ["bash", str(skill_dir / "scripts" / "mb-work-codex-preflight.sh"), "--json"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        try:
            if not json.loads(probe.stdout or "{}").get("available"):
                return {}
        except ValueError:
            return {}
    return cfg


def run_external(cfg: dict, top: str, prompt: Path, timeout: int) -> str:
    out = prompt.with_suffix(".out")
    values = {
        "tree": top,
        "model": cfg.get("model", ""),
        "effort": cfg.get("effort", ""),
        "prompt": str(prompt),
        "out": str(out),
    }
    command = cfg["command"]
    for key, value in values.items():
        command = command.replace("{" + key + "}", shlex.quote(value))
    result = run_command(["bash", "-c", command], top, timeout)
    if result["timed_out"]:
        raise EvidenceError(f"external reviewer timed out after {timeout}s")
    return out.read_text(encoding="utf-8", errors="replace") if out.is_file() else result["stdout"]
