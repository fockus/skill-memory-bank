"""Tiers end to end through workflows/mb-team-track.js: real workflow-args from a temporary bank, and a
runtime whose agents EXECUTE the bash lines their prompts name — the trusted launcher running a local stub
in place of Pi (the project's `team.tiers.pi_command`) inside the real sandbox, and the real mb-team.sh
bookkeeping and verdict commands. The agents only fill the prompt's <placeholders>; no model, no network.

Covered: a simple track to GO (verdict recorded through --evidence and confirmed by --check), a Pi failure
and a silent Pi run both booked blocked by the launcher (never a false DONE), and a verdict NO_GO → external
fix → NO_GO again. Without macOS sandbox-exec every external executor is refused and booked blocked."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from test_mb_team_state import _bank, _team
from test_mb_team_track_tiers import WORKFLOW

REPO_ROOT = Path(__file__).resolve().parents[2]
DOUBLE = REPO_ROOT / "tests" / "fixtures" / "pi-double" / "pi"
REAL = sys.platform == "darwin" and os.access("/usr/bin/sandbox-exec", os.X_OK)

STUB = """#!/bin/sh
cat > /dev/null
case "$STUB_MODE" in
  exec) printf 'Files: x\\nSTATUS: DONE\\n' > "$STUB_REPORT"; echo 'done' ;;
  silent) printf 'Files: x\\nSTATUS: DONE\\n' > "$STUB_REPORT" ;;
  fix) printf '\\nFix execute-fix1\\nkept: 1\\nSTATUS: DONE\\n' >> "$STUB_REPORT"; echo 'fixed' ;;
  pass) printf 'ISSUES:\nnone\nVERDICT: PASS\n' ;;
  go) printf 'ISSUES:\\nnone\\nBACKLOG:\\nnone\\nCOMMIT_PATHS:\\nx\\nVERDICT: GO\\n' ;;
  nogo) printf 'ISSUES:\\nblocker a.py:1 missing test x\\nVERDICT: NO_GO\\n' ;;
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
const stemOf = (line) => grab(/--stem ('[^']+'|\S+)/, line).replace(/^'|'$/g, '');
const promptOf = (line) => stemOf(line) + '.prompt.md';
// the wrapper writes the prompt file (its step 2) before the Pi line runs
const writePrompt = (pi) => { const f = promptOf(pi); fs.mkdirSync(require('path').dirname(f), { recursive: true }); fs.writeFileSync(f, 'task\n') };
const outOf = (line) => stemOf(line) + '.out.md';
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
    if (r.status !== 0) return { status: 'BLOCKED', summary: r.stdout };  // the launcher booked it
    must(grab(/DONE_WITH_CONCERNS → run (.+)$/m, prompt));
    return { status: 'DONE', summary: 'ok' };
  }
  if (p === 'verify') {  // the external verifier (Pi): its Run-first booking, then the stub's answer
    must(grab(/Run first: (.+)$/m, prompt));
    const r = sh(pi, env);
    return { pass: r.status === 0, issues: r.status === 0 ? [] : [`verifier exit ${r.status}`] };
  }
  if (p.startsWith('combined')) {
    must(grab(/Run first: (.+)$/m, prompt));
    const r = sh(pi, env);
    const text = fs.existsSync(outOf(pi)) ? fs.readFileSync(outOf(pi), 'utf8') : '';
    let d = r.status === 0 && /ISSUES:\nnone\n/.test(text) && /VERDICT: GO\n?$/.test(text) ? 'GO' : 'NO_GO';
    const record = (dec) => grab(/7\. Record, confirm and book it: (.+)$/m, prompt).replaceAll('<decision>', dec)
      .replace('<COMMIT_PATHS, comma-separated>', sc.paths[id])
      .replace(dec === 'NO_GO' ? ' --status done' : '\u0000', '');
    if (sh(record(d)).status !== 0) { d = 'NO_GO'; must(record(d)) }
    return { decision: d, rationale: 'r', blocking: d === 'NO_GO' ? ['blocker a.py:1 missing test x'] : [], backlog: [],
             commit_paths: [sc.paths[id]], orchestrator_checks: [] };
  }
  if (p === 'fix') {
    must(grab(/1\. Run: (.+)$/m, prompt));
    if (pi) { const r = sh(pi, env); if (r.status !== 0) throw new Error('fix launcher failed: ' + r.stdout + r.stderr); must(grab(/7\. Run: (.+)$/m, prompt)) }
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


def test_tiers_run_end_to_end_through_the_workflow_with_a_stub_pi(tmp_path, monkeypatch):
    bank = _bank(tmp_path)
    tree = bank.parent
    stub = tmp_path / "pi-stub.sh"
    stub.write_text(STUB, encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PI_DOUBLE_SCRIPT", str(stub))  # the local Pi stand-in runs the stub for each model call
    monkeypatch.setenv("PATH", f"{DOUBLE.parent}{os.pathsep}{os.environ['PATH']}")  # `pi` = the stand-in
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  tiers:\n"
        "    pi_command: pi {provider} {model} < {prompt} > {out}\n",
        encoding="utf-8",
    )
    _team_sh(bank, "init", "demo", "--no-goal", "--tree", str(tree))
    for tid in ("G", "F", "E", "H"):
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
    args = json.loads(_team_sh(bank, "workflow-args", "--tracks", "G,F,E,H"))
    sc = {
        "tree": str(tree),
        "reports": {t["id"]: t["report"] for t in args["tracks"]},
        "paths": {tid: f"{tid.lower()}/a.py" for tid in "GFEH"},
        "modes": {
            "exec:G": ["exec"],
            "verify:G": ["pass"],
            "combined1:G": ["go"],
            "exec:F": ["fail"],
            "exec:E": ["exec"],
            "verify:E": ["pass"],
            "combined1:E": ["nogo"],
            "fix:E": ["fix"],
            "combined2:E": ["nogo"],
            "exec:H": ["silent"],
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
    if not REAL:  # no sandbox: every external executor is refused and booked blocked, nothing runs
        assert all(res[t]["decision"] == "BLOCKED" and tracks[t]["status"] == "blocked" for t in "GFEH")
        return

    # GO: the combined verdict went through `verdict --evidence --exit-code` and the track is done
    assert res["G"]["decision"] == "GO"
    assert tracks["G"]["status"] == "done" and tracks["G"]["verdict"]["decision"] == "GO"
    # Pi exit 3, and a Pi run that wrote its report but answered nothing: the launcher booked both blocked
    assert res["F"]["decision"] == "BLOCKED" and tracks["F"]["status"] == "blocked"
    assert res["H"]["decision"] == "BLOCKED" and tracks["H"]["status"] == "blocked"
    assert "empty answer" in res["H"]["blocking"][0]
    # verdict review NO_GO, the sandboxed Pi fixer, NO_GO again: a NO_GO recorded, no climb (automatic escalation is off)
    assert [c for c in out["calls"] if c.endswith(":E")] == [
        "exec:E",
        "verify:E",
        "combined1:E",
        "fix:E",
        "combined2:E",
    ]
    assert res["E"]["decision"] == "NO_GO" and "escalated_to" not in res["E"]
    assert tracks["E"]["tier"] == "simple" and tracks["E"]["verdict"]["decision"] == "NO_GO"
