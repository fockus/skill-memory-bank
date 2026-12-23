#!/usr/bin/env python3
"""Port the Longtail-SWE roster of rhiever/superpowers-benchmark into this benchmark's task file.

    port_tasks.py --manifest <checkout>/data/tasks.json --commit <sha> [--out <dir>]

The upstream manifest is read as data (never executed). For every Longtail-SWE record it
writes one task in run.py's format and fetches the task's published statement from its
Harbor record, refusing any statement whose SHA-256 differs from the pinned one.

The 12 SWE-bench-Live records are not ported: grading them needs the pinned
microsoft/SWE-bench-Live evaluator and its answer-data split, a grader this repository does
not implement, and an ungradeable task in the roster would only invite paid runs whose
result cannot be scored. README.md records the exclusion.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

HARBOR = "https://hub.harborframework.com/api/tasks/longtail-swe/{id}/{rev}/files/instruction.md"
# The agent reads the repository and runs its own tooling; the task's own test command is not
# offered, the published verifier grades the patch afterwards (pilot/grade.py).
BASH_ALLOW = ("git status", "git diff", "ls", "find", "grep")
# The standalone runtime three R images need, pinned by the upstream manifest's digest.
PORTABLE_PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261201/"
    "cpython-3.12.16%2B20261201-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
)


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "skill-benchmark"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https host
        return response.read()


def statement(task: dict, out: Path) -> str:
    """Write the task's published instruction, refusing a payload the manifest does not pin."""
    rel = f"statements/{task['id']}.md"
    target = out / rel
    if (
        not target.is_file()
        or hashlib.sha256(target.read_bytes()).hexdigest() != task["instruction_sha256"]
    ):
        payload = fetch(HARBOR.format(id=task["id"], rev=task["harbor_task_revision"]))
        if hashlib.sha256(payload).hexdigest() != task["instruction_sha256"]:
            raise ValueError(
                f"{task['id']}: published instruction does not match the pinned digest"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return rel


def port(task: dict, out: Path) -> dict:
    return {
        "id": task["id"],
        "language": task["language"],
        "repo": f"https://github.com/{task['repo']}.git",
        "base_commit": task["base_commit"],
        "statement": statement(task, out),
        "bash_allow": list(BASH_ALLOW),
        "checks": [{"name": "longtail-verifier", "required": True}],
        "grader": {
            "suite": "longtail-swe",
            "image": task["image"],
            "workdir": task["workdir"],
            "harbor_task_revision": task["harbor_task_revision"],
            "instruction_sha256": task["instruction_sha256"],
            "needs_portable_python": bool(task["needs_portable_python"]),
            "source_license": task["source_license"],
        },
    }


def build(manifest: dict, commit: str, out: Path) -> dict:
    suite = manifest["longtail-swe"]
    return {
        "source": f"rhiever/superpowers-benchmark@{commit} data/tasks.json",
        "suites_not_ported": {
            "swe-bench-live": "graded only by the pinned microsoft/SWE-bench-Live evaluator"
            " and its answer-data split; no grader here (README.md § Task source)"
        },
        "portable_python": {
            "url": PORTABLE_PYTHON_URL,
            "release": suite["portable_python"]["release"],
            "archive_sha256": suite["portable_python"]["archive_sha256"],
        },
        "swift_test_exclusions": list(suite["additional_swift_test_exclusions"]),
        "tasks": [port(task, out) for task in suite["tasks"]],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="port_tasks.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--manifest", required=True, help="the upstream data/tasks.json")
    parser.add_argument("--commit", required=True, help="the upstream commit it was read from")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args(argv)
    out = Path(args.out).resolve()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    ported = build(manifest, args.commit, out)
    (out / "tasks.json").write_text(json.dumps(ported, indent=2) + "\n", encoding="utf-8")
    print(f"{len(ported['tasks'])} tasks -> {out / 'tasks.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
