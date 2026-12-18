"""The tests related to a set of changed files, for the gates that decide in code (AGR-160).

`run(tree, files)` -> (refusals, notes). A selected test that could not run is a refusal, never a pass; only
"no test covers these files" is a note."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from mb_evidence_store import is_test_path

SCRIPTS = Path(__file__).resolve().parent


def _run(cmd: list[str], cwd: str) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=cwd)


def _is(known: str, failure: dict) -> bool:
    file, name = str(failure.get("file") or ""), str(failure.get("name") or "")
    if not file:  # bats and go report the name alone
        return bool(name) and (known == name or known.endswith(f"::{name}"))
    return bool(name) and known in (name, f"{file}::{name}", f"{Path(file).name}::{name}")


def run(tree: str, files: list[str], known_red: tuple[str, ...] = (), changed_only: bool = False) -> tuple[list[str], list[str]]:
    """(refusals, notes) of the tests related to the files.

    The runner starts nothing when they select over half of the suite (AGR-145); the run's own test files are
    still run then: their number is bound by the change, not by the suite. `known_red`: ids of tests that failed
    before the change; their failures are notes."""
    more = ["--allow-full"] if changed_only else []
    r = _run(["bash", str(SCRIPTS / "mb-test-run.sh"), "--dir", tree, "--files", ",".join(files), "--out", "json", *more], tree)
    try:
        out = json.loads(next(x for x in reversed(r.stdout.splitlines()) if x.startswith("{")))
    except (StopIteration, ValueError):
        return [f"tests: unreadable result (exit {r.returncode}): {r.stderr.strip()[:300]}"], []
    if out.get("tests_pass") is False:
        failures = out.get("failures") or []
        new = [f for f in failures if not any(_is(k, f) for k in known_red)]
        if new or not failures or out.get("runner_error") or len(failures) != out.get("tests_failed"):
            return [f"tests: {json.dumps(f, ensure_ascii=False)[:400]}" for f in new[:20]] or ["tests: failed"], []
        if not out.get("not_run"):
            return [], [f"known red before this change: {f.get('name')}" for f in failures]
    if out.get("not_run"):
        return [f"tests: selected but not run: {', '.join(map(str, out['not_run']))}"], []
    if out.get("tests_pass") is not True:
        own = [f for f in files if is_test_path(f) and (Path(tree) / f).is_file()]
        wide = "--allow-full" in str(out.get("reason"))
        if own and not changed_only and wide:
            red, notes = run(tree, own, known_red, changed_only=True)
            return red, notes or [f"only the {len(own)} changed test file(s) ran: {out['reason']}"]
        if wide:  # the change reaches over half of the suite and brings no test: only a recorded run proves it
            return _recorded(tree)
        return [], [f"no test ran: {out.get('reason') or 'none covers these files'}"]
    return [], []


def _recorded(tree: str) -> tuple[list[str], list[str]]:
    tool = str(SCRIPTS / "mb-evidence.py")
    if _run([sys.executable, tool, "--dir", tree, "check", "test"], tree).returncode == 0:
        return [], []
    return [f"tests: the change reaches over half of the suite and none ran; run `python3 {tool} test "
            "--changed-since HEAD --allow-full`, then repeat"], []
