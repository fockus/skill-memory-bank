"""`/mb config adopt-defaults` and `pins`: pins above the shipped default (Stage 2)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "mb-pipeline.sh"
sys.path.insert(0, str(ROOT / "scripts"))
import mb_pipeline_adopt as adopt  # noqa: E402
from mb_work_models import resolve_cost, resolve_model  # noqa: E402


@pytest.fixture
def bank(tmp_path: Path) -> Path:
    mb = tmp_path / ".memory-bank"
    mb.mkdir()
    text = (ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    edits = [
        ("backend:   { agent: mb-backend,   fallback: mb-developer }",
         "backend:   { agent: mb-backend,   model: opus, fallback: mb-developer }  # keep me"),
        ("judge:                { agent: mb-judge }",
         "judge:                { agent: mb-judge, model: opus }"),
        ("\nworkflow:\n", "\n# foreign\nmy_key:  [1,  2]\nworkflow:\n"),
        ("large: complex", "large: governed  # why"),
    ]
    for old, new in edits:
        assert old in text
        text = text.replace(old, new, 1)
    (mb / "pipeline.yaml").write_text(text, encoding="utf-8")
    return mb


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPT), *args, "--host", "claude-code"],
                          capture_output=True, text=True, check=False)


def test_pins_and_dry_run_list_the_difference_without_writing(bank: Path):
    before = (bank / "pipeline.yaml").read_bytes()
    for command in ("pins", "adopt-defaults"):
        result = run(command, str(bank))
        assert result.returncode == 0, result.stderr
        assert "roles.backend.model: opus → sonnet" in result.stdout
        assert "effort_tiers.large: governed → complex" in result.stdout
        assert "judge" not in result.stdout
    assert (bank / "pipeline.yaml").read_bytes() == before
    assert [p.name for p in bank.iterdir()] == ["pipeline.yaml"]


def test_yes_changes_only_listed_values_and_keeps_every_backup(bank: Path):
    path = bank / "pipeline.yaml"
    before = path.read_text(encoding="utf-8")
    older = bank / "pipeline.yaml.bak-older"
    older.write_text("older", encoding="utf-8")

    result = run("adopt-defaults", "--yes", str(bank))

    assert result.returncode == 0, result.stderr
    expected = before.replace("model: opus, fallback: mb-developer }  # keep me",
                              "fallback: mb-developer }  # keep me")
    expected = expected.replace("large: governed  # why", "large: complex  # why")
    assert path.read_text(encoding="utf-8") == expected
    backups = sorted(bank.glob("pipeline.yaml.bak-*"))
    assert len(backups) == 2 and older.read_text(encoding="utf-8") == "older"
    assert backups[0].read_text(encoding="utf-8") == before


def test_failed_validation_leaves_the_original(bank: Path, monkeypatch):
    before = (bank / "pipeline.yaml").read_bytes()
    monkeypatch.setattr(adopt, "validate", lambda _path: False)
    assert adopt.main(["adopt-defaults", "--yes", "--file", str(bank / "pipeline.yaml")]) == 1
    assert (bank / "pipeline.yaml").read_bytes() == before
    assert not list(bank.glob("*.tmp-*"))


def test_shared_anchor_is_reported_for_hand_editing():
    text = "roles:\n  backend: &r {agent: a, model: opus}\n  qa: *r\n"
    pins = [(("roles", "backend", "model"), "opus", None, "backend")]
    assert adopt.apply(text, pins) == (text, [], pins)


def test_added_gate_is_pinned_and_custom_values_are_not_guessed():
    default = adopt.load_default()
    cfg = {"roles": {"developer": {"model": "my-model"}},
           "effort_tiers": {"extra": "codex-governed"},
           "workflows": {"medium": {"steps": ["implement", "verify", "review", "done"]}}}
    pins, skipped = adopt.compare(cfg, default, "claude-code")
    assert [p[2] for p in pins] == [["implement", "verify", "done"]]
    assert len(skipped) == 2


def test_adopting_a_premium_cost_really_lowers_implementers(bank: Path):
    path = bank / "pipeline.yaml"
    text = path.read_text(encoding="utf-8")
    assert "\ncost: optimal" in text
    path.write_text(text.replace("\ncost: optimal", "\ncost: premium"), encoding="utf-8")

    result = run("adopt-defaults", "--yes", str(bank))

    assert "cost: premium → optimal" in result.stdout, result.stderr
    default = adopt.load_default()
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cost = resolve_cost(cfg, default, "claude-code")
    assert resolve_model("backend", cfg, default, "claude-code", cost)[0] == "sonnet"


def test_the_active_named_pipeline_is_compared_and_edited(bank: Path):
    other = bank / "pipeline.yaml"
    before = other.read_bytes()
    heavy = bank / "pipelines" / "heavy.yaml"
    heavy.parent.mkdir()
    text = (ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    pinned = text.replace("developer: { agent: mb-developer }",
                          "developer: { model: opus, agent: mb-developer }", 1)
    assert pinned != text
    heavy.write_text(pinned, encoding="utf-8")
    assert run("use", "heavy", str(bank)).returncode == 0

    result = run("adopt-defaults", "--yes", str(bank))

    assert result.returncode == 0, result.stderr
    assert f"active file: {heavy.resolve()}" in result.stdout
    assert "roles.developer.model: opus → sonnet" in result.stdout
    assert heavy.read_text(encoding="utf-8") == text
    assert other.read_bytes() == before


def test_heavier_host_preset_is_adopted_like_the_default_workflow(bank: Path):
    path = bank / "pipeline.yaml"
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\nhosts:\n  claude-code: {preset: governed}\n  codex: {preset: governed}\n")

    result = run("adopt-defaults", "--yes", str(bank))

    assert "hosts.claude-code.preset: governed → medium" in result.stdout, result.stderr
    hosts = yaml.safe_load(path.read_text(encoding="utf-8"))["hosts"]
    assert hosts == {"claude-code": {"preset": "medium"}, "codex": {"preset": "governed"}}


def test_cost_line_names_every_role_whose_model_changes():
    default = adopt.load_default()
    cfg = {**default, "cost": "premium",
           "roles": {**default["roles"], "qa": {"agent": "mb-qa", "model": "opus"}}}
    pins, _ = adopt.compare(cfg, default, "claude-code")
    label = next(p[3] for p in pins if p[0] == ("cost",))
    move = next(part for part in label.split("; ") if part.startswith("opus → sonnet: "))
    # Everything on the mid slot of `optimal`; qa keeps its own pin and its own line.
    assert set(move.removeprefix("opus → sonnet: ").split(", ")) == {
        "developer", "backend", "frontend", "ios", "android", "devops", "debugger",
        "analyst", "researcher", "verifier"}


@pytest.mark.parametrize("value", [
    "{model: opus, # reason\n    agent: a}",
    "{agent: a, # about the agent\n    model: opus}",
])
def test_a_comment_next_to_a_removed_key_is_never_lost(value: str):
    text = f"roles:\n  backend: {value}\n"
    pins = [(("roles", "backend", "model"), "opus", None, "backend")]
    assert adopt.apply(text, pins) == (text, [], pins)
