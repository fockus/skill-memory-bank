export const meta = {
  name: 'mb-work',
  description: 'Execute Memory Bank plans or specs: implement the pending items wave by wave → verifier and review side by side → fix → re-check → a decision taken in code. Which of these stages run comes from pipeline.yaml. Each finished item is closed in the bank.',
  whenToUse: '`/mb work` runs whose args say route: workflow; args = the JSON printed by `mb_work_workflow.py args --target <plan|spec>`',
  phases: [
    { title: 'Implement', detail: 'one role agent per item; independent items of a wave in parallel' },
    { title: 'Check', detail: 'plan-verifier over the whole plan next to the reviewer (one or an ensemble)' },
    { title: 'Fix', detail: 'a fix over both lists per round' },
    { title: 'Recheck', detail: 'a fresh look at exactly that fix' },
    { title: 'Decide', detail: 'the gate command decides and closes the last item; a judge when the pipeline has one' },
  ],
}

// Every path, model and command comes from args (scripts/mb_work_workflow.py); a workflow script cannot read files.
const A = args
// sha256 of this file with this line's value blanked (scripts/mb_team_script_sha.py --refresh workflows/mb-work.js).
const SCRIPT_SHA = 'e5bad3d62085c2912e80ffd400cdfcecb84a95aa8126457b63cbd8b2197ab0a9'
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
const ITEM = obj({ status: { type: 'string', enum: ['DONE', 'BLOCKED', 'ADAPT', 'OWNED'] }, summary: STR, files: LIST })
const SPLIT = obj({ items: { type: 'array', items: obj({ title: STR, files: LIST, done_when: STR }) } })
const VERIFY = obj({ pass: { type: 'boolean' }, issues: LIST })
const REVIEW = obj({ verdict: { type: 'string', enum: ['APPROVED', 'CHANGES_REQUESTED', 'SKIPPED'] }, findings: { type: 'array', items: { type: 'object', properties: { severity: { type: 'string', enum: ['blocker', 'major', 'minor', 'info'] }, where: STR, text: STR }, required: ['severity', 'text'] } } })
const FIX = obj({ status: { type: 'string', enum: ['DONE', 'BLOCKED'] }, summary: STR, kept: LIST, rejected: { type: 'array', items: obj({ item: { type: 'integer' }, reason: STR }) }, files: LIST })
// `item`: the number of the listed finding the re-check leaves open, 0 for a new one.
const RECHECK = obj({ verdict: REVIEW.properties.verdict, findings: { type: 'array', items: { type: 'object', properties: { ...REVIEW.properties.findings.items.properties, item: { type: 'integer' } }, required: ['severity', 'text', 'item'] } } })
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

// The ladder of an item: its own model, A.escalate_after failed attempts → A.escalate with the evidence → A.split
// into sub-items → the owner. The fixes of the final checks climb it the same way.
const BEGIN_STEP = (L, it, again) => `${again && it.eval ? `The item may be open in this run already, and \`begin\` would drop its recorded red: skip it when MB_WORK_PARALLEL=1 bash ${q(`${A.skill}/scripts/mb-work-state.sh`)} status --run-id ${it.run_id} --mb ${q(A.bank)} shows it. Otherwise run` : 'Run'}: ${BEGIN(L, it)}
   Exit 4 means another run owns the item: stop and return OWNED.`

// The declared files of an item as git pathspecs: git matches them in the diffs, `csv_paths` turns them into the changed
// files for the gate. So a file only a dead attempt touched is checked without anybody reporting it.
const declared = (it) => (it.files || []).map((f) => `:(top)${f}`)
const EVERY = 'every file the item changed, earlier attempts and sub-items included'

const itemPrompt = (L, it, last, note, again) => `${RULES}

Implement ${WHERE(L, it.n)}: ${it.heading}.
${note ? note + '\n' : ''}1. ${BEGIN_STEP(L, it, again)}
2. Read the item${L.spec ? ` and the parts of ${L.spec} it names` : ''}. Its DoD and Files are the contract.${it.strict ? '' : ' The method is yours; report a deviation from its suggested steps in one line.'}${DOD(L)}${it.eval ? `
   The item declares an Eval: record the red before the code and the green after it with mb-work-state.sh eval-red / eval-green --run-id ${it.run_id} (${A.skill}/references/work-loop-reference.md § 5a0, with MB_WORK_PARALLEL=1 in the environment); the item cannot close without both.${again ? ' When the state of this run already holds a recorded red, keep it: do not run eval-red again.' : ''}` : ''}${it.strict ? `
   Follow ${A.skill}/agents/mb-discipline-strict.md.` : ''}
3. Make the change. New logic gets a test that fails without it. Run the tests and the linter for the files you changed.
4. ${last ? 'Leave the item open: the run closes it after its final checks.' : `When every DoD line holds, run: ${CLOSE(it)} '<${again ? EVERY : 'every file you touched'}, comma-separated, relative to the repository>'${again && declared(it).length ? `,${q(declared(it).join(','))}` : ''}
   A refusal is BLOCKED with its output; do not work around it.`} Never edit the DoD checkboxes yourself.
${A.notes ? `Notes from the orchestrator: ${A.notes}\n` : ''}If the item is clearly more than one item, stop before the code and return ADAPT with the split you propose in summary.
Return {status, summary, files}: summary at most 10 lines (result, test counts, open questions); files = ${again ? `${EVERY} (git status shows them)` : 'every file you touched'}.`

const subPrompt = (L, it, s, k, n) => `${RULES}

Implement only sub-item ${k} of ${n} of ${WHERE(L, it.n)}: ${it.heading}.
Sub-item: ${s.title}
Files: ${s.files.join(', ')}
Done when: ${s.done_when}
1. ${BEGIN_STEP(L, it, true)}
2. The tree may hold partial work: continue from it, do not redo it.${DOD(L)}${it.eval && k === 1 ? `
   The item declares an Eval and cannot close without its red: when the state of run ${it.run_id} holds no recorded red, record it before any more code with mb-work-state.sh eval-red --run-id ${it.run_id} (${A.skill}/references/work-loop-reference.md § 5a0, with MB_WORK_PARALLEL=1 in the environment).` : ''}${it.strict ? `
   Follow ${A.skill}/agents/mb-discipline-strict.md.` : ''}
3. New logic gets a test that fails without it. Run the tests and the linter for the files you changed.
Do not close the item and never edit the DoD checkboxes.
Return {status, summary, files}: summary at most 10 lines; files = every file this sub-item changed, the partial work you found in the tree included.`

// agent() throws when a subagent hits its maxTurns and returns null on a terminal error or a skip: both are signals.
const STOPPED = 'stopped at the turn limit or returned nothing'
const attempt = async (prompt, o) => {
  try {
    return (await agent(prompt, o)) || { status: 'BLOCKED', summary: STOPPED, files: [], cut: true }
  } catch (e) {
    return { status: 'BLOCKED', summary: `${STOPPED}: ${e.message}`, files: [], cut: true }
  }
}
// Every other call: a throw is the null its caller already handles, so the lane keeps its findings and files.
const ask = async (prompt, o) => {
  try {
    return await agent(prompt, o)
  } catch (e) {
    log(`${o.label} ${STOPPED}: ${e.message}`)
    return null
  }
}

// The ladder never moves work down: a model it cannot rank counts as the strongest.
const RANK = (m) => (['haiku', 'sonnet', 'opus', 'fable'].findIndex((x) => m.includes(x)) + 1) || 9
const weaker = (it) => RANK(it.model) < RANK(A.escalate.model)
const tries = (it) => (weaker(it) ? A.escalate_after || 2 : 1)
// Step mode: pending items left for later runs. This one only closes its item; the run of the last item (remaining 0)
// checks the whole plan, the earlier items through `prior`.
const LATER = A.remaining > 0
// budget.spent() counts the output tokens of this turn, across the main session and every workflow.
const broke = () => A.budget > 0 && budget.spent() >= A.budget
const spent = (why) => ({ status: 'BUDGET', summary: `the token budget is spent; before it: ${why}` })

const split = async (L, it, last, why, run) => {
  log(`escalate item ${it.n}:${L.id}: ${why.status} → split by ${A.split.agent}`)
  const plan = await attempt(`${RULES}

Split ${WHERE(L, it.n)}: ${it.heading}. One implementer could not finish it. Do not edit files.
Evidence: ${why.summary}
The tree may hold partial work. Return {items}: 2 to 5 sub-items {title, files, done_when} that run one after another and together meet the item's DoD.`,
  opts(`split-${it.n}:${L.id}`, 'Implement', A.split, SPLIT))
  const subs = plan.items || []
  if (subs.length < 2 || subs.length > 5) return { status: 'BLOCKED', summary: `no split into 2-5 sub-items (${plan.summary || subs.length}); before it: ${why.summary}` }
  for (let k = 0; k < subs.length; k++) {
    if (broke()) return spent(`${k} of ${subs.length} sub-items done`)
    // No ladder of its own: depth is 1.
    const x = await run(`sub-${it.n}.${k + 1}:${L.id}`, subPrompt(L, it, subs[k], k + 1, subs.length), it)
    if (x.status !== 'DONE') return { status: 'BLOCKED', summary: `sub-item ${k + 1} of ${subs.length} "${subs[k].title}": ${x.summary}` }
  }
  if (broke()) return spent('every sub-item done, the item not closed')
  return run(`close-${it.n}:${L.id}`, itemPrompt(L, it, last, `Its sub-items are done: ${subs.map((s) => s.title).join('; ')}. Check every DoD line, fill what is missing, do not redo the rest.`, true), it)
}

const implement = async (L, it, last) => {
  let files = []
  let cut = false
  const run = async (label, prompt, role) => {
    const r = await attempt(prompt, opts(label, 'Implement', role, ITEM))
    cut = cut || !!r.cut
    files = uniq([...files, ...r.files.map(rel)])
    return r
  }
  let r = await run(`item-${it.n}:${L.id}`, itemPrompt(L, it, last), it)
  const failed = () => r.status === 'BLOCKED' || r.status === 'ADAPT'
  if (failed() && broke()) r = spent(r.summary)
  const retry = (tag, what, role) => run(`item-${it.n}:${L.id}:${tag}`, itemPrompt(L, it, last, `${what} failed: ${r.summary}
The tree may already hold its partial work: continue from it, do not redo it.`, true), role)
  for (let k = 1; k < tries(it) && r.status === 'BLOCKED'; k++) {
    r = await retry(`again${k}`, 'A previous attempt', it)
    if (failed() && broke()) r = spent(r.summary)
  }
  if (r.status === 'BLOCKED' && weaker(it)) {
    log(`escalate item ${it.n}:${L.id}: ${it.model} blocked → ${A.escalate.model}`)
    r = await retry('up', 'Every attempt on a weaker model', { agent: it.agent, ...A.escalate })
  }
  if (failed()) r = broke() ? spent(r.summary) : await split(L, it, last, r, run)
  if (!cut) return { ...r, files }
  const gap = `item ${it.n}: an attempt stopped before it reported its files; ${declared(it).length ? 'the checks cover the declared ones, a file outside them may be missing' : 'the item declares none, so a file may be missing from the checks'} (compare git status)`
  return { ...r, files: uniq([...files, ...declared(it)]), gap }
}

const verify = (L, files) => ask(`${RULES}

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
const reviewBy = async (role, label, phase, prompt, schema = REVIEW) => {
  const r = await ask(prompt, opts(label, phase, role, schema))
  if (ran(r) || !role.external) return r
  log(`${label}: the external reviewer did not run, a Claude reviewer takes over`)
  return ask(prompt, opts(label, phase, FRESH, schema))
}

const review = (L, role, files) => reviewBy(role, `review${role.focus ? '-' + role.focus : ''}:${L.id}`, 'Check', `${RULES}

Review the change of this run${role.focus ? `, looking only at ${role.focus}` : ''}. You did not write it. Do not edit files.
${A.notes ? `What the previous run left open, check it first: ${A.notes}\n` : ''}Goal and DoD: ${L.source}${L.spec ? `, spec ${L.spec}` : ''}${DOD(L)}
Read these criteria first: ${A.criteria.join(', ')}.
Diff: ${DIFF(files)}
Severity: ${SEVERITY}. Report defects of this change only, no style notes.
Return {verdict, findings}; verdict SKIPPED only when you could not review at all.`)

const MUST = 'must fix: '
const fix = (L, items, files, role, failure) => ask(`${RULES}

Fix the findings on the change of ${L.source}. Diff so far: ${DIFF(files)}${DOD(L)}
Check each finding against the code first. An item marked "${MUST.trim()}" comes from the verifier and is fixed, never rejected. Reject a review finding only when it is not real, with the reason. For each one you keep: a test that fails, then the smallest fix.
${numbered(items)}
${failure ? `A previous fix attempt failed: ${failure}\nThe tree may hold its partial work: continue from it, do not redo it.\n` : ''}Run the tests and the linter for the files you changed, then: ${GATE} '<every file of the run, comma-separated>' (files so far: ${files.join(',')}) until it prints "gate: ok".
Return {status, summary, kept, rejected, files}: rejected = [{item: its number in the list above, reason}]; files = the files this fix touched${failure ? ' and those of the earlier fix attempts (git status shows them)' : ''}.`,
opts(`fix:${L.id}`, 'Fix', role, FIX))

const recheck = (L, items, fx, files, role) => reviewBy(role, `recheck:${L.id}`, 'Recheck', `${RULES}

A fix was made for these findings on ${L.source}. You did not write it. Do not edit files. Decide for each one whether it is really resolved:
${numbered(items)}
${fx.rejected.length ? `The fixer rejected these; report one again only with proof that it is real:\n${fx.rejected.map((x) => `item ${x.item}: ${x.reason}`).join('\n')}\n` : ''}Fixed files: ${fx.files.join(', ') || 'none'}. Diff: ${DIFF(files)}
Do not review the rest again. A finding still open keeps its severity (a "${MUST.trim()}" item is a blocker); a new one counts only when the fix introduced it. Severity: ${SEVERITY}.
Return {verdict, findings}: only what is still open or newly broken; \`item\` = the number above of the finding it leaves open, 0 for a new one.`, RECHECK)

const judge = (L, files, backlog) => ask(`${RULES}

Final judge for the run on ${L.source}${L.spec ? ` (spec ${L.spec})` : ''}. The verifier and the reviewers passed it, after a fix where one was needed. Do not edit files.
Diff: ${DIFF(files)}${DOD(L)}
Open minor points: ${backlog.length ? '\n' + numbered(backlog) : 'none'}
Decide on what needs judgement: acceptance criteria met in ordinary use, security and data-loss risk, reach of the open points. The tests and the rules check run after you in code.
Return {decision, rationale, blocking, backlog}.`, opts(`judge:${L.id}`, 'Decide', A.judge, JUDGE))

// One process runs the gate and, only when it is green, closes the item: red is NO_GO whatever was said before.
// The main session then checks the record in the bank (`confirm`), so a GO never rests on this agent's word.
const settle = (L, last, files) => ask(`Run exactly this one command from ${A.tree}, in the background, wait for it to finish (tests may take minutes) and report its output; change nothing and decide nothing:
${SETTLE_CMD(last)} ${q(files.join(','))}
Return {settled, lines}: settled = the word after "SETTLED" ("FAILED" when there is no such line); lines = its "red:", "note:" and refusal lines.`,
opts(`settle:${L.id}`, 'Decide', { model: 'haiku' }, SETTLE))

const HARD = (f) => !/^(minor|info)$/.test(f.severity)
const text = (f) => `${f.severity}${f.where ? ' ' + f.where : ''}: ${f.text}`
const STILL = ' — still open: '
// What the next fix gets, decided by item number, not by wording: a verifier item (MUST) stays one until the re-check
// drops it, the fixer cannot reject it, and a number that names no listed item lifts nothing.
const afterRound = (items, rejected, findings) => {
  const listed = (n) => Number.isInteger(n) && n >= 1 && n <= items.length
  const open = new Map()
  const reported = new Set()
  const minor = []
  for (const f of findings) {
    const at = listed(f.item) ? items[f.item - 1] : ''
    if (at) reported.add(f.item)
    // No number on a hard finding: it may be a verifier item the re-check failed to name.
    const must = at ? at.startsWith(MUST) : !!f.item || (HARD(f) && items.some((x) => x.startsWith(MUST)))
    if (!must && !HARD(f)) { minor.push(text(f)); continue }
    const key = at ? f.item : text(f)
    const head = !must ? '' : at ? at.split(STILL)[0] + STILL : MUST
    open.set(key, open.has(key) ? `${open.get(key)}; ${text(f)}` : head + text(f))
  }
  for (const x of rejected) {
    if (!listed(x.item)) { minor.push(`rejected, unknown item ${x.item}: ${x.reason}`); continue }
    const at = items[x.item - 1]
    if (!at.startsWith(MUST)) { if (!reported.has(x.item)) minor.push(`rejected: ${at} (${x.reason})`) }
    else if (!open.has(x.item)) open.set(x.item, at)
  }
  return { hard: uniq([...open.values()]), minor }
}
// keep.stop: what the lane knows so far, for an error nobody expected.
async function runLane(L, keep) {
  const closed = []
  let files = (L.prior || {}).files || [] // closed by an earlier run that never reached these checks
  let gaps = [] // files a dead attempt may have left out: a GO names them
  let minor = []
  let hard = []
  const all = L.waves.flat()
  const last = all[all.length - 1]
  const out = (decision, x = {}) => {
    log(`${L.id}: ${decision}`)
    return { id: L.id, source: L.source, decision, closed, open: all.map((i) => i.n).filter((n) => !closed.includes(n)),
      blocking: x.blocking || [], backlog: uniq([...gaps, ...minor]), files, runs: all.map((i) => i.run_id) }
  }
  keep.stop = (e) => out('BLOCKED', { blocking: [`the lane stopped: ${e.message}`, ...hard] })
  const bare = all.find((it) => !it.model || it.model === 'inherit')
  if (bare || !(A.escalate || {}).model) return out('BLOCKED', { blocking: [bare ? `item ${bare.n}: no named model for ${bare.agent}` : 'no named escalation model'] })
  for (const wave of L.waves) {
    if (broke()) return out('BUDGET')
    const done = await parallel(wave.map((it) => () => implement(L, it, it === last && !LATER)))
    files = uniq([...files, ...done.filter(Boolean).flatMap((r) => r.files.map(rel))])
    gaps = [...gaps, ...done.flatMap((r) => (r && r.gap ? [r.gap] : []))]
    wave.forEach((it, i) => { if (done[i] && done[i].status === 'DONE' && (LATER || it !== last)) closed.push(it.n) })
    const left = done.filter((r) => !r || r.status !== 'DONE')
    if (left.length) return out(left.every((r) => r && r.status === 'BUDGET') ? 'BUDGET' : 'BLOCKED', { blocking: done.flatMap((d, k) => (d && d.status === 'DONE' ? [] : [`item ${wave[k].n}${d && d.status === 'OWNED' ? ' (open in another run)' : ''}: ${d ? d.summary : 'the agent returned nothing'}`])) })
  }
  if (!files.length) return out('BLOCKED', { blocking: ['no item reported a changed file'] })
  if (LATER) return out('CLOSED')
  if (broke()) return out('BUDGET')

  const [v, ...reviews] = await parallel([async () => (A.verify ? verify(L, files) : { pass: true, issues: [] }), ...A.reviewers.map((r) => () => review(L, r, files))])
  const found = reviews.filter(Boolean).flatMap((r) => r.findings)
  minor = uniq(found.filter((f) => !HARD(f)).map(text))
  hard = uniq([...(v ? v.issues : []).map((x) => MUST + x), ...found.filter(HARD).map(text)])
  if (!v || (!v.pass && !v.issues.length)) return out('BLOCKED', { blocking: ['the verifier gave no result', ...hard] })
  const lost = reviews.findIndex((r) => !ran(r))
  if (lost >= 0) return out('BLOCKED', { blocking: [`the ${A.reviewers[lost].focus || 'code'} review did not run`, ...hard] })

  if (hard.length && !A.fix) return out('NO_GO', { blocking: hard }) // the pipeline reviews without a fix step
  // Fix k runs on the item's own model below A.escalate_after, on the stronger one at it; each gets its own re-check.
  let failure = ''
  for (let k = 1; hard.length; k++) {
    if (broke()) return out('BUDGET', { blocking: hard })
    const up = weaker(last) && k === tries(last)
    const role = up ? { agent: last.agent, ...A.escalate } : last
    log(up ? `escalate fix:${L.id}: a recorded check failed → ${role.model}` : `fix:${L.id}: ${k} of ${tries(last)} on ${role.model}`)
    const fx = await fix(L, hard, files, role, failure)
    if (!fx) gaps.push(`the fix ${STOPPED}: its partial edits may touch files missing from \`files\` (compare git status)`)
    // A dead fix reports no files: the declared ones of every item stand in for them.
    files = uniq([...files, ...(fx ? fx.files.map(rel) : all.flatMap(declared))])
    if (!fx || fx.status === 'BLOCKED') {
      failure = fx ? fx.summary : `the fix ${STOPPED}; the tree may hold its partial work`
      if (k === tries(last)) return out('BLOCKED', { blocking: [failure, ...hard] })
      continue
    }
    failure = ''
    const r = await recheck(L, hard, fx, files, A.reviewers.length === 1 ? A.reviewers[0] : FRESH)
    if (!ran(r)) return out('BLOCKED', { blocking: ['the re-check of the fix did not run', ...hard] })
    const next = afterRound(hard, fx.rejected, r.findings)
    minor = uniq([...minor, ...next.minor])
    hard = next.hard
    if (hard.length && k === tries(last)) return out('NO_GO', { blocking: hard }) // the orchestrator decides
  }
  if (A.judge) {
    const j = await judge(L, files, [...gaps, ...minor])
    if (!j) return out('BLOCKED', { blocking: ['the judge returned nothing'] })
    minor = uniq([...minor, ...j.backlog])
    if (j.decision === 'NO_GO') return out('NO_GO', { blocking: j.blocking.length ? j.blocking : [j.rationale] })
  }
  const s = await settle(L, last, files)
  if (s && s.settled === 'GO' && !s.lines.some((x) => /^red:/.test(x))) {
    closed.push(last.n)
    minor = uniq([...minor, ...s.lines.filter((x) => /^note:/.test(x))])
    return out(minor.length || gaps.length ? 'GO_WITH_BACKLOG' : 'GO')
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
    const keep = {}
    results[i] = await runLane(A.lanes[i], keep).catch((e) => keep.stop(e))
  }
}
await parallel(Array.from({ length: Math.max(1, Math.min(A.max_parallel || A.lanes.length, A.lanes.length)) }, () => worker))
return results
