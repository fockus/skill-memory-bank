"""Per-task phase split and counters of `mb-effort-report.sh` (performance-simplification Stage 2).

Fixtures live in tests/bats/fixtures/effort_report (shared with the bats tests):

phases.jsonl — Claude Code main session, offsets in seconds from 10:00:00:
    0 human · 30 text reply · 85 task-notification · 90 human (slash command)
    100 Read src/b.py · 110 Grep · 120 Write plans/p.md · 130 Edit src/a.py
    140 pytest tests/test_a.py · 180 the same pytest again (no edit between → repeat)
    210 Read src/b.py again (unchanged → repeat) · 220 ruff check
    240 Agent mb-reviewer (sync, result 270) · 280 text · 290 Edit .memory-bank/progress.md
    5000 human after a 78-minute absence · 5010 text
  phases/subagents/agent-r1.jsonl — the reviewer: prompt 241, Read src/b.py 251
  (cold start 10 s; a third read of the unchanged file), text 263.
pi-session.jsonl — Pi: read, `pytest` twice without an edit, reply, user turn after 60 s.
codex-rollout.jsonl — Codex: `pytest -q`, a file change, `pytest -q` twice, one subagent
  thread touched twice, a reply.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from memory_bank_skill.effort_hosts import load_streams
from memory_bank_skill.effort_phases import build_tasks, render_tasks
from memory_bank_skill.effort_shell import PHASES

FX = Path(__file__).resolve().parents[1] / "bats" / "fixtures" / "effort_report"


def _tasks(name: str, split_idle_min: float = 0) -> list[dict]:
    return build_tasks(FX / name, split_idle_min=split_idle_min)


def test_claude_session_phase_split_matches_the_timeline():
    task = _tasks("phases.jsonl", split_idle_min=60)[0]

    assert task["format"] == "claude"
    assert task["phases_sec"] == {
        "research": 32,
        "discussion": 30,
        "planning": 10,
        "spec": 0,
        "implementation": 10,
        "tests": 69,
        "verification": 14,
        "review": 47,
        "memory": 11,
        "other": 0,
    }
    assert task["agent_sec"] == sum(task["phases_sec"].values()) == 223
    assert task["wait_sec"] == 60
    assert task["wall_sec"] == 291


def test_claude_session_counters_cover_dispatch_repeats_and_user_turns():
    task = _tasks("phases.jsonl", split_idle_min=60)[0]

    counters = {
        k: task[k]
        for k in (
            "user_turns",
            "dispatches",
            "subagents",
            "test_runs",
            "full_suite_runs",
            "repeat_checks",
            "repeat_reads",
            "handoff_sec",
            "repeat_check_sec",
            "repeat_explore_sec",
        )
    }
    assert counters == {
        "user_turns": 2,
        "dispatches": 1,
        "subagents": 1,
        "test_runs": 2,
        "full_suite_runs": 0,
        "repeat_checks": 1,
        "repeat_reads": 2,
        "handoff_sec": 35,
        "repeat_check_sec": 30,
        "repeat_explore_sec": 13,
    }
    assert (task["input_tokens"], task["output_tokens"]) == (14, 140)


def test_split_idle_opens_a_new_task_at_a_prompt_after_a_long_absence():
    first, second = _tasks("phases.jsonl", split_idle_min=60)

    assert second["user_turns"] == 1
    assert second["agent_sec"] == second["phases_sec"]["discussion"] == 10
    assert second["wait_sec"] == 0  # the 78-minute absence is neither wait nor work
    assert second["subagents"] == 0
    assert (second["input_tokens"], second["output_tokens"]) == (1, 10)
    assert first["task"].endswith("#1") and second["task"].endswith("#2")


def test_without_split_the_whole_session_is_one_task():
    (task,) = _tasks("phases.jsonl")

    assert task["user_turns"] == 3
    assert task["agent_sec"] == 233
    assert task["wait_sec"] == 60


def test_pi_session_counts_tests_repeats_tokens_and_wait():
    (task,) = _tasks("pi-session.jsonl")

    assert task["format"] == "pi"
    assert {k: v for k, v in task["phases_sec"].items() if v} == {"research": 22, "tests": 68}
    assert (task["test_runs"], task["full_suite_runs"], task["repeat_checks"]) == (2, 2, 1)
    assert task["repeat_check_sec"] == 30
    assert (task["user_turns"], task["wait_sec"]) == (2, 60)
    assert task["total_tokens"] == 398


def test_codex_rollout_counts_commands_file_changes_and_subagent_threads():
    (task,) = _tasks("codex-rollout.jsonl")

    assert task["format"] == "codex"
    assert {k: v for k, v in task["phases_sec"].items() if v} == {
        "discussion": 10,
        "tests": 90,
        "implementation": 1,
        "review": 9,
    }
    assert (task["test_runs"], task["repeat_checks"], task["dispatches"]) == (3, 1, 1)
    assert (task["handoff_sec"], task["repeat_check_sec"]) == (7, 30)
    assert task["user_turns"] == 1
    assert (task["input_tokens"], task["cache_read_tokens"], task["output_tokens"]) == (
        300,
        1200,
        70,
    )


def test_format_detection_reads_each_host_without_errors():
    formats = {
        name: load_streams(FX / name)[0]
        for name in (
            "phases.jsonl",
            "pi-session.jsonl",
            "codex-rollout.jsonl",
            "s1.jsonl",
        )
    }
    assert formats == {
        "phases.jsonl": "claude",
        "pi-session.jsonl": "pi",
        "codex-rollout.jsonl": "codex",
        "s1.jsonl": "claude",
    }


def test_render_shows_one_row_per_task_and_the_gate_share():
    text = render_tasks(_tasks("phases.jsonl", split_idle_min=60))

    assert text.count("phases#") == 2
    assert "gate share" in text
    # (35 + 30 + 13) / 233 agent seconds over both tasks
    assert "33.5%" in text
    for phase in PHASES:
        assert phase[:5] in text


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("pytest tests/test_a.py", "test"),
        ("cd /p && uv run pytest", "test"),
        ("ruff check scripts", "check"),
        ("bash scripts/mb-verify.sh", "check"),
        ("cat a.py | head -5", "explore"),
        ("git log --oneline -3", "explore"),
        ('bash "$SKILL_DIR"/scripts/mb-graph.sh who-calls X', "explore"),
        ("bash scripts/mb-review.sh --item 3", "review"),
        ("bash scripts/mb-checklist-prune.sh", "memory"),
        ("bash scripts/mb-plan-sync.sh p.md", "planning"),
        ("bash scripts/mb-spec-validate.sh t", "check"),
        ("sed -i '' s/a/b/ x.py", "other"),
        ("make build", "other"),
    ],
)
def test_bash_kind_classifies_shell_commands(command, kind):
    from memory_bank_skill.effort_shell import bash_kind

    assert bash_kind(command) == kind


def test_pi_child_session_folds_into_its_parent_as_a_subagent_stream():
    (task,) = _tasks("pi/parent.jsonl")

    assert (task["subagents"], task["dispatches"], task["user_turns"]) == (1, 1, 1)
    assert task["handoff_sec"] == 30  # compose 10 + child cold start 10 + result read 10
    assert {k: v for k, v in task["phases_sec"].items() if v} == {"review": 20, "research": 19}
    assert task["agent_sec"] == 39


def test_pi_child_session_alone_has_no_user_turns():
    (task,) = _tasks("pi/child.jsonl")

    assert task["user_turns"] == 0


@pytest.mark.parametrize(("name", "args", "expected"), [
    ("codemode", {"code": 'await tools.bash({command:"pytest -q"})'}, ("bash", "pytest -q")),
    ("codemode", {"code": 'await tools.read({path:"a"}); await tools.edit({path:"a"})'}, ("write", "")),
    ("codemode", {"code": 'await tools.read({path:"a"})'}, ("search", 'await tools.read({path:"a"})')),
    ("Agent", {"subagent_type": "mb-reviewer", "description": "check"}, ("dispatch", "mb-reviewer check")),
    ("lens_diagnostics", {"id": "1"}, ("other", "lens_diagnostics")),
    ("TaskUpdate", {}, ("todo", "")),
    ("web_fetch", {"url": "u"}, ("search", '{"url": "u"}')),
])
def test_pi_tool_maps_native_and_codemode_calls(name, args, expected):
    from memory_bank_skill.effort_hosts import pi_tool

    assert pi_tool(name, args)[:2] == expected


@pytest.mark.parametrize(("command", "kind"), [
    ("/usr/bin/grep -n x a.py | cut -d: -f1 | sort | uniq", "explore"),
    ("rtk git log -3", "explore"),
    ("python3 - <<'EOF'\nimport json\nfor x in y:\n    print(x)\nEOF", "other"),
    ("cat > notes.txt <<'EOF'\npytest\nEOF", "other"),
    ("until [ -f done ]; do sleep 5; done", "wait"),
    ("sleep 30", "wait"),
])
def test_bash_kind_handles_paths_wrappers_heredocs_and_polling(command, kind):
    from memory_bank_skill.effort_shell import bash_kind

    assert bash_kind(command) == kind


@pytest.mark.parametrize(("command", "mutating"), [
    ("python3 build_index.py", False),
    ("git status", False),
    ("sed -i '' s/a/b/ x.py", True),
    ("echo x > a.py", True),
    ("git checkout -- a.py", True),
    ("python3 - <<'EOF'\nopen(p, 'w').write(s)\nEOF", True),
    ("apply_patch <<'EOF'\n*** Begin Patch\nEOF", True),
])
def test_mutates_flags_only_commands_that_change_files(command, mutating):
    from memory_bank_skill.effort_shell import mutates

    assert mutates(command) is mutating


def test_coordination_tools_count_as_hand_off_not_other():
    from memory_bank_skill.effort_events import claude_tool
    from memory_bank_skill.effort_hosts import pi_tool

    assert claude_tool("SendMessage", {"to": "x"})[0] == "coord"
    assert pi_tool("get_subagent_result", {"id": "1"})[0] == "coord"


def _at(sec: int):
    from datetime import UTC, datetime, timedelta

    return datetime(2026, 12, 1, tzinfo=UTC) + timedelta(seconds=sec)


def test_coordination_call_counts_compose_and_pickup_as_hand_off_but_not_the_wait():
    from memory_bank_skill.effort_events import Event, Stream
    from memory_bank_skill.effort_phases import _account, _new_acc

    stream = Stream("m", [
        Event(_at(0), "human"),
        Event(_at(10), "tool_use", "coord", call_id="c1"),
        Event(_at(100), "tool_result", call_id="c1"),
        Event(_at(110), "assistant"),
    ])
    acc = _new_acc("m#1", Path("m.jsonl"), "claude")
    _account(stream, stream.events, acc)

    assert (acc["agent_sec"], acc["handoff_sec"], acc["phases_sec"]["discussion"]) == (20, 20, 20)


def test_repeat_marks_survive_non_mutating_commands_and_reset_on_blind_writes():
    from memory_bank_skill.effort_events import Event, Stream
    from memory_bank_skill.effort_phases import mark_repeats

    events = [
        Event(_at(0), "tool_use", "bash", "pytest a_test.py", "t1"),
        Event(_at(1), "tool_use", "bash", "python3 report.py", "x"),
        Event(_at(2), "tool_use", "bash", "pytest a_test.py", "t2"),
        Event(_at(3), "tool_use", "read", "a.py", "r1"),
        Event(_at(4), "tool_use", "write", "", "w"),
        Event(_at(5), "tool_use", "read", "a.py", "r2"),
    ]
    mark_repeats([Stream("m", events)])

    assert [e.repeat for e in events] == ["", "", "check", "", "", ""]


def test_repeat_check_ignores_flags_wrappers_and_output_plumbing():
    from memory_bank_skill.effort_events import Event, Stream
    from memory_bank_skill.effort_phases import mark_repeats

    events = [
        Event(_at(0), "tool_use", "bash", "cd /p && pytest -q tests/a_test.py", "t1"),
        Event(_at(1), "tool_use", "bash", "uv run pytest tests/a_test.py -x 2>&1 | tail -5", "t2"),
        Event(_at(2), "tool_use", "bash", "pytest tests/b_test.py", "t3"),
    ]
    mark_repeats([Stream("m", events)])

    assert [e.repeat for e in events] == ["", "check", ""]
