"""Consumers read the pipeline `mb-pipeline.sh path` resolves, not only <bank>/pipeline.yaml."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def named_bank(tmp_path, edit):
    bank = tmp_path / ".memory-bank"
    (bank / "pipelines").mkdir(parents=True)
    (bank / "plans").mkdir()
    (bank / "qa").mkdir()
    (bank / "qa" / "README.md").write_text("# QA\n", encoding="utf-8")
    (bank / ".mb-config").write_text("pipeline=strict\n", encoding="utf-8")
    text = (ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    (bank / "pipelines" / "strict.yaml").write_text(edit(text), encoding="utf-8")
    return bank


def run(script, *args, cwd):
    return subprocess.run(
        ["bash", str(SCRIPTS / script), *args], cwd=cwd, text=True, capture_output=True, check=False
    )


def test_plan_qa_declaration_reads_the_named_pipeline(tmp_path):
    bank = named_bank(tmp_path, lambda t: t.replace("  enabled: auto ", "  enabled: false", 1))

    result = run("mb-plan.sh", "feature", "demo", "--tier", "standard", str(bank), cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    (plan,) = (bank / "plans").glob("*.md")
    assert "qa: off — disabled" in plan.read_text(encoding="utf-8")


def test_rules_resolve_uses_the_named_pipeline_rubric(tmp_path):
    marker = "named-pipeline-only rubric bullet"
    bank = named_bank(
        tmp_path,
        lambda t: t.replace("review_rubric:\n", f"review_rubric:\n  extra:\n    - {marker}\n", 1),
    )

    result = run(
        "mb-rules-resolve.sh", "--repo", str(tmp_path), "--mb", str(bank), "--json", cwd=tmp_path
    )

    assert result.returncode == 0, result.stderr
    assert marker in result.stdout


def test_done_gates_read_the_named_pipeline(tmp_path):
    bank = named_bank(
        tmp_path,
        lambda t: t.replace("done_gates:\n  enabled: true", "done_gates:\n  enabled: false", 1),
    )

    result = run("mb-done-gates.sh", "--mb", str(bank), "--dir", str(tmp_path), cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert "done_gates disabled in config" in result.stderr


def test_reviewer_resolve_reads_the_named_pipeline(tmp_path):
    bank = named_bank(
        tmp_path,
        lambda t: t.replace(
            "  reviewer:  { agent: mb-reviewer }", "  reviewer:  { agent: named-reviewer }", 1
        ),
    )

    result = run("mb-reviewer-resolve.sh", "--mb", str(bank), cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "named-reviewer"
