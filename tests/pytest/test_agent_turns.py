"""`adapt.max_turns`: the implementers' request limit, as each host takes it."""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "agents" / "mb-developer.md"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


turns = _load("mb_agent_turns_t", "mb_agent_turns.py")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "home" / ".claude"))
    (tmp_path / "p" / ".memory-bank").mkdir(parents=True)
    return tmp_path / "p"


def _set(project: Path, value) -> Path:
    path = project / ".memory-bank" / "pipeline.yaml"
    path.write_text(f"adapt: {{max_turns: {value}}}\n", encoding="utf-8")
    return path


def test_only_claude_gets_a_limit_and_without_a_pipeline_it_is_the_files(project):
    render, pipeline = turns.renderer.render, _set(project, 90)
    assert "\nmaxTurns: 100\n" in render(AGENT, ROOT)
    assert "\nmaxTurns: 90\n" in render(AGENT, ROOT, pipeline=pipeline)
    for host in ("pi", "opencode"):
        head = render(AGENT, ROOT, host, pipeline).split("\n---\n")[0]
        assert not any(k in head for k in ("maxTurns", "max_turns", "steps:")), host


def test_generated_files_appear_and_leave_but_the_owners_stay(project):
    folder = project / ".claude" / "agents"
    folder.mkdir(parents=True)
    (folder / "mb-qa.md").write_text("mine\n", encoding="utf-8")
    cmd = ["bash", str(ROOT / "scripts" / "mb-pipeline.sh"), "render-agents", str(project / ".memory-bank")]
    _set(project, 90)
    done = subprocess.run(cmd, cwd=project, env=dict(os.environ), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "maxTurns: 90" in (folder / "mb-developer.md").read_text(encoding="utf-8") and turns.MARKER in done.stdout + (
        folder / "mb-developer.md").read_text(encoding="utf-8")
    assert (folder / "mb-qa.md").read_text(encoding="utf-8") == "mine\n" and "skipped" in done.stdout
    assert not (project.parent / "home").exists()
    turns.sync(project, _set(project, 100))
    assert [p.name for p in folder.iterdir()] == ["mb-qa.md"]


def test_the_note_names_the_command_for_a_mismatch_and_an_old_generated_file(project):
    assert turns.note(project, 100) == ""
    assert "render-agents" in turns.note(project, 90) and "new session" in turns.note(project, 90)
    turns.sync(project, _set(project, 90))
    assert turns.note(project, 90) == ""
    path = project / ".claude" / "agents" / "mb-developer.md"
    path.write_text(path.read_text(encoding="utf-8").replace(turns._version(), "0.0.1"), encoding="utf-8")
    assert "another skill version" in turns.note(project, 90)


@pytest.mark.parametrize("value", [9, 0, "many", "true"])
def test_an_invalid_value_is_refused_and_the_default_applies(project, value):
    pipeline = _set(project, value)
    errors: list[str] = []
    import yaml

    turns.renderer.turns_of(pipeline)  # puts scripts/ on sys.path
    import mb_work_adapt

    mb_work_adapt.validate(yaml.safe_load(pipeline.read_text(encoding="utf-8")), errors.append)
    assert errors and "adapt.max_turns" in errors[0]
    assert turns.renderer.turns_of(pipeline) == 100


def test_symlinks_are_left_alone_and_a_folder_outside_the_project_is_refused(project, tmp_path):
    folder, outside = project / ".claude" / "agents", tmp_path / "outside"
    folder.mkdir(parents=True)
    outside.mkdir()
    (outside / "t.md").write_text(f"{turns.MARKER}\n", encoding="utf-8")
    (folder / "mb-developer.md").symlink_to(outside / "t.md")
    assert any("a symlink" in x for x in turns.sync(project, _set(project, 90)))
    assert (outside / "t.md").read_text(encoding="utf-8") == f"{turns.MARKER}\n"
    assert not list(folder.glob(".*.tmp"))
    other = tmp_path / "q"
    (other / ".claude").mkdir(parents=True)
    (other / ".claude" / "agents").symlink_to(outside)
    with pytest.raises(ValueError, match="outside the project"):
        turns.sync(other, _set(project, 90))


def test_the_note_names_the_owners_own_file(project):
    path = project / ".claude" / "agents" / "mb-developer.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: mb-developer\nmaxTurns: 33\n---\nmine\n", encoding="utf-8")
    text = turns.note(project, 100)
    assert str(path) in text and "render-agents" not in text
