"""GitHub merge with a server-side compare against the tested pull request head."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from mb_evidence_store import FULL_SUITE, EvidenceError, cmd_key, read_record, run_command

SHA = re.compile(r"[0-9a-f]{40}")
REPO_PATH = re.compile(r"/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)")
PR_NUMBER = re.compile(r"[1-9][0-9]*")


def head_record(tree: str, head: str) -> str:
    return f"test-{tree}-{cmd_key(FULL_SUITE)}-{head}.json"


def _github(top: str, args: list[str], failure: str) -> dict:
    try:
        result = run_command(["gh", *args], top, 45)
    except OSError as exc:
        raise EvidenceError(f"{failure}: {exc}") from exc
    if result["rc"] != 0:
        detail = result["stderr"].strip() or result["stdout"].strip() or "timed out"
        raise EvidenceError(f"{failure}: {detail}")
    try:
        data = json.loads(result["stdout"])
    except ValueError as exc:
        raise EvidenceError(f"{failure}: invalid GitHub response") from exc
    if not isinstance(data, dict):
        raise EvidenceError(f"{failure}: invalid GitHub response")
    return data


def _pull_request(top: str, number: str) -> tuple[str, str, str]:
    if not PR_NUMBER.fullmatch(number):
        raise EvidenceError(
            "merge needs an explicit numeric pull request ID in the current GitHub repository"
        )
    failure = f"Cannot verify PR #{number}"
    data = _github(top, ["pr", "view", number, "--json", "headRefOid,url"], failure)
    head, url = data.get("headRefOid"), data.get("url")
    if not isinstance(head, str) or not SHA.fullmatch(head) or not isinstance(url, str):
        raise EvidenceError(f"{failure}: invalid head SHA or pull request URL")
    try:
        parsed = urlsplit(url)
        path = REPO_PATH.fullmatch(parsed.path)
        host = parsed.hostname
    except ValueError as exc:
        raise EvidenceError(f"{failure}: invalid pull request URL") from exc
    if (
        parsed.scheme != "https"
        or not host
        or not re.fullmatch(r"[a-z0-9.-]+", host)
        or parsed.netloc != host
        or not path
        or path[2] != number
        or parsed.query
        or parsed.fragment
    ):
        raise EvidenceError(f"{failure}: invalid pull request URL")
    return head, host, f"repos/{path[1]}/pulls/{path[2]}/merge"


def merge(top: str, receipts: Path, number: str, method: str, evidence_command: str) -> int:
    head, host, endpoint = _pull_request(top, number)
    suffix = f"-{cmd_key(FULL_SUITE)}-{head}.json"
    for path in receipts.glob(f"test-*{suffix}"):
        record = read_record(path)
        if (
            record
            and record.get("head") == head
            and record.get("command") == FULL_SUITE
            and record.get("passed") is True
        ):
            break
    else:
        sys.stderr.write(
            f"[evidence] PR #{number} head {head[:12]} has no passing full-suite record for that SHA. "
            f"Check out that exact commit with a clean code tree and run `{evidence_command} test --full`.\n"
        )
        return 1
    # GitHub compares sha atomically. Use a direct merge request, never queue or enable auto-merge.
    result = _github(
        top,
        [
            "api",
            "--hostname",
            host,
            "--method",
            "PUT",
            endpoint,
            "-f",
            f"sha={head}",
            "-f",
            f"merge_method={method}",
        ],
        f"PR #{number} merge request did not confirm a merge",
    )
    if result.get("merged") is not True:
        raise EvidenceError(
            f"PR #{number} was not merged: {result.get('message') or 'GitHub refused the merge'}"
        )
    print(f"Merged PR #{number} at verified head {head}.")
    return 0
