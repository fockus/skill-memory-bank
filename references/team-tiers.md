# Team pipeline tiers

## Contents

- [Now and in MBPIPE-2](#now-and-in-mbpipe-2)
- [For agents](#for-agents)
- [Choose a tier](#choose-a-tier)
- [Configure](#configure)
- [How a tier runs](#how-a-tier-runs)
- [Escalation](#escalation)
- [ADaPT in tracks](#adapt-in-tracks)

A tier chooses a track's pipeline by its complexity (AGR-223): who executes and fixes, who verifies,
how many review rounds and who judges. It is chosen per track, not by size. Everything is data in
`team.tiers` of `pipeline.yaml`. Bundled defaults are in `references/pipeline.default.yaml`, and
`mb-team.sh tier show` prints the effective block.

**Backward compatibility.** A track without `--tier` runs its size preset (`team.presets`) exactly as before.

## Now and in MBPIPE-2

**Works now (MBPIPE-1):**
- Tiers as data, each with roles from `workflow-args`.
- `tier show`, `tier suggest` and a manual `tier escalate`.
- `track add|set --tier`. A tier change drops the track's verdict.
- The verdict is bound to the tier and its policy revision.
- `team.checks` (AGR-224).
- Mandatory review rounds; a further round runs only after a blocker (AGR-222 (7)).
- Executor, fix and judge are Claude agents. Verifier and review may be external Pi runs (Sol, Astra).

**Comes in MBPIPE-2:**
- An external executor/fix through Pi: DeepSeek for `simple`, per AGR-223.
- The combined pass (`verifier.combined`).
- Automatic escalation (`escalate.on_no_go`, `escalate.blocker_rounds`).

The validator refuses each of them with "comes in MBPIPE-2". The Workflow script keeps their code
unreachable. Until then the bundled `simple` tier is a Sonnet (medium) executor, the Sol verifier
and the Opus (high) judge, without review rounds.

## For agents

- **Planner** (`/mb plan`, `/mb team plan`): split work into tracks of at most `suggest.split_lines`
  (1–1.5k) changed lines. Mark each track's tier in the plan (`Tier: simple|medium|complex` + one reason).
  Cut a complex track into a **core** and **satellites**:
  - core (last tier): the part with data, security, concurrency or paid calls;
  - satellites (lower tiers): docs, tests, wiring.
- **Orchestrator**, when a wave starts:
  1. For each track, run `mb-team.sh tier suggest <ID> --lines <estimate>`.
  2. Decide the tier yourself; the suggestion is advisory. Record it with `track add|set <ID> --tier <name>`.
     Changing the tier drops the track's verdict and judge start: there is no commit until the new tier accepts it.
  3. Then run `workflow-args`. Relaunch it after any tier or config change: the judge begins with
     `verdict --begin --tier T --policy P` from these args, and args of another tier or policy
     revision (`policy` = hash of the tier's config) are refused.

  On a NO_GO, or on review rounds that keep finding blockers, escalate yourself: run
  `tier escalate <ID> --reason R`, then relaunch with `--start fix`.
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
4. Anything else goes to the **middle** tier.

Without `--lines` only the size rules (2 and 3) are off; a marker still sends the track to the last
tier. Above `split_lines`, or for any last-tier track while `split_top_tier: true`, the output also
has a `split` hint: a core in the last tier plus satellites in the lower ones.

## Configure

Bundled default levels (MBPIPE-1):

| Tier | Executor / fixer | Verifier | Review | Judge |
|---|---|---|---|---|
| `simple` | Sonnet medium | Sol high | none | Opus high |
| `medium` | Sonnet xhigh | Sol high | Astra medium, 1 round, +1 on blocker | Opus high |
| `complex` | Opus medium | Sol high | Astra medium, 2 rounds | Opus high |

The model ids are **examples**: override them, the roles and the rounds in the project's `pipeline.yaml`.
A project block overrides levels role by role, and `suggest` / `escalate` key by key.

```yaml
team:
  checks: [uv run lint-imports, uv run pytest -q tests/arch]   # AGR-224, every tier and size
  tiers:
    order: [simple, medium, complex]        # names, count and the escalation ladder
    pi_command: perl -e 'alarm 3600; exec @ARGV' env -u OPENAI_API_KEY pi --mode json -p --provider {provider} --model {model} --thinking {thinking} {tools} --no-session < {prompt} > {out} 2>&1
    levels:
      medium:
        executor: {model: sonnet, effort: xhigh}          # Claude agent; optional `agent`
        fix: {model: sonnet, effort: xhigh}
        verifier: {provider: openai, model: gpt-6.2-sol, thinking: high, tools: read grep find ls bash}
        review: {provider: openai, model: gpt-6.2-astra, thinking: medium, tools: read grep find ls, rounds: 1, extra_on_blocker: 1}
        judge: {model: opus, effort: high}
    suggest: {simple_max_lines: 300, medium_max_lines: 1000, split_lines: 1500}
```

**Roles**
- Executor, fix and judge are Claude agents `{model, effort}`, with an optional `agent`.
- The verifier is either a Claude agent or an external Pi run `{provider, model, thinking, tools}`.
  The review is always an external Pi run.
- `none` drops the verifier or the review.

**Validation**
- Types are strict: `on_no_go: 'false'` is an error, not a silent policy flip.
- `order` holds unique names, each defined in `levels` after the merge.
- `pi_command` must contain `{prompt}` and `{out}`.

**Pi tools.** The reviewer only reads (`read grep find ls`). The verifier also gets `bash` for tests.

**`pi_command`**
- `workflow-args` passes the template (`cmd_template`) and the quoted values (`cmd_values`) apart. The
  Workflow fills every placeholder in ONE pass over the original template, so a value is never
  scanned for placeholders again.
- The bundled template runs Pi with `--mode json`, and the bundled external review runs `codex exec --json`.
  Their outputs keep the model's usage and cost, so `mb-team.sh track usage-collect --external` records
  external tokens in `track.usage` (AGR-254). The Workflow reads the answer through
  `scripts/mb_team_ext_usage.py text`. A text-mode command still works, but its tokens are not counted.
- The BUNDLED template drops `OPENAI_API_KEY`, so a subscription login never turns into paid API calls.
  That is a property of this template, not a guarantee for a project's own `pi_command`: keep
  `env -u OPENAI_API_KEY` when you override it.

**`team.checks`** — the project's architecture checks (AGR-224).
- Every executor and fixer runs them green before handing in, and every verifier reruns them.
- They run regardless of the "affected tests only" rule.

## How a tier runs

- **Verifier.** It is mandatory for a tier: no result, or a FAIL without issues, stops the track as
  BLOCKED, without review and without a judge. An external verifier hashes the content of the
  track's files before and after its run; any change is an issue.
- **Review rounds.** Every `rounds` round of a tier is mandatory, even after a clean round; with
  `rounds: 2` (complex) both run.
  - A round after a fix sees only the fix diff and the previous findings. A mandatory base round without
    a fix (complex round 2 after a clean round 1) reviews the full scope: an independent second review.
  - `extra_on_blocker` adds rounds on top, and only after a round with a blocker.
  - A due round that did not run (SKIPPED or no result) stops the track as BLOCKED. This covers a base
    round and an extra round a blocker triggered.
  - A track without a tier keeps the early stop of its size preset.
- **Verdict.** The judge's `verdict --begin --tier T --policy P` must match the track's current tier and
  policy, and so must the decision. The stale args of a changed tier or config can never record a GO.

## Escalation

The orchestrator escalates, one step up `order`:

```
mb-team.sh tier escalate <ID> --reason R [--from <tier>]
```

- `escalate` updates the tier in `team.json` and posts an entry on the board, together under the team
  lock. A failed post writes nothing.
- Each event has a stable id (`<ID>-escN`, in the board title): a retry never posts twice, and with
  `--from` it never climbs twice.
- The new tier drops the verdict. Relaunch `workflow-args --tracks <ID> --start fix`.
- `escalate.on_no_go` / `escalate.blocker_rounds` (the automatic climb) come in MBPIPE-2.

## ADaPT in tracks

A track that is too big or does not converge is split (AGR-226, `references/adapt.md` § MB Team tracks):
- The executor's `complexity_escalation` block gives `decision: ADAPT` with proposed sub-tracks.
- A tiered track whose review round `team.adapt.review_rounds` (2) still finds a blocker stops without
  another fix: `decision: ADAPT, reason: not_converging`.
- A tier's NO_GO carries `adapt.action`.

The stop drops the verdict, and no GO is accepted until `adapt split` or `adapt clear`. `policy` also
covers `team.adapt` and `team.checks`, so args made under another ADaPT or checks setting are stale.
`team.adapt.on_trouble` picks `split` (`adapt split <ID>` creates the sub-tracks) or `escalate` (a
hint: run `tier escalate`). The defaults: split when not converging, escalate on NO_GO.
