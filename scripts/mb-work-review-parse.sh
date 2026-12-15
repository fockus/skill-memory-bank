#!/usr/bin/env bash
# mb-work-review-parse.sh — validate reviewer output for /mb work review-loop.
#
# Reads structured reviewer output from stdin, validates schema, and emits a
# normalized JSON document on stdout that the review-loop driver can consume.
#
# Usage:
#   mb-work-review-parse.sh [--lenient|--external] [--require-tests-blocker] < reviewer-output
#
# Schema (strict):
#   {
#     "verdict": "APPROVED" | "CHANGES_REQUESTED",
#     "counts": {"blocker": int, "major": int, "minor": int},   # all >= 0
#     "issues": [
#       {"severity": "blocker|major|minor",   # or "medium" (optional level)
#        "category": "...",
#        "file": "...",
#        "line": int,
#        "message": "...",
#        "fix": "...",        # optional
#        "evidence": "...",   # required for blocker/major (see Proof)
#        "dispute": "..."}    # optional, the implementer's reason
#     ]
#   }
#
# `medium` is optional (AGR-097): a report that uses it (a counts.medium key
# or a medium issue) gets counts.medium in the output; a report without it is
# normalized exactly as before, with no medium key.
#
# Proof (AGR-124): a blocker or major issue carries `evidence` — either
# `run: <command> -> <observed output>` or `code: <file>:<line> <quoted line>`.
# Without it the report is rejected (exit 1) and goes back to the reviewer,
# in strict and --external mode alike; minor/medium need none. `evidence` and
# an implementer's `dispute` (a reason given instead of a fix) are carried to
# the output for the lead or judge who decides the dispute.
#
# Cross-checks:
#   - verdict == CHANGES_REQUESTED requires len(issues) > 0
#   - verdict == APPROVED requires len(issues) == 0 and all counts == 0
#   - output counts are always recomputed from the validated issues
#
# Lenient mode (--lenient): if JSON parse fails, attempt Markdown fallback —
# regex `verdict:` and `counts:` lines, with empty issues list.
#
# External mode (--external): lenient normalization for cross-model reviewers
# (e.g. the codex-reviewer subagent contract, ~/.claude/agents/codex-reviewer.md).
# Implies --lenient's Markdown fallback, plus:
#   - top-level {"status":"SKIPPED","reason":...} passes through as
#     {"verdict":"SKIPPED","reason":...,"counts":{blocker:0,major:0,minor:0},
#     "issues":[]}, exit 0 — the parser never fabricates a verdict for a
#     skipped review.
#   - issue schema mapping: description->message, recommendation->fix,
#     severity "info" (or any value outside blocker|major|medium|minor)->"minor",
#     missing/invalid line->0.
#   - counts are always recomputed from the normalized issues — a cross-model
#     reviewer's self-reported counts are never trusted.
#   - an APPROVED verdict carrying non-empty issues is downgraded to
#     CHANGES_REQUESTED (stricter, never looser).
#
# --require-tests-blocker (opt-in safety net, reviewer-2.0 design.md §5
# "Reviewer obligation"; REQ-103): pass this ONLY when the caller already
# knows this item's touched-file tests were failing (e.g. mb-review.sh's
# payload carried a "## Auto-generated findings (MUST INCLUDE)" section).
# After normalization, if the issue list has no entry with
# category=="tests" AND severity=="blocker", the parser PREPENDS one
# (auto-generated, file="", line=0), sets verdict to CHANGES_REQUESTED,
# increments counts.blocker, and logs a one-line WARNING to stderr. This
# also fires when the review itself parsed as an external SKIPPED
# passthrough — a cross-model review that never ran must not let a red
# test slip through the gate either. Idempotent: a tests/blocker issue
# already present (severity not downgraded) is left untouched, never
# duplicated. Without this flag, output is byte-identical to today's
# behavior (REQ-105) — it is dead code unless explicitly requested.
#
# Exit codes:
#   0  valid, normalized JSON on stdout
#   1  schema/cross-check error (details on stderr)
#   2  usage error (empty stdin, --help)

set -eu

LENIENT=0
EXTERNAL=0
REQUIRE_TESTS_BLOCKER=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --lenient) LENIENT=1; shift ;;
    --external) EXTERNAL=1; shift ;;
    --require-tests-blocker) REQUIRE_TESTS_BLOCKER=1; shift ;;
    -h|--help) sed -n '2,79p' "$0" >&2; exit 0 ;;
    *) echo "[review-parse] unknown arg '$1'" >&2; exit 2 ;;
  esac
done

INPUT=$(cat -)
if [ -z "$INPUT" ]; then
  echo "[review-parse] empty stdin" >&2
  exit 2
fi

REVIEW_INPUT="$INPUT" LENIENT="$LENIENT" EXTERNAL="$EXTERNAL" \
REQUIRE_TESTS_BLOCKER="$REQUIRE_TESTS_BLOCKER" python3 - <<'PY'
import json
import os
import re
import sys

text = os.environ.get("REVIEW_INPUT", "")
lenient = os.environ.get("LENIENT") == "1"
external = os.environ.get("EXTERNAL") == "1"
require_tests_blocker = os.environ.get("REQUIRE_TESTS_BLOCKER") == "1"

AUTO_TESTS_BLOCKER_MESSAGE = (
    "auto-generated tests blocker restored; touched-file tests failing and "
    "the reviewer omitted the mandatory finding"
)
AUTO_TESTS_EVIDENCE = "run: touched-file tests (mb-test-runner evidence) -> failing"
# The proof a blocker or major carries (AGR-124): a run that shows the defect or
# a quoted code line on the traced path — the grammar of mb_evidence_review.py.
PROOF = re.compile(r"^(run|code):\s*\S")


SEVERITIES = ("blocker", "major", "medium", "minor")


def zero_counts(with_medium: bool) -> dict:
    return {k: 0 for k in SEVERITIES if with_medium or k != "medium"}


def uses_medium(counts, issues) -> bool:
    return (isinstance(counts, dict) and "medium" in counts) or any(
        isinstance(i, dict) and i.get("severity") == "medium" for i in issues)


def fail(msg: str) -> None:
    sys.stderr.write(f"[review-parse] {msg}\n")
    sys.exit(1)


def parse_markdown(s: str) -> dict | None:
    m_v = re.search(r"verdict\s*:\s*([A-Z_]+)", s)
    if not m_v:
        return None
    verdict = m_v.group(1)
    m_c = re.search(r"counts\s*:\s*\{([^}]*)\}", s)
    counts = zero_counts(bool(m_c and re.search(r"medium\s*:", m_c.group(1))))
    if m_c:
        for k in counts:
            mm = re.search(rf"{k}\s*:\s*(\d+)", m_c.group(1))
            if mm:
                counts[k] = int(mm.group(1))
    return {"verdict": verdict, "counts": counts, "issues": []}


def carry_proof(idx: int, raw: dict, item: dict) -> None:
    """Copy `evidence` and an implementer's `dispute` onto the item; a blocker
    or major without proof goes back to the reviewer (exit 1), never to the
    implementer. A failing touched-file test is its own run."""
    evidence = str(raw.get("evidence") or "").strip()
    if evidence:
        item["evidence"] = evidence
    dispute = str(raw.get("dispute") or "").strip()
    if dispute:
        item["dispute"] = dispute
    if item["severity"] not in ("blocker", "major") or PROOF.match(evidence):
        return
    if require_tests_blocker and item["severity"] == "blocker" and item["category"] == "tests":
        item["evidence"] = AUTO_TESTS_EVIDENCE
        return
    fail(
        f"issues[{idx}].evidence: a {item['severity']} needs proof — "
        "`run: <command> -> <observed output>` or `code: <file>:<line> <quoted line>`; "
        "the finding goes back to the reviewer"
    )


def has_tests_blocker(issues: list) -> bool:
    """True if `issues` already carries a category=="tests"/severity=="blocker"
    entry (REQ-103 "cannot drop" — a demoted severity or moved category does
    NOT count as present; the reviewer must not be allowed to soften it)."""
    return any(
        isinstance(i, dict) and i.get("category") == "tests" and i.get("severity") == "blocker"
        for i in issues
    )


def build_auto_tests_blocker() -> dict:
    return {
        "severity": "blocker",
        "category": "tests",
        "file": "",
        "line": 0,
        "message": AUTO_TESTS_BLOCKER_MESSAGE,
        "evidence": AUTO_TESTS_EVIDENCE,
    }


try:
    data = json.loads(text)
except json.JSONDecodeError as exc:
    if lenient or external:
        data = parse_markdown(text)
        if data is None:
            fail(f"JSON parse failed and Markdown fallback found no verdict: {exc}")
    else:
        fail(f"JSON parse error: {exc}")

if not isinstance(data, dict):
    fail("top-level must be an object")

if external and data.get("status") == "SKIPPED":
    reason = data.get("reason") or "cross-model review unavailable"
    if require_tests_blocker:
        # --require-tests-blocker is only ever passed when the caller already
        # knows this item's touched-file tests were failing. A review that
        # never ran (SKIPPED) had no chance to include the mandatory finding
        # either -- so the same safety net applies: restore the blocker,
        # force CHANGES_REQUESTED, never let a red test slip through a
        # skipped cross-model review (REQ-103).
        sys.stderr.write(
            "[review-parse] WARNING: tests blocker restored "
            f"(cross-model review SKIPPED: {reason})\n"
        )
        print(json.dumps({
            "verdict": "CHANGES_REQUESTED",
            "reason": reason,
            "counts": {"blocker": 1, "major": 0, "minor": 0},
            "issues": [build_auto_tests_blocker()],
        }, ensure_ascii=False))
        sys.exit(0)
    print(json.dumps({
        "verdict": "SKIPPED",
        "reason": reason,
        "counts": {"blocker": 0, "major": 0, "minor": 0},
        "issues": [],
    }, ensure_ascii=False))
    sys.exit(0)

verdict = data.get("verdict")
if verdict not in ("APPROVED", "CHANGES_REQUESTED"):
    fail(f"verdict: must be APPROVED or CHANGES_REQUESTED (got {verdict!r})")

issues = data.get("issues", [])
if not isinstance(issues, list):
    fail("issues: must be a list")

normalized_issues = []
if external:
    # Lenient normalization for cross-model reviewers (e.g. codex-reviewer):
    # map the alternate schema and never trust self-reported counts.
    for idx, raw in enumerate(issues):
        if not isinstance(raw, dict):
            fail(f"issues[{idx}]: must be an object")
        sev = raw.get("severity")
        if sev not in SEVERITIES:
            sev = "minor"
        message = raw.get("message") or raw.get("description") or ""
        line = raw.get("line")
        if not isinstance(line, int) or isinstance(line, bool) or line < 0:
            line = 0
        item = {
            "severity": sev,
            "category": raw.get("category") or "",
            "file": raw.get("file") or "",
            "line": line,
            "message": message,
        }
        fix = raw.get("fix") or raw.get("recommendation")
        if fix:
            item["fix"] = fix
        carry_proof(idx, raw, item)
        normalized_issues.append(item)

    normalized_counts = zero_counts(uses_medium(None, normalized_issues))
    for item in normalized_issues:
        normalized_counts[item["severity"]] += 1

    if verdict == "APPROVED" and normalized_issues:
        verdict = "CHANGES_REQUESTED"
    # Fix-cycle 1 MAJOR #2: under --require-tests-blocker, a fully-omitted
    # mandatory finding (verdict:CHANGES_REQUESTED, issues:[]) must be silently
    # RESTORED by the safety net below, not rejected here -- rejecting it burns
    # the review-loop's one bounded retry on exactly the failure mode the flag
    # exists to recover from. Without the flag, behavior is unchanged (REQ-105).
    if verdict == "CHANGES_REQUESTED" and not normalized_issues and not require_tests_blocker:
        fail("CHANGES_REQUESTED verdict requires non-empty issues list")
else:
    counts = data.get("counts")
    if not isinstance(counts, dict):
        fail("counts: must be an object")

    with_medium = uses_medium(counts, issues)
    normalized_counts = zero_counts(with_medium)
    for k in normalized_counts:
        if k in counts:
            v = counts[k]
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                fail(f"counts.{k}: must be int >= 0 (got {v!r})")
            normalized_counts[k] = v

    for idx, raw in enumerate(issues):
        if not isinstance(raw, dict):
            fail(f"issues[{idx}]: must be an object")
        sev = raw.get("severity")
        if sev not in SEVERITIES:
            fail(f"issues[{idx}].severity: must be blocker|major|medium|minor (got {sev!r})")
        for required in ("category", "file", "message"):
            if not raw.get(required):
                fail(f"issues[{idx}].{required}: required, missing or empty")
        line = raw.get("line")
        if not isinstance(line, int) or isinstance(line, bool) or line < 0:
            fail(f"issues[{idx}].line: must be int >= 0 (got {line!r})")
        item = {
            "severity": sev,
            "category": raw["category"],
            "file": raw["file"],
            "line": line,
            "message": raw["message"],
        }
        if raw.get("fix"):
            item["fix"] = raw["fix"]
        carry_proof(idx, raw, item)
        normalized_issues.append(item)

    # Fix-cycle 1 MAJOR #2: same restore-not-reject rule as the --external
    # branch above -- see its comment.
    if verdict == "CHANGES_REQUESTED" and len(normalized_issues) == 0 and not require_tests_blocker:
        fail("CHANGES_REQUESTED verdict requires non-empty issues list")

    if verdict == "APPROVED":
        if normalized_issues:
            fail("APPROVED verdict requires an empty issues list")
        nonzero = {k: v for k, v in normalized_counts.items() if v != 0}
        if nonzero:
            fail(f"APPROVED verdict requires zero counts (got {nonzero})")

    # Self-reported counts are only a consistency check for APPROVED above;
    # the gate reads counts, so they are always recomputed from the validated
    # issues — a reviewer cannot hide a listed blocker behind counts.blocker=0.
    normalized_counts = zero_counts(with_medium)
    for item in normalized_issues:
        normalized_counts[item["severity"]] += 1

# REQ-103 safety net (design.md §5 "Reviewer obligation") -- shared by both
# --external and strict-mode callers, applied once normalization/validation
# above has produced a final verdict/counts/issues. verdict is never
# "SKIPPED" here (that path already exited above); the check stays anyway so
# this stays correct if a future caller reaches this point with one.
# Idempotent: a tests/blocker issue already present short-circuits the `not`.
if require_tests_blocker and verdict != "SKIPPED" and not has_tests_blocker(normalized_issues):
    sys.stderr.write(
        "[review-parse] WARNING: reviewer output omitted the mandatory tests/blocker "
        "finding for failing touched-file tests -- restoring it and forcing "
        "CHANGES_REQUESTED\n"
    )
    normalized_issues = [build_auto_tests_blocker()] + normalized_issues
    normalized_counts["blocker"] += 1
    verdict = "CHANGES_REQUESTED"

print(json.dumps({
    "verdict": verdict,
    "counts": normalized_counts,
    "issues": normalized_issues,
}, ensure_ascii=False))
PY
