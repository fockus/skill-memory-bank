# Team pipeline tiers

## Contents

- [For agents](#for-agents)
- [Choose a tier](#choose-a-tier)
- [Configure](#configure)
- [How a tier runs](#how-a-tier-runs)
- [Escalation (ADAPT)](#escalation-adapt)

A tier chooses a track's pipeline by its complexity (AGR-223): who executes and fixes, who verifies,
how many review rounds and who judges. It is chosen per track, not by size. Everything is data in
`team.tiers` of `pipeline.yaml`. Bundled defaults are in `references/pipeline.default.yaml`, and
`mb-team.sh tier show` prints the effective block.

**Backward compatibility.** A track without `--tier` runs its size preset (`team.presets`) exactly as before.

## For agents

- **Planner** (`/mb plan`, `/mb team plan`): split work into tracks of at most `suggest.split_lines`
  (1–1.5k) changed lines. Mark each track's tier in the plan (`Tier: simple|medium|complex` + one reason).
  Cut a complex track into a **core** and **satellites**:
  - core (last tier): the part with data, security, concurrency or paid calls;
  - satellites (lower tiers): docs, tests, wiring.
- **Orchestrator**, when a wave starts:
  1. For each track, run `mb-team.sh tier suggest <ID> --lines <estimate>`.
  2. Decide the tier yourself; the suggestion is advisory. Record it with `track add|set <ID> --tier <name>`.
     Changing the tier of a track drops its verdict and judge start: no commit until the new tier accepts it.
  3. Then run `workflow-args`.

  Escalation is automatic (see below): read `escalated_from/escalated_to` in the result and on the board.
- **Executor / fixer:**
  - before handing in, make `commit-check`, `team.checks` and the brief's linters green;
  - return at most 15 lines; put the details in the report (AGR-222).

## Choose a tier

`tier suggest` applies `team.tiers.suggest` to the track's title, task, DoD and files, in this order:

1. Any `complex_markers` word sends the track to the **last** tier. Categories: data / migrations /
   backups, security / access / secrets, concurrency / daemon / supervisor / recovery, paid calls.
2. More than `medium_max_lines` lines sends it to the last tier.
3. At most `simple_max_lines`, no marker, and either every file is under `simple_files` or the text
   has a `simple_markers` word (docs, tests only, wiring by recipe): the **first** tier.
4. Anything else goes to the **middle** tier. Without `--lines` only the size rules (2 and 3) are
   off; a marker still sends the track to the last tier.

Above `split_lines`, or for any last-tier track while `split_top_tier: true`, the output also has a
`split` hint: a core in the last tier plus satellites in the lower ones.

## Configure

Bundled default levels:

| Tier | Executor / fixer | Verifier | Review | Judge |
|---|---|---|---|---|
| `simple` | Pi DeepSeek flash, thinking max | combined Sol high | none | none |
| `medium` | Sonnet xhigh | Sol high | Astra medium, 1 round, +1 on blocker | Opus high |
| `complex` | Opus medium | Sol high | Astra medium, 2 rounds | Opus high |

The model ids are **examples**: override them, the roles and the rounds in the project's `pipeline.yaml`.
A project block overrides levels role by role, and `suggest` / `escalate` key by key.

```yaml
team:
  checks: [uv run lint-imports, uv run pytest -q tests/arch]   # AGR-224, every tier and size
  tiers:
    order: [simple, medium, complex]        # names, count and the escalation ladder
    pi_command: perl -e 'alarm 3600; exec @ARGV' env -u OPENAI_API_KEY pi -p --provider {provider} --model {model} --thinking {thinking} {tools} --no-session < {prompt} > {out} 2>&1
    levels:
      simple:
        executor: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: max, tools: read bash edit write grep find ls}
        fix: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: max, tools: read bash edit write grep find ls}
        verifier: {provider: openai, model: gpt-6.2-sol, thinking: high, tools: read grep find ls bash, combined: true}
        review: none
        judge: none
      medium:
        executor: {model: sonnet, effort: xhigh}          # Claude agent of the track role
        fix: {model: sonnet, effort: xhigh}
        verifier: {provider: openai, model: gpt-6.2-sol, thinking: high, tools: read grep find ls bash}
        review: {provider: openai, model: gpt-6.2-astra, thinking: medium, tools: read grep find ls, rounds: 1, extra_on_blocker: 1}
        judge: {model: opus, effort: high}
    suggest: {simple_max_lines: 300, medium_max_lines: 1000, split_lines: 1500}
    escalate: {on_no_go: true, blocker_rounds: 2}
```

**Roles**
- A role is either a Claude agent `{model, effort}` (the verifier may also name an `agent`) or an
  external Pi run `{provider, model, thinking, tools}`.
- `none` drops the verifier, the review or the judge. Executor and fix are required.
- A tier without a judge needs a combined verifier.
- The judge is always a Claude agent: a judge with `provider` is refused. The wrapper of external
  stages is Claude too (see below).
- Types are strict: `on_no_go: 'false'` or `combined: 'yes'` is an error, not a silent policy flip.
  `order` holds unique names. `pi_command` must contain `{prompt}` and `{out}`.

**Pi tools.** The reviewer only reads (`read grep find ls`). The verifier also gets `bash` for tests.
An external executor or fixer also gets `edit write`.

**`pi_command`**
- Placeholders: `{tree} {provider} {model} {thinking} {tools}`, filled by `workflow-args`, and
  `{prompt} {out}`, filled for each run.
- It drops `OPENAI_API_KEY` by default, so a subscription login never turns into paid API calls.
  Override the command to change that.

**`team.checks`** — the project's architecture checks (AGR-224).
- Every executor and fixer runs them green before handing in, and every verifier reruns them.
- They run regardless of the "affected tests only" rule.

## How a tier runs

- **External executor / fixer** (a role with `provider`):
  1. A Claude wrapper writes `<run>-exec.prompt.md` or `<run>-fixN.prompt.md` and runs `pi_command`.
  2. It reads the STATUS line of the report.
  3. It books every stage through `mb-team.sh` and builds the fix diff itself.

  A run counts only when the command exits 0 and the report changed in this run: the executor's report
  ends with a STATUS line, the fixer's report has a new Fix section. Otherwise the track is booked
  `blocked`. A fresh report whose STATUS is BLOCKED is booked `blocked` too, never `returned`. External read-only passes hash the content of the track's files (not the whole tree)
  before and after the run. Any change is an issue.

  The wrapper takes the tier judge's model. Without a judge it takes a Claude verifier's model, else
  the team default (effort low).
- **Combined** (`verifier.combined: true`):
  - One external pass checks the DoD, reviews the diff and ends with `VERDICT: GO|GO_WITH_BACKLOG|NO_GO`.
  - The wrapper reruns `team.checks` and `commit-check`, then records
    `team verdict --decision D --evidence <out> --exit-code N`. The command itself refuses GO unless
    the run exited 0, the output ends with that VERDICT and lists no ISSUES; the wrapper then records NO_GO.
  - NO_GOs are counted in a row, whatever the start mode, with or without a blocking list. Up to
    `blocker_rounds - 1` of them get a fix in the same tier and a re-pass over the fix diff only. A GO
    re-pass ends it without escalation. The `blocker_rounds`-th NO_GO in a row climbs (2 by default).
- **Review rounds.** Every `rounds` round of a tier is mandatory, even after a clean round. With
  `rounds: 2` (complex) both run (AGR-222 (7)). The next round sees the last fix diff, or the same
  scope when nothing changed. `extra_on_blocker` adds rounds on top of that, only after a round with
  a blocker. A mandatory round that did not run (SKIPPED, no result) stops the track as BLOCKED: no
  verdict without it. The blocker streak counts every finished round, so a clean round resets it.
  A track without a tier keeps the early stop of its size preset.

## Escalation (ADAPT)

`team.tiers.escalate`:
- `on_no_go`: a judge NO_GO climbs at once.
- `blocker_rounds`: that many review rounds in a row with a blocker, or combined NO_GO passes in a row.

Either one moves the track **automatically** one step up `order`:

1. The next fix runs with the higher tier's fixer. Its first command is
   `mb-team.sh tier escalate <ID> --from <tier> --reason NO_GO|blocker_rounds`. It updates the tier in
   `team.json` and posts an entry on the board, together under the team lock. A failed post writes
   nothing. Each event has a stable id (`<ID>-escN`, in the board title), so a retry never posts twice
   and with `--from` never climbs twice. The reason is a fixed kind; details stay in the report.
2. The higher tier's verdict stage re-judges only that fix.
3. The result carries `escalated_from` / `escalated_to`.

On the last tier a NO_GO stays NO_GO. For a manual step, run `tier escalate` and relaunch with `--start fix`.
