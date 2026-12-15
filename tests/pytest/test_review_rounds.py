"""Full-track review rounds, reuse, disputes and the checklist (performance-simplification Stage 10).

The review record is the Stage 7 evidence record (`review-<diff digest>.json`): round 1 sees the
whole diff and the requirements, a later round only the changes since the previous one plus the
earlier findings and the code they touch; an unchanged diff under unchanged requirements reuses its
record; an implementer's dispute travels with its finding to the lead or judge.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REVIEW = REPO_ROOT / "scripts" / "mb-review.sh"
ROUNDS = REPO_ROOT / "scripts" / "mb_review_rounds.py"
CHECKLIST = REPO_ROOT / "references" / "review-checklist.md"
FINDING = {
    "severity": "blocker",
    "category": "logic",
    "file": "a.py",
    "line": 2,
    "message": "the copy is deleted before it is written",
    "evidence": "code: a.py:2 value = 2",
}


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t")
    env["GIT_COMMITTER_EMAIL"] = "t@t"
    return env


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env=_env(),
        timeout=60,
    ).stdout.strip()


def _project(tmp_path: Path) -> tuple[Path, Path, Path]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.py").write_text("value = 1\nvalue = 1\nvalue = 1\n", encoding="utf-8")
    (repo / "b.py").write_text("other = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    bank = repo / ".memory-bank"
    (bank / "plans").mkdir(parents=True)
    plan = bank / "plans" / "p1.md"
    plan.write_text(
        f"---\nbaseline_commit: {base}\n---\n# Plan\n\n<!-- mb-stage:1 -->\n"
        "### Stage 1: Keep the copy\n\n- [ ] the copy survives\n",
        encoding="utf-8",
    )
    return repo, bank, plan


def _payload(repo: Path, bank: Path, plan: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            str(REVIEW),
            "--emit-payload",
            "--plan",
            str(plan),
            "--item",
            "1",
            "--mb",
            str(bank),
            *extra,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_env(),
        timeout=120,
    )


def _rounds(
    repo: Path, bank: Path, plan: Path, *args: str, stdin: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "python3",
            str(ROUNDS),
            args[0],
            "--dir",
            str(repo),
            "--mb",
            str(bank),
            "--plan",
            str(plan),
            "--item",
            "1",
            *args[1:],
        ],
        input=stdin,
        capture_output=True,
        text=True,
        env=_env(),
        timeout=120,
    )


def _record(repo: Path, bank: Path, plan: Path, issues: list[dict]) -> None:
    report = {
        "verdict": "CHANGES_REQUESTED" if issues else "APPROVED",
        "counts": {
            "blocker": sum(i["severity"] == "blocker" for i in issues),
            "major": 0,
            "minor": 0,
        },
        "issues": issues,
    }
    done = _rounds(
        repo, bank, plan, "record", "--reviewer", "mb-reviewer", stdin=json.dumps(report)
    )
    assert done.returncode == 0, done.stderr


def _section(payload: str, heading: str) -> str:
    start = payload.index(heading)
    end = payload.find("\n## ", start + len(heading))
    return payload[start : end if end != -1 else None]


def test_second_round_sees_only_changes_since_the_first_and_earlier_findings(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (repo / "a.py").write_text("value = 1\nvalue = 2\nvalue = 1\n", encoding="utf-8")
    first = _payload(repo, bank, plan)
    assert first.returncode == 0, first.stderr
    assert "value = 2" in _section(first.stdout, "## Diff")
    assert "## Earlier findings" not in first.stdout
    _record(repo, bank, plan, [FINDING])

    (repo / "b.py").write_text("other = 2\n", encoding="utf-8")
    second = _payload(repo, bank, plan)

    assert second.returncode == 0, second.stderr
    diff = _section(second.stdout, "## Diff")
    assert "other = 2" in diff
    assert "value = 2" not in diff
    earlier = _section(second.stdout, "## Earlier findings (round 1)")
    assert FINDING["message"] in earlier
    code = _section(second.stdout, "## Code the earlier findings touch")
    assert "a.py:2" in code and "value = 2" in code


def test_unchanged_diff_reuses_its_review_record(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (repo / "a.py").write_text("value = 1\nvalue = 2\nvalue = 1\n", encoding="utf-8")
    assert _payload(repo, bank, plan).returncode == 0
    _record(repo, bank, plan, [FINDING])

    again = _payload(repo, bank, plan)

    assert again.returncode == 3, again.stderr
    reused = json.loads(again.stdout)
    assert reused["verdict"] == "CHANGES_REQUESTED"
    assert reused["issues"][0]["message"] == FINDING["message"]
    assert "reused" in again.stderr


def test_changed_requirements_are_reviewed_again(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (repo / "a.py").write_text("value = 1\nvalue = 2\nvalue = 1\n", encoding="utf-8")
    assert _payload(repo, bank, plan).returncode == 0
    _record(repo, bank, plan, [])
    plan.write_text(
        plan.read_text(encoding="utf-8") + "- [ ] and a second criterion\n", encoding="utf-8"
    )

    assert _payload(repo, bank, plan).returncode == 0


def test_a_3000_line_diff_is_reviewed_whole(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (repo / "big.py").write_text(
        "".join(f"line_{n} = {n}\n" for n in range(3000)), encoding="utf-8"
    )
    _git(repo, "add", "big.py")

    result = _payload(repo, bank, plan)

    assert result.returncode == 0, result.stderr
    diff = _section(result.stdout, "## Diff")
    assert "+line_0 = 0" in diff and "+line_2999 = 2999" in diff


def test_disputed_finding_reaches_the_next_round_with_its_reason(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (repo / "a.py").write_text("value = 1\nvalue = 2\nvalue = 1\n", encoding="utf-8")
    assert _payload(repo, bank, plan).returncode == 0
    _record(repo, bank, plan, [FINDING])

    disputed = _rounds(
        repo,
        bank,
        plan,
        "dispute",
        "--file",
        "a.py",
        "--line",
        "2",
        "--reason",
        "REQ-004 allows it",
    )
    assert disputed.returncode == 0, disputed.stderr
    again = _payload(repo, bank, plan)
    assert again.returncode == 3
    assert json.loads(again.stdout)["issues"][0]["dispute"] == "REQ-004 allows it"

    (repo / "b.py").write_text("other = 2\n", encoding="utf-8")
    second = _payload(repo, bank, plan)
    assert "dispute: REQ-004 allows it" in _section(second.stdout, "## Earlier findings (round 1)")


def test_dispute_without_a_matching_finding_fails(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (repo / "a.py").write_text("value = 2\n", encoding="utf-8")
    assert _payload(repo, bank, plan).returncode == 0
    _record(repo, bank, plan, [FINDING])

    result = _rounds(
        repo, bank, plan, "dispute", "--file", "zzz.py", "--line", "9", "--reason", "x"
    )

    assert result.returncode == 2
    assert "no finding" in result.stderr


def _checklist_lines() -> list[str]:
    return [
        line for line in CHECKLIST.read_text(encoding="utf-8").splitlines() if line.startswith("- ")
    ]


def test_payload_carries_the_checklist_and_no_dropped_rubric_bullet(tmp_path):
    repo, bank, plan = _project(tmp_path)
    (bank / "review-checklist.md").write_text(
        "- Project-only class: a cache keyed by name only\n", encoding="utf-8"
    )
    rules = tmp_path / "rules.json"
    dod = tmp_path / "dod.md"
    resolved = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "scripts" / "mb-rules-resolve.sh"),
            "--repo",
            str(repo),
            "--mb",
            str(bank),
            "--json",
        ],
        capture_output=True,
        text=True,
        env=_env(),
        timeout=120,
    )
    assert resolved.returncode == 0, resolved.stderr
    rules.write_text(resolved.stdout, encoding="utf-8")
    rendered = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "mb-quality-dod.sh"), "--rules-json", str(rules)],
        capture_output=True,
        text=True,
        env=_env(),
        timeout=120,
    )
    assert rendered.returncode == 0, rendered.stderr
    dod.write_text(rendered.stdout, encoding="utf-8")

    result = _payload(repo, bank, plan, "--quality-dod", str(dod))

    assert result.returncode == 0, result.stderr
    section = _section(result.stdout, "## Review checklist")
    lines = _checklist_lines()
    assert len(lines) >= 10
    assert all(line in section for line in lines)
    assert "Project-only class: a cache keyed by name only" in section
    for dropped in (
        "Async where IO-bound",
        "No raw SQL string concat",
        "Imports complete, functions copy-paste ready",
    ):
        assert dropped not in result.stdout


def test_every_checklist_line_names_its_record():
    lines = _checklist_lines()
    assert len(lines) >= 10
    assert all("(recorded:" in line for line in lines), [
        ln for ln in lines if "(recorded:" not in ln
    ]
