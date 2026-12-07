"""Tokens of external models (AGR-254): Pi (`--mode json`, message_end usage + cost) and codex
(`exec --json`, usage events) outputs of a track's Workflow steps land in track.usage."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mb_team_ext_usage import final_text, parse  # noqa: E402
from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402
from test_mb_team_workflow_args import _run  # noqa: E402


def _pi_usage(inp: int, out: int, read: int, write: int, cost: float) -> dict:
    return {
        "input": inp,
        "output": out,
        "cacheRead": read,
        "cacheWrite": write,
        "totalTokens": inp + out + read + write,
        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": cost},
    }


PI = (
    "\n".join(
        json.dumps(e)
        for e in (
            {"type": "message_start", "message": {"role": "assistant"}},
            {"type": "message_end", "message": {"role": "user", "content": "task"}},
            {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "looking"}],
                    "usage": _pi_usage(100, 20, 1000, 50, 0.01),
                },
            },
            {
                "type": "message_end",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "ISSUES:\nnone\nVERDICT: APPROVED"}],
                    "usage": _pi_usage(10, 5, 2000, 0, 0.002),
                },
            },
        )
    )
    + "\n"
)

CODEX = (
    "\n".join(
        json.dumps(e)
        for e in (
            {"type": "thread.started", "thread_id": "t1"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "first"}},
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 1200,
                    "cached_input_tokens": 1000,
                    "cache_write_input_tokens": 30,
                    "output_tokens": 80,
                    "reasoning_output_tokens": 40,
                },
            },
            {"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: PASS"}},
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 300, "cached_input_tokens": 200, "output_tokens": 10},
            },
        )
    )
    + "\n"
)


def test_pi_message_end_usage_and_cost_are_summed():
    u = parse(PI)
    assert u["kinds"] == {"input": 110, "output": 25, "cache_read": 3000, "cache_creation": 50}
    assert u["tokens"] == 3185 and round(u["cost_usd"], 6) == 0.012
    assert final_text(PI) == "ISSUES:\nnone\nVERDICT: APPROVED"


def test_codex_usage_splits_cached_input_and_has_no_cost():
    u = parse(CODEX)
    # input_tokens include the cached part: input = 1500 - 1200 uncached
    assert u["kinds"] == {"input": 300, "output": 90, "cache_read": 1200, "cache_creation": 30}
    assert u["tokens"] == 1620 and u["cost_usd"] is None
    assert final_text(CODEX) == "VERDICT: PASS"


def test_plain_text_has_no_usage_and_passes_only_when_text_is_chosen():
    assert parse("ISSUES:\nnone\nVERDICT: PASS\n") is None
    assert final_text("VERDICT: PASS\n", "text") == "VERDICT: PASS\n"
    assert final_text("VERDICT: PASS\n") == ""  # JSON mode: no events → no answer, never the raw output


def test_json_answer_is_the_last_finished_reply_only():
    first = json.dumps({"type": "message_end", "message": {"role": "assistant", "content": "VERDICT: GO"}})
    empty = json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [
        {"type": "toolCall", "name": "bash"}]}})
    assert final_text(f"{first}\n{empty}\n") == ""  # an earlier GO is never the final answer
    assert final_text(json.dumps({"type": "agent_end"}) + "\n") == ""  # service events are no answer


def test_usage_collect_external_reads_the_review_outputs_once(tmp_path):
    bank = _tiered(tmp_path, S="medium")
    rdir = bank / "reports" / "demo" / "S-review"
    rdir.mkdir(parents=True)
    (rdir / "R1-execute-round1.out.md").write_text(PI, encoding="utf-8")
    (rdir / "R1-execute-verify.out.md").write_text(CODEX, encoding="utf-8")
    (rdir / "R1-execute-round2.out.md").write_text("VERDICT: APPROVED\n", encoding="utf-8")
    (rdir / "R1-execute-round1.prompt.md").write_text("not an output", encoding="utf-8")
    r = _run(bank, "track", "usage-collect", "--external")
    assert r.returncode == 0, r.stderr
    report = json.loads(r.stdout)
    assert report["no_usage"] == ["S-review/R1-execute-round2.out.md"]
    u = next(t for t in _team(bank)["tracks"] if t["id"] == "S")["usage"]
    assert u["by_stage"] == {"review_r1": 3185, "verifier": 1620} and u["rounds"] == 1
    assert u["kinds"] == {"input": 410, "output": 115, "cache_read": 4200, "cache_creation": 80}
    assert round(u["cost_usd"], 6) == 0.012
    assert _run(bank, "track", "usage-collect", "--external").returncode == 0
    assert next(t for t in _team(bank)["tracks"] if t["id"] == "S")["usage"]["tokens_total"] == 4805


def test_status_shows_tokens_without_cache_reads_and_money(tmp_path):
    bank = _tiered(tmp_path, S="medium")
    rdir = bank / "reports" / "demo" / "S-review"
    rdir.mkdir(parents=True)
    (rdir / "R1-execute-round1.out.md").write_text(PI, encoding="utf-8")
    assert _run(bank, "track", "usage-collect", "--external").returncode == 0
    track = json.loads(_run(bank, "status", "--json").stdout)["tracks"][0]
    assert track["tokens_uncached"] == 185 and round(track["usage"]["cost_usd"], 3) == 0.012
    text = _run(bank, "status").stdout
    assert "tokens 3185 (185 without cache reads) · $0.012" in text


def test_text_command_unwraps_for_the_workflow_wrappers(tmp_path):
    import subprocess

    out = tmp_path / "x.out.md"
    out.write_text(PI, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_ext_usage.py"), "text", str(out)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and r.stdout.strip().endswith("VERDICT: APPROVED")
    out.write_text(json.dumps({"type": "agent_end"}) + "\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_ext_usage.py"), "text", str(out)],
        capture_output=True, text=True,
    )
    assert r.returncode == 1 and "no final answer" in r.stderr and r.stdout == ""


def test_bundled_commands_emit_json_and_the_workflow_reads_through_the_text_command():
    yaml = (ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    assert "pi --mode json -p" in yaml and "codex exec --json" in yaml
    js = (ROOT / "workflows" / "mb-team-track.js").read_text(encoding="utf-8")
    assert "mb_team_ext_usage.py" in js and "text ${q(`${s}.out.md`)}" in js
