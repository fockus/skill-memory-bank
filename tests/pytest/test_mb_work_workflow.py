"""The native `/mb work` run (AGR-159): args and gate commands on a real bank, the Workflow script under a fake runtime."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "mb_work_workflow.py"
SCRIPT = ROOT / "workflows" / "mb-work.js"

PLAN = """---
type: feature
topic: {topic}
status: in_progress
---
# Plan

## Stages

<!-- mb-stage:1 -->
### Stage 1: Alpha

**Files:** {d}/a.txt

**DoD:**
- [ ] alpha exists

<!-- mb-stage:2 -->
### Stage 2: Beta

**Files:** {d}/b.txt

**DoD:**
- [ ] beta exists

<!-- mb-stage:3 -->
### Stage 3: Gamma

**Blocked-by:** 1, 2

**Files:** {d}/c.txt

**DoD:**
- [ ] gamma exists
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    bank = repo / ".memory-bank"
    (bank / "plans").mkdir(parents=True)
    for topic in ("one", "two"):
        (bank / "plans" / f"2026-12-18_feature_{topic}.md").write_text(PLAN.format(topic=topic, d=topic), encoding="utf-8")
    (repo / "x.txt").write_text("x\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo


def _tool(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    return subprocess.run([sys.executable, str(TOOL), *args], cwd=repo, env=env, capture_output=True, text=True)


def _args(repo: Path, *extra: str) -> dict:
    extra = extra or ("--size", "large")
    r = _tool(repo, "args", "--mb", ".memory-bank", "--target", ".memory-bank/plans/2026-12-18_feature_one.md", *extra)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_args_group_pending_items_into_waves_with_their_commands(repo):
    a = _args(repo)
    (lane,) = a["lanes"]
    assert [[i["n"] for i in w] for w in lane["waves"]] == [[1, 2], [3]]
    assert a["judge"] is None and len(a["reviewers"]) == 1
    item = lane["waves"][0][0]
    assert item["agent"] == "mb-developer" and item["run_id"].endswith("-1-1")
    assert len(json.dumps(a)) < 2100  # the main session types it into the Workflow call
    extra = _args(repo, "--size", "extra")
    assert extra["judge"]["agent"] == "mb-judge" and len(extra["reviewers"]) == 5


def test_begin_and_close_record_an_item_so_the_next_run_starts_after_it(repo):
    plan = repo / ".memory-bank" / "plans" / "2026-12-18_feature_one.md"
    out = _play(_args(repo))
    for label in ("item-1", "item-2"):  # the commands the agents get, from a shell that stands elsewhere
        r = subprocess.run(["bash", "-c", _command(out, label, " begin ")], cwd="/", capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    (repo / "one").mkdir()
    (repo / "one" / "a.txt").write_text("a\n", encoding="utf-8")
    cmds = [_command(out, f"item-{n}", " close ").split(" '<")[0] + f" one/{f}.txt" for n, f in ((1, "a"), (2, "b"))]
    both = [subprocess.Popen(["bash", "-c", c], cwd="/", stdout=subprocess.PIPE, stderr=subprocess.PIPE) for c in cmds]
    assert [p.wait() for p in both] == [0, 0], [p.stderr.read() for p in both]
    text = plan.read_text(encoding="utf-8")
    assert "- [x] alpha exists" in text and "- [x] beta exists" in text and "- [ ] gamma exists" in text
    assert [[i["n"] for i in w] for w in _args(repo)["lanes"][0]["waves"]] == [[3]]


def test_an_item_open_in_another_run_is_refused_until_resumed(repo):
    first = _args(repo)
    item = first["lanes"][0]["waves"][0][0]
    begin = _command(_play(first), "item-1", " begin ")
    assert subprocess.run(["bash", "-c", begin], cwd=repo, capture_output=True).returncode == 0
    target = ("args", "--mb", ".memory-bank", "--target", ".memory-bank/plans/2026-12-18_feature_one.md")
    refused = _tool(repo, *target)
    assert refused.returncode == 4 and "--resume" in refused.stderr
    again = json.loads(_tool(repo, *target, "--resume").stdout)
    assert again["lanes"][0]["waves"][0][0]["run_id"] == item["run_id"]
    begin = _command(_play(again), "item-1", " begin ")
    assert subprocess.run(["bash", "-c", begin], cwd=repo, capture_output=True).returncode == 0


def test_two_plans_become_two_lanes_unless_their_files_overlap(repo):
    plans = [".memory-bank/plans/2026-12-18_feature_one.md", ".memory-bank/plans/2026-12-18_feature_two.md"]
    flags = [x for p in plans for x in ("--target", p)]
    r = _tool(repo, "args", "--mb", ".memory-bank", *flags)
    assert [lane["source"].rsplit("_", 1)[1] for lane in json.loads(r.stdout)["lanes"]] == ["one.md", "two.md"]
    second = repo / plans[1]
    second.write_text(second.read_text(encoding="utf-8").replace("two/b.txt", "one/a.txt"), encoding="utf-8")
    r = _tool(repo, "args", "--mb", ".memory-bank", *flags)
    assert r.returncode == 1 and "share files" in r.stderr


def test_a_contract_task_and_a_finished_plan_are_refused(repo):
    plan = repo / ".memory-bank" / "plans" / "2026-12-18_feature_one.md"
    original = plan.read_text(encoding="utf-8")
    plan.write_text(original.replace("### Stage 1: Alpha\n", "### Stage 1: Alpha\n\n**Layer:** contract\n"), encoding="utf-8")
    target = ("args", "--mb", ".memory-bank", "--target", str(plan))
    assert _tool(repo, *target).returncode == 3
    plan.write_text(original.replace("- [ ]", "- [x]"), encoding="utf-8")
    done = _tool(repo, *target)
    assert done.returncode == 1 and "nothing pending" in done.stderr


def test_gate_is_red_on_a_failing_test_a_project_check_and_a_protected_path(repo):
    assert "red: protected" in _tool(repo, "gate", "--mb", ".memory-bank", "--files", ".env").stdout
    (repo / "calc.py").write_text("def one():\n    return 1\n", encoding="utf-8")
    test = repo / "tests" / "test_calc.py"
    test.parent.mkdir()
    body = "import sys\nsys.path.insert(0, '.')\nfrom calc import one\n\n\ndef test_one_returns_one():\n    assert one() == {}\n"
    (repo / "pyproject.toml").write_text("[project]\nname = 'x'\nversion = '0'\n", encoding="utf-8")
    test.write_text(body.format(2), encoding="utf-8")
    flags = ("gate", "--mb", ".memory-bank", "--files", "calc.py,tests/test_calc.py")
    red = _tool(repo, *flags)
    assert red.returncode == 1 and "red: tests" in red.stdout, red.stdout + red.stderr
    test.write_text(body.format(1), encoding="utf-8")
    ok = _tool(repo, *flags)
    assert ok.returncode == 0 and "gate: ok" in ok.stdout, ok.stdout + ok.stderr
    (repo / ".memory-bank" / "pipeline.yaml").write_text("version: 1\nteam:\n  checks: ['echo boom; exit 3']\n", encoding="utf-8")
    checked = _tool(repo, *flags)
    assert checked.returncode == 1 and "exit 3: boom" in checked.stdout
    (repo / ".memory-bank" / "pipeline.yaml").write_text("version: 1\nteam:\n  checks: ['false']\n", encoding="utf-8")
    quiet = _tool(repo, *flags)
    assert quiet.returncode == 1 and "`false` exit 1: no output" in quiet.stdout


def test_a_selected_test_that_could_not_run_is_red(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import mb_touched_tests as touched

    def answer(**out):
        monkeypatch.setattr(touched, "_run", lambda cmd, cwd: subprocess.CompletedProcess(cmd, 0, json.dumps(out), ""))
        return touched.run(str(tmp_path), ["a.sh"])

    assert answer(tests_pass=None, not_run=["bats"]) == (["tests: selected but not run: bats"], [])
    red, notes = answer(tests_pass=None, reason="no tests map to the change")
    assert red == [] and notes == ["no test ran: no tests map to the change"]

    def failing(known: tuple, **out):
        monkeypatch.setattr(touched, "_run", lambda cmd, cwd: subprocess.CompletedProcess(cmd, 1, json.dumps(out), ""))
        return touched.run(str(tmp_path), ["a.py"], known)

    old = {"file": "tests/test_a.py", "name": "test_old", "error_head": "x"}
    new = {"file": "tests/test_a.py", "name": "test_new", "error_head": "y"}
    known = ("tests/test_a.py::test_old",)
    red, notes = failing(known, tests_pass=False, tests_failed=1, failures=[old])
    assert red == [] and "test_old" in notes[0]
    red, _ = failing(known, tests_pass=False, tests_failed=2, failures=[old, new])
    assert len(red) == 1 and "test_new" in red[0]
    assert failing(known, tests_pass=False, tests_failed=9, failures=[old])[0] == ["tests: failed"]  # a cut list hides failures


# ── the pipeline a project configured (AGR-161) ─────────────────────────────


def _pipeline(repo: Path, text: str) -> None:
    (repo / ".memory-bank" / "pipeline.yaml").write_text("version: 1\n" + text, encoding="utf-8")


def _stages(a: dict) -> tuple:
    return a["route"], a["verify"], len(a["reviewers"]), a["judge"] is not None


BUNDLED = {"small": ("main", False, 0, False), "standard": ("main", True, 0, False),
           "large": ("workflow", True, 1, False), "extra": ("workflow", True, 5, True)}


def test_without_a_project_pipeline_the_size_picks_the_stages(repo):
    assert {s: _stages(_args(repo, "--size", s)) for s in BUNDLED} == BUNDLED
    _pipeline(repo, "team:\n  max_parallel: 2\n")  # a file that configures something else changes nothing
    assert _stages(_args(repo, "--size", "large")) == BUNDLED["large"]


def test_a_pipeline_mapped_to_a_size_really_runs_its_stages(repo):
    _pipeline(repo, "effort_tiers:\n  trivial: governed\n  small: complex\n  large: medium\n")
    trivial = _args(repo, "--size", "trivial")
    assert _stages(trivial) == BUNDLED["extra"]
    labels = _labels(_play(trivial))
    assert "verify" in labels and "judge" in labels and len([x for x in labels if x.startswith("review-")]) == 5
    assert _stages(_args(repo, "--size", "small")) == BUNDLED["large"]
    assert _stages(_args(repo, "--size", "large")) == ("workflow", True, 0, False)


def test_the_default_a_project_chose_beats_the_estimate_but_not_the_user(repo):
    for text in ("workflow:\n  default: governed\n", "hosts:\n  claude-code:\n    preset: governed\n"):
        _pipeline(repo, text)
        assert _stages(_args(repo, "--size", "small")) == BUNDLED["extra"], text
        assert _stages(_args(repo, "--size", "small", "--tier", "small")) == BUNDLED["small"]
        assert _stages(_args(repo, "--size", "small", "--workflow", "complex")) == BUNDLED["large"]


def test_mapping_one_size_keeps_the_project_default_for_the_others(repo):
    _pipeline(repo, "workflow:\n  default: governed\neffort_tiers:\n  trivial: simple\n")
    assert _stages(_args(repo, "--size", "trivial")) == BUNDLED["small"]
    for size in ("small", "standard", "large"):
        assert _stages(_args(repo, "--size", size)) == BUNDLED["extra"], size


def test_roles_cadence_and_a_review_without_a_fix_are_followed(repo):
    _pipeline(repo, "workflow:\n  default: own\nroles:\n  verifier: {agent: my-verifier}\n  judge: {agent: my-judge}\n"
                    "workflows:\n  own:\n    steps: [implement, verify, review, judge, done]\n")
    args = _args(repo, "--size", "small")
    assert args["configured"] and args["lanes"][0]["verifier"]["agent"] == "my-verifier"
    assert args["judge"]["agent"] == "my-judge"
    out = _play(args, review=MAJOR)
    assert "fix" not in _labels(out) and out["res"][0]["decision"] == "NO_GO"
    _pipeline(repo, "hosts:\n  claude-code:\n    preset: complex\n    verify: off\n")
    assert "verify" not in _labels(_play(_args(repo, "--size", "small")))
    _pipeline(repo, "team:\n  max_parallel: 2\n")
    assert _args(repo, "--size", "small")["configured"] is False


def test_own_steps_and_enabled_stages_are_followed_without_the_missing_ones(repo):
    _pipeline(repo, "workflow:\n  default: lean\nworkflows:\n  lean:\n    steps: [implement, review, fix, done]\n")
    out = _play(_args(repo, "--size", "extra"))
    assert "verify" not in _labels(out) and "review" in _labels(out) and "judge" not in _labels(out)
    _pipeline(repo, "review:\n  enabled: true\n")
    assert _stages(_args(repo, "--size", "small"))[2] == 1


def test_a_pipeline_the_workflow_cannot_honour_goes_to_the_script_loop(repo):
    flows = "workflow:\n  default: own\nworkflows:\n  own:\n    "
    target = ("args", "--mb", ".memory-bank", "--target", ".memory-bank/plans/2026-12-18_feature_one.md")
    for text in (flows + "steps: [sdd, implement, verify, done]\n",
                 flows + "steps: [implement, verify, done]\n    verify: {cadence: stage}\n",
                 flows + "steps: [implement, verify, review, fix, done]\n    loop: {after: review, until: severity_gate_pass, returns_to: verify, max_cycles: 6}\n",
                 flows + "steps: [implement, verify, done]\nroles:\n  verifier: {agent: codex-cli}\n",
                 "review:\n  enabled: true\n  severity_gate: {blocker: 0, major: 0, minor: 0}\n"):
        _pipeline(repo, text)
        r = _tool(repo, *target)
        assert r.returncode == 3 and "script-driven loop" in r.stderr, text + r.stderr


def test_reviewers_get_the_checklists_and_the_project_rubric(repo):
    (repo / ".memory-bank" / "review-checklist.md").write_text("- own class\n", encoding="utf-8")
    _pipeline(repo, "review_rubric:\n  logic: [own rule]\n")
    out = _play(_args(repo, "--size", "extra"))
    for c in out["calls"]:
        if c["label"].startswith("review-"):
            assert ".memory-bank/review-checklist.md" in c["prompt"] and "review_rubric in" in c["prompt"]


def test_a_spec_is_a_target_with_or_without_its_quality_dod(repo):
    spec = repo / ".memory-bank" / "specs" / "demo"
    spec.mkdir(parents=True)
    (spec / "requirements.md").write_text("# R\n", encoding="utf-8")
    (spec / "tasks.md").write_text("# Tasks\n\n<!-- mb-task:1 -->\n## Task 1: A\n\n**Files:** a.py\n\n**DoD:**\n- [ ] a\n<!-- /mb-task:1 -->\n", encoding="utf-8")

    def lane() -> dict:
        r = _tool(repo, "args", "--mb", ".memory-bank", "--target", "demo", "--size", "large")
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)["lanes"][0]

    assert lane()["quality_dod"] == ""  # a spec older than the section
    (repo / "RULES.md").write_text("# Rules\n", encoding="utf-8")
    (spec / "design.md").write_text("# D\n\n## Quality DoD\n\nRule sources:\n- [project] RULES.md\n", encoding="utf-8")
    assert "RULES.md" in Path(lane()["quality_dod"]).read_text(encoding="utf-8")


# ── what is closed, and what was checked ────────────────────────────────────


def _bash(cmd: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", cmd], cwd=cwd, capture_output=True, text=True)


def test_files_closed_before_an_interruption_reach_the_final_checks_of_the_next_run(repo):
    out = _play(_args(repo))
    (repo / "one").mkdir()
    for n, f in ((1, "a"), (2, "b")):
        (repo / "one" / f"{f}.txt").write_text(f, encoding="utf-8")
        assert _bash(_command(out, f"item-{n}", " begin "), repo).returncode == 0
        closed = _bash(_command(out, f"item-{n}", " close ").split(" '<")[0] + f" one/{f}.txt", repo)
        assert closed.returncode == 0, closed.stderr
    again = _args(repo)  # the first run stopped here
    assert again["lanes"][0]["prior"] == {"items": [1, 2], "files": ["one/a.txt", "one/b.txt"]}
    second = _play(again)
    for label in ("verify", "review", "settle"):
        assert "one/a.txt" in _prompt(second, label) and "one/b.txt" in _prompt(second, label)

    runs = [i["run_id"] for w in again["lanes"][0]["waves"] for i in w]
    confirm = ("confirm", "--mb", ".memory-bank", *[x for r in runs for x in ("--run-id", r)])
    assert _tool(repo, *confirm).returncode == 1  # an agent's GO is not the record
    assert _bash(_command(second, "item-3", " begin "), repo).returncode == 0
    (repo / "one" / "c.md").write_text("c", encoding="utf-8")
    settle = _command(second, "settle", " settle ").split(" --files")[0]
    red = _bash(f"{settle} --files .env", repo)
    assert "SETTLED NO_GO" in red.stdout and _tool(repo, *confirm).returncode == 1
    green = _bash(f"{settle} --files one/a.txt,one/b.txt,one/c.md", repo)  # the run's files, the prior ones too
    assert "SETTLED GO" in green.stdout, green.stdout + green.stderr
    told = _tool(repo, *confirm)
    assert told.returncode == 0 and "note: no test ran" in told.stdout  # not left to the agent that relays it
    assert (repo / ".memory-bank" / ".work-state" / "unchecked.jsonl").read_text(encoding="utf-8") == ""


# ── the script ──────────────────────────────────────────────────────────────

_DRIVER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta');
const AsyncFunction = (async () => {}).constructor;
const sc = JSON.parse(process.argv[3]);
const calls = [], running = new Set(), together = [], seen = {};
const agent = async (prompt, opts) => {
  for (const l of running) together.push([l, opts.label].sort().join('+'));
  running.add(opts.label);
  await new Promise((r) => setTimeout(r, 5));
  running.delete(opts.label);
  calls.push({label: opts.label, prompt, opts});
  const p = opts.label.split(':')[0];
  const n = (seen[p] = (seen[p] || 0) + 1);
  const own = sc[p + '#' + n] !== undefined ? sc[p + '#' + n] : sc[p];
  if (own === 'THROW') throw new Error('60 turns'); // what agent() does at maxTurns
  if (own !== undefined) return own;
  if (p.startsWith('split-')) return {items: []};
  if (p.startsWith('item-')) return {status: 'DONE', summary: 'ok', files: ['one/' + p + '.txt']};
  if (p === 'verify') return {pass: true, issues: []};
  if (p.startsWith('review') || p === 'recheck') return {verdict: 'APPROVED', findings: []};
  if (p === 'fix') return {status: 'DONE', summary: 'ok', kept: ['x'], rejected: [], files: ['one/fix.txt']};
  if (p === 'judge') return {decision: 'GO', rationale: 'ok', blocking: [], backlog: []};
  if (p === 'settle') return {settled: 'GO', lines: []};
  throw new Error('unexpected agent ' + opts.label);
};
const parallel = async (thunks) => Promise.all(thunks.map((t) => t()));
const budget = {total: null, spent: () => (calls.length >= (sc.spentAfter || 0) ? sc.spent || 0 : 0), remaining: () => Infinity};
new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'log', 'phase', 'budget', src)(
  JSON.parse(process.argv[2]), agent, parallel, null, () => {}, () => {}, budget)
  .then((res) => console.log(JSON.stringify({res, calls, together})));
"""
MAJOR = {"verdict": "CHANGES_REQUESTED", "findings": [{"severity": "major", "where": "a.py:3", "text": "race"}]}
MINOR = {"verdict": "APPROVED", "findings": [{"severity": "minor", "text": "name"}]}
SKIPPED = {"verdict": "SKIPPED", "findings": []}


def _play(args: dict, **scenario) -> dict:
    r = subprocess.run(["node", "-e", _DRIVER, str(SCRIPT), json.dumps(args), json.dumps(scenario)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _labels(out: dict) -> list[str]:
    return [c["label"].split(":")[0] for c in out["calls"]]


def _prompt(out: dict, label: str) -> str:
    return next(c["prompt"] for c in out["calls"] if c["label"].split(":")[0] == label)


def _command(out: dict, label: str, word: str) -> str:
    line = next(x for x in _prompt(out, label).splitlines() if word in x and "python3 " in x)
    return line[line.index("python3 "):]


def test_large_run_closes_every_item_and_checks_once(repo):
    out = _play(_args(repo))
    labels = _labels(out)
    assert sorted(labels[:2]) == ["item-1", "item-2"] and labels[2] == "item-3"
    assert sorted(labels[3:5]) == ["review", "verify"] and labels[5:] == ["settle"]
    assert any("review:" in x and "verify:" in x for x in out["together"])
    res = out["res"][0]
    assert res["decision"] == "GO" and sorted(res["closed"]) == [1, 2, 3] and res["open"] == []
    assert " close " in _prompt(out, "item-1") and " close " not in _prompt(out, "item-3")
    settle = _prompt(out, "settle")
    assert " settle " in settle and " close " not in settle  # gate and close are one process


def test_findings_get_one_fix_and_one_recheck(repo):
    out = _play(_args(repo), review=MAJOR, verify={"pass": False, "issues": ["no test for gamma"]})
    assert _labels(out)[5:] == ["fix", "recheck", "settle"]
    fix = _prompt(out, "fix")
    assert "must fix: no test for gamma" in fix and "major a.py:3: race" in fix
    assert "one/fix.txt" in _prompt(out, "settle")


def test_a_finding_open_after_the_recheck_is_no_go_and_the_last_item_stays_open(repo):
    out = _play(_args(repo), review=MAJOR, recheck=MAJOR)
    assert _labels(out).count("fix") == 2 and "settle" not in _labels(out)
    res = out["res"][0]
    assert res["decision"] == "NO_GO" and res["open"] == [3] and "race" in res["blocking"][0]


def test_a_red_gate_is_no_go_even_when_every_agent_agreed(repo):
    out = _play(_args(repo), settle={"settled": "NO_GO", "lines": ["red: tests: x"]})
    assert out["res"][0]["decision"] == "NO_GO" and out["res"][0]["blocking"] == ["red: tests: x"]


def test_a_blocked_item_stops_the_run_and_keeps_what_is_closed(repo):
    out = _play(_args(repo), **{"item-2": {"status": "BLOCKED", "summary": "needs a key", "files": []}})
    assert set(_labels(out)) == {"item-1", "item-2", "split-2"} and "item-3" not in _labels(out)
    res = out["res"][0]
    assert res["decision"] == "BLOCKED" and res["closed"] == [1] and "item 2" in res["blocking"][0]


def test_extra_runs_the_ensemble_and_the_judge(repo):
    args = _args(repo, "--size", "extra")
    out = _play(args)
    assert len([x for x in _labels(out) if x.startswith("review-")]) == 5 and _labels(out)[-2:] == ["judge", "settle"]
    refused = _play(args, judge={"decision": "NO_GO", "rationale": "r", "blocking": ["data loss"], "backlog": []})
    assert refused["res"][0]["blocking"] == ["data loss"] and "settle" not in _labels(refused)


def test_absolute_and_relative_names_of_one_file_are_one_file(repo):
    args = _args(repo)
    done = {"status": "DONE", "summary": "ok", "files": ["one/a.txt", f"{args['tree']}/one/a.txt", "./one/a.txt"]}
    out = _play(args, **{"item-1": done, "item-2": done, "item-3": done})
    assert out["res"][0]["files"] == ["one/a.txt"]
    (repo / "note.md").write_text("n\n", encoding="utf-8")
    flags = ("gate", "--mb", ".memory-bank", "--files")
    assert "gate: ok" in _tool(repo, *flags, f"{repo}/note.md,note.md").stdout
    outside = _tool(repo, *flags, "../x.md")
    assert outside.returncode == 2 and "outside the repository" in outside.stderr


def test_issues_next_to_a_pass_and_a_refusal_without_findings_never_give_go(repo):
    out = _play(_args(repo), verify={"pass": True, "issues": ["test_x fails"]})
    assert "must fix: test_x fails" in _prompt(out, "fix")
    lost = _play(_args(repo), review={"verdict": "CHANGES_REQUESTED", "findings": []})
    assert lost["res"][0]["decision"] == "BLOCKED" and "settle" not in _labels(lost)


def test_a_rejected_verifier_item_a_red_line_and_a_thrown_error_never_give_go(repo):
    bad = {"pass": False, "issues": ["no test for gamma"]}
    fx = {"status": "DONE", "summary": "", "kept": [], "rejected": [{"item": 1, "reason": "not needed"}], "files": []}
    assert _play(_args(repo), verify=bad, fix=fx)["res"][0]["decision"] == "NO_GO"
    relayed = _play(_args(repo), settle={"settled": "GO", "lines": ["red: tests: x"]})["res"][0]
    assert relayed["decision"] == "NO_GO" and 3 in relayed["open"]
    broken = _play(_args(repo), settle={"settled": "GO"})["res"][0]  # `lines` missing: the script throws
    assert broken["decision"] == "BLOCKED" and "the lane stopped" in broken["blocking"][0]
    assert sorted(broken["closed"]) == [1, 2] and broken["open"] == [3] and "one/item-1.txt" in broken["files"]


def test_a_call_that_throws_keeps_the_findings_the_files_and_what_is_closed(repo):
    bad = {"pass": False, "issues": ["no test for gamma"]}
    for scenario, finding in (({"fix": "THROW", "verify": bad}, "no test for gamma"), ({"fix": "THROW", "review": MAJOR}, "race"),
                              ({"recheck": "THROW", "review": MAJOR}, "race"), ({"verify": "THROW", "review": MAJOR}, "race"),
                              ({"review": "THROW", "verify": bad}, "no test for gamma"), ({"settle": "THROW"}, "did not finish")):
        out = _play(_args(repo), **scenario)
        res = out["res"][0]
        assert res["decision"] == "BLOCKED" and any(finding in x for x in res["blocking"]), (scenario, res)
        assert sorted(res["closed"]) == [1, 2] and res["open"] == [3] and "one/item-1.txt" in res["files"], scenario
        assert _labels(out).count("fix") <= 2
        assert any("the fix stopped" in x for x in res["backlog"]) == (scenario.get("fix") == "THROW")


def test_a_declared_pathspec_stands_for_the_files_that_changed(repo):
    (repo / "one").mkdir()
    flags = ("gate", "--mb", ".memory-bank", "--files")
    unchanged = _tool(repo, *flags, ":(top)x.txt,:(top)one")
    assert unchanged.returncode == 1 and "no files" in unchanged.stderr
    (repo / "one" / ".env").write_text("k\n", encoding="utf-8")
    red = _tool(repo, *flags, "x.txt,:(top)one/**")
    assert red.returncode == 1 and "red: protected" in red.stdout and "one/.env" in red.stdout


def test_the_files_and_open_points_of_a_stopped_run_reach_the_next_checks(repo):
    again = _args(repo, "--size", "large", "--resume", "--files", "one/fix.txt", "--notes", "race in fix.txt")
    out = _play(again)
    for label in ("verify", "review", "settle"):
        assert "one/fix.txt" in _prompt(out, label)
    assert "race in fix.txt" in _prompt(out, "review")


def test_minor_findings_are_backlog_without_a_fix(repo):
    out = _play(_args(repo), review=MINOR)
    assert "fix" not in _labels(out)
    assert out["res"][0]["decision"] == "GO_WITH_BACKLOG" and out["res"][0]["backlog"] == ["minor: name"]


def test_a_missing_external_reviewer_falls_back_and_a_lost_review_blocks(repo):
    args = _args(repo)
    args["reviewers"] = [{"agent": "codex-reviewer", "model": "", "focus": "", "external": True}]
    out = _play(args, **{"review#1": SKIPPED})
    agents = [c["opts"]["agentType"] for c in out["calls"] if c["label"].startswith("review")]
    assert agents == ["codex-reviewer", "mb-reviewer"] and out["res"][0]["decision"] == "GO"
    lost = _play(args, review=SKIPPED)
    assert lost["res"][0]["decision"] == "BLOCKED" and "settle" not in _labels(lost)


def test_a_stale_script_and_a_spent_budget_start_no_agent(repo):
    args = _args(repo)
    stale = _play({**args, "script_sha": "0"})
    assert stale["calls"] == [] and stale["res"][0]["decision"] == "STALE_SCRIPT"
    spent = _play({**args, "budget": 10}, spent=10)
    assert spent["calls"] == [] and spent["res"][0]["decision"] == "BUDGET"


# ── the command Claude Code follows ─────────────────────────────────────────


def test_claude_work_command_is_short_and_the_other_hosts_keep_theirs():
    claude = (ROOT / "references" / "claude" / "work.md").read_text(encoding="utf-8")
    shared = (ROOT / "commands" / "work.md").read_text(encoding="utf-8")
    assert len(claude.encode()) <= 8_000
    assert "workflows/mb-work.js" in claude and "mb_work_workflow.py" in claude
    assert "references/claude/work.md" in shared and "## Per-item workflow for every host" in shared
    assert "references/claude/work.md" in (ROOT / "references" / "mb" / "work.md").read_text(encoding="utf-8")
    for decision in ("GO", "GO_WITH_BACKLOG", "NO_GO", "BLOCKED", "BUDGET", "STALE_SCRIPT"):
        assert f"| `{decision}` |" in claude, decision


def test_install_gives_claude_code_its_own_work_command():
    install = (ROOT / "install.sh").read_text(encoding="utf-8")
    swap = install.index('claude_src="$SOURCE_SKILL_DIR/references/claude/work.md"')
    assert swap < install.index('install_file "$claude_src" "$CLAUDE_DIR/commands/$name"')
    assert 'install_file "$f" "$CODEX_DIR/prompts/$name"' in install


def test_drive_runs_its_plans_as_lanes_and_knows_its_own_runs(repo):
    """`/mb drive` on Claude Code: several ready plans are one launch, and `runs` is what `returned --work-run` takes."""
    plans = [".memory-bank/plans/2026-12-18_feature_one.md", ".memory-bank/plans/2026-12-18_feature_two.md"]
    r = _tool(repo, "args", "--mb", ".memory-bank", "--size", "large", *[x for p in plans for x in ("--target", p)])
    args = json.loads(r.stdout)
    out = _play(args, **{"settle#2": {"settled": "NO_GO", "lines": ["red: rules: x"]}})
    assert sorted(x["decision"] for x in out["res"]) == ["GO", "NO_GO"]
    begin = _command(out, "item-1", " begin ")
    assert subprocess.run(["bash", "-c", begin], cwd=repo, capture_output=True).returncode == 0
    refused = _tool(repo, "args", "--mb", ".memory-bank", "--target", plans[0])
    assert refused.returncode == 4 and any(run in refused.stderr for run in out["res"][0]["runs"])
    drive = (ROOT / "commands" / "drive.md").read_text(encoding="utf-8")
    assert "mb_work_workflow.py" in drive and "references/claude/work.md" in drive
    assert "team init drive-<run8> --no-goal" in drive  # the other hosts keep the team path


def test_verify_of_a_whole_spec_asks_for_its_requirement_coverage():
    """Shortening the role once dropped the trigger: a REQ no task covers went unreported."""
    role = (ROOT / "agents" / "plan-verifier.md").read_text(encoding="utf-8")
    line = next(x for x in role.splitlines() if "mb_spec_coverage.py" in x)
    assert "`/mb verify` on a spec" in line
    assert "Verify: whole spec" in (ROOT / "references" / "mb" / "verify.md").read_text(encoding="utf-8")
