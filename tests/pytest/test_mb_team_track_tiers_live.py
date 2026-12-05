"""Tiers end to end through workflows/mb-team-track.js: real workflow-args from a temporary bank, and a
runtime whose agents EXECUTE the bash lines their prompts name — the Pi command (a local stub in place of
Pi, through the project's `team.tiers.pi_command`) and the real mb-team.sh bookkeeping, verdict and
escalation commands. The agents only fill the prompt's <placeholders>; no model and no network.

Covered: a simple track to GO (verdict recorded through --evidence), a Pi failure booked blocked, and
combined NO_GO twice → automatic climb to medium (board entry, team.json) → medium fix → judge."""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

import pytest  # noqa: E402
from test_mb_team_state import _bank, _team
from test_mb_team_track_tiers import WORKFLOW

# ponytail: both scenarios run a simple track through the external Pi executor and the combined pass,
# refused by the validator until MBPIPE-2.
pytestmark = pytest.mark.skip(
    reason="MBPIPE-2: external executor/fix and the combined pass are off"
)

REPO_ROOT = Path(__file__).resolve().parents[2]

STUB = """#!/bin/sh
cat > /dev/null
case "$STUB_MODE" in
  exec) printf 'Files: x\\nSTATUS: DONE\\n' > "$STUB_REPORT" ;;
  fix) printf '\\nFix execute-fix1\\nkept: 1\\nSTATUS: DONE\\n' >> "$STUB_REPORT" ;;
  go) printf 'ISSUES:\\nnone\\nBACKLOG:\\nnone\\nCOMMIT_PATHS:\\nx\\nVERDICT: GO\\n' ;;
  nogo) printf 'ISSUES:\\nmajor a.py:1 missing test x\\nVERDICT: NO_GO\\n' ;;
  *) echo 'provider down' >&2; exit 3 ;;
esac
"""

# sc: {tree, modes: {"<label>": [stub mode per call]}, reports: {id: path}, paths: {id: commit path}}
_LIVE = r"""
const fs = require('fs');
const { spawnSync } = require('child_process');
const src = fs.readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta');
const AsyncFunction = (async () => {}).constructor;
const sc = JSON.parse(process.argv[3]);
const calls = [];
const sh = (cmd, env) => spawnSync('bash', ['-c', cmd], { encoding: 'utf8', cwd: sc.tree, env: { ...process.env, ...(env || {}) } });
const must = (cmd) => { const r = sh(cmd); if (r.status !== 0) throw new Error(`failed: ${cmd}\n${r.stderr}`); return r };
const grab = (re, text) => { const m = text.match(re); if (!m) throw new Error(`no ${re} in prompt`); return m[1] };
const promptOf = (line) => grab(/< ('[^']+\.prompt\.md'|\S+\.prompt\.md)/, line).replace(/^'|'$/g, '');
// the wrapper writes the prompt file (its step 2) before the Pi line runs
const writePrompt = (pi) => { const f = promptOf(pi); fs.mkdirSync(require('path').dirname(f), { recursive: true }); fs.writeFileSync(f, 'task\n') };
const outOf = (line) => grab(/> ('[^']+\.out\.md'|\S+\.out\.md)/, line).replace(/^'|'$/g, '');
const agent = async (prompt, opts) => {
  calls.push({ label: opts.label, prompt, opts });
  const [p, id] = opts.label.split(':');
  const mode = (sc.modes[opts.label] || []).shift();
  const env = { STUB_MODE: mode || '', STUB_REPORT: sc.reports[id] };
  const pi = (prompt.match(/^\s+(cd .+ && .+)$/m) || [])[1];
  if (pi) writePrompt(pi);
  if (p === 'exec') {
    must(grab(/1\. Run: (.+)$/m, prompt));
    const r = sh(pi, env);
    if (r.status !== 0) { must(grab(/Otherwise run (.+?) and return BLOCKED/, prompt)); return { status: 'BLOCKED', summary: `exit ${r.status}` } }
    must(grab(/DONE_WITH_CONCERNS → run (.+)$/m, prompt));
    return { status: 'DONE', summary: 'ok' };
  }
  if (p.startsWith('combined')) {
    must(grab(/Run first: (.+)$/m, prompt));
    const r = sh(pi, env);
    const text = fs.existsSync(outOf(pi)) ? fs.readFileSync(outOf(pi), 'utf8') : '';
    let d = r.status === 0 && /ISSUES:\nnone\n/.test(text) && /VERDICT: GO\n?$/.test(text) ? 'GO' : 'NO_GO';
    const record = (dec) => grab(/7\. Record and book it: (.+)$/m, prompt).replace('<decision>', dec).replace('<decision>', dec)
      .replace('<COMMIT_PATHS, comma-separated>', sc.paths[id]).replace('<exit code>', String(r.status))
      .replace(dec === 'NO_GO' ? ' --status done' : '\u0000', '');
    if (sh(record(d)).status !== 0) { d = 'NO_GO'; must(record(d)) }
    return { decision: d, rationale: 'r', blocking: d === 'NO_GO' ? ['major a.py:1 missing test x'] : [], backlog: [],
             commit_paths: [sc.paths[id]], orchestrator_checks: [] };
  }
  if (p === 'fix') {
    must(grab(/1\. Run: (.+)$/m, prompt));
    if (pi) { if (sh(pi, env).status !== 0) throw new Error('fix stub failed'); must(grab(/7\. Run: (.+)$/m, prompt)) }
    else { fs.appendFileSync(sc.reports[id], '\nFix\nSTATUS: DONE\n'); must(grab(/5\. Run: (.+)$/m, prompt)) }
    return { status: 'DONE', summary: 'ok', kept: ['x'], rejected: [] };
  }
  if (p === 'judge') return { decision: 'GO', rationale: 'r', blocking: [], backlog: [], commit_paths: [sc.paths[id]], orchestrator_checks: [] };
  throw new Error('unexpected agent ' + opts.label);
};
const parallel = async (thunks) => { const out = []; for (const t of thunks) out.push(await t()); return out };
new AsyncFunction('args', 'agent', 'parallel', 'pipeline', 'log', 'phase', src)(JSON.parse(process.argv[2]), agent, parallel, null, () => {}, () => {})
  .then((res) => console.log(JSON.stringify({ res, calls: calls.map((c) => c.label) })))
  .catch((e) => { console.error(e.stack || String(e)); process.exit(1) });
"""


def _team_sh(bank: Path, *args: str) -> str:
    r = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "mb-team.sh"), "--mb", str(bank), *args],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_tiers_run_end_to_end_through_the_workflow_with_a_stub_pi(tmp_path):
    bank = _bank(tmp_path)
    tree = bank.parent
    stub = tmp_path / "pi-stub.sh"
    stub.write_text(STUB, encoding="utf-8")
    stub.chmod(0o755)
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  tiers:\n"
        f"    pi_command: sh {shlex.quote(str(stub))} {{provider}} {{model}} < {{prompt}} > {{out}}\n",
        encoding="utf-8",
    )
    _team_sh(bank, "init", "demo", "--no-goal", "--tree", str(tree))
    for tid in ("G", "F", "E"):
        (tree / tid.lower()).mkdir()
        (tree / tid.lower() / "a.py").write_text("x = 1\n", encoding="utf-8")
        _team_sh(
            bank,
            "track",
            "add",
            tid,
            "--task",
            f"wire {tid}",
            "--dod",
            "a test proves it",
            "--files",
            f"{tid.lower()}/**",
            "--tier",
            "simple",
        )
    args = json.loads(_team_sh(bank, "workflow-args", "--tracks", "G,F,E"))
    sc = {
        "tree": str(tree),
        "reports": {t["id"]: t["report"] for t in args["tracks"]},
        "paths": {tid: f"{tid.lower()}/a.py" for tid in "GFE"},
        "modes": {
            "exec:G": ["exec"],
            "combined1:G": ["go"],
            "exec:F": ["fail"],
            "exec:E": ["exec"],
            "combined1:E": ["nogo"],
            "fix:E": ["fix"],
            "combined2:E": ["nogo"],
        },
    }
    r = subprocess.run(
        ["node", "-e", _LIVE, str(WORKFLOW), json.dumps(args), json.dumps(sc)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    res = {x["id"]: x for x in out["res"]}
    tracks = {t["id"]: t for t in _team(bank)["tracks"]}

    # GO: the combined verdict went through `verdict --evidence --exit-code` and the track is done
    assert res["G"]["decision"] == "GO"
    assert tracks["G"]["status"] == "done" and tracks["G"]["verdict"]["decision"] == "GO"
    # Pi exit 3: the executor wrapper booked blocked, the run says BLOCKED
    assert res["F"]["decision"] == "BLOCKED" and tracks["F"]["status"] == "blocked"
    # combined NO_GO, same-tier fix, NO_GO again → climb: the medium fixer booked `tier escalate`, the judge closed it
    assert [c for c in out["calls"] if c.endswith(":E")] == [
        "exec:E",
        "combined1:E",
        "fix:E",
        "combined2:E",
        "fix:E",
        "judge:E",
    ]
    assert (res["E"]["escalated_from"], res["E"]["escalated_to"], res["E"]["decision"]) == (
        "simple",
        "medium",
        "GO",
    )
    assert tracks["E"]["tier"] == "medium" and tracks["E"]["escalations"][0]["id"] == "E-esc1"
    assert (
        "verdict" not in tracks["E"]
    )  # the climb dropped the simple tier's NO_GO; the judge records anew
    board = (bank / "COORDINATION.md").read_text(encoding="utf-8")
    assert board.count("E escalated: tier simple -> medium: NO_GO [E-esc1]") == 1
