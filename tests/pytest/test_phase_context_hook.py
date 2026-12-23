"""performance-simplification Stage 9 — phase rules arrive when their phase starts (AGR-126, AGR-133).

`hooks/mb-phase-context.sh` adds `rules/phases/<phase>.md` to the context once per session when the
phase starts and again after a compaction; the build phase carries the default-on code criteria.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from memory_bank_skill.key_rules import phase_lines, render_block, resolve_effective

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "hooks" / "mb-phase-context.sh"
PHASES = REPO_ROOT / "rules" / "phases"
PHASE_BUDGET = 2048
# AGR-133: the nine base criteria a default install delivers at the first file edit.
BASE_CRITERIA = (
    "SOLID:",
    "DRY:",
    "KISS:",
    "YAGNI:",
    "DDD folders:",
    "Clean Architecture:",
    "Modular monolith:",
    "FSD (frontend):",
    "Testing Trophy:",
)


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir()
    return {**os.environ, "HOME": str(home), "MB_PHASE_STATE_DIR": str(tmp_path / "state")}


def _hook(env: dict[str, str], payload: dict | None = None, *args: str) -> dict:
    proc = subprocess.run(
        ["bash", str(HOOK), *args],
        input=json.dumps(payload) if payload else "",
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _context(out: dict) -> str:
    return out.get("hookSpecificOutput", {}).get("additionalContext", "")


def _edit(cwd: Path, session: str = "s1") -> dict:
    return {
        "session_id": session,
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "cwd": str(cwd),
        "tool_input": {"file_path": str(cwd / "a.py")},
    }


def test_phase_hook_emits_build_rules_on_first_edit_and_nothing_on_second(env, tmp_path) -> None:
    # A project with a Memory Bank gets the nine; one without gets no architecture (AGR-138,
    # tests/pytest/test_base_rules_scope.py).
    (tmp_path / ".memory-bank").mkdir()
    first = _context(_hook(env, _edit(tmp_path)))
    second = _hook(env, _edit(tmp_path))

    assert first.startswith("# Build phase")
    assert all(line in first for line in BASE_CRITERIA)
    assert second == {}


def test_phase_hook_emits_build_rules_again_after_compaction(env, tmp_path) -> None:
    _hook(env, _edit(tmp_path))
    assert _hook(env, None, "--reset") == {}

    assert _context(_hook(env, _edit(tmp_path))).startswith("# Build phase")


def test_phase_hook_starts_each_phase_once(env, tmp_path) -> None:
    commit = {
        "session_id": "s1",
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git -C repo commit -m 'x'"},
    }
    plan = {
        "session_id": "s1",
        "hook_event_name": "UserPromptSubmit",
        "prompt": "/mb plan fix sync",
    }
    plan_mode = {
        "session_id": "s2",
        "hook_event_name": "UserPromptSubmit",
        "prompt": "think it through",
        "permission_mode": "plan",
    }
    review = {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "/mb review"}
    plain = {
        "session_id": "s3",
        "hook_event_name": "UserPromptSubmit",
        "prompt": "please plan a review",
    }
    ls = {
        "session_id": "s3",
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls -la"},
    }

    assert _context(_hook(env, commit)).startswith("# Publish phase")
    assert _context(_hook(env, plan)).startswith("# Plan phase")
    assert _context(_hook(env, plan_mode)).startswith("# Plan phase")
    assert _context(_hook(env, review)).startswith("# Review phase")
    assert _hook(env, plain) == {} and _hook(env, ls) == {}
    assert _hook(env, commit) == {}


def test_a_description_that_mentions_a_commit_does_not_spend_the_publish_phase(env) -> None:
    look = {
        "session_id": "s1",
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git log --oneline -5", "description": "Show the last git commit messages"},
    }
    commit = {**look, "tool_input": {"command": "git commit -m x", "description": "Commit the fix"}}

    assert _hook(env, look) == {}
    assert _context(_hook(env, commit)).startswith("# Publish phase")


def test_phase_hook_shows_the_projects_own_architecture(env, tmp_path) -> None:
    # A saved selection wins over the defaults (AGR-133): a profile picking hexagonal and
    # switching YAGNI off changes the build lines.
    bank = tmp_path / ".memory-bank"
    bank.mkdir()
    (bank / "rules-profile.json").write_text(
        json.dumps({"architecture": ["hexagonal"], "quality": {"principles": {"yagni": "off"}}}),
        encoding="utf-8",
    )

    text = _context(_hook(env, _edit(tmp_path)))

    assert "Hexagonal:" in text and "SOLID:" in text
    assert "Modular monolith:" not in text and "YAGNI:" not in text


def test_phase_hook_fails_open_on_garbage(env) -> None:
    proc = subprocess.run(
        ["bash", str(HOOK)],
        input="not json",
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0 and json.loads(proc.stdout) == {}


@pytest.mark.parametrize("phase", ["plan", "build", "review", "publish"])
def test_phase_files_fit_two_kb(phase: str) -> None:
    assert (PHASES / f"{phase}.md").stat().st_size <= PHASE_BUDGET


def test_build_file_carries_the_catalog_default_lines() -> None:
    # The hook prints the file as is when no profile exists: it must equal the catalog defaults.
    text = (PHASES / "build.md").read_text(encoding="utf-8")
    block = text.split("<!-- mb-build-rules:start -->\n", 1)[1].split(
        "<!-- mb-build-rules:end -->", 1
    )[0]
    assert block.splitlines() == phase_lines(resolve_effective(None, None))


def test_default_build_output_fits_two_kb(env, tmp_path) -> None:
    assert len(_context(_hook(env, _edit(tmp_path))).encode("utf-8")) <= PHASE_BUDGET


def test_claude_block_leaves_build_rules_to_the_hook_other_hosts_keep_them_inline() -> None:
    resolved = resolve_effective(None, None)
    claude = render_block(resolved, "Details.", phases="hook")
    inline = render_block(resolved, "Details.")

    assert not any(line in claude for line in BASE_CRITERIA)
    assert all(line in inline for line in BASE_CRITERIA)
    assert "the method is yours" in claude


def test_strict_discipline_drops_the_autonomy_contract() -> None:
    strict = render_block(resolve_effective(None, {"discipline": "strict"}), "Details.")
    assert "the method is yours" not in strict and "Strict:" in strict


def test_phase_hook_is_registered_with_a_timeout() -> None:
    hooks = json.loads((REPO_ROOT / "settings" / "hooks.json").read_text(encoding="utf-8"))
    found = {
        (event, entry.get("matcher")): h
        for event, entries in hooks.items()
        for entry in entries
        for h in entry["hooks"]
        if "mb-phase-context.sh" in h["command"]
    }
    assert set(found) == {
        ("PreToolUse", "Edit|Write|MultiEdit|NotebookEdit|Bash"),
        ("UserPromptSubmit", None),
        ("SessionStart", "compact"),
    }
    assert "--reset" in found[("SessionStart", "compact")]["command"]
    assert all(h.get("timeout") for h in found.values())


# AGR-137: the CLAUDE.md block leaves the build rules out only while the phase hook is registered.
NINE = ("SOLID:", "DRY:", "KISS:", "YAGNI:", "Modular monolith:", "Clean Architecture:",
        "FSD (frontend):", "DDD folders:", "Testing Trophy:")


def _settings_with(hook: bool) -> dict:
    command = "~/.claude/skills/memory-bank/hooks/" + ("mb-phase-context.sh" if hook else "mb-other.sh")
    return {"hooks": {"PreToolUse": [{"matcher": "Edit|Write|MultiEdit|NotebookEdit|Bash",
                                      "hooks": [{"type": "command", "command": command}]}]}}


def test_phase_mode_follows_the_registration_state(tmp_path: Path) -> None:
    from memory_bank_skill.key_rules import phase_mode

    user, project = tmp_path / "settings.json", tmp_path / "project.json"
    assert phase_mode([user]) == "inline"  # unknown state
    user.write_text("{broken", encoding="utf-8")
    assert phase_mode([user]) == "inline"
    user.write_text(json.dumps(_settings_with(False)), encoding="utf-8")
    assert phase_mode([user]) == "inline"  # removed / disabled by the user
    project.write_text(json.dumps(_settings_with(True)), encoding="utf-8")
    assert phase_mode([user, project]) == "hook"  # a project registers it
    user.write_text(json.dumps(_settings_with(True)), encoding="utf-8")
    assert phase_mode([user]) == "hook"
    project.write_text(json.dumps({"disableAllHooks": True}), encoding="utf-8")
    assert phase_mode([user, project]) == "inline"


def _sync(home: Path, project: Path, scope: str) -> None:
    proc = subprocess.run(["bash", str(REPO_ROOT / "scripts" / "mb-rules.sh"), "sync", f"--scope={scope}"],
                          cwd=project, env={**os.environ, "HOME": str(home)}, capture_output=True,
                          text=True, check=False, timeout=120)
    assert proc.returncode == 0, proc.stderr


def test_resync_flips_the_claude_blocks_with_the_hook_state(tmp_path: Path) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    (home / ".claude").mkdir(parents=True)
    (home / ".codex").mkdir()
    (project / ".memory-bank").mkdir(parents=True)
    for path in (home / ".claude" / "CLAUDE.md", home / ".codex" / "AGENTS.md", project / "CLAUDE.md"):
        path.write_text("# notes\n", encoding="utf-8")
    # A project override of a build-phase rule makes the project delta block observable.
    (project / ".memory-bank" / "rules-profile.json").write_text(
        json.dumps({"quality": {"principles": {"kiss": "off"}}}), encoding="utf-8")
    settings = home / ".claude" / "settings.json"

    def blocks() -> tuple[str, str, str]:
        _sync(home, project, "user")
        _sync(home, project, "project")
        return tuple(p.read_text(encoding="utf-8") for p in
                     (home / ".claude" / "CLAUDE.md", home / ".codex" / "AGENTS.md", project / "CLAUDE.md"))

    settings.write_text(json.dumps(_settings_with(True)), encoding="utf-8")
    claude, codex, project_md = blocks()
    assert not any(line in claude for line in NINE)
    assert all(line in codex for line in NINE)
    assert "`kiss`" not in project_md

    settings.write_text(json.dumps(_settings_with(False)), encoding="utf-8")  # user disabled it
    claude, _, project_md = blocks()
    assert all(line in claude for line in NINE)
    assert "Off in this project: `kiss`" in project_md

    settings.unlink()  # not registered at all
    claude, _, _ = blocks()
    assert all(line in claude for line in NINE)

    settings.write_text(json.dumps(_settings_with(True)), encoding="utf-8")  # re-enabled
    claude, _, _ = blocks()
    assert not any(line in claude for line in NINE)


def test_phase_rules_reach_only_a_strict_model(env: dict[str, str]) -> None:
    edit = {"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": "a.py"}}
    for model, shown in (("claude-opus-5-6", False), ("gpt-6.3-astra", False), ("deepseek-v4", True)):
        out = _context(_hook(env, {**edit, "session_id": model, "model": model}))
        assert bool(out) is shown, model
