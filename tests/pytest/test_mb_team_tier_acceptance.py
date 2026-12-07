"""Acceptance of tiered tracks through the real CLI (Astra r3): the verdict binds to the tier and its
policy revision, the evidence parse refuses ambiguous output, topics stay inside the bank, and the
topic stays inside the bank."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402
from test_mb_team_workflow_args import _args, _run  # noqa: E402

GO_OUT = "ISSUES:\nnone\nBACKLOG:\nnone\nCOMMIT_PATHS:\ns/a.py\nVERDICT: GO\n"


def _ready(tmp_path: Path, tier: str = "simple") -> tuple[Path, dict]:
    bank = _tiered(tmp_path, S=tier)
    (bank.parent / "s").mkdir()
    (bank.parent / "s" / "a.py").write_text("x = 1\n", encoding="utf-8")
    for step in (
        ["track", "set", "S", "--status", "dispatched"],
        ["track", "set", "S", "--status", "returned"],
    ):
        assert _run(bank, *step).returncode == 0
    return bank, _args(bank, "S")["tracks"][0]


def _begin(bank: Path, t: dict) -> subprocess.CompletedProcess:
    return _run(
        bank, "verdict", "--tracks", "S", "--begin", "--tier", t["tier"], "--policy", t["policy"]
    )


def test_stale_workflow_args_cannot_begin_a_judge(tmp_path):
    bank, simple = _ready(tmp_path)
    assert _run(bank, "track", "set", "S", "--tier", "complex").returncode == 0
    stale = _begin(bank, simple)
    assert stale.returncode == 1 and "relaunch workflow-args" in stale.stderr
    assert "judge_start" not in _team(bank)["tracks"][0]
    fresh = _args(bank, "S")["tracks"][0]
    assert _begin(bank, fresh).returncode == 0
    assert _team(bank)["tracks"][0]["judge_start"]["tier"] == "complex"
    # a judged tier records without evidence and refuses it
    out = tmp_path / "out.md"
    out.write_text(GO_OUT, encoding="utf-8")
    r = _run(
        bank,
        "verdict",
        "--tracks",
        "S",
        "--decision",
        "GO",
        "--evidence",
        str(out),
    )
    assert r.returncode == 1 and "belongs to a verdict review" in r.stderr
    assert _run(bank, "verdict", "--tracks", "S", "--decision", "GO").returncode == 0


def test_a_policy_change_after_begin_voids_the_judge(tmp_path):
    bank, t = _ready(tmp_path, "medium")
    assert _begin(bank, t).returncode == 0
    yaml = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    medium = yaml.index("      medium:")
    changed = yaml[:medium] + yaml[medium:].replace(
        "judge: {model: opus, effort: medium}", "judge: {model: opus, effort: low}", 1
    )
    (bank / "pipeline.yaml").write_text(changed, encoding="utf-8")
    r = _run(bank, "verdict", "--tracks", "S", "--decision", "GO")
    assert r.returncode == 1 and "re-run the judge" in r.stderr
    assert "verdict" not in _team(bank)["tracks"][0]


def _evidence(bank: Path, text: str, track: str = "S", attempt: str | None = None, code: int = 0,
              name: str = "out") -> list[str]:
    """An output with the run record the launcher (mb_team_pi_run.py) leaves; attempt: the current one."""
    import hashlib
    import json

    out = bank / "reports" / "demo" / "S-review" / f"{name}.out.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    start = _team(bank)["tracks"][0].get("judge_start") or {}
    Path(f"{out}.run.json").write_text(json.dumps({
        "track": track, "role": "verdict", "attempt": attempt or start.get("attempt"), "exit_code": code,
        "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "format": "text"}), encoding="utf-8")
    return ["verdict", "--tracks", "S", "--decision", "GO", "--evidence", str(out)]


def test_verdict_tier_needs_evidence_and_refuses_an_ambiguous_one(tmp_path):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    plain = _run(bank, "verdict", "--tracks", "S", "--decision", "GO")
    assert plain.returncode == 1 and "needs --evidence" in plain.stderr
    two = _run(bank, *_evidence(bank, "ISSUES:\nnone\nBACKLOG:\nnone\nISSUES:\nblocker a.py:1 x\nVERDICT: GO\n"))
    assert two.returncode == 1 and "exactly one ISSUES block" in two.stderr
    assert _run(bank, *_evidence(bank, "VERDICT: GO\nISSUES:\nnone\nVERDICT: GO\n")).returncode == 1
    issues = _run(bank, *_evidence(bank, "ISSUES:\nmajor x:1 leak\nVERDICT: GO\n"))
    assert issues.returncode == 1 and "ISSUES lists 1 item" in issues.stderr
    failed = _run(bank, *_evidence(bank, GO_OUT, code=2))  # the exit code comes from the run record
    assert failed.returncode == 1 and "exited 2" in failed.stderr
    assert "verdict" not in _team(bank)["tracks"][0]
    assert _run(bank, *_evidence(bank, GO_OUT)).returncode == 0
    v = _team(bank)["tracks"][0]["verdict"]
    assert v["decision"] == "GO" and v["tier"] == "simple" and v["policy"] == t["policy"]


def test_evidence_binds_to_the_track_and_the_begin_attempt(tmp_path):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    first = _team(bank)["tracks"][0]["judge_start"]["attempt"]
    other = _run(bank, *_evidence(bank, GO_OUT, track="T"))
    assert other.returncode == 1 and "another track" in other.stderr
    stale = _evidence(bank, GO_OUT, name="old")  # an answer of this attempt …
    assert _begin(bank, t).returncode == 0  # … then a new --begin
    assert _team(bank)["tracks"][0]["judge_start"]["attempt"] != first
    r = _run(bank, *stale)
    assert r.returncode == 1 and "attempt" in r.stderr
    go = _evidence(bank, GO_OUT)
    out = Path(go[-1])
    out.write_text(GO_OUT + "\n", encoding="utf-8")  # edited after the run
    r = _run(bank, *go)
    assert r.returncode == 1 and "changed after the run" in r.stderr
    Path(f"{out}.run.json").unlink()
    r = _run(bank, *go)
    assert r.returncode == 1 and "no run record" in r.stderr
    assert _run(bank, *_evidence(bank, GO_OUT)).returncode == 0


def test_check_confirms_a_recorded_decision_from_the_bank(tmp_path):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    assert _run(bank, "verdict", "--tracks", "S", "--check", "GO").returncode == 1  # nothing recorded
    assert _run(bank, *_evidence(bank, GO_OUT)).returncode == 0
    assert _run(bank, "verdict", "--tracks", "S", "--check", "GO").returncode == 0
    assert _run(bank, "verdict", "--tracks", "S", "--check", "NO_GO").returncode == 1
    (bank.parent / "s" / "a.py").write_text("x = 2\n", encoding="utf-8")
    r = _run(bank, "verdict", "--tracks", "S", "--check", "GO")
    assert r.returncode == 1 and "diff changed" in r.stderr


def test_a_policy_change_after_the_verdict_refuses_the_commit(tmp_path):
    bank, t = _ready(tmp_path, "medium")
    for step in (["verdict", "--tracks", "S", "--decision", "GO"], ["track", "set", "S", "--status", "done"]):
        if step[0] == "verdict":
            assert _begin(bank, t).returncode == 0
        assert _run(bank, *step).returncode == 0, step
    yaml = (REPO_ROOT / "references" / "pipeline.default.yaml").read_text(encoding="utf-8")
    medium = yaml.index("      medium:")
    (bank / "pipeline.yaml").write_text(yaml[:medium] + yaml[medium:].replace(
        "rounds: 1, extra_on_blocker: 1", "rounds: 2, extra_on_blocker: 1", 1), encoding="utf-8")
    r = _run(bank, "commit", "--tracks", "S", "-m", "x")
    assert r.returncode == 1 and "the config now says medium" in r.stderr


def test_an_old_verdict_without_tier_fields_needs_a_new_one(tmp_path):
    import json

    bank, t = _ready(tmp_path, "medium")
    assert _begin(bank, t).returncode == 0
    assert _run(bank, "verdict", "--tracks", "S", "--decision", "GO").returncode == 0
    assert _run(bank, "track", "set", "S", "--status", "done").returncode == 0
    path = bank / "reports" / "demo" / "team.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("tier", "policy"):
        data["tracks"][0]["verdict"].pop(key)
    path.write_text(json.dumps(data), encoding="utf-8")
    r = _run(bank, "commit", "--tracks", "S", "-m", "x")
    assert r.returncode == 1 and "re-run the verdict" in r.stderr


def test_a_topic_outside_the_bank_is_refused_and_nothing_changes(tmp_path):
    one = _tiered(tmp_path / "one", S="simple")
    two = _tiered(tmp_path / "two", S="simple")
    before = (two / "reports" / "demo" / "team.json").read_text(encoding="utf-8")
    (one / "reports" / "evil").symlink_to(two / "reports" / "demo")
    for topic in (
        str(two / "reports" / "demo"),
        "../../../two/proj with space/.memory-bank/reports/demo",
        "evil",
    ):
        r = _run(
            one, "tier", "escalate", "S", "--topic", topic, "--from", "simple", "--reason", "NO_GO"
        )
        assert r.returncode == 2 and "must be a team name" in r.stderr, topic
    assert (two / "reports" / "demo" / "team.json").read_text(encoding="utf-8") == before
    assert _team(one)["tracks"][0]["tier"] == "simple"


def test_an_inline_none_issues_line_backs_a_go(tmp_path):
    """The NODERUN verdict (Sol via Pi --mode json): `ISSUES: none` and `BACKLOG: none` on one line each,
    markdown line breaks (two trailing spaces), a COMMIT_PATHS list, then the VERDICT — one ISSUES block."""
    import json as _json

    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    answer = ("Checked every DoD line.\n\nISSUES: none  \nBACKLOG: none  \nCOMMIT_PATHS:\n- `s/a.py`\n"
              "- `s/b.py` (deleted)\n\nVERDICT: GO")
    events = "\n".join(_json.dumps(e) for e in (
        {"type": "message_end", "message": {"role": "user", "content": "…\nISSUES:\n…\nVERDICT: GO|NO_GO"}},
        {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": answer}]}},
    )) + "\n"
    go = _evidence(bank, events)
    rec = Path(f"{go[-1]}.run.json")
    rec.write_text(rec.read_text(encoding="utf-8").replace('"format": "text"', '"format": "json"'), encoding="utf-8")
    r = _run(bank, *go)
    assert r.returncode == 0, r.stderr
    assert _team(bank)["tracks"][0]["verdict"]["decision"] == "GO"


def test_an_inline_issue_still_refuses_the_go(tmp_path):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    r = _run(bank, *_evidence(bank, "ISSUES: major a.py:1 leak\nBACKLOG: none\nVERDICT: GO\n"))
    assert r.returncode == 1 and "ISSUES lists 1 item" in r.stderr
    two = _run(bank, *_evidence(bank, "ISSUES: none\nISSUES:\nblocker x\nVERDICT: GO\n", name="two"))
    assert two.returncode == 1 and "exactly one ISSUES block" in two.stderr


@pytest.mark.parametrize("answer", [
    "**ISSUES:** major a.py:1 leak\nISSUES: none\nVERDICT: GO\n",           # a bold header is still a header
    "issues: major a.py:1 leak\nISSUES: none\nVERDICT: GO\n",               # so is a lower-case one
    "ISSUES : major a.py:1 leak\nISSUES: none\nVERDICT: GO\n",              # and one with a space
    "Format:\n```\nISSUES: none\nBACKLOG: none\n```\nmajor a.py:1 leak\nVERDICT: GO\n",  # an example in a code block
    "ISSUES: none\n- major a.py:1 leak\nVERDICT: GO\n",                     # an item under an inline none
    "ISSUES:\n```\nmajor a.py:1 leak\n```\nVERDICT: GO\n",                   # an issue inside a code block
    "ISSUES:\nBACKLOG: none\nVERDICT: GO\n",                               # an empty ISSUES block
])
def test_doubtful_issues_never_back_a_go(tmp_path, answer):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    r = _run(bank, *_evidence(bank, answer))
    assert r.returncode == 1 and "verdict refused" in r.stderr, answer
    assert "verdict" not in _team(bank)["tracks"][0]


@pytest.mark.parametrize("block", ["ISSUES: none", "ISSUES:\n- none", "**ISSUES:** None."])
def test_a_plain_none_still_backs_a_go(tmp_path, block):
    bank, t = _ready(tmp_path)
    assert _begin(bank, t).returncode == 0
    r = _run(bank, *_evidence(bank, f"{block}\nBACKLOG: none\nVERDICT: GO\n"))
    assert r.returncode == 0, r.stderr
