export const meta = {
  name: 'mb-team-track',
  description: 'Run MB Team tracks: executor → verifier and review side by side → fix and re-check rounds → a decision taken in code (a judge only for size extra); a track with a tier runs its tier pipeline instead. team.json, board and console are booked at every milestone',
  whenToUse: 'Driving /mb team tracks; args = the JSON printed by `mb-team.sh workflow-args --tracks A,B` (per track you may set start: execute|verify|fix|fix-review|judge, blocking = the previous judge blocking items, fixes, notes, reviewFile)',
  phases: [
    { title: 'Execute', detail: 'track agent, TDD, track prompt' },
    { title: 'Verify', detail: 'plan-verifier over the DoD plus the team commit rules gate' },
    { title: 'Review', detail: 'cross-model reviewer, next to the verifier; then a re-check after each fix, on the fix diffs. A tier runs its own rounds' },
    { title: 'Fix', detail: 'track agent: triages findings under the brief severity scale, failing test first' },
    { title: 'Judge', detail: 'the decision is recorded by one command that runs the rules gate first; mb-judge for size extra, for a preset with `judge: mb-judge` and for tiers that name one; a combined tier gets its verdict from the external verifier pass' },
  ],
}

// Every path, model and effort comes from args (mb_team_workflow.py); a workflow script cannot read files.
const A = args
// sha256 of this file with this line's value blanked (scripts/mb_team_script_sha.py; --refresh rewrites it).
const SCRIPT_SHA = 'b16c4a40d719faa786933bde35c3f1c4b0b5b577e253c108b2371e663be22b4b'
const STARTS = ['execute', 'verify', 'fix', 'fix-review', 'judge']
const q = (p) => (/^[\w@%+=:,./-]+$/.test(p) ? p : "'" + p.replace(/'/g, "'\\''") + "'")
const book = (t, status, note, summary) =>
  `${A.team} track set ${t.id}${status ? ' --status ' + status : ''} --note "${note}"${summary ? ' --summary-file ' + q(summary) : ''}`
// A planned track that starts past execute had its work done outside this run: the first stage books
// dispatched → returned before its own status, or the status machine refuses that status.
const catchUp = (t) => {
  if (t.status !== 'planned' || t.start === 'execute' || t.caughtUp) return ''
  t.caughtUp = true
  return `${book(t, 'dispatched', `work done before this run (start ${t.start})`)} && ${book(t, 'returned', 'ready for ' + t.start)} && `
}
const rdir = (t) => `${A.bank}/reports/${A.topic}/${t.id}-review`
const MK = (t) => `mkdir -p -- ${q(rdir(t))}`
// Files of one run are prefixed with its run id (workflow-args) and start mode, so a later run never overwrites earlier evidence.
const stem = (t) => `${rdir(t)}/${A.run}-${t.start}`
const gate = (t) => `${A.gate} ${t.id}`
// A tiered judge binds its verdict to the tier and policy it was launched for: stale args are refused.
const BEGIN = (t) => `${A.team} verdict --tracks ${t.id} --begin${t.tier ? ` --tier ${q(t.tier)} --policy ${q(t.policy || '')}` : ''}`
const opts = (label, phase, role, schema) => {
  const o = { label, phase, schema }
  if (role.agent) o.agentType = role.agent
  if (role.model) o.model = role.model
  if (role.effort) o.effort = role.effort
  return o
}
// An external role. A tier's (launch: its role name) runs only through the trusted launcher
// (mb_team_pi_run.py): it reads provider, model and pi_command from the bank's config, runs them as argv
// inside the sandbox and leaves a run record; args carry no command for it. Any other external command
// (team.external_review, verify.command) is filled in ONE pass over its template: a value is never scanned again.
// The launcher command is built HERE from the skill path; args only name which slot a role fills.
const LAUNCHER = `python3 ${q(`${A.skill}/scripts/mb_team_pi_run.py`)} --mb ${q(A.bank)} --topic ${q(A.topic)}`
const ext = (role, s, t, name, extra) => {
  if (t.tier && role.provider) return `${LAUNCHER} --track ${q(t.id)} --role ${name} --stem ${q(s)}${extra || ''}`
  const vals = { ...(role.cmd_values || {}), prompt: q(`${s}.prompt.md`), out: q(`${s}.out.md`) }
  return (role.cmd_template || role.command).replace(/\{(\w+)\}/g, (m, k) => (k in vals ? vals[k] : m))
}
// AGR-222 (1): the executor makes the gate and linters green itself before it hands in.
const CHECKS = () => ((A.checks || []).length ? `the project checks (${A.checks.join('; ')}), ` : '')
const RECHECK = () => ((A.checks || []).length ? `Run the project checks yourself: ${A.checks.join('; ')}; a red one is an issue. ` : '')
const HANDIN = (t) => `Before you hand in, run ${gate(t)}, ${CHECKS()}and the linters and import contracts the brief names (ruff on the changed files, lint-imports and the like) until every one is green; never hand in red.`
// AGR-222 (8): the orchestrator gets 10–15 lines, details go to the report.
const SHORT = 'summary: at most 15 lines (result, test counts, open questions); every detail goes to the report.'
const RUN_EXT = (cmd, what) => `Run exactly, in the background, and wait for it to finish (it can take 15–60 minutes):
   cd ${q(A.tree)} && ${cmd}
   Never change the model or the command. If the CLI is missing or unauthenticated, or ${what}, stop and report it loudly — never a silent success.`
// The tree guard of an external read-only pass: content hashes of the track's files only, so a parallel
// track's edit is no false alarm and a same-size rewrite is still caught; the wrapper's own artifacts stay out.
const HASHES = (t, file) => `Hash the content of every file of the track's globs (${(t.files || []).join(', ') || 'see the prompt'}) that exists — git ls-files -co --exclude-standard -- <globs> | sort, then sha256 of each (shasum -a 256) — into ${q(file)}, leaving out everything under ${q(rdir(t))}.`
// Token usage per track (calibration, AGR-251/253). Counted only when agent() reports it; today its
// result is the schema object alone, so the run's journal and agent transcripts are the source:
// `mb-team.sh track usage-collect --workflow-dir <run dir>` writes track.usage in team.json.
const USAGE = {}
const stageOf = (label) => {
  const [p, id] = label.split(':')
  const key = /^review-r\d+$/.test(p) ? p.replace('review-r', 'review_r') : /^combined/.test(p) ? 'combined'
    : { exec: 'executor', verify: 'verifier', fix: 'fix', judge: 'judge', settle: 'settle', adapt: 'adapt' }[p]
  return [id, key]
}
const tokensOf = (u) => (typeof u === 'number' ? u : u && typeof u === 'object'
  ? (typeof u.total_tokens === 'number' ? u.total_tokens
    : ['input_tokens', 'output_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens']
      .reduce((n, k) => n + (typeof u[k] === 'number' ? u[k] : 0), 0))
  : null)
const call = async (prompt, o) => {
  const r = await agent(prompt, o)
  const n = tokensOf(r && r.usage)
  const [id, key] = stageOf(o.label)
  if (typeof n === 'number' && key) {
    const u = (USAGE[id] = USAGE[id] || { tokens_total: 0, by_stage: {} })
    u.tokens_total += n
    u.by_stage[key] = (u.by_stage[key] || 0) + n
  }
  return r
}
// A Claude implementer has a turn limit (maxTurns): agent() throws there, and returns null on a terminal error or a
// skip. Both are a signal. A role weaker than args.stronger continues on its own model until args.escalate_after attempts
// failed, then once on the stronger one; any other role continues once on itself. Then BLOCKED with what is known. No split here: the orchestrator splits tracks.
const STOPPED = 'stopped at the turn limit or returned nothing'
const RANK = (m) => (['haiku', 'sonnet', 'opus', 'fable'].findIndex((x) => m.includes(x)) + 1) || 9
const stronger = (role) => (A.stronger && (!role.model || RANK(role.model) < RANK(A.stronger.model)) ? { agent: role.agent, ...A.stronger } : role)
const carry = async (t, role, label, phase, schema, prompt, left) => {
  let why = ''
  const own = stronger(role) === role ? 1 : left || A.escalate_after || 2 // left: own-model attempts still allowed
  for (let k = 0; k <= own; k++) {
    const again = k > 0
    const by = k === own ? stronger(role) : role
    if (by !== role) t.climbed = true
    try {
      const r = await call(prompt(again), opts(label, phase, by, schema))
      if (r) return r
      why = STOPPED
    } catch (e) {
      why = `${STOPPED}: ${e.message}`
    }
    if (by === role) t.cuts = (t.cuts || 0) + 1
    log(`${label} (${by.model || 'inherit'}) ${why}`)
  }
  return { status: 'BLOCKED', kept: [], rejected: [], summary: `${label} and its ${own === 1 ? 'one continuation' : own + ' continuations'} ${why}. Partial work may be in the tree: compare git status with ${(t.files || []).join(', ') || 'the globs of the prompt'}; the report ${t.report} may be missing or unfinished` }
}
const AGAIN = (again) => (again ? `
A first attempt ${STOPPED}. The tree holds its partial work: continue from it, do not redo it; finish the report section it began, if any.` : '')
// The first attempt may have booked its steps already: then the move is refused and only a note lands.
const REBOOK = (t, again, cmd) => (again ? `{ ${cmd}; } || ${book(t, '', 'continued after a stopped attempt')}` : cmd)
// No clock here: Workflow refuses Date.now() / new Date() (they break resume). Wall time comes from the
// agent transcripts' timestamps through `track usage-collect`; the run's start is args.run.
const withUsage = (t, res) => ({ ...res,
  usage: USAGE[t.id] || null,
  ...(USAGE[t.id] ? {} : { usage_note: 'agent() results carry no usage: run `track usage-collect --workflow-dir <run dir>`' }) })
// The final answer of an external model (AGR-254): strict for JSON output (the last finished reply, exit 1
// when there is none); the format comes from the launcher's run record, else from the command itself.
const FMT = (role) => (role.launch ? '' : ` --format ${/--json\b|--mode json/.test(role.command || '') ? 'json' : 'text'}`)
const ANSWER = (s, role) => `python3 ${q(`${A.skill}/scripts/mb_team_ext_usage.py`)} text ${q(`${s}.out.md`)}${FMT(role)}`
// A writer's launcher run: it accepts the run itself and books BLOCKED when it fails.
const LAUNCHED = (cmd) => `Run exactly, in the background, and wait for it to finish (it can take 15–60 minutes):
   cd ${q(A.tree)} && ${cmd}
   It is the trusted launcher: it runs the model inside the sandbox and checks the run itself — exit code, a non-empty final answer, a report this run changed whose new part ends in a STATUS line — and books the track blocked when any of that fails. Never change or replace the command. Its last output line is JSON {status, reason}.`
// A read-only external role still needs scratch space (pytest's tmp_path, tool caches): the launcher gives
// each run a private $TMPDIR; a self-made write blocker would break the very tests it must run.
const TMPNOTE = 'Scratch files go to $TMPDIR only — never /tmp or another temp dir (private and writable; uv\'s cache lives there, uv runs offline on the ready .venv, pytest\'s cache plugin is off). macOS mktemp ignores $TMPDIR: always give it a template, mktemp -d "$TMPDIR/work.XXXXXX". The sandbox already refuses every other write, so never add a write blocker of your own (an audit hook or the like breaks pytest).'
// After recording a decision: it counts only when the bank holds it (a refused or lost record is no GO).
const CONFIRM = (t) => `${A.team} verdict --tracks ${t.id} --check <decision>`
const numbered = (items) => items.map((x, i) => `   ${i + 1}. ${x}`).join('\n')

const RULES = `Repository ${A.tree}; work only there. Team brief (binding: rules, contract, severity scale, test commands): ${A.brief}.
Never commit, push, change permissions or configuration, read secrets (.env*), or touch protected paths; no network or paid model calls in tests.
Bookkeeping commands below are mandatory; run them exactly — they update team.json, the COORDINATION board and the orchestrator console.
Paths may contain spaces or shell characters: single-quote every path you put into a shell command.`
const TRACK_DIFF = `the track's changes vs HEAD (git diff HEAD -- <the track globs> — staged changes too, plus each new untracked file via git diff --no-index /dev/null <file>; no caches or build output)`
const GATE = (t) => `the team commit rules gate, exactly: ${gate(t)}
   It is the check \`team commit\` runs (SRP size limit including tests, the project's rules_gate lint, the track's globs and contract, open HANDOVER/BLOCKED entries for the track).`

const LIST = { type: 'array', items: { type: 'string' } }
const SUBS = { type: 'array', items: { type: 'object', properties: { title: { type: 'string' }, files: LIST }, required: ['title', 'files'] } }
const STATUS = { type: 'object', properties: { status: { type: 'string' }, summary: { type: 'string' }, proposed_subitems: SUBS }, required: ['status', 'summary'] }
const FIX = { type: 'object', properties: { status: { type: 'string' }, summary: { type: 'string' }, kept: LIST, rejected: LIST }, required: ['status', 'summary', 'kept', 'rejected'] }
const VERIFY = { type: 'object', properties: { pass: { type: 'boolean' }, issues: LIST, outside: LIST, checks: LIST }, required: ['pass', 'issues'] }
const REVIEW = { type: 'object', properties: { verdict: { type: 'string' }, file: { type: 'string' }, findings: { type: 'array', items: { type: 'object', properties: { severity: { type: 'string' }, where: { type: 'string' }, text: { type: 'string' } }, required: ['severity', 'text'] } } }, required: ['verdict', 'file', 'findings'] }
const SETTLE = { type: 'object', properties: { settled: { type: 'string' }, lines: LIST, commit_paths: LIST }, required: ['settled', 'lines', 'commit_paths'] }
const JUDGE = { type: 'object', properties: { decision: { type: 'string' }, rationale: { type: 'string' }, blocking: LIST, backlog: LIST, commit_paths: LIST, orchestrator_checks: LIST }, required: ['decision', 'rationale', 'blocking', 'backlog', 'commit_paths', 'orchestrator_checks'] }

// The executor's task, shared by a Claude executor and an external one (whose wrapper does the bookkeeping).
// ADaPT (AGR-226): the bookkeeping of a track stopped for a split or an escalation hint.
const ADAPT_REC = (t, reason, action, src) => `${A.team} adapt record ${t.id} --reason ${reason} --action ${action}${src ? ' --from ' + q(src) : ''}`
const execTask = (t) => `Task and DoD: ${t.prompt} (read it and the brief first).
- If the track turns out not to fit (it needs a new subsystem or clearly more than one track), stop instead of pushing on: put a \`complexity_escalation\` block in the report (${A.skill}/references/adapt.md: reason, estimate, 2–5 proposed_subitems with title and Files that together cover the track) with STATUS: BLOCKED, skip the "returned" booking (the Workflow books the stop) and return status ADAPT with proposed_subitems.
- Do the task with TDD: a failing test first for every behaviour, then the code. Keep the diff minimal and inside the track's globs (${(t.files || []).join(', ') || 'see the prompt'}).
- Run the track's tests, the linter on changed files, and any contract the prompt names. ${HANDIN(t)}
- Write your report to ${t.report} (if it exists, append a new section; never rewrite earlier text): Files · Tests (red → green with output) · Remaining · Questions · Follow-ups, last line STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED.
${t.notes ? 'Orchestrator notes: ' + t.notes : ''}`

// A finished track that is checked again keeps its status: only a fix may reopen it.
const VERIFYING = (t) => (/^done/.test(t.status || '') ? '' : 'verifying')

const executeClaude = (t) => carry(t, t, `exec:${t.id}`, 'Execute', STATUS, (again) => `${RULES}

You are the executor of MB Team track ${t.id}.${AGAIN(again)}
1. Run: ${REBOOK(t, again, book(t, 'dispatched', 'executor started'))}
2. ${execTask(t)}
3. Unless you stopped with ADAPT, run: ${book(t, 'returned', '<one-line result with test counts>', t.report)}
Return {status, summary} — ${SHORT}`)

// An ADaPT decision stands only when its record landed in team.json and on the board.
const adaptBooked = (r) => !!(r && r.status === 'DONE')
const bookAdapt = (t, reason, action, src) => call(`${RULES}

Book the ADaPT stop of MB Team track ${t.id} (${reason}; reaction ${action}). Run exactly:
   ${ADAPT_REC(t, reason, action, src)}
Return {status, summary}: status DONE when it exited 0, else BLOCKED with its error.`, opts(`adapt:${t.id}`, 'Fix', t.wrapper, STATUS))

// provider (tier, MBPIPE-2): the executor is an external Pi run inside the sandbox ({sandbox} of its command,
// mb_team_sandbox.py); a cheap Claude wrapper (the tier's wrapper) writes its prompt and books the stages.
const executeExternal = (t) => {
  const s = `${stem(t)}-exec`
  return call(`${RULES}

You drive the external executor (${t.model} ${t.effort}) of MB Team track ${t.id}; you do not write code yourself.
1. Run: ${book(t, 'dispatched', 'external executor started')}
2. ${MK(t)}. Write ${s}.prompt.md, self-contained: the executor of the track, working tree ${A.tree}, the team brief ${A.brief} (binding), never commit, push, use the network beyond the model, read secrets or run bookkeeping commands; it may write only the track's files and its report (the sandbox refuses anything else); a needed file outside them means: stop with STATUS: BLOCKED naming the path, never work around it; ${TMPNOTE} Then exactly this task:
${execTask(t)}
3. ${LAUNCHED(ext(t, s, t, 'executor'))}
4. status BLOCKED → return BLOCKED with its reason (already booked). DONE or DONE_WITH_CONCERNS → run ${book(t, 'returned', '<one-line result with test counts>', t.report)}
Return {status, summary} — status from the launcher; ${SHORT}`, opts(`exec:${t.id}`, 'Execute', t.wrapper, STATUS))
}

const execute = (t) => (t.provider ? executeExternal(t) : executeClaude(t))

// What the judge used to add for the orchestrator: files the commit needs outside the globs, checks only it may run.
const DUTIES = (t) => `outside = files this track changed or needs that its globs (${(t.files || []).join(', ') || 'see the prompt'}) do not cover, tree-relative, from the executor report and the diff; checks = what only the orchestrator may check before the commit, such as a read-only look at live user state. Empty lists when there are none.`

// verify.command (args): the DoD check runs in an external model; a Claude wrapper drives it, runs the gate itself and checks the tree stayed untouched.
const verifyExternal = (t, begin = '') => {
  const s = `${stem(t)}-verify`
  const role = t.verifier.provider ? t.verifier : A.verify
  const cmd = ext(role, s, t, 'verifier')
  return call(`${RULES}

You drive the external verifier (${role.model} ${role.effort}) for MB Team track ${t.id}. Run first: ${catchUp(t)}${begin}${book(t, VERIFYING(t), 'external verifier started')}
1. ${MK(t)}. ${HASHES(t, `${s}.before.txt`)}
2. Write ${s}.prompt.md for the external verifier, self-contained: it is the plan-verifier of the track; working tree ${A.tree}; it must read the task and DoD ${t.prompt}, the brief ${A.brief} and the executor report ${t.report}, check EVERY DoD line against the real code and tests (git diff HEAD plus new untracked files of the track), run the named tests itself (one pytest process at a time, test commands and environment from the brief), and must NOT edit, create or delete any file in the repository, commit, use the network or call models. ${TMPNOTE} Output format it must end with: a list "ISSUES:" (one concrete unmet DoD item, regression or failing test per line, with file:line and the command output that proves it; "none" if none), then a last line "VERDICT: PASS" or "VERDICT: FAIL".
3. Run exactly, in the background, and wait for it to finish (it can take 15–40 minutes):
   cd ${q(A.tree)} && ${cmd}
   Never change the model or the command. If the CLI is missing, unauthenticated or produced no VERDICT line, return pass=false with that as the only issue — loudly, never a silent pass.
4. Recompute the same hashes into ${q(`${s}.after.txt`)} and compare with ${s}.before.txt: every new, removed or changed file is an issue "external verifier changed the tree: <files>" (do not revert it yourself).
5. ${RECHECK()}Run ${GATE(t)}
   A non-zero exit: put every line it reports into issues.
6. Read the answer with ${ANSWER(s, role)} (exit 1 = no final answer: that is the only issue). Issues = its ISSUES list (verbatim, deduplicated) + step 4 + step 5. pass = VERDICT PASS and no issues.
7. Run: ${book(t, '', 'verifier <PASS|FAIL>: <one line>')}
Return {pass, issues, outside, checks}. ${DUTIES(t)}`, opts(`verify:${t.id}`, 'Verify', t.wrapper, VERIFY))
}

const verifyClaude = (t, begin = '') => call(`${RULES}

You are the plan-verifier for MB Team track ${t.id}. Run first: ${catchUp(t)}${begin}${book(t, VERIFYING(t), 'verifier started')}
1. Check every DoD line in ${t.prompt} against the real code and tests in the working tree (git diff vs HEAD plus new files), run the named tests yourself, and read the executor report ${t.report}. Do not edit files.
2. ${RECHECK()}Run ${GATE(t)}
   A non-zero exit fails this stage: put every line it reports into issues.
3. Run: ${book(t, '', 'verifier <PASS|FAIL>: <one line>')}
Return {pass, issues, outside, checks} — issues are concrete unmet DoD items, regressions and rules-gate lines. ${DUTIES(t)}`, opts(`verify:${t.id}`, 'Verify', t.verifier, VERIFY))

const verify = (t, begin) => (t.verifier.provider || (A.verify && A.verify.command) ? verifyExternal : verifyClaude)(t, begin)

// A re-check of a track without a tier answers by item number: the number of the listed item a finding leaves open.
const FIX_BY_ITEM = { ...FIX, properties: { ...FIX.properties, rejected: { type: 'array', items: { type: 'object', properties: { item: { type: 'integer' }, reason: { type: 'string' } }, required: ['item', 'reason'] } } } }
const RECHECK_BY_ITEM = { ...REVIEW, properties: { ...REVIEW.properties, findings: { type: 'array', items: { type: 'object', properties: { ...REVIEW.properties.findings.items.properties, item: { type: 'integer' } }, required: ['severity', 'text', 'item'] } } } }

// A re-check (tracks without a tier): were these items really fixed, and is each rejected one really no defect?
const SCOPE = (items, rejected, diff) => `Check ONLY ${diff ? `the fix diff ${diff} and ` : ''}whether each item is resolved; do not re-review the rest of the track. An item still open keeps its severity (a DoD or gate item is a blocker); a new problem counts only when the fix introduces it. Each finding carries \`item\`: the number below of the item it leaves open, 0 for a new one. Items:
${numbered(items)}${rejected.length ? `
   The fixer rejected these; report one again only with proof that it is real:
${rejected.map((x) => `item ${x.item}: ${x.reason}`).join('\n')}` : ''}`
// What the agent that runs a re-check proves itself, next to the reviewer's reading.
const PROVE = (t) => `Run the track's tests yourself (commands from the brief). ${RECHECK()}Then run ${GATE(t)}
   Every failing test and every line of a non-zero gate is a finding with severity blocker ("rules gate: <line>").`

// diff: null → a round over the whole track diff; a path → a round over that fix diff only.
// again {items, rejected}: the re-check of a track without a tier; begin: the verdict's --begin step; side: the
// round runs next to the verifier, which books the track's status, so this one only leaves a note.
const review = (t, round, max, diff, prev, { again, side, begin = '' } = {}) => {
  const s = `${stem(t)}-round${round}`
  const rv = t.review || A.review // a tier brings its own reviewer
  const cmd = ext(rv, s, t, 'review')
  return call(`${RULES}

You run the cross-model review (${rv.model} ${rv.effort}), round ${round} of at most ${max}, for MB Team track ${t.id}. Run first: ${side ? '' : catchUp(t)}${begin}${book(t, side ? '' : 'reviewing', `external review r${round} started`)}
1. ${diff ? `This round reviews ONLY the fix diff ${diff}: copy it${diff.includes(' then ') ? ' (several files: concatenate them in this order)' : ''} to ${s}.diff (${MK(t)}); do not rebuild or widen it.` : `Build ${TRACK_DIFF} into ${s}.diff (${MK(t)}).`}
2. Write ${s}.prompt.md from the template ${rv.template}, filling it from ${t.prompt}, ${t.report} and the brief, and add: ${TMPNOTE}${diff ? `; use the template's fix-diff shape${prev ? `, the previous findings are in ${prev} and the report's Fix section says which were kept or rejected` : ''}` : ''}.${again ? ` The reviewer's task: ${SCOPE(again.items, again.rejected, diff)}` : ''}
3. Run exactly, in the background, and wait for it to finish (it can take 10–30 minutes):
   cd ${q(A.tree)} && ${cmd}
   Never change the model or the command. If the reviewer CLI is missing or unauthenticated, return verdict SKIPPED with the reason — loudly, never a silent pass.
4. Read the model's answer with ${ANSWER(s, rv)} (the raw file holds JSON events with the usage; exit 1 = no final answer: verdict SKIPPED with that reason); the real verdict is the LAST "VERDICT:" block of that answer.
5. ${again ? `${PROVE(t)} Add them to findings.
6. ` : ''}Run: ${book(t, '', `external review r${round}: <verdict> <counts>`)}
Return {verdict, file, findings} — file is the output path.`, opts(`review-r${round}:${t.id}`, 'Review', t.wrapper, again ? RECHECK_BY_ITEM : REVIEW))
}

// The Claude reviewer: the re-check of a track without an external review, and the fallback when its CLI is missing.
const reviewClaude = (t, round, diff, role, { again, begin = '' } = {}) => {
  const s = `${stem(t)}-round${round}`
  return call(`${RULES}

You are the fresh reviewer (round ${round}) of MB Team track ${t.id}: you did not write this code. Do not edit files. Run first: ${begin}${book(t, again ? 'reviewing' : '', `review r${round} started`)}
1. ${again ? SCOPE(again.items, again.rejected, diff) : `Review ${TRACK_DIFF} against the task and DoD ${t.prompt} and the report ${t.report}.`}
   Severity by the brief's scale: blocker or major = shows in ordinary use and carries its proof (a failing run or a quoted code line); anything else is minor.
2. ${again ? PROVE(t) : 'Run the tests you need for a proof.'}
3. ${MK(t)}. Write your findings to ${s}.out.md. Run: ${book(t, '', `review r${round}: <verdict> <counts>`)}
Return {verdict, file, findings} — verdict APPROVED or CHANGES_REQUESTED, file ${s}.out.md.`, opts(`review-r${round}:${t.id}`, 'Review', role, again ? RECHECK_BY_ITEM : REVIEW))
}

// triage: review findings are triaged here; verifier issues and judge blocking items are all fixed.
const MUST = 'must fix: ' // a verifier issue inside a mixed fix list
const fixTask = (t, items, tag, triage) => `${triage ? `Triage every finding first under the brief's severity scale: verify it against the code it cites; keep it only when it is real (blocker/major = shows in ordinary use and carries its proof: a failing run or a quoted code line) or a cheap one-line item; reject the rest with a reason (backlog material)${items.some((x) => x.startsWith(MUST)) ? `; an item marked "${MUST.trim()}" is fixed, never rejected` : ''}. Then, for each kept finding` : 'For each item (all must be fixed)'}: a failing test first, then the smallest fix. Items:
${numbered(items)}
- Run the track's tests, the linter on changed files, and any contract the prompt names. ${HANDIN(t)}
- Append a section headed exactly "## Fix ${t.start}-${tag}" to ${t.report} (never rewrite earlier text): per item kept | rejected + reason, red → green per kept item, what was not covered; its last line is STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED.`
const BASE = (t, out) => `Before any edit, save ${TRACK_DIFF} into ${out}.base.diff (${MK(t)}).`
const fixDiff = (out) => `Write ONLY the fix changes into ${out}.diff: rebuild HEAD + ${out}.base.diff in a scratch copy (git archive HEAD <paths> | tar -x; git apply), then diff -u that copy against the working tree for the changed files.`

const fix = (t, items, tag, triage, src, { role = t.fix, byItem = false, failure = '', sameCycle = false, left } = {}) => {
  const out = `${stem(t)}-${tag}`
  const climbed = t.escalating || '' // `tier escalate … &&` of an escalation this fix starts
  t.escalating = ''
  const head = `MB Team track ${t.id} (task: ${t.prompt}; earlier report: ${t.report}${src ? '; review output: ' + src : ''})`
  const schema = byItem ? FIX_BY_ITEM : FIX
  const fixing = sameCycle ? 'fixing --same-cycle' : 'fixing' // one run of fix rounds is one fix cycle of the track
  const answer = byItem ? 'rejected = [{item: its number in the list above, reason}]' : 'each item as given plus a short reason'
  const earlier = failure ? `\nA previous fix attempt failed: ${failure}\nThe tree holds its partial work: continue from it, do not redo it, and name its files in your report section.` : ''
  if (role.provider) {
    const section = `Fix ${t.start}-${tag}`
    return call(`${RULES}

You drive the external fixer (${role.model} ${role.effort}) of ${head}; you do not edit code yourself.
1. Run: ${catchUp(t)}${climbed}${book(t, fixing, `external fix of ${items.length} item(s)`)}
2. ${BASE(t, out)}
3. Write ${out}.prompt.md, self-contained: the executor fixing the track, working tree ${A.tree}, the brief ${A.brief} (binding), never commit, push, use the network beyond the model, read secrets or run bookkeeping commands; it may write only the track's files and its report (the sandbox refuses anything else); a needed file outside them means: stop with STATUS: BLOCKED naming the path, never work around it; ${TMPNOTE} Then exactly:
${fixTask(t, items, tag, triage)}
4. ${LAUNCHED(ext(role, out, t, 'fix', ` --section ${q(section)}`))} For a fix it also needs a new "${section}" section with a STATUS line.
5. status BLOCKED → return status BLOCKED with its reason (already booked; no step 6–7).
6. ${fixDiff(out)}
7. Run: ${book(t, 'returned', 'fixes done: <kept>/<rejected> counts', t.report)}
Return {status, summary, kept, rejected} from the new Fix section — ${answer}; ${SHORT}`, opts(`fix:${t.id}`, 'Fix', t.wrapper, schema))
  }
  const start = `${catchUp(t)}${climbed}${book(t, fixing, `fixing ${items.length} item(s)`)}`
  return carry(t, role, `fix:${t.id}`, 'Fix', schema, (again) => `${RULES}

You are the executor fixing ${head}.${AGAIN(again)}${earlier}
1. Run: ${REBOOK(t, again || !!failure, start)}
2. ${again ? `Keep ${out}.base.diff when it exists: it is the state before the first attempt. Only when it does not: ` : ''}${BASE(t, out)}
3. ${fixTask(t, items, tag, triage)}
4. ${fixDiff(out)}
5. Run: ${book(t, 'returned', 'fixes done: <kept>/<rejected> counts', t.report)}
Return {status, summary, kept, rejected} — ${answer}; ${SHORT}`, left)
}

// ctx: {unreviewed: the last fix diff no reviewer saw, or null; fixDiffs; blocking: the previous judge blocking items;
// size; reviewRounds: the track's review_rounds; reviews: the verdicts of the rounds that ran}.
const judge = (t, ctx) => {
  const rejudge = ctx.blocking.length > 0 && ctx.fixDiffs.length > 0
  const scope = rejudge
    ? `This is a re-judge after a fix. Look ONLY at the fix diff(s) ${ctx.fixDiffs.join(', ')} and whether each of your previous blocking items is resolved:
${numbered(ctx.blocking)}
Do not re-review the rest of the track: it was judged before. A new problem counts only when the fix diff introduces it.`
    : `Task and DoD ${t.prompt}, executor report ${t.report}, ${ctx.reviewRounds === 0
      ? `no external review ran for size ${ctx.size} (review_rounds 0) and none is required: judge on the DoD, the tests, the rules gate and the report; never ask for review evidence.`
      : `review evidence of this run in ${stem(t)}-* (rounds ran: ${ctx.reviews.join(', ') || 'none'}; read each .out.md through python3 ${q(`${A.skill}/scripts/mb_team_ext_usage.py`)} text <file>${FMT(t.review || A.review)}, its verdict block is at the END). Check that what was reviewed matches the working tree and that rejected or backlog items are really minor under the brief's scale.`}${ctx.unreviewed ? `
The fix ${ctx.unreviewed} is unreviewed (no review round follows it): review that hunk yourself with the same severity scale.` : ''}`
  return call(`${RULES}

You are the final judge for MB Team track ${t.id}. Run first: ${catchUp(t)}${BEGIN(t)} && ${book(t, '', 'judge started')}
${scope}
Verify yourself: run the track's tests and named contracts and the linter on changed files, then ${GATE(t)}
   A non-zero exit is NO_GO with its lines in blocking — the commit would refuse this track.
Give the exact commit path list for this track (no caches, nothing owned by other tracks); a needed file outside the track's globs stays in the list and goes to orchestrator_checks as "widen: track set ${t.id} --add-files <paths>". List in orchestrator_checks every check only the orchestrator may run before the commit (for example a read-only look at live user state the tracks may not touch); empty when none.
Then record your decision, which binds it to the current diff and to your commit path list (\`team commit\` refuses without it; widening the track with exactly those paths keeps it valid), and book it:
   ${A.team} verdict --tracks ${t.id} --decision <GO|GO_WITH_BACKLOG|NO_GO> --paths <your commit_paths, comma-separated, tree-relative> && ${CONFIRM(t)} && ${book(t, 'done', 'judge <decision>: <one line>')}
   The check confirms the decision from team.json; if it fails, the decision is NO_GO with its output in blocking.
   (GO → done; GO_WITH_BACKLOG → --status done_with_concerns; NO_GO, or a track already finished → drop --status.)
Return {decision, rationale, blocking, backlog, commit_paths, orchestrator_checks}.`, opts(`judge:${t.id}`, 'Judge', t.judge, JUDGE))
}

// review.verdict (tier, judge none): the LAST review round gives the verdict in place of a judge; the wrapper
// runs the rules gate, records the verdict with --evidence (the launcher's run record binds it to this track
// and this --begin attempt), confirms it from the bank and books it. diff: a re-pass over that fix diff only.
const combined = (t, pass, diff, blocking) => {
  const s = `${stem(t)}-combined${pass}`
  const role = t.verdict
  return call(`${RULES}

You drive the verdict review pass ${pass} (${role.model} ${role.effort}: the reviewer whose verdict replaces a judge) for MB Team track ${t.id}. Run first: ${catchUp(t)}${BEGIN(t)} && ${book(t, '', `combined pass ${pass} started`)}
1. ${MK(t)}. ${HASHES(t, `${s}.before.txt`)} ${diff ? `Copy the fix diff ${diff} to ${s}.diff.` : `Build ${TRACK_DIFF} into ${s}.diff.`}
2. Write ${s}.prompt.md, self-contained: working tree ${A.tree}; read the task and DoD ${t.prompt}, the brief ${A.brief} (its severity scale binds), the executor report ${t.report} and the diff ${s}.diff${diff ? `; this is a re-pass after a fix: check ONLY that diff and whether each previous blocking item is resolved:
${numbered(blocking)}` : `; check EVERY DoD line against the real code and tests and review the diff for defects`}; run the named tests itself (one pytest process at a time); must NOT edit, create or delete any file in the repository, commit, use the network or call models. ${TMPNOTE} It must end with: "ISSUES:" (blocker/major defects and unmet DoD lines, file:line and proof; "none"), "BACKLOG:" (minor items), "COMMIT_PATHS:" (tree-relative paths of the track), then a last line "VERDICT: GO", "VERDICT: GO_WITH_BACKLOG" or "VERDICT: NO_GO".
3. ${RUN_EXT(ext(role, s, t, 'verdict'), 'it exits non-zero (a technical failure: step 6)')} It is the trusted launcher; it records the run (exit code, output digest, this attempt) next to the output.
4. Recompute the same hashes into ${q(`${s}.after.txt`)} and compare with ${s}.before.txt: every new, removed or changed file is a blocking item "external verifier changed the tree: <files>".
5. ${RECHECK()}Run ${GATE(t)}
   A non-zero exit is NO_GO with its lines in blocking.
6. A technical failure — the launcher exited non-zero, ${ANSWER(s, role)} exits 1 (no final answer), the CLI is missing — is no review result: skip step 7, run ${book(t, 'blocked', 'verdict run failed: <reason>')} and return decision BLOCKED with the reason in blocking. Otherwise read the answer with that command: blocking = every ISSUES line, each starting with its severity (blocker or major) (not "none") + steps 4–5; backlog = BACKLOG. decision = NO_GO whenever blocking is non-empty or there is no VERDICT line, else the VERDICT — a GO with a known defect is never recorded.
7. Record, confirm and book it: ${A.team} verdict --tracks ${t.id} --decision <decision> --paths <COMMIT_PATHS, comma-separated> --evidence ${q(`${s}.out.md`)} && ${CONFIRM(t)} && ${book(t, 'done', 'combined <decision>: <one line>')}
   The command itself refuses GO/GO_WITH_BACKLOG against that output and its run record (exit code, track, attempt, VERDICT line, ISSUES); a refusal means: record NO_GO instead. Return a decision only after the check confirmed it.
   (GO → done; GO_WITH_BACKLOG → --status done_with_concerns; NO_GO, or a track already finished → drop --status.)
Return {decision, rationale, blocking, backlog, commit_paths, orchestrator_checks}.`, opts(`combined${pass}:${t.id}`, 'Judge', t.wrapper, JUDGE))
}

// The decision of a track without a judge is taken in code; this one command records it. The rules gate runs
// first, so a red one is NO_GO whatever the checks said, and a GO binds to the digest of the last check
// (`verdict` refuses it when a file changed since).
const settle = (t, decision, first, outside) => {
  const no = `${A.team} verdict --tracks ${t.id} --decision NO_GO; ${book(t, '', 'decision NO_GO')}; echo "SETTLED NO_GO"`
  const go = `${A.team} verdict --tracks ${t.id} --decision ${decision}${outside.length ? ` --paths ${q(outside.join(','))}` : ''} && { ${book(t, decision === 'GO' ? 'done' : 'done_with_concerns', `decision ${decision}`)} || ${book(t, '', `decision ${decision}`)}; } && echo "SETTLED ${decision}"`
  const cmd = `${first || ''}${decision === 'NO_GO' ? `{ ${no}; }` : `if ${gate(t)} --tests${(A.checks || []).map((c) => ` && (cd ${q(A.tree)} && ${c})`).join('')}; then ${go}; else ${no}; fi`}`
  return call(`Run exactly this one command from ${A.tree}, in the background, wait for it to finish (the project's lint may take minutes) and report its output; change nothing and decide nothing:
${cmd}
Return {settled, lines, commit_paths}: settled = the word after its last "SETTLED" line ("FAILED" when there is none); lines = the refusal or error lines it printed (empty when none); commit_paths = the paths under "to commit".`, opts(`settle:${t.id}`, 'Judge', { model: 'haiku', effort: 'low' }, SETTLE))
}

const finding = (f) => `${f.severity}${f.where ? ' ' + f.where : ''}: ${f.text}`

// The args themselves may not ask for what the validator refuses — saved or hand-made args with a fresh
// script_sha are checked here, before the first agent. A tier's external role runs only through the launcher (MBPIPE-2).
// each external role must name exactly the slot it fills (the launcher re-reads the role from the config)
const raw = (r, slot) => !!(r && r.provider && r.launch !== slot)
const notYet = (t) => (t.tier && (raw(t, 'executor') || raw(t.fix, 'fix') || raw(t.verifier, 'verifier') || raw(t.review, 'review') || raw(t.verdict, 'verdict')) ? 'an external tier role without the launcher'
  : t.verifier && 'combined' in t.verifier ? 'verifier.combined (use review.verdict)'
  : t.verdict && t.judge ? 'a verdict review next to a judge'
  : t.escalating || (t.escalate && (t.escalate.on_no_go || t.escalate.blocker_rounds)) ? 'automatic escalation' : null)

const HARD = (f) => !/^(minor|info|nit)/i.test(f.severity)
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
    if (!must && !HARD(f)) { minor.push(finding(f)); continue }
    const key = at ? f.item : finding(f)
    const head = !must ? '' : at ? at.split(STILL)[0] + STILL : MUST
    open.set(key, open.has(key) ? `${open.get(key)}; ${finding(f)}` : head + finding(f))
  }
  for (const x of rejected) {
    if (!listed(x.item)) { minor.push(`rejected, unknown item ${x.item}: ${x.reason}`); continue }
    const at = items[x.item - 1]
    if (!at.startsWith(MUST)) { if (!reported.has(x.item)) minor.push(`rejected: ${at} (${x.reason})`) }
    else if (!open.has(x.item)) open.set(x.item, at)
  }
  return { hard: [...new Set(open.values())], minor }
}

// Anything but a verdict with its findings (SKIPPED, ERROR, a refusal without a list) is no review.
const ran = (r) => !!r && (/^APPROVED$/i.test(r.verdict) || (/^CHANGES_REQUESTED$/i.test(r.verdict) && r.findings.length > 0))

// A track without a tier (AGR-160): verifier and review read the same diff side by side, a fix takes both lists and a
// re-check looks at it. Fix k runs on the executor's own model below args.escalate_after and on args.stronger at it
// (AGR-183, as in mb-work.js); a role not weaker gets one. What is still open after the last is NO_GO.
async function runSized(t) {
  const reviews = []
  const fixDiffs = []
  let hard = []
  let minor = []
  let src = t.reviewFile
  let outside = []
  let checks = []
  const blocked = (why) => ({ id: t.id, decision: 'BLOCKED', blocking: [why], reviews })
  const begin = t.judge ? '' : `${BEGIN(t)} && ` // the judge begins its own verdict
  const fresh = { agent: 'mb-reviewer', model: t.wrapper.model, effort: 'high' }
  const external = (t.review_rounds || 0) > 0
  let begun = false
  const rejudge = t.start === 'judge'
  if (t.start === 'fix' || t.start === 'fix-review') {
    hard = t.fixes && t.fixes.length ? t.fixes : t.blocking || []
    if (!hard.length) return { ...blocked(`start '${t.start}' needs the items to fix in the track's "fixes" or "blocking"`), decision: 'BAD_ARGS' }
  } else if (!(rejudge && t.judge)) {
    if (rejudge && !t.verifier) t.verifier = { ...fresh, agent: 'plan-verifier' }
    const withReview = external && !rejudge
    const first = async () => {
      const r = await review(t, 1, 2, null, null, t.verifier ? { side: true } : { begin })
      return ran(r) ? r : await reviewClaude(t, 1, null, fresh, t.verifier ? {} : { begin })
    }
    const [v, r] = await parallel([
      async () => (t.verifier ? await verify(t, begin) : null),
      async () => (withReview ? await first() : null),
    ])
    if (t.verifier && (!v || (!v.pass && !v.issues.length))) return blocked(v ? 'verifier failed without issues' : 'verifier returned nothing')
    if (withReview) reviews.push(r ? r.verdict : 'NONE')
    if (withReview && !ran(r)) return blocked('the review did not run')
    begun = !!t.verifier || withReview
    if (v) { outside = v.outside || []; checks = v.checks || [] }
    const found = r ? r.findings : []
    minor = found.filter((f) => !HARD(f)).map(finding)
    hard = [...(v ? v.issues.map((x) => MUST + x) : []), ...found.filter(HARD).map(finding)] // an issue counts whatever `pass` says
    src = r ? r.file : src
  }
  let rounds = hard.length && !t.fix.provider && stronger(t.fix) !== t.fix ? A.escalate_after || 2 : 1
  let failure = ''
  let dead = false // a failed fix wrote no diff of its own: the re-check then reads the whole track diff
  for (let k = 1; hard.length; k++) {
    t.climbed = false
    t.cuts = 0
    const tag = `fix${k}`
    const role = k === rounds && !t.fix.provider ? stronger(t.fix) : t.fix
    const triage = !/^fix/.test(t.start) && hard.some((x) => !x.startsWith(MUST))
    const fx = await fix(t, hard, tag, triage, src, { role, byItem: true, failure, sameCycle: k > 1, left: k < rounds ? rounds - k : 0 })
    if (t.climbed) rounds = k // carry already moved this fix to the stronger model: it is the last one
    else k += t.cuts // a cut-off attempt was one of the own-model rounds
    if (!fx || /BLOCKED/.test(fx.status)) {
      failure = fx ? fx.summary : 'fix returned nothing'
      dead = true
      if (k >= rounds) return { ...blocked(failure), blocking: [failure, ...hard], backlog: minor, reviewFile: src }
      continue
    }
    failure = ''
    if ((fx.kept || []).length) fixDiffs.push(`${stem(t)}-${tag}.diff`)
    const diff = dead ? null : fixDiffs.join(' then ') || null
    const n = reviews.length + 1
    const how = { begin, again: { items: hard, rejected: fx.rejected || [] } }
    let r = external ? await review(t, n, Math.max(n, n + rounds - k), diff, src, how) : null
    if (!ran(r)) r = await reviewClaude(t, n, diff, external || !t.verifier || t.verifier.provider ? fresh : t.verifier, how)
    reviews.push(r ? r.verdict : 'NONE')
    const lost = 'the re-check of the fix did not run'
    if (!ran(r)) return { ...blocked(lost), blocking: [lost, ...hard], backlog: minor, reviewFile: src }
    begun = true
    src = r.file || src
    const next = afterRound(hard, fx.rejected || [], r.findings)
    hard = next.hard
    minor = [...new Set([...minor, ...next.minor])]
    if (k >= rounds) break
  }
  const out = (decision, x) => {
    log(`${t.id}: ${decision}`)
    return { id: t.id, decision, commit_paths: x.commit_paths || [], blocking: x.blocking || [], backlog: x.backlog || minor,
      orchestrator_checks: [...(outside.length ? [`widen: track set ${t.id} --add-files ${outside.join(',')}`] : []), ...checks, ...(x.orchestrator_checks || [])], reviews, unreviewed_fix: false }
  }
  if (t.judge && !hard.length) {
    const j = await judge(t, { unreviewed: null, fixDiffs, blocking: rejudge ? t.blocking || [] : [], size: t.size, reviewRounds: external ? 1 : 0, reviews })
    return j ? out(j.decision, j) : out('NO_VERDICT', {})
  }
  const want = hard.length ? 'NO_GO' : minor.length ? 'GO_WITH_BACKLOG' : 'GO'
  const s = await settle(t, want, want !== 'NO_GO' && !begun ? `${catchUp(t)}${begin}` : '', outside)
  if (s && s.settled === want) return out(want, { commit_paths: [...new Set([...s.commit_paths, ...outside])], blocking: hard })
  if (s && s.settled === 'NO_GO') return out('NO_GO', { blocking: s.lines.length ? s.lines : ['the rules gate is red'] })
  return blocked(`the decision ${want} was not recorded: ${s ? s.lines.join('; ') || s.settled : 'no result'}`)
}

// The full stage results live in the run's journal.jsonl; the return value stays short for the notification.
async function runTrack(t) {
  if (!STARTS.includes(t.start)) return { id: t.id, decision: 'BAD_ARGS', blocking: [`start '${t.start}' not in ${STARTS.join('|')}`] }
  const off = notYet(t)
  if (off) return { id: t.id, decision: 'BAD_ARGS', blocking: [`${off} is not supported: relaunch workflow-args from a valid config`] }
  const blocking = t.blocking || []
  const fixDiffs = []
  const reviews = []
  let unreviewed = null
  // A fix that changed code yields its diff path; one that kept nothing yields null. A blocked or silent
  // fix sets fixBlocked: the track stops there, it never reaches a review or the judge.
  let fixBlocked = null
  const doFix = async (items, triage, src) => {
    const tag = `fix${fixDiffs.length + 1}`
    const r = await fix(t, items, tag, triage, src)
    if (!r || /BLOCKED/.test(r.status)) fixBlocked = [r ? r.summary : 'fix returned nothing', ...items]
    if (fixBlocked || (triage && !(r.kept || []).length)) return null
    fixDiffs.push(`${stem(t)}-${tag}.diff`)
    return fixDiffs[fixDiffs.length - 1]
  }
  // ponytail: automatic climbing is unreachable until MBPIPE-2 — the validator refuses escalate.on_no_go/blocker_rounds;
  // the orchestrator escalates with `tier escalate`.
  // Tier escalation (ADAPT, AGR-223): blocker_rounds review rounds in a row with a blocker, or a NO_GO,
  // move the track one tier up (escalate.next = that tier's roles from workflow-args); the next fix books
  // `tier escalate` (team.json + board) and runs with the new tier, whose verdict stage then re-judges it.
  const fromTier = t.tier
  let streak = 0
  let missed = null // a mandatory review round of a tier that did not run
  let troubled = null // AGR-226: a review loop that does not converge
  const canClimb = (rule) => !!(t.escalate && t.escalate.to && t.escalate.next && t.escalate[rule])
  // reason: a fixed kind, never diagnostic text (it lands in the journal and on the board); details stay in the report.
  const climb = (reason) => {
    t.escalating = `${t.escalate.command} --from ${q(t.tier)} --reason ${q(reason)} && `
    log(`${t.id}: escalate ${t.tier} -> ${t.escalate.to}: ${reason}`)
    Object.assign(t, t.escalate.next)
  }
  // A tier's base rounds are all mandatory (AGR-222 (7): complex tracks always get both); review_extra more
  // run only after a round with a blocker. A track without a tier keeps the early stop of its size preset.
  const reviewRounds = async (base, firstDiff, extra = t.review_extra || 0) => {
    const max = base + extra
    let diff = firstDiff
    let prev = null
    for (let round = 1; round <= max; round++) {
      const rv = await review(t, round, max, diff, prev)
      reviews.push(rv ? rv.verdict : 'NONE')
      if (rv && !/SKIPPED/.test(rv.verdict)) unreviewed = null
      if (!rv || /SKIPPED/.test(rv.verdict)) {
        // a tier's base round is mandatory: without it no verdict may allow the commit
        // every round of a tier is mandatory once it is due: a base round, or an extra one a blocker triggered
        if (t.tier) missed = `mandatory review round ${round} of ${round > base ? max + ' (extra after a blocker)' : base} did not run: ${rv ? rv.verdict : 'no result'}`
        break
      }
      const must = !!t.tier && round < base // the next base round runs over the same scope when nothing changed
      const blocker = rv.findings.some((f) => /^blocker$/i.test(f.severity))
      streak = blocker ? streak + 1 : 0 // every finished round counts, a clean one resets the run
      // AGR-226: a tier's round number adapt.review_rounds (or later) that still finds a blocker does not converge:
      // no further fix; the reaction (split | escalate hint) comes from team.adapt.on_trouble.
      if (t.tier && blocker && round >= ((A.adapt && A.adapt.review_rounds) || 2)) {
        troubled = { reason: 'not_converging', src: rv.file }
        break
      }
      if (!rv.findings.length) { if (must) { prev = rv.file; continue } break }
      const stuck = canClimb('blocker_rounds') && streak >= t.escalate.blocker_rounds
      if (stuck) climb('blocker_rounds')
      const fd = await doFix(rv.findings.map(finding), true, rv.file)
      if (stuck) { unreviewed = fd; break } // the higher tier's verdict stage reviews this fix
      if (!fd) { if (must && !fixBlocked) { prev = rv.file; continue } break }
      unreviewed = fd
      if (/APPROVED/.test(rv.verdict) && !must) break // minor findings only: no extra round, the judge reviews the fix
      diff = fd
      prev = rv.file
      if (round >= base && !blocker) break
    }
  }
  if (t.start === 'execute') {
    const ex = await execute(t)
    // only the status ADAPT itself stops for a split: a status that merely mentions it ("ADAPT-not-needed") runs on
    if (ex && String(ex.status || '').trim().toUpperCase() === 'ADAPT') {
      const booked = await bookAdapt(t, 'complexity_escalation', 'split', t.report)
      if (!adaptBooked(booked)) return { id: t.id, decision: 'BLOCKED', blocking: [`adapt record failed: ${booked ? booked.summary : 'no result'}`] }
      return { id: t.id, decision: 'ADAPT', reason: 'complexity_escalation', action: 'split',
        proposed_subitems: ex.proposed_subitems || [], next: `${A.team} adapt split ${t.id}` }
    }
    if (!ex || /BLOCKED/.test(ex.status)) return { id: t.id, decision: 'BLOCKED', blocking: [ex ? ex.summary : 'executor returned nothing'] }
  }
  if (!t.tier) return await runSized(t)
  const isCombined = !!t.verdict // review.verdict: the LAST review round is the verdict stage
  // a verdict tier runs its rounds but the last as plain review rounds; its extra rounds are verdict re-passes
  const plainRounds = isCombined ? Math.max(0, (t.review_rounds || 1) - 1) : t.review_rounds || 0
  const plainExtra = isCombined ? 0 : t.review_extra || 0
  let passes = 0
  // A combined pass may say GO next to an ISSUES line: a known defect is a NO_GO (its verdict command refuses it too).
  const pass = async (diff, items) => {
    const r = await combined(t, ++passes, diff, items)
    if (r && !/^(GO|GO_WITH_BACKLOG|NO_GO)$/.test(r.decision)) return { ...r, decision: 'BLOCKED' } // a technical failure, never a re-pass
    return r && r.blocking.length && r.decision !== 'NO_GO' ? { ...r, decision: 'NO_GO' } : r
  }
  // B4: a start fix runs first for every tier; a verdict tier then re-passes exactly its diff and items
  const startItems = t.fixes && t.fixes.length ? t.fixes : blocking
  if (t.start === 'fix' || t.start === 'fix-review') {
    const fd = await doFix(startItems, false, t.reviewFile)
    unreviewed = fd
    if (fd && t.start === 'fix-review') await reviewRounds(plainRounds, fd, plainExtra)
  } else if (t.start === 'execute' || t.start === 'verify') {
    if (t.verifier) {
      const v = await verify(t)
      // a tier's verifier is mandatory: no result, or a FAIL without issues, is a technical BLOCKED, never a pass
      if (t.tier && (!v || (!v.pass && !v.issues.length))) {
        return { id: t.id, decision: 'BLOCKED', blocking: [v ? 'verifier failed without issues' : 'verifier returned nothing'], reviews }
      }
      if (v && !v.pass && v.issues.length) await doFix(v.issues, false)
    }
    if (!fixBlocked) await reviewRounds(plainRounds, null, plainExtra)
  }
  const NONE = { decision: 'NO_VERDICT', blocking: [], backlog: [], commit_paths: [], orchestrator_checks: [] }
  // The verdict stage of the track's current tier: the combined pass or the judge; after a fix it sees only that fix.
  const verdict = async (items) => {
    const last = fixDiffs.length ? fixDiffs[fixDiffs.length - 1] : null
    if (t.verdict) return await pass(last && items.length ? last : null, last ? items : [])
    return await judge(t, { unreviewed, fixDiffs, blocking: items, size: t.size, reviewRounds: t.review_rounds || 0, reviews })
  }
  const action = (trouble) => ((A.adapt && A.adapt.on_trouble) || {})[trouble] || (trouble === 'no_go' ? 'escalate' : 'split')
  const nextFor = (act) => (act === 'split' ? `${A.team} adapt split ${t.id} --from <a complexity_escalation block>` : `${A.team} tier escalate ${t.id} --reason <R>`)
  if (troubled && !fixBlocked) {
    const act = action('not_converging')
    const booked = await bookAdapt(t, troubled.reason, act, troubled.src)
    if (!adaptBooked(booked)) return { id: t.id, decision: 'BLOCKED', blocking: [`adapt record failed: ${booked ? booked.summary : 'no result'}`], reviews }
    log(`${t.id}: ADAPT not_converging -> ${act}`)
    return { id: t.id, decision: 'ADAPT', reason: troubled.reason, action: act, reviewFile: troubled.src, reviews, next: nextFor(act) }
  }
  if (missed && !fixBlocked) {
    log(`${t.id}: ${missed}`)
    return { id: t.id, decision: 'BLOCKED', blocking: [missed], reviews }
  }
  // NO_GO in a row: a combined tier fixes in place until blocker_rounds NO_GOs in a row, then climbs;
  // a judged tier climbs on its first NO_GO (on_no_go). Counted per decision, whatever the start mode.
  const inRow = () => Math.max(1, (t.escalate && t.escalate.blocker_rounds) || 2)
  let j = (fixBlocked ? null : await verdict(isCombined ? startItems : blocking)) || NONE
  let nogo = 0
  while (!fixBlocked && /NO_GO/.test(j.decision)) {
    nogo++
    const comb = !!t.verdict
    const items = j.blocking && j.blocking.length ? j.blocking : [j.rationale || 'NO_GO without blocking items']
    const up = comb ? nogo >= inRow() && canClimb('blocker_rounds') : canClimb('on_no_go')
    // a verdict tier re-passes after a fix only for a blocker, up to its extra_on_blocker rounds; a judged tier stops here
    if (up) { climb('NO_GO'); nogo = 0 } else if (!comb || nogo > (t.review_extra || 0) || !(j.blocking || []).some((x) => /^blocker\b/i.test(x))) break
    unreviewed = await doFix(items, false)
    if (!fixBlocked) j = (await verdict(items)) || NONE
  }
  const climbed = t.tier !== fromTier ? { escalated_from: fromTier, escalated_to: t.tier } : {}
  if (fixBlocked) return { id: t.id, decision: 'BLOCKED', blocking: fixBlocked, reviews, ...climbed }
  log(`${t.id}: ${t.verdict ? 'verdict review' : 'judge'} ${j.decision}`)
  const res = { id: t.id, decision: j.decision, commit_paths: j.commit_paths, blocking: j.blocking, backlog: j.backlog,
    orchestrator_checks: j.orchestrator_checks, reviews, unreviewed_fix: unreviewed !== null, ...climbed }
  // AGR-226: a tier's final NO_GO carries the configured reaction; split also books the stop for the planner
  if (t.tier && /NO_GO/.test(j.decision)) {
    const act = action('no_go')
    if (act === 'split') {
      const booked = await bookAdapt(t, 'no_go', act, t.report)
      if (!adaptBooked(booked)) return { ...res, decision: 'BLOCKED', blocking: [`adapt record failed: ${booked ? booked.summary : 'no result'}`, ...(j.blocking || [])] }
    }
    res.adapt = { reason: 'no_go', action: act, next: nextFor(act) }
  }
  return res
}

// A stale cached script (Workflow runs the copy from session start) spawns nothing.
if (A.script_sha !== SCRIPT_SHA) {
  const why = `args.script_sha ${A.script_sha || '<none>'} != script ${SCRIPT_SHA}: relaunch the current workflow`
  return A.tracks.map((t) => ({ id: t.id, decision: 'STALE_SCRIPT', blocking: [why] }))
}

// At most team.max_parallel tracks at once; results keep the order of args.tracks.
const results = []
let next = 0
const worker = async () => {
  while (next < A.tracks.length) {
    const i = next++
    const t = A.tracks[i]
    results[i] = withUsage(t, await runTrack(t).catch((e) => ({ id: t.id, decision: 'BLOCKED', blocking: [`the track stopped: ${e.message}`] })))
  }
}
const width = Math.max(1, Math.min(A.max_parallel || A.tracks.length, A.tracks.length))
await parallel(Array.from({ length: width }, () => worker))
return results
