"""Governed work through native commands and public event-bus child execution."""

import json
import subprocess
from pathlib import Path

import pytest
from test_pi_native_commands import ROOT, bank, host


def project(
    tmp_path,
    steps="implement, verify, review, judge, done",
    named=False,
    model="opus",
    agent="mb-developer",
    backend="nico",
):
    mb = bank(tmp_path / ".memory-bank")
    (mb / "plans").mkdir()
    source = mb / "plans/2026-10-05_feature_sample.md"
    source.write_text(
        "---\ntitle: Sample\nstatus: in_progress\ntype: feature\n---\n\n<!-- mb-stage:1 -->\n## Stage 1: Sample\n\n**Role:** developer\n**Status:** pending\n\n- [ ] observable outcome\n"
    )
    yaml = f"""version: 1
roles:
  developer: {{agent: {agent}, model: {model}}}
  verifier: {{agent: plan-verifier}}
  reviewer: {{agent: mb-reviewer}}
  judge: {{agent: mb-judge, model: sonnet}}
workflow:
  default: sample-flow
workflows:
  sample-flow:
    steps: [{steps}]
    entrypoint: plan_or_spec
    loop: {{max_cycles: 2, returns_to: verify}}
review:
  enabled: {str("review" in steps).lower()}
  severity_gate: {{blocker: 0, major: 0, minor: 3}}
protected_paths: ['.env*']
"""
    path = mb / "pipeline.yaml"
    # This battery exercises the Nico contract; selection is by bank policy.
    config = f"pi_subagent_backend={backend}\n" if backend else ""
    if named:
        (mb / "pipelines").mkdir()
        path = mb / "pipelines/native-test.yaml"
        config += "pipeline=native-test\n"
    if config:
        (mb / ".mb-config").write_text(config)
    path.write_text(yaml)
    return mb, source


def evidence(mb):
    slots = list((mb / ".work-state").glob("*.json"))
    return [json.loads(p.read_text()) for p in slots]


@pytest.mark.parametrize(
    "named,steps,expected",
    [
        (False, "implement, verify, done", ["mb-developer", "plan-verifier"]),
        (
            True,
            "implement, verify, review, judge, done",
            ["mb-developer", "plan-verifier", "mb-reviewer", "mb-judge"],
        ),
    ],
)
def test_named_pipeline_dispatch_and_durable_outputs(tmp_path, named, steps, expected):
    mb, source = project(tmp_path, named=named, steps=steps)
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert not result.get("error"), result
    assert [row["agent"] for row in result["launches"]] == expected, result
    for row in result["launches"]:
        assert row["context"] == "fresh"
        assert row.get("model") is None, "Legacy aliases must inherit current provider/model"
        assert row["output"] and __import__("pathlib").Path(row["output"]).is_file()
    states = evidence(mb)
    assert len(states) == 1 and states[0]["phase"] == "done", states
    assert states[0]["source_path"] == str(source)
    assert states[0]["item_no"] == 1 and states[0]["source_topic"] == "feature_sample"
    assert states[0].get("eval_gate") != "verified:red_green"
    assert "- [x] observable outcome" in source.read_text()  # flipped by mb-work-checkbox.sh after done


@pytest.mark.parametrize(
    "step,verdict", [("verify", "FAIL"), ("review", "CHANGES_REQUESTED"), ("judge", "NO_GO")]
)
def test_negative_gate_retains_open_source_and_run(tmp_path, step, verdict):
    mb, source = project(tmp_path)
    result = host(
        tmp_path,
        tmp_path,
        args="work sample --range 1",
        negative={"step": step, "verdict": verdict},
    )
    assert result.get("error"), result
    assert evidence(mb) and all(s["phase"] != "done" for s in evidence(mb)), result
    assert "- [ ] observable outcome" in source.read_text()
    assert not any(row["key"].startswith("done") for row in result["launches"])


@pytest.mark.parametrize("step", ["verify", "review", "judge"])
def test_malformed_verdict_never_closes(tmp_path, step):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", malformed=step)
    assert result.get("error"), result
    assert evidence(mb) and all(s["phase"] != "done" for s in evidence(mb))
    assert "- [ ] observable outcome" in source.read_text()


def test_infrastructure_failure_is_explicit_no_inline(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", offline=True)
    assert result.get("error") and "RPC" in result["error"], result
    assert not result["launches"]
    assert not any(m["kind"] == "user" for m in result["messages"])
    assert "- [ ] observable outcome" in source.read_text()


@pytest.mark.parametrize(
    "model,authorization,allowed",
    [
        ("anthropic/claude-opus-4", "", False),
        ("anthropic/claude-opus-4", " --authorize-provider anthropic", True),
        ("anthropic/claude-opus-4", " --authorize-provider openai", False),
        ("anthropic/missing", " --authorize-provider anthropic", False),
        ("ambiguous-model", "", False),
    ],
)
def test_cross_provider_override_requires_run_specific_owner_authorization(
    tmp_path, model, authorization, allowed
):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args=f"work sample --range 1 --model {model}{authorization}")
    if allowed:
        assert not result.get("error"), result
        assert result["launches"] and all(row["model"] == model for row in result["launches"])
        identity = json.loads(
            next((mb / "reports/native-work").rglob("identity-1.json")).read_text()
        )
        assert identity["ownerAuthorization"] == {
            "runId": evidence(mb)[0]["run_id"],
            "provider": "anthropic",
        }
    else:
        assert result.get("error") and not result["launches"], result
        assert all(s["phase"] != "done" for s in evidence(mb))


def test_missing_agent_preflight_refuses_before_launch(tmp_path):
    project(tmp_path, agent="missing-agent")
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert result.get("error") and not result["launches"], result


def test_cancel_stops_owned_run_and_preserves_source(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", cancel=True)
    assert result.get("error") and result["cancelled"], result
    assert all(s["phase"] != "done" for s in evidence(mb))
    assert "- [ ] observable outcome" in source.read_text()


def test_concurrent_command_does_not_duplicate_steps(tmp_path):
    project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", concurrent=True)
    assert [row["agent"] for row in result["launches"]].count("mb-developer") == 1, result


def test_exhausted_fix_cycles_stay_open(tmp_path):
    mb, source = project(tmp_path, steps="implement, verify, review, judge, fix, done")
    result = host(
        tmp_path,
        tmp_path,
        args="work sample --range 1",
        negative={"step": "judge", "verdict": "NO_GO"},
    )
    assert result.get("error") and "cycle" in result["error"].lower(), result
    assert evidence(mb)[0]["phase"] != "done"
    assert evidence(mb)[0]["cycle"] >= 2
    assert sum(r["key"].startswith("fix-") for r in result["launches"]) == 2
    assert "- [ ] observable outcome" in source.read_text()


def add_second_stage(source):
    source.write_text(
        source.read_text()
        + "\n<!-- mb-stage:2 -->\n## Stage 2: Second\n\n**Role:** developer\n**Status:** pending\n\n- [ ] second outcome\n"
    )


def test_medium_plan_cadence_verifies_once_after_the_last_item(tmp_path):
    mb, source = project(tmp_path, steps="implement, verify, done")
    add_second_stage(source)
    result = host(tmp_path, tmp_path, args="work sample")
    assert not result.get("error"), result
    assert [r["key"] for r in result["launches"]] == [
        "implement-1-0",
        "implement-2-0",
        "verify-2-0",
    ]
    assert "self-check" in result["launches"][0]["task"]
    assert "- [x] observable outcome" in source.read_text()
    assert "- [x] second outcome" in source.read_text()


def test_verify_fail_redispatches_the_implementer_then_closes(tmp_path):
    mb, source = project(tmp_path, steps="implement, verify, done")
    result = host(
        tmp_path,
        tmp_path,
        args="work sample --range 1",
        negative={"step": "verify", "verdict": "FAIL", "cycle": 0},
    )
    assert not result.get("error"), result
    assert [r["key"] for r in result["launches"]] == [
        "implement-1-0",
        "verify-1-0",
        "fix-1-1",
        "verify-1-1",
    ]
    assert result["launches"][2]["agent"] == "mb-developer"
    assert evidence(mb)[0]["phase"] == "done" and "verify_fail" in evidence(mb)[0]["steps"]
    assert "- [x] observable outcome" in source.read_text()


def test_review_changes_requested_enters_the_fix_loop(tmp_path):
    mb, source = project(tmp_path, steps="implement, verify, review, fix, done")
    result = host(
        tmp_path,
        tmp_path,
        args="work sample --range 1",
        negative={"step": "review", "verdict": "CHANGES_REQUESTED", "cycle": 0},
    )
    assert not result.get("error"), result
    assert [r["key"] for r in result["launches"]] == [
        "implement-1-0",
        "verify-1-0",
        "review-1-0",
        "fix-1-1",
        "verify-1-1",
        "review-1-1",
    ]
    assert evidence(mb)[0]["phase"] == "done"


def test_enabled_qa_refuses_instead_of_being_skipped(tmp_path):
    mb, source = project(tmp_path)
    pipeline = mb / "pipeline.yaml"
    pipeline.write_text(pipeline.read_text() + "qa: {enabled: true}\n")
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert result.get("error") and "QA" in result["error"], result
    assert not result["launches"]


def test_implementer_escalation_halts_with_the_item_open(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", escalate=True)
    assert result.get("error") and "escalat" in result["error"].lower(), result
    assert [r["agent"] for r in result["launches"]] == ["mb-developer"]
    assert all(s["phase"] != "done" for s in evidence(mb))
    assert "- [ ] observable outcome" in source.read_text()


def test_protected_path_gate_is_not_dropped(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", protected=True)
    assert result.get("error") and ".env.secret" in result["error"], result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_budget_gate_is_not_dropped(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1 --budget 5", tokens=10)
    assert result.get("error") and "budget" in result["error"].lower(), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_explicit_codex_cli_reviewer_receives_no_native_override(tmp_path):
    mb, source = project(tmp_path)
    pipeline = mb / "pipeline.yaml"
    pipeline.write_text(
        pipeline.read_text().replace(
            "agent: mb-reviewer", "agent: codex-cli, model: gpt-5.6-sol, thinking: xhigh"
        )
    )
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert not result.get("error"), result
    assert any(r["agent"] == "codex-cli" and "model" not in r for r in result["launches"]), result


def test_configured_main_review_requires_independent_receipt(tmp_path):
    mb, source = project(tmp_path)
    pipeline = mb / "pipeline.yaml"
    pipeline.write_text(
        pipeline.read_text().replace(
            "agent: mb-reviewer", "agent: mb-reviewer, parallel_with: main-agent"
        )
    )
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert result.get("error") and "main" in result["error"].lower(), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_work_alias_executes_pipeline_not_prompt(tmp_path):
    project(tmp_path)
    result = host(tmp_path, tmp_path, command="work", args="sample --range 1")
    assert not result.get("error") and result["launches"], result
    assert not any(m["kind"] == "user" for m in result["messages"])


def test_resume_reverifies_without_resetting_prior_run(tmp_path):
    mb, source = project(tmp_path)
    first = host(
        tmp_path,
        tmp_path,
        args="work sample --range 1",
        negative={"step": "verify", "verdict": "FAIL"},
    )
    assert first.get("error")
    run = evidence(mb)[0]
    second = host(tmp_path, tmp_path, args=f"work sample --range 1 --resume-run {run['run_id']}")
    assert not second.get("error"), second
    assert [r["agent"] for r in second["launches"]] == ["plan-verifier", "mb-reviewer", "mb-judge"]
    assert len(evidence(mb)) == 1 and evidence(mb)[0]["phase"] == "done"
    assert first["launches"][-1]["output"] != second["launches"][0]["output"]
    assert evidence(mb)[0]["steps"].count("implement") == 1


def test_runtime_usage_not_child_prose_controls_budget(tmp_path):
    mb, source = project(tmp_path)
    result = host(
        tmp_path, tmp_path, args="work sample --range 1 --budget 5", tokens=0, runtimeTokens=10
    )
    assert result.get("error") and "budget" in result["error"].lower(), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_late_terminal_failure_cannot_approve_output(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", failedChild=True)
    assert result.get("error"), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_same_source_live_slot_refuses_new_command(tmp_path):
    mb, source = project(tmp_path)
    host(
        tmp_path,
        tmp_path,
        args="work sample --range 1",
        negative={"step": "verify", "verdict": "FAIL"},
    )
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert result.get("error") and "claimed" in result["error"], result
    assert not result["launches"]
    assert len(evidence(mb)) == 1


def test_paused_child_cannot_close_even_with_exit_zero(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", pausedChild=True)
    assert result.get("error"), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_judge_go_with_failed_acceptance_never_closes(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", judgeUnmet=True)
    assert result.get("error"), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_go_with_backlog_registers_before_done(tmp_path):
    mb, source = project(tmp_path)
    (mb / "backlog.md").write_text("# Backlog\n\n## Ideas\n")
    result = host(tmp_path, tmp_path, args="work sample --range 1", backlog=True)
    assert not result.get("error"), result
    assert "Native follow-up" in (mb / "backlog.md").read_text()
    assert evidence(mb)[0]["phase"] == "done"


def test_go_with_backlog_passes_despite_similar_out_of_scope_entry(tmp_path):
    mb, source = project(tmp_path)
    (mb / "backlog.md").write_text(
        "# Backlog\n\n## Ideas\n\n## Out of scope\n\n"
        "### I-050 \u2014 Native follow-up measured nonblocking concern [LOW, WONTFIX, 2026-03-01]\n\n"
        "**Reason:** not now\n"
    )
    result = host(tmp_path, tmp_path, args="work sample --range 1", backlog=True)
    assert not result.get("error"), result
    assert "source:" in (mb / "backlog.md").read_text().split("## Out of scope")[0]
    assert evidence(mb)[0]["phase"] == "done"


def test_unbound_main_review_receipt_cannot_close(tmp_path):
    mb, source = project(tmp_path)
    pipeline = mb / "pipeline.yaml"
    pipeline.write_text(
        pipeline.read_text().replace(
            "agent: mb-reviewer", "agent: mb-reviewer, parallel_with: main-agent"
        )
    )
    receipt = tmp_path / "main.json"
    receipt.write_text(
        json.dumps(
            {"verdict": "APPROVED", "counts": {"blocker": 0, "major": 0, "minor": 0}, "issues": []}
        )
    )
    result = host(tmp_path, tmp_path, args=f"work sample --range 1 --main-review {receipt}")
    assert result.get("error"), result
    assert all(s["phase"] != "done" for s in evidence(mb))


def test_ensemble_profile_is_not_silently_reduced_to_single_review(tmp_path):
    mb, source = project(tmp_path)
    pipeline = mb / "pipeline.yaml"
    pipeline.write_text(
        pipeline.read_text().replace(
            "    entrypoint: plan_or_spec",
            "    review_profile: ensemble\n    entrypoint: plan_or_spec",
        )
    )
    result = host(tmp_path, tmp_path, args="work sample --range 1")
    assert result.get("error") and "ensemble" in result["error"].lower(), result
    assert not result["launches"]


def test_cancel_during_spawn_retains_and_stops_child_identity(tmp_path):
    mb, source = project(tmp_path)
    result = host(tmp_path, tmp_path, args="work sample --range 1", cancelDuringSpawn=True)
    assert result.get("error") and result["cancelled"], result
    assert list((mb / "reports/native-work").rglob("*.launch.json"))
    assert all(s["phase"] != "done" for s in evidence(mb))


def verify_inputs(mb):
    """Snapshot the source, bank bookkeeping and run slots, excluding new receipts."""
    return {
        path.relative_to(mb): path.read_bytes()
        for path in mb.rglob('*')
        if path.is_file() and 'reports' not in path.relative_to(mb).parts
    }


@pytest.mark.parametrize('backend,target', [('tintin', 'sample'), ('nico', '')])
def test_standalone_verify_checks_whole_source_without_closing(tmp_path, monkeypatch, backend, target):
    mb, source = project(tmp_path, named=True, backend=backend)
    source.write_text(source.read_text() + '\n<!-- mb-stage:2 -->\n## Stage 2: Already done\n\n- [x] prior outcome\n')
    slots = mb / '.work-state'
    slots.mkdir()
    slot = slots / 'verification-test.json'
    slot.write_text(json.dumps({'run_id': slot.stem, 'phase': 'verify', 'source': 'plan',
                                'source_path': str(source), 'item_no': 2, 'cycle': 1}))
    if not target:
        monkeypatch.setenv('MB_WORK_RUN_ID', slot.stem)
    prior = mb / 'reports/native-verify/prior-run/verdict.json'
    prior.parent.mkdir(parents=True)
    prior.write_text('{"verdict":"FAIL","report":"Previous failure"}\n')
    prior_bytes = prior.read_bytes()
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args=f'verify {target}', concurrent=True)
    assert not result.get('error'), result
    launch, = result['launches']
    assert (launch['agent'], launch['context'], launch['backend']) == ('plan-verifier', 'fresh', backend)
    assert str(source) in launch['task'] and 'agreements.md' not in launch['task']
    assert 'Stage 2: Already done' in launch['task']
    message, = [m for m in result['messages'] if m.get('customType') == 'mb-native-verify']
    assert json.loads(message['content'])['verdict'] == 'PASS'
    assert not any(m['kind'] == 'user' for m in result['messages'])
    identity_path, = (mb / 'reports/native-verify').glob('*/identity.json')
    folder = identity_path.parent
    identity = json.loads(identity_path.read_text())
    assert identity['source_path'] == str(source) and identity['source'] == 'plan'
    assert [item['item_no'] for item in identity['items']] == [1, 2]
    launch_id = json.loads((folder / 'verifier.json.launch.json').read_text())['runId']
    terminal = json.loads((folder / 'verifier.json.terminal.json').read_text())
    assert terminal['success'] is True and terminal['runId'] == launch_id
    assert json.loads((folder / 'verdict.json').read_text())['verdict'] == 'PASS'
    assert verify_inputs(mb) == before and prior.read_bytes() == prior_bytes


@pytest.mark.parametrize('options,error', [
    ({'negative': {'step': 'verify', 'verdict': 'FAIL'}}, 'Verification FAIL'),
    ({'negative': {'step': 'verify', 'verdict': 'pass'}}, 'Malformed verify verdict'),
    ({'malformed': 'verify'}, 'Malformed verify verdict'),
])
def test_standalone_verify_fails_on_negative_or_malformed_verdict(tmp_path, options, error):
    mb, _ = project(tmp_path)
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample', **options)
    assert error in result.get('error', ''), result
    assert [row['agent'] for row in result['launches']] == ['plan-verifier']
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text())['verdict'] != 'PASS'
    assert not result['messages'] and verify_inputs(mb) == before


@pytest.mark.parametrize('backend,error', [('nico', 'RPC child failed'), ('tintin', 'Tintin child failed')])
def test_standalone_verify_retains_failed_dispatch_without_claiming_terminal(tmp_path, backend, error):
    mb, _ = project(tmp_path, backend=backend)
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample', failedChild=True)
    assert error in result.get('error', ''), result
    launch, = result['launches']
    assert (launch['agent'], launch['backend']) == ('plan-verifier', backend)
    path, = (mb / 'reports/native-verify').glob('*/verifier.json.launch.json')
    folder = path.parent
    launched = json.loads(path.read_text())
    disposition = json.loads((folder / 'verifier.json.dispatch.json').read_text())
    assert disposition['runId'] == launched['runId'] and disposition['backend'] == backend
    assert disposition['disposition'] == 'dispatch-error' and error in disposition['error']
    assert not {'state', 'success', 'exitCode'} & disposition.keys()
    assert not (folder / 'verifier.json.terminal.json').exists()
    assert json.loads((folder / 'verdict.json').read_text())['verdict'] is None
    assert not result['messages'] and verify_inputs(mb) == before


@pytest.mark.parametrize('reply,error', [
    ('lost', 'Selected Tintin spawn unavailable or timed out'),
    ('conflicting', 'Tintin spawn omitted/conflicted native child identity'),
])
def test_standalone_verify_retains_owned_child_without_valid_spawn_reply(tmp_path: Path, reply: str, error: str):
    mb, _ = project(tmp_path, backend='tintin')
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample', spawnReply=reply)
    assert error in result.get('error', ''), result
    launch, = result['launches']
    assert (launch['key'], launch['agent'], launch['backend']) == ('verify-source', 'plan-verifier', 'tintin')
    assert result['controls'] == ['tintin']
    child_id, = result['tintinStops']
    assert child_id == 'tintin-child-1'
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    folder = receipt.parent
    binding = {'runId': child_id, 'backend': 'tintin', 'acknowledged': False}
    assert json.loads((folder / 'verifier.json.launch.json').read_text()) == binding
    disposition = json.loads((folder / 'verifier.json.dispatch.json').read_text())
    assert disposition == {**binding, 'disposition': 'dispatch-error', 'error': error}
    assert not (folder / 'verifier.json.terminal.json').exists()
    assert json.loads(receipt.read_text())['verdict'] is None
    assert not result['messages'] and verify_inputs(mb) == before


@pytest.mark.parametrize('reply,error', [
    ('lost', 'Selected Tintin spawn unavailable or timed out'),
    ('delayed', 'Tintin wrong-owner terminal record'),
])
def test_standalone_verify_rejects_early_unowned_terminal(tmp_path: Path, reply: str, error: str):
    mb, _ = project(tmp_path, backend='tintin')
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample', spawnReply=reply, earlyInvalidTerminal=True)
    assert error in result.get('error', ''), result
    launch, = result['launches']
    assert (launch['key'], launch['agent'], launch['backend']) == ('verify-source', 'plan-verifier', 'tintin')
    assert result['controls'] == ['tintin'] and result['tintinStops'] == ['tintin-child-1']
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    folder = receipt.parent
    binding = {'runId': 'tintin-child-1', 'backend': 'tintin'}
    if reply == 'lost':
        binding['acknowledged'] = False
    assert json.loads((folder / 'verifier.json.launch.json').read_text()) == binding
    disposition = json.loads((folder / 'verifier.json.dispatch.json').read_text())
    assert disposition == {**binding, 'disposition': 'dispatch-error', 'error': error}
    assert not (folder / 'verifier.json.terminal.json').exists()
    assert not (folder / 'verifier.json').exists()
    assert json.loads(receipt.read_text())['verdict'] is None
    assert not result['messages'] and verify_inputs(mb) == before


def test_standalone_verify_does_not_bind_reply_to_an_invalid_observed_id(tmp_path: Path):
    mb, _ = project(tmp_path, backend='tintin')
    result = host(tmp_path, tmp_path, args='verify sample', invalidObservedId=True)
    assert 'omitted/conflicted native child identity' in result.get('error', ''), result
    assert not result['tintinStops'] and not result['messages']
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text())['verdict'] is None
    assert not list(receipt.parent.glob('verifier.json.*.json'))


def test_standalone_verify_stops_observed_child_even_if_launch_receipt_cannot_be_saved(tmp_path: Path):
    mb, _ = project(tmp_path, backend='tintin')
    result = host(tmp_path, tmp_path, args='verify sample', spawnReply='lost', blockLaunchReceipt=True)
    assert result['tintinStops'] == ['tintin-child-1'] and not result['messages'], result
    assert 'EISDIR' in result.get('error', '') and 'timed out' in result['error'], result
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text())['verdict'] is None
    assert not (receipt.parent / 'verifier.json.terminal.json').exists()


@pytest.mark.parametrize('selection,task_range,scope', [
    ('sample', '1', [1]),
    ('sample', '"1-2" # full task range is still ranged', [1, 2]),
    ('sample', None, [1, 2]),
    ('linked', '1', [1, 2]),
], ids=['ranged', 'full-range', 'unranged', 'direct'])
def test_standalone_verify_audits_selected_wrapper_and_scoped_spec_or_whole_direct_spec(
    tmp_path, selection, task_range, scope,
):
    mb, wrapper = project(tmp_path)
    tasks = linked_tasks(mb, wrapper, task_range)
    assert 'REQ-003' in tasks.with_name('requirements.md').read_text()
    assert 'REQ-003' not in tasks.read_text()
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args=f'verify {selection}')
    assert not result.get('error'), result
    launch, = result['launches']
    prompt = launch['task']
    assert launch['agent'] == 'plan-verifier'
    assert f'Source file: {json.dumps(str(tasks))}' in prompt and 'Source kind: spec' in prompt
    for name in ['requirements.md', 'design.md']:
        assert str(tasks.with_name(name)) in prompt
    identity, = (mb / 'reports/native-verify').glob('*/identity.json')
    value = json.loads(identity.read_text())
    assert value['source_path'] == str(tasks)
    assert value['resolvedPath'] == str(wrapper if selection == 'sample' else tasks)
    assert [item['item_no'] for item in value['items']] == scope
    inventory = next(line for line in prompt.splitlines() if line.startswith('Resolved item inventory (JSON data): '))
    assert json.loads(inventory.split(': ', 1)[1]) == value['items']
    if selection == 'sample':
        assert f'Plan wrapper: {json.dumps(str(wrapper))}' in prompt
        assert 'Plan DoD' in prompt and 'Spec REQ coverage' in prompt
        if task_range is None:
            assert 'Verify: whole spec' in prompt and 'all spec REQs' in prompt
            assert 'including those not covered by any task' in prompt and 'Covers union' not in prompt
        else:
            assert 'Covers union' in prompt and 'Do not audit unselected tasks' in prompt
            assert 'Verify: whole spec' not in prompt
    else:
        assert str(wrapper) not in prompt and 'Verify: whole spec' in prompt
    assert verify_inputs(mb) == before


def linked_tasks(mb: Path, wrapper: Path, task_range: str | None = '1') -> Path:
    metadata = 'type: feature\nlinked_spec: specs/linked\n'
    if task_range is not None:
        metadata += f'tasks: {task_range}\n'
    wrapper.write_text(wrapper.read_text().replace('type: feature\n', metadata)
                       .replace('observable outcome', 'wrapper-only DoD'))
    spec = mb / 'specs/linked'
    spec.mkdir(parents=True)
    (spec / 'design.md').write_text('# Design\n')
    (spec / 'requirements.md').write_text(
        '# Requirements\n\n- REQ-001: Preserve data.\n- REQ-002: Log results.\n- REQ-003: Report failures.\n'
    )
    tasks = spec / 'tasks.md'
    tasks.write_text('# Tasks\n\n<!-- mb-task:1 -->\n## Task 1: Selected\n\n**Covers:** REQ-001\n\n**DoD:**\n- [ ] selected outcome\n'
                     '\n<!-- mb-task:2 -->\n## Task 2: Not selected\n\n**Covers:** REQ-002\n\n**DoD:**\n- [ ] outside slice\n')
    return tasks


@pytest.mark.parametrize('changed_source', ['wrapper', 'tasks'])
def test_standalone_verify_refuses_changed_wrapper_or_tasks(tmp_path, changed_source):
    mb, wrapper = project(tmp_path, backend='tintin')
    tasks = linked_tasks(mb, wrapper)
    path = wrapper if changed_source == 'wrapper' else tasks
    result = host(tmp_path, tmp_path, args='verify sample', mutateVerifySource=str(path))
    assert 'changed during dispatch' in result.get('error', ''), result
    assert not result['messages']
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text())['verdict'] is None


def test_standalone_verify_requires_canonical_agreement_with_parenthesized_source(tmp_path):
    mb, _ = project(tmp_path, backend='tintin')
    agree = ['bash', str(ROOT / 'scripts/mb-agree.sh')]
    subprocess.run([*agree, 'add', 'Preserve data; see AGR-900.', '--source', 'Owner (review)', str(mb)],
                   cwd=tmp_path, check=True, capture_output=True, text=True)
    active = subprocess.run([*agree, 'list', str(mb)], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert '- AGR-001 (' in active.stdout and 'Owner (review)): Preserve data' in active.stdout
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample')
    assert 'AGR-001' in result.get('error', '') and not result['messages'], result
    identity, = (mb / 'reports/native-verify').glob('*/identity.json')
    assert json.loads(identity.read_text())['activeAgreementIds'] == ['AGR-001']
    assert verify_inputs(mb) == before


AGREEMENT_REPORT = 'No blocking findings.'
AGREEMENT_CLASSES = {
    'AGR-001': {'status': 'satisfied', 'evidence': 'The diff leaves data untouched.'},
    'AGR-102': {'status': 'not-applicable', 'evidence': 'No release was attempted.'},
}
VIOLATED_AGREEMENTS = {**AGREEMENT_CLASSES, 'AGR-001': {'status': 'violated', 'evidence': 'The diff removes data.'}}


@pytest.mark.parametrize('verdict,fields,diagnostic', [
    pytest.param('PASS', {'agreements': AGREEMENT_CLASSES, 'report': AGREEMENT_REPORT}, None, id='valid'),
    pytest.param('PASS', {}, 'AGR-001', id='no-mapping'),
    pytest.param('PASS', {'agreements': {'AGR-001': AGREEMENT_CLASSES['AGR-001']},
                         'report': AGREEMENT_REPORT}, 'AGR-102', id='missing-id'),
    pytest.param('PASS', {'agreements': {**AGREEMENT_CLASSES, 'AGR-900': AGREEMENT_CLASSES['AGR-001']},
                         'report': AGREEMENT_REPORT}, 'AGR-900', id='unknown-id'),
    pytest.param('PASS', {'agreements': {'AGR-001': 'satisfied', 'AGR-102': 'not-applicable'},
                         'report': 'AGR-001\nAGR-102'}, 'AGR-001', id='ids-only-report'),
    pytest.param('PASS', {'agreements': {**AGREEMENT_CLASSES, 'AGR-001': {'status': 'approved', 'evidence': 'Found.'}},
                         'report': AGREEMENT_REPORT}, 'status', id='invalid-status'),
    pytest.param('PASS', {'agreements': {**AGREEMENT_CLASSES, 'AGR-001': {'status': 'satisfied', 'evidence': ' '}},
                         'report': AGREEMENT_REPORT}, 'evidence', id='blank-evidence'),
    pytest.param('PASS', {'agreements': {**AGREEMENT_CLASSES, 'AGR-001': {'status': 'satisfied', 'evidence': 123}},
                         'report': AGREEMENT_REPORT}, 'evidence', id='invalid-evidence'),
    pytest.param('PASS', {'agreements': VIOLATED_AGREEMENTS, 'report': AGREEMENT_REPORT}, 'violated', id='violation'),
    pytest.param('PASS', {'agreements': AGREEMENT_CLASSES, 'report': ' '}, 'report', id='blank-report'),
    pytest.param('PASS', {'agreements': {**AGREEMENT_CLASSES, 'AGR-001': {'status': 'satisfied', 'evidence': '`AGR-001`'}},
                         'report': AGREEMENT_REPORT}, 'evidence', id='id-only-evidence'),
    pytest.param('PASS', {'agreements': AGREEMENT_CLASSES, 'report': '1. **AGR-001**\n2. `AGR-102`'},
                 'report', id='id-list-only-report'),
    pytest.param('FAIL', {'report': 'A real DoD failure'}, 'AGR-001', id='fail-with-diagnostic'),
    pytest.param('FAIL', {'agreements': VIOLATED_AGREEMENTS, 'report': 'Data loss'}, 'Data loss', id='fail-with-evidence'),
])
def test_standalone_verify_validates_exact_active_agreement_classifications(tmp_path, verdict, fields, diagnostic):
    mb, _ = project(tmp_path, backend='tintin')
    registry = mb / 'agreements.md'
    registry.write_text('# Agreements\n\n## Active\n\n- AGR-001 (2026-10-05): Preserve data; see AGR-900.\n'
                        '- AGR-102 (2026-10-05): Release requirements.\n\n## Deferred\n\n'
                        '- AGR-002 (2026-10-05): Later.\n\n## Archive\n\n- AGR-003 (2026-10-05): Retired.\n')
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample', verifyResult={'verdict': verdict, **fields})
    launch, = result['launches']
    assert verify_inputs(mb) == before
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    value = json.loads(receipt.read_text())
    if diagnostic is None:
        assert not result.get('error'), result
        assert value == {'verdict': 'PASS', **fields}
    else:
        assert result.get('error') and not result['messages'], result
        assert value['verdict'] != 'PASS' and diagnostic in receipt.read_text()
        if verdict == 'FAIL':
            assert value['verdict'] == 'FAIL' and value['report'] == fields['report']
            if 'agreements' in fields:
                assert value == {'verdict': verdict, **fields}
            else:
                assert diagnostic in value['agreementDiagnostic']
    assert str(registry) in launch['task'] and json.dumps(list(AGREEMENT_CLASSES), separators=(',', ':')) in launch['task']
    assert all(agr not in launch['task'] for agr in ['AGR-002', 'AGR-003', 'AGR-900'])


def test_standalone_verify_accepts_present_registry_with_no_active_agreements(tmp_path):
    mb, _ = project(tmp_path)
    (mb / 'agreements.md').write_text('# Agreements\n\n## Active\n\n## Deferred\n\n- AGR-001 (2026-10-05): Later.\n')
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify sample', verifyResult={'verdict': 'PASS', 'report': AGREEMENT_REPORT})
    assert not result.get('error'), result
    launch, = result['launches']
    assert 'agreements.md' not in launch['task'] and verify_inputs(mb) == before
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text()) == {'verdict': 'PASS', 'report': AGREEMENT_REPORT}


@pytest.mark.parametrize('registry, fields', [
    pytest.param(None, {}, id='missing-registry-bare-pass'),
    pytest.param('# Agreements\n\n## Active\n', {}, id='empty-registry-bare-pass'),
    pytest.param(None, {'report': '  '}, id='blank-report'),
    pytest.param(None, {'report': 'AGR-001'}, id='id-only-report'),
])
def test_standalone_verify_rejects_pass_without_substantive_report(tmp_path: Path, registry: str | None, fields: dict[str, str]):
    mb, _ = project(tmp_path)
    if registry is not None:
        (mb / 'agreements.md').write_text(registry)
    result = host(tmp_path, tmp_path, args='verify sample', verifyResult={'verdict': 'PASS', **fields})
    assert 'report' in result.get('error', '') and not result['messages'], result
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text())['verdict'] is None


@pytest.mark.parametrize('raw', [
    pytest.param('{"verdict":"FAIL","verdict":"PASS","report":"No blocking findings."}', id='top-level'),
    pytest.param(r'{"verdict":"PASS","report":"No blocking findings.","agreements":{'
                 r'"AGR-001":{"status":"violated","evidence":"Data loss."},'
                 r'"AGR-\u003001":{"status":"satisfied","evidence":"Data preserved."}}}', id='escaped-agreement-id'),
    pytest.param('{"verdict":"PASS","report":"No blocking findings.","agreements":{'
                 '"AGR-001":{"status":"violated","status":"satisfied","evidence":"Data preserved."}}}',
                 id='nested-status'),
])
def test_standalone_verify_rejects_duplicate_keys_before_verdict_validation(tmp_path: Path, raw: str):
    mb, _ = project(tmp_path, backend='tintin')
    if '"agreements"' in raw:
        (mb / 'agreements.md').write_text('# Agreements\n\n## Active\n\n- AGR-001 (2026-10-05): Preserve data.\n')
    result = host(tmp_path, tmp_path, args='verify sample', rawVerifyResult=raw)
    assert 'Malformed verify verdict' in result.get('error', '') and not result['messages'], result
    receipt, = (mb / 'reports/native-verify').glob('*/verdict.json')
    assert json.loads(receipt.read_text())['verdict'] is None


@pytest.mark.parametrize('args,options,error', [
    ('verify', {}, 'Specify the exact'),
    ('verify missing', {}, 'not found'),
    ('verify --mb=/tmp', {}, 'Specify the exact'),
    ('verify sample', {'unbound': True}, 'ready native extension'),
])
def test_standalone_verify_refuses_without_fallback(tmp_path, args, options, error):
    mb, source = project(tmp_path)
    (mb / 'roadmap.md').write_text(
        f'<!-- mb-active-plans -->\n- [{source.stem}](plans/{source.name})\n<!-- /mb-active-plans -->\n'
    )
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args=args, **options)
    assert error in result.get('error', ''), result
    assert not result['launches'] and not result['messages']
    assert verify_inputs(mb) == before


@pytest.mark.parametrize('target', ['other', 'other/'])
def test_standalone_verify_never_imports_openspec(tmp_path, target):
    mb, _ = project(tmp_path)
    (tmp_path / 'openspec/changes/other').mkdir(parents=True)
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args=f'verify {target}')
    assert 'OpenSpec' in result.get('error', ''), result
    assert not result['launches'] and verify_inputs(mb) == before


def test_standalone_verify_checks_closed_spec_contract_before_launch(tmp_path):
    mb, _ = project(tmp_path)
    spec = mb / 'specs/spec-sample'
    spec.mkdir(parents=True)
    for name in ['requirements', 'design']:
        (spec / f'{name}.md').write_text(f'# {name}\n')
    tasks = spec / 'tasks.md'
    tasks.write_text('# Tasks\n\n<!-- mb-task:1 -->\n## Task 1: Contract\n\n**Layer:** contract\n\n**DoD:**\n- [x] contract closed\n')
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args='verify spec-sample')
    assert '[contract-gate]' in result.get('error', ''), result
    assert not result['launches'] and verify_inputs(mb) == before
    tasks.write_text(tasks.read_text().replace('[x]', '[ ]'))
    result = host(tmp_path, tmp_path, args='verify spec-sample')
    assert not result.get('error'), result
    launch, = result['launches']
    for name in ['requirements.md', 'design.md', 'tasks.md']:
        assert str(spec / name) in launch['task']


def test_standalone_verify_rejects_an_unavailable_configured_model(tmp_path):
    mb, _ = project(tmp_path, named=True, backend="tintin")
    pipeline = mb / "pipelines/native-test.yaml"
    pipeline.write_text(
        pipeline.read_text().replace("agent: plan-verifier", "agent: plan-verifier, model: openai/missing")
    )
    before = verify_inputs(mb)
    result = host(tmp_path, tmp_path, args="verify sample")
    assert "Unavailable model: openai/missing" in result.get("error", ""), result
    assert not result["launches"] and not result["messages"]
    assert verify_inputs(mb) == before


def _result(result):
    return json.loads(next(m["content"] for m in result["messages"] if m.get("customType") == "mb-native-work"))


def test_pi_native_step_stops_after_one_item_and_resumes(tmp_path):
    mb, source = project(tmp_path, steps="implement, done")
    source.write_text(source.read_text() + "<!-- mb-stage:2 -->\n## Stage 2: Next\n\n**Role:** developer\n\n- [ ] second\n")
    first = _result(host(tmp_path, tmp_path, args="work sample --step"))
    assert (first["pause"], len(first["completed"]), first["remaining"]) == ("stage", 1, 1)
    assert "- [ ] second" in source.read_text()
    second = _result(host(tmp_path, tmp_path, args="work sample --step"))
    assert len(second["completed"]) == 1 and "pause" not in second
    assert "- [ ] second" not in source.read_text()


@pytest.mark.parametrize("older", [False, True])
def test_pi_native_resume_ignores_the_pause_mode(tmp_path, older):
    mb, _ = project(tmp_path)
    failed = host(tmp_path, tmp_path, args="work sample --range 1 --step", negative={"step": "verify", "verdict": "FAIL"})
    assert failed.get("error")
    run_id = evidence(mb)[0]["run_id"]
    if older:  # a record from before the pause mode existed
        record = mb / f"reports/native-work/{run_id}/identity-1.json"
        saved = json.loads(record.read_text())
        del saved["workflow"]["pause"]
        record.write_text(json.dumps(saved))
    resumed = host(tmp_path, tmp_path, args=f"work sample --range 1 --resume-run {run_id}")
    assert not resumed.get("error"), resumed


@pytest.mark.parametrize(("steps", "flags", "error"), [
    ("implement", "--step", "'done' step"),
    ("implement, done", "--step --auto", "exclude each other"),
])
def test_pi_native_refuses_an_impossible_step_mode_before_any_launch(tmp_path, steps, flags, error):
    project(tmp_path, steps=steps)
    result = host(tmp_path, tmp_path, args=f"work sample {flags}")
    assert error in result.get("error", "") and not result["launches"], result
