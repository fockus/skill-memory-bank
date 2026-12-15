"""performance-simplification Stage 3 — rules and prompts fit the model.

Strong models get outcomes and constraints; method rules (TDD order, Contract-First, Clean
Architecture, numeric SOLID thresholds) reach weak models and projects that opted in.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from memory_bank_skill.key_rules import load_catalog, render_block, resolve_effective

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_FIRST = (
    "Contract-First and DIP apply only when a second implementation or an external boundary exists"
)


def _ids(resolved: dict) -> set[str]:
    return {r["id"] for r in resolved["rules"]}


def _class_ids(cls: str) -> set[str]:
    return {r["id"] for r in load_catalog()["rules"] if r["class"] == cls}


def test_default_render_has_no_project_or_advice_rule() -> None:
    rendered = _ids(resolve_effective(None, None))

    assert rendered & (_class_ids("project") | _class_ids("advice")) == set()
    assert _class_ids("constraint") <= rendered


def test_saved_selection_keeps_its_project_and_advice_rules() -> None:
    user = {
        "quality": {"tdd": "on", "principles": {"solid": "on"}},
        "architecture": "clean",
        "key_rules": {"enabled": ["contract-first"], "disabled": [], "custom": []},
    }

    rendered = _ids(resolve_effective(user, None))

    assert {"tdd", "solid", "architecture", "contract-first"} <= rendered


def test_stale_disable_of_a_constraint_does_not_break_the_render(tmp_path: Path) -> None:
    profile = tmp_path / "rules-profile.json"
    profile.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "scope": "user",
                "role": "backend",
                "stack": "generic",
                "key_rules": {"disabled": ["scoped-git"]},
            }
        )
    )
    proc = subprocess.run(
        [sys.executable, "-m", "memory_bank_skill.key_rules", "resolve", f"--user={profile}",
         f"--catalog={REPO_ROOT / 'rules' / 'key-rules.json'}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert "Scoped `git add`" in proc.stdout


def test_constraints_are_locked_and_classes_are_known() -> None:
    rules = load_catalog()["rules"]

    assert {r["class"] for r in rules} <= {"constraint", "outcome", "project", "advice"}
    assert all(r["locked"] and r["default"] for r in rules if r["class"] == "constraint")
    assert not any(
        r["default"] for r in rules if r["class"] in ("project", "advice") and "source" not in r
    )


def _render_project(project: Path, home: Path) -> str:
    env = {**os.environ, "HOME": str(home)}
    proc = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "scripts" / "mb-rules.sh"),
            "render",
            "--target=project",
            "--mode=full",
            f"--project={project}",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_rendered_block_has_no_code_context_line_on_unconfigured_index(tmp_path: Path) -> None:
    project = tmp_path / "repo"
    (project / ".memory-bank").mkdir(parents=True)
    (project / "main.py").write_text("def run():\n    return True\n")
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    subprocess.run(["git", "-C", str(project), "add", "main.py"], check=True)

    assert "code_context" not in _render_project(project, tmp_path / "home")


def test_rendered_block_names_code_context_when_the_index_is_ready() -> None:
    resolved = resolve_effective(None, None)

    assert "code_context" in render_block(resolved, "Details.", index="ready")
    assert "code_context" not in render_block(resolved, "Details.", index="unconfigured")


def test_contract_first_condition_reads_the_same_in_all_four_places() -> None:
    places = {
        "rules": load_catalog()["rules"],
        "core": (REPO_ROOT / "agents" / "mb-engineering-core.md").read_text(encoding="utf-8"),
        "strict": (REPO_ROOT / "agents" / "mb-discipline-strict.md").read_text(encoding="utf-8"),
        "rubric": (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8"),
    }
    places["rules"] = next(r["text"] for r in places["rules"] if r["id"] == "contract-first")

    assert [name for name, text in places.items() if CONTRACT_FIRST not in text] == []


def _debugger_identity_lines() -> list[str]:
    text = (REPO_ROOT / "agents" / "mb-debugger.md").read_text(encoding="utf-8")
    return [
        line.strip()
        for line in text.splitlines()
        if "IDENTITY" in line and re.match(r"\s*(echo|env|printenv|\[)", line)
    ]


def test_debugger_examples_never_print_the_identity_value() -> None:
    lines = _debugger_identity_lines()
    assert lines, "the multi-layer example lost its IDENTITY probes"
    proc = subprocess.run(
        ["bash", "-c", "\n".join(lines)],
        env={**os.environ, "IDENTITY": "secret"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert "secret" not in proc.stdout + proc.stderr
    assert "IDENTITY" in proc.stdout


@pytest.mark.parametrize("path", ["rules/CLAUDE-GLOBAL.md", "SKILL.md", "rules/RULES.md"])
def test_rag_offer_is_made_once_per_project(path: str) -> None:
    text = (REPO_ROOT / path).read_text(encoding="utf-8")

    assert "once per project" in text
    assert "once per user session" not in text
