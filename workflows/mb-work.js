export const meta = {
  name: 'mb-work',
  description: 'Execute Memory Bank plans or specs: implement the pending items wave by wave → verifier and review side by side → one fix → one re-check → a decision taken in code. Which of these stages run comes from pipeline.yaml. Each finished item is closed in the bank.',
  whenToUse: '`/mb work` runs whose args say route: workflow; args = the JSON printed by `mb_work_workflow.py args --target <plan|spec>`',
  phases: [
    { title: 'Implement', detail: 'one role agent per item; independent items of a wave in parallel' },
    { title: 'Check', detail: 'plan-verifier over the whole plan next to the reviewer (one or an ensemble)' },
    { title: 'Fix', detail: 'one fix over both lists' },
    { title: 'Recheck', detail: 'a fresh look at exactly that fix' },
    { title: 'Decide', detail: 'the gate command decides and closes the last item; a judge when the pipeline has one' },
  ],
}

// Every path, model and command comes from args (scripts/mb_work_workflow.py); a workflow script cannot read files.
const A = args
// sha256 of this file with this line's value blanked (scripts/mb_team_script_sha.py --refresh workflows/mb-work.js).
const SCRIPT_SHA = 'e162bafdec732a603892b7f751d1e3a54a290bdd03bafccd010511489168fb05'
const q = (p) => (/^[\w@%+=:,./-]+$/.test(p) ? p : "'" + p.replace(/'/g, "'\\''") + "'")
const uniq = (xs) => [...new Set(xs)]
// Agents report the same file absolute and relative.
const rel = (p) => (p.startsWith(A.tree + '/') ? p.slice(A.tree.length + 1) : p.replace(/^\.\//, ''))
const numbered = (xs) => xs.map((x, i) => `${i + 1}. ${x}`).join('\n')

const AGENT_TOOL = (cmd) => `python3 ${q(`${A.skill}/scripts/mb_work_workflow.py`)} ${cmd} --mb ${q(A.bank)} --tree ${q(A.tree)}`
const ALLOW = A.allow_protected ? ' --allow-protected' : ''
const BEGIN = (L, it) => `${AGENT_TOOL('begin')} --kind ${L.kind} --source ${q(L.source)} --item ${it.n} --run-id ${it.run_id} --topic ${q(L.topic)}`
const CLOSE = (it) => `${AGENT_TOOL('close')} --item ${it.n} --run-id ${it.run_id}${ALLOW} --unchecked --files`
const GATE = `${AGENT_TOOL('gate')}${ALLOW} --files`
const SETTLE_CMD = (it) => `${AGENT_TOOL('settle')} --item ${it.n} --run-id ${it.run_id}${ALLOW} --files`

const LIST = { type: 'array', items: { type: 'string' } }
const obj = (properties) => ({ type: 'object', properties, required: Object.keys(properties) })
const STR = { type: 'string' }
const ITEM = obj({ status: { type: 'string', enum: ['DONE', 'BLOCKED', 'ADAPT'] }, summary: STR, files: LIST })
const VERIFY = obj({ pass: { type: 'boolean' }, issues: LIST })
const REVIEW = obj({ verdict: { type: 'string', enum: ['APPROVED', 'CHANGES_REQUESTED', 'SKIPPED'] }, findings: { type: 'array', items: { type: 'object', properties: { severity: { type: 'string', enum: ['blocker', 'major', 'minor', 'info'] }, where: STR, text: STR }, required: ['severity', 'text'] } } })
const FIX = obj({ status: { type: 'string', enum: ['DONE', 'BLOCKED'] }, summary: STR, kept: LIST, rejected: LIST, files: LIST })
const JUDGE = obj({ decision: { type: 'string', enum: ['GO', 'GO_WITH_BACKLOG', 'NO_GO'] }, rationale: STR, blocking: LIST, backlog: LIST })
const SETTLE = obj({ settled: STR, lines: LIST })

const opts = (label, phase, role, schema) => {
  const o = { label, phase, schema }
  if (role.agent) o.agentType = role.agent
  if (role.model) o.model = role.model
  if (role.effort) o.effort = role.effort
  return o
}

const RULES = `Repository ${A.tree}; work only there. Memory Bank: ${A.bank}. Skill path: ${A.skill}.
Other sessions may have uncommitted edits in this tree: leave them alone. Do not commit, push, change permissions or configuration, or read secrets (.env*).
Put every path you pass to a shell in single quotes when it holds a space.`
const DOD = (L) => (L.quality_dod ? `\nQuality DoD (binding for implementer, reviewer and judge): ${L.quality_dod}` : '')
const WHERE = (L, n) => `item ${n} of ${L.source}, between <!-- ${L.marker}:${n} --> and the next marker`
const DIFF = (files) => `git diff ${A.baseline} -- ${files.map(q).join(' ')} (plus the content of each file there that git does not track yet)`

const implement = (L, it, last) => agent(`${RULES}

Implement ${WHERE(L, it.n)}: ${it.heading}.
1. Run: ${BEGIN(L, it)}
   Exit 4 means another run owns the item: stop and return BLOCKED.
2. Read the item${L.spec ? ` and the parts of ${L.spec} it names` : ''}. Its DoD and Files are the contract.${it.strict ? '' : ' The method is yours; report a deviation from its suggested steps in one line.'}${DOD(L)}${it.eval ? `
   The item declares an Eval: record the red before the code and the green after it with mb-work-state.sh eval-red / eval-green --run-id ${it.run_id} (${A.skill}/references/work-loop-reference.md § 5a0, with MB_WORK_PARALLEL=1 in the environment); the item cannot close without both.` : ''}${it.strict ? `
   Follow ${A.skill}/agents/mb-discipline-strict.md.` : ''}
3. Make the change. New logic gets a test that fails without it. Run the tests and the linter for the files you changed.
4. ${last ? 'Leave the item open: the run closes it after its final checks.' : `When every DoD line holds, run: ${CLOSE(it)} '<every file you touched, comma-separated, relative to the repository>'
   A refusal is BLOCKED with its output; do not work around it.`} Never edit the DoD checkboxes yourself.
${A.notes ? `Notes from the orchestrator: ${A.notes}\n` : ''}If the item is clearly more than one item, stop before the code and return ADAPT with the split you propose in summary.
Return {status, summary, files}: summary at most 10 lines (result, test counts, open questions); files = every file you touched.`,
opts(`item-${it.n}:${L.id}`, 'Implement', it, ITEM))

const verify = (L, files) => agent(`${RULES}

Source file: ${L.source}
Source kind: ${L.kind}
Bank path: ${A.bank}
Skill path: ${A.skill}
Baseline ref: ${A.baseline}
Final item: yes
Spec: ${L.spec || 'none'}
Plan wrapper: ${L.plan || 'none'}
Items of this run: ${[...((L.prior || {}).items || []), ...L.waves.flat().map((i) => i.n)].join(', ')}
Diff: ${DIFF(files)}${DOD(L)}

Check every DoD line of those items against the real code and tests. The run's own gate reruns the tests and the rules check afterwards, so run only the tests a DoD line needs as proof. Do not edit files.
Return {pass, issues}: issues are concrete unmet DoD lines or regressions with file:line and the evidence.`,
opts(`verify:${L.id}`, 'Check', L.verifier, VERIFY))

const SEVERITY = 'blocker or major = it shows in ordinary use and you give the proof (a command with its output, or file:line with the quoted code); everything else is minor'
const FRESH = { agent: 'mb-reviewer', model: '', effort: 'high' }
// A refusal without its findings is as lost as a skipped review.
const ran = (r) => !!r && (r.verdict === 'APPROVED' || (r.verdict === 'CHANGES_REQUESTED' && r.findings.length > 0))

// A reviewer whose CLI is missing reports SKIPPED; a fresh Claude reviewer takes the round then.
const reviewBy = async (role, label, phase, prompt) => {
  const r = await agent(prompt, opts(label, phase, role, REVIEW))
  if (ran(r) || !role.external) return r
  log(`${label}: the external reviewer did not run, a Claude reviewer takes over`)
  return agent(prompt, opts(label, phase, FRESH, REVIEW))
}

const review = (L, role, files) => reviewBy(role, `review${role.focus ? '-' + role.focus : ''}:${L.id}`, 'Check', `${RULES}

Review the change of this run${role.focus ? `, looking only at ${role.focus}` : ''}. You did not write it. Do not edit files.
${A.notes ? `What the previous run left open, check it first: ${A.notes}\n` : ''}Goal and DoD: ${L.source}${L.spec ? `, spec ${L.spec}` : ''}${DOD(L)}
Read these criteria first: ${A.criteria.join(', ')}.
Diff: ${DIFF(files)}
Severity: ${SEVERITY}. Report defects of this change only, no style notes.
Return {verdict, findings}; verdict SKIPPED only when you could not review at all.`)

const MUST = 'must fix: '
const fix = (L, items, files, role) => agent(`${RULES}

Fix the findings on the change of ${L.source}. Diff so far: ${DIFF(files)}${DOD(L)}
Check each finding against the code first. An item marked "${MUST.trim()}" comes from the verifier and is fixed, never rejected. Reject a review finding only when it is not real, with the reason. For each one you keep: a test that fails, then the smallest fix.
${numbered(items)}
Run the tests and the linter for the files you changed, then: ${GATE} '<every file of the run, comma-separated>' (files so far: ${files.join(',')}) until it prints "gate: ok".
Return {status, summary, kept, rejected, files}: rejected = each item with your reason; files = the files this fix touched.`,
opts(`fix:${L.id}`, 'Fix', role, FIX))

const recheck = (L, items, fx, files, role) => reviewBy(role, `recheck:${L.id}`, 'Recheck', `${RULES}

A fix was made for these findings on ${L.source}. You did not write it. Do not edit files. Decide for each one whether it is really resolved:
${numbered(items)}
${fx.rejected.length ? `The fixer rejected these; report one again only with proof that it is real:\n${numbered(fx.rejected)}\n` : ''}Fixed files: ${fx.files.join(', ') || 'none'}. Diff: ${DIFF(files)}
Do not review the rest again. A finding still open keeps its severity (a "${MUST.trim()}" item is a blocker); a new one counts only when the fix introduced it. Severity: ${SEVERITY}.
Return {verdict, findings}: only what is still open or newly broken.`)

const judge = (L, files, backlog) => agent(`${RULES}

Final judge for the run on ${L.source}${L.spec ? ` (spec ${L.spec})` : ''}. The verifier and the reviewers passed it, after a fix where one was needed. Do not edit files.
Diff: ${DIFF(files)}${DOD(L)}
Open minor points: ${backlog.length ? '\n' + numbered(backlog) : 'none'}
Decide on what needs judgement: acceptance criteria met in ordinary use, security and data-loss risk, reach of the open points. The tests and the rules check run after you in code.
Return {decision, rationale, blocking, backlog}.`, opts(`judge:${L.id}`, 'Decide', A.judge, JUDGE))

// One process runs the gate and, only when it is green, closes the item: red is NO_GO whatever was said before.
// The main session then checks the record in the bank (`confirm`), so a GO never rests on this agent's word.
const settle = (L, last, files) => agent(`Run exactly this one command from ${A.tree}, in the background, wait for it to finish (tests may take minutes) and report its output; change nothing and decide nothing:
${SETTLE_CMD(last)} ${q(files.join(','))}
Return {settled, lines}: settled = the word after "SETTLED" ("FAILED" when there is no such line); lines = its "red:", "note:" and refusal lines.`,
opts(`settle:${L.id}`, 'Decide', { model: 'haiku' }, SETTLE))

const HARD = (f) => !/^(minor|info)$/.test(f.severity)
const text = (f) => `${f.severity}${f.where ? ' ' + f.where : ''}: ${f.text}`
// budget.spent() counts the output tokens of this turn, across the main session and every workflow.
const broke = () => A.budget > 0 && budget.spent() >= A.budget

async function runLane(L) {
  const closed = []
  let files = (L.prior || {}).files || [] // closed by an earlier run that never reached these checks
  let minor = []
  const all = L.waves.flat()
  const last = all[all.length - 1]
  const out = (decision, x = {}) => {
    log(`${L.id}: ${decision}`)
    return { id: L.id, source: L.source, decision, closed, open: all.map((i) => i.n).filter((n) => !closed.includes(n)),
      blocking: x.blocking || [], backlog: minor, files, runs: all.map((i) => i.run_id), ...(x.next ? { next: x.next } : {}) }
  }
  for (const wave of L.waves) {
    if (broke()) return out('BUDGET')
    const done = await parallel(wave.map((it) => () => implement(L, it, it === last)))
    files = uniq([...files, ...done.filter(Boolean).flatMap((r) => r.files.map(rel))])
    wave.forEach((it, i) => { if (done[i] && done[i].status === 'DONE' && it !== last) closed.push(it.n) })
    const i = done.findIndex((r) => !r || r.status !== 'DONE')
    if (i >= 0) {
      const r = done[i]
      return out(r ? r.status : 'BLOCKED', { blocking: done.flatMap((d, k) => (d && d.status === 'DONE' ? [] : [`item ${wave[k].n}: ${d ? d.summary : 'the agent returned nothing'}`])),
        next: r && r.status === 'ADAPT' ? `split item ${wave[i].n} (references/adapt.md), then run again` : undefined })
    }
  }
  if (!files.length) return out('BLOCKED', { blocking: ['no item reported a changed file'] })
  if (broke()) return out('BUDGET')

  const [v, ...reviews] = await parallel([async () => (A.verify ? verify(L, files) : { pass: true, issues: [] }), ...A.reviewers.map((r) => () => review(L, r, files))])
  if (!v || (!v.pass && !v.issues.length)) return out('BLOCKED', { blocking: ['the verifier gave no result'] })
  const lost = reviews.findIndex((r) => !ran(r))
  if (lost >= 0) return out('BLOCKED', { blocking: [`the ${A.reviewers[lost].focus || 'code'} review did not run`] })
  const found = reviews.flatMap((r) => r.findings)
  minor = uniq(found.filter((f) => !HARD(f)).map(text))
  let hard = uniq([...v.issues.map((x) => MUST + x), ...found.filter(HARD).map(text)])

  if (hard.length && !A.fix) return out('NO_GO', { blocking: hard }) // the pipeline reviews without a fix step
  if (hard.length) {
    const fx = await fix(L, hard, files, { agent: last.agent, model: last.model, effort: last.effort })
    if (!fx || fx.status === 'BLOCKED') return out('BLOCKED', { blocking: [fx ? fx.summary : 'the fix returned nothing', ...hard] })
    files = uniq([...files, ...fx.files.map(rel)])
    const r = await recheck(L, hard, fx, files, A.reviewers.length === 1 ? A.reviewers[0] : FRESH)
    if (!ran(r)) return out('BLOCKED', { blocking: ['the re-check of the fix did not run'] })
    minor = uniq([...minor, ...fx.rejected, ...r.findings.filter((f) => !HARD(f)).map(text)])
    hard = [...fx.rejected.filter((x) => x.includes(MUST.trim())), ...r.findings.filter(HARD).map(text)] // the verifier's items are not the fixer's to reject
    if (hard.length) return out('NO_GO', { blocking: hard }) // never a second fix: the orchestrator decides
  }
  if (A.judge) {
    const j = await judge(L, files, minor)
    if (!j) return out('BLOCKED', { blocking: ['the judge returned nothing'] })
    minor = uniq([...minor, ...j.backlog])
    if (j.decision === 'NO_GO') return out('NO_GO', { blocking: j.blocking.length ? j.blocking : [j.rationale] })
  }
  const s = await settle(L, last, files)
  if (s && s.settled === 'GO' && !s.lines.some((x) => /^red:/.test(x))) {
    closed.push(last.n)
    minor = uniq([...minor, ...s.lines.filter((x) => /^note:/.test(x))])
    return out(minor.length ? 'GO_WITH_BACKLOG' : 'GO')
  }
  return out(s && s.lines.some((x) => /^red:/.test(x)) || (s && s.settled === 'NO_GO') ? 'NO_GO' : 'BLOCKED', { blocking: s && s.lines.length ? s.lines : ['the gate did not finish'] })
}

// A cached copy of the script that differs from the installed one spawns nothing.
if (A.script_sha !== SCRIPT_SHA) {
  return A.lanes.map((L) => ({ id: L.id, decision: 'STALE_SCRIPT', blocking: ['relaunch with scriptPath: the running copy is not the installed script'] }))
}
const results = []
let next = 0
const worker = async () => {
  while (next < A.lanes.length) {
    const i = next++
    results[i] = await runLane(A.lanes[i]).catch((e) => ({ id: A.lanes[i].id, source: A.lanes[i].source, decision: 'BLOCKED', blocking: [`the lane stopped: ${e.message}`], runs: A.lanes[i].waves.flat().map((x) => x.run_id) }))
  }
}
await parallel(Array.from({ length: Math.max(1, Math.min(A.max_parallel || A.lanes.length, A.lanes.length)) }, () => worker))
return results
