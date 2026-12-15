"""proportional-effort Sprint 2 Stage 3a — instruction tone by model strength (AGR-068).

The engineering core is calm and gives reasons; the strict addendum (Iron Law, NEVER phrasings,
rationalization table) is a separate partial that `/mb work` appends for models matching
`pipeline.yaml: discipline.strict_models`.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS = REPO_ROOT / "agents"
WORK_PLAN = REPO_ROOT / "scripts" / "mb-work-plan.sh"
DEFAULT_PIPELINE = REPO_ROOT / "references" / "pipeline.default.yaml"


def test_core_has_no_rationalization_table_or_never() -> None:
    core = (AGENTS / "mb-engineering-core.md").read_text(encoding="utf-8")
    assert "Rationalization table" not in core
    assert "NEVER" not in core
    assert "Iron Law" not in core


def test_strict_partial_is_a_partial_carrying_the_iron_law() -> None:
    strict = (AGENTS / "mb-discipline-strict.md").read_text(encoding="utf-8")
    assert strict.splitlines()[1].strip() == "partial: true"
    assert "EVIDENCE BEFORE CLAIMS, ALWAYS." in strict
    assert "Rationalization table" in strict
    assert "Codex delivers the final response automatically" in strict
    assert "hosts that only notify on idle need `SendMessage` to the dispatcher" in strict


def test_work_md_appends_strict_partial_on_strict_discipline() -> None:
    work = (REPO_ROOT / "commands" / "work.md").read_text(encoding="utf-8")
    assert '"$SKILL_DIR"/agents/mb-discipline-strict.md' in work
    assert "discipline" in work


def test_default_pipeline_lists_strict_models() -> None:
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load(DEFAULT_PIPELINE.read_text(encoding="utf-8"))
    patterns = cfg["discipline"]["strict_models"]
    assert any("haiku" in p for p in patterns)
    assert all(isinstance(p, str) and p for p in patterns)


def test_default_pipeline_with_discipline_still_validates() -> None:
    r = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "mb-pipeline-validate.sh"), str(DEFAULT_PIPELINE)],
        capture_output=True, text=True, check=False,
    )
    assert r.returncode == 0, r.stderr


def _bank_with_plan(tmp_path: Path, pipeline: str) -> tuple[Path, Path]:
    mb = tmp_path / ".memory-bank"
    (mb / "plans" / "done").mkdir(parents=True)
    (mb / "specs").mkdir()
    (mb / "checklist.md").write_text("# Checklist\n", encoding="utf-8")
    (mb / "roadmap.md").write_text(
        "# Roadmap\n\n<!-- mb-active-plans -->\n<!-- /mb-active-plans -->\n", encoding="utf-8")
    (mb / "pipeline.yaml").write_text(pipeline, encoding="utf-8")
    plan = mb / "plans" / "p.md"
    plan.write_text(
        "---\ntype: feature\ntopic: foo\nstatus: in-progress\n---\n\n# Plan\n\n"
        "<!-- mb-stage:1 -->\n## Stage 1: do A\n\n- ⬜ DoD bit\n", encoding="utf-8")
    return mb, plan


def _pipeline(model: str, discipline: str = "") -> str:
    return f"version: 1\nroles:\n  developer: {{ agent: mb-developer, model: {model} }}\n" + discipline


def _discipline(mb: Path, plan: Path) -> str:
    r = subprocess.run(["bash", str(WORK_PLAN), "--target", str(plan), "--mb", str(mb)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    item = json.loads(r.stdout.strip().splitlines()[0])
    return item["discipline"]


@pytest.mark.parametrize(
    ("model", "expected"),
    [("haiku", "strict"), ("claude-haiku-4-5", "strict"), ("gpt-5-mini", "strict"),
     ("ollama/qwen2.5-coder", "strict"), ("opus", "calm"), ("sonnet", "calm")],
)
def test_work_plan_discipline_follows_model(tmp_path: Path, model: str, expected: str) -> None:
    mb, plan = _bank_with_plan(tmp_path, _pipeline(model))
    assert _discipline(mb, plan) == expected


_METHOD_HEADING = re.compile(r"^#+ .*(TDD|Contract-First|Clean Architecture)", re.MULTILINE)


def _dispatch_prompt(discipline: str) -> str:
    # commands/work.md step 5: the composed agent carries the core; strict appends the addendum.
    prompt = (AGENTS / "mb-engineering-core.md").read_text(encoding="utf-8")
    if discipline == "strict":
        prompt += (AGENTS / "mb-discipline-strict.md").read_text(encoding="utf-8")
    return prompt


def test_dispatch_for_opus_has_no_method_sections_and_haiku_has_all(tmp_path: Path) -> None:
    sections = {}
    for model in ("opus", "claude-haiku-4-5"):
        mb, plan = _bank_with_plan(tmp_path / model, _pipeline(model))
        prompt = _dispatch_prompt(_discipline(mb, plan))
        sections[model] = {m.group(1) for m in _METHOD_HEADING.finditer(prompt)}

    assert sections["opus"] == set()
    assert sections["claude-haiku-4-5"] == {"TDD", "Contract-First", "Clean Architecture"}


def _item(mb: Path, plan: Path) -> dict:
    r = subprocess.run(["bash", str(WORK_PLAN), "--target", str(plan), "--mb", str(mb)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[0])


def test_dispatch_for_opus_carries_the_autonomy_contract_and_haiku_does_not(tmp_path: Path) -> None:
    # AGR-126: a strong model owns the method; a strict model gets the strict addendum instead.
    items = {}
    for model in ("opus", "claude-haiku-4-5"):
        mb, plan = _bank_with_plan(tmp_path / model, _pipeline(model))
        items[model] = _item(mb, plan)

    contract = items["opus"]["autonomy"]
    for term in ("DoD", "test first or after", "What to do", "irreversible", "materially different"):
        assert term in contract, term
    assert "autonomy" not in items["claude-haiku-4-5"]
    work = (REPO_ROOT / "commands" / "work.md").read_text(encoding="utf-8")
    assert "`autonomy`" in work


def test_project_override_of_strict_models(tmp_path: Path) -> None:
    mb, plan = _bank_with_plan(
        tmp_path, _pipeline("opus", "discipline:\n  strict_models: [\"opus\"]\n"))
    assert _discipline(mb, plan) == "strict"


def test_project_pipeline_without_discipline_falls_back_to_default_list(tmp_path: Path) -> None:
    mb, plan = _bank_with_plan(tmp_path, _pipeline("haiku"))
    assert _discipline(mb, plan) == "strict"
