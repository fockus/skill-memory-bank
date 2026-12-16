"""performance-simplification Stage 13 — base rules apply where they belong (AGR-138, AGR-139, AGR-140).

A new project gets the full base set, an existing codebase gets `existing` (match the code), a project
without a Memory Bank gets no architecture rule; project rule files win; `/plan` teaches one shape;
QA runs after the review by default.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from memory_bank_skill.key_rules import phase_lines, resolve_effective
from memory_bank_skill.quality import validate_architecture

REPO = Path(__file__).resolve().parents[2]
INIT = REPO / "scripts" / "mb-init-bank.sh"
HOOK = REPO / "hooks" / "mb-phase-context.sh"
ARCHITECTURE_LINES = ("Modular monolith:", "Clean Architecture:", "FSD (frontend):", "DDD folders:")
PRINCIPLES = ("SOLID:", "DRY:", "KISS:", "YAGNI:")


def _run(
    args: list[str], cwd: Path, home: Path, stdin: str = ""
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(home), "MB_PHASE_STATE_DIR": str(home / "phase-state")}
    env.pop("MB_PATH", None)
    proc = subprocess.run(
        args, cwd=cwd, env=env, input=stdin, capture_output=True, text=True, timeout=60, check=False
    )
    assert proc.returncode == 0, proc.stderr
    return proc


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    return path


def _init(project: Path, home: Path) -> tuple[str, dict]:
    out = _run(["bash", str(INIT)], project, home).stdout
    profile = json.loads(
        (project / ".memory-bank" / "rules-profile.json").read_text(encoding="utf-8")
    )
    return out, profile


def test_init_empty_repository_writes_the_full_base_set(tmp_path: Path, home: Path) -> None:
    project = tmp_path / "empty"
    project.mkdir()
    (project / "README.md").write_text("# new\n", encoding="utf-8")

    out, profile = _init(project, home)

    assert profile["architecture"] == ["modular-monolith", "clean", "fsd", "ddd"]
    assert "Rules profile: new project — full base set" in out
    assert "/mb rules set architecture" in out


def test_init_repository_with_code_writes_existing(tmp_path: Path, home: Path) -> None:
    project = tmp_path / "code"
    (project / "src").mkdir(parents=True)
    for name in ("a", "b", "c"):
        (project / "src" / f"{name}.py").write_text("x = 1\n", encoding="utf-8")
    (project / "docs").mkdir()
    (project / "docs" / "conf.py").write_text("x = 1\n", encoding="utf-8")

    out, profile = _init(project, home)

    assert profile["architecture"] == "existing"
    assert "Rules profile: existing code (3 source files)" in out


def test_init_keeps_a_saved_architecture(tmp_path: Path, home: Path) -> None:
    project = tmp_path / "saved"
    (project / ".memory-bank").mkdir(parents=True)
    saved = {"schema_version": 1, "scope": "project", "architecture": ["hexagonal"]}
    (project / ".memory-bank" / "rules-profile.json").write_text(
        json.dumps(saved), encoding="utf-8"
    )

    out, profile = _init(project, home)

    assert profile["architecture"] == ["hexagonal"]
    assert "your saved architecture is kept" in out


def test_existing_is_a_valid_architecture_with_a_one_liner() -> None:
    assert validate_architecture("existing") == []
    lines = phase_lines(resolve_effective(None, {"architecture": "existing"}))
    assert any(line.startswith("- Existing code: match its conventions") for line in lines)
    assert not any(a in line for line in lines for a in ARCHITECTURE_LINES)


def test_build_phase_without_a_bank_has_principles_and_no_architecture(
    tmp_path: Path, home: Path
) -> None:
    project = tmp_path / "nobank"
    project.mkdir()
    payload = {
        "session_id": "s",
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "cwd": str(project),
    }

    out = json.loads(_run(["bash", str(HOOK)], project, home, json.dumps(payload)).stdout)
    text = out["hookSpecificOutput"]["additionalContext"]

    assert all(p in text for p in PRINCIPLES)
    assert "Existing code: match its conventions" in text
    assert not any(a in text for a in ARCHITECTURE_LINES)
    assert "Modular monolith" not in text and "FSD" not in text and "DDD" not in text
    assert "Clean Architecture" not in text
    # A process rule is no architecture default: without a bank it still arrives (AGR-135).
    assert "No new documents" in text


def test_project_rules_md_wins_in_the_rendered_block(tmp_path: Path, home: Path) -> None:
    project = tmp_path / "project"
    (project / ".memory-bank").mkdir(parents=True)
    (project / "RULES.md").write_text(
        "# Rules\n\n- Architecture: hexagonal, no modules\n", encoding="utf-8"
    )

    block = _run(
        [
            "bash",
            str(REPO / "scripts" / "mb-rules.sh"),
            "render",
            "--target=project",
            "--mode=full",
            f"--project={project}",
        ],
        project,
        home,
    ).stdout

    assert "Modular monolith:" in block  # the default stays listed…
    assert (
        "Details: `RULES.md` — its lines win over the ones above." in block
    )  # …the project file wins


PLAN_CMD = REPO / "commands/plan.md"


def test_plan_command_is_short_and_names_phase_and_sprint_on_one_trigger_line() -> None:
    text = PLAN_CMD.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if re.search(r"phase|sprint", line, re.IGNORECASE)]

    assert PLAN_CMD.stat().st_size <= 5632
    assert len(lines) == 1
    assert (
        "several specs" in lines[0] and "references/templates.md` § Plan decomposition" in lines[0]
    )


def test_new_scaffold_dod_has_one_empty_criterion_line(tmp_path: Path, home: Path) -> None:
    project = tmp_path / "plan"
    (project / ".memory-bank" / "plans").mkdir(parents=True)

    path = (
        _run(
            [
                "bash",
                str(REPO / "scripts" / "mb-plan.sh"),
                "fix",
                "reload",
                "--tier",
                "small",
                str(project / ".memory-bank"),
            ],
            project,
            home,
        )
        .stdout.strip()
        .splitlines()[-1]
    )
    dod = (
        Path(path)
        .read_text(encoding="utf-8")
        .split("**DoD (Definition of Done):**", 1)[1]
        .split("---", 1)[0]
    )

    assert [line for line in dod.splitlines() if line.startswith("- [ ]")] == [
        "- [ ] <!-- concrete, measurable criterion (SMART) -->"
    ]


def test_default_qa_runs_after_review(tmp_path: Path, home: Path) -> None:
    bank = tmp_path / ".memory-bank"
    bank.mkdir()
    out = _run(
        [
            "bash",
            str(REPO / "scripts" / "mb-workflow.sh"),
            "--mb",
            str(bank),
            "--host",
            "claude-code",
            "--qa",
            "--json",
        ],
        tmp_path,
        home,
    ).stdout

    assert json.loads(out)["qa"]["position"] == "after_review"
