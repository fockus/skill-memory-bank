# pipeline.yaml reference

`pipeline.yaml` is the declarative config `/mb work` (and its supporting hooks) read to decide
which agent handles which role, which workflow steps run by default, how strict the review gates
are, and which paths are off-limits for automated edits. The skill ships a bundled default at
`references/pipeline.default.yaml`; `/mb config init` copies it into `<bank>/pipeline.yaml` so a
project can override any value locally.

The full selection is a 5-step ladder, checked in order (first match wins):

1. `--pipeline <name>` (or the `$MB_PIPELINE` env var) → `<mb_path>/pipelines/<name>.yaml`.
2. Host binding — the pipeline whose `agents:` list includes the detected code-agent host.
3. `<mb_path>/.mb-config` `pipeline=<name>` (set by `/mb pipeline use`).
4. The pipeline marked `default: true` under `<mb_path>/pipelines/*.yaml`.
5. Legacy `<mb_path>/pipeline.yaml`, then the bundled `references/pipeline.default.yaml`.

The rest of this page documents step 5 — the legacy single-file `pipeline.yaml` — which is still
the simplest path for a single-pipeline project: `/mb work` reads `<bank>/pipeline.yaml` if it
exists, otherwise falls back to the bundled default. The default is always present and always
self-validates, so a project never starts with a broken config. See `commands/work.md` for the
full named-pipeline ladder (steps 1-4).

## Publish gate — `publish_gate` in `.mb-config`

One per-project switch lives next to `pipeline=` in `<mb_path>/.mb-config` rather than in
`pipeline.yaml` (AGR-142): `publish_gate=block|warn|block-without-ci`, default `block`. It decides
what a `git push` / `gh pr create` does when the published tree has no passing full-suite record
(`mb-evidence.py test --full`): `block` refuses it, `warn` reports it and lets it through,
`block-without-ci` blocks only when the repository has no CI file. With no saved value the agent's
first push or PR is refused once with a question for the user; a plain `git push` through the
`pre-push` hook applies `block`. Set it with
`MB_PATH=<bank> bash scripts/mb-config.sh set publish_gate <mode>` (an invalid value is rejected; one
found in the file falls back to `block` with a warning).

The separate GitHub `merge_gate=block` setting opts in to exact-head evidence (default `off`).
See [Publish phase](../rules/phases/publish.md) for recording evidence and requesting a guarded merge.

## roles — mapping a role to an agent

```yaml
roles:
  developer: { agent: mb-developer }
  backend:   { agent: mb-backend,   fallback: mb-developer }
  frontend:  { agent: mb-frontend,  fallback: mb-developer }
  reviewer:  { agent: mb-reviewer }
  judge:     { agent: mb-judge }
  verifier:  { agent: plan-verifier }
```

Every dev-role (`backend`, `frontend`, `ios`, `android`, `devops`, `qa`, `analyst`, `architect`,
`researcher`) can declare a `fallback` agent used when the primary specialist isn't a good fit for
a stage. To review with another agent, set `roles.reviewer.agent`.

## workflow — selecting and naming presets

```yaml
workflow:
  default: medium
  aliases:
    everything: full
    execution: medium
    governed-execution: governed
```

`workflow.default` picks which named preset `/mb work` uses when no `--workflow` flag is passed.
`aliases` lets a project give a preset a shorter or more memorable name. The bundled aliases keep
the pre-2026-10 names working: `execution` → `medium`, `governed-execution` / `strict` → `governed`.

## workflows — the named presets themselves

Each entry under `workflows.<name>` declares an ordered `steps` list plus optional loop behavior:

```yaml
workflows:
  medium:
    description: Default /mb work path from an existing plan/spec; one verifier pass at plan end.
    steps: [implement, verify, done]
    entrypoint: plan_or_spec
    verify: {cadence: plan}

  governed:
    description: Verifier, review ensemble, lead reviewer, independent judge, bounded fix loop.
    steps: [implement, verify, review, judge, fix, done]
    entrypoint: plan_or_spec
    verify: {cadence: plan}
    review_profile: ensemble
    judge_profile: independent
    loop:
      after: judge
      until: judge_go
      returns_to: verify
      max_cycles: 2
      on_max_cycles: judge_decides
```

The bundled default ships four complexity presets — `simple` (implementer only, self-check),
`medium` (the review-free default), `complex` (one reviewer, bounded fix loop) and `governed`
(review ensemble + judge) — plus `full` (the whole composable chain from `discuss` to `done`),
`full-cycle`, `requirements-plan`, `implement-only`, `review-fix`, and `review-only`. `review_profile: single` resolves one reviewer
via `mb-reviewer-resolve.sh`; `review_profile: ensemble` dispatches the 3-5 aspect reviewers plus a
lead-role synthesis, driven by the `review_ensemble` block below.

## stage_pipeline — legacy per-item fallback

`stage_pipeline` exists for older `/mb work` orchestrators that only understand a flat per-item
list rather than named workflows. It documents the same review-free baseline
(`implement → verify → done`) so an orchestrator that predates `workflows.*` still behaves
sensibly. New orchestrators should read `workflow.default` / `workflows.<name>` instead.

## review / judge / discuss / sdd / plan — composable stage toggles

```yaml
review:
  enabled: false
  role: reviewer
  categories: [logic, code_rules, security, scalability, tests]
  severity_gate: { blocker: 0, major: 0, minor: 3 }
  max_cycles: 3
  on_max_cycles: stop_for_human
  pivot_after_cycles: 2
  pivot_escalate_to_architect_on: 4

judge:
  enabled: false
  role: judge
  decisions: [GO, GO_WITH_BACKLOG, NO_GO]
  blocking_policy:
    - unmet_acceptance_criteria
    - failed_verification
    - security_or_data_loss_risk
    - broken_build_or_tests
    - protected_path_violation

discuss: { enabled: false }
plan:    { enabled: false }
sdd:
  enabled: false
  require_ears_in_sdd_command: true
  require_ears_in_plan_command: false
  covers_requirements_policy: warn
```

Every one of these stages is **off by default** — a project turns one on persistently by setting
`enabled: true`, or per-run with the matching launch flag (`--review`, `--judge`, `--brainstorm`,
`--sdd`, `--plan`). Launch flags always win over the persisted `pipeline.yaml` value. `judge`
requires `review` to also be active; requesting `--judge` alone fails fast with a message naming
the missing prerequisite.

`review.pivot_after_cycles` / `review.pivot_escalate_to_architect_on` feed the strategic-pivoting
behavior documented in [/mb work § Sprint contracts](mb-work.md#sprint-contracts-progress-trend-and-strategic-pivoting-work-loop-v2).

## review_ensemble — the governed reviewer wave

```yaml
review_ensemble:
  min_reviewers: 3
  max_reviewers: 5
  reviewers:
    - role: reviewer_logic
      focus: logic
    - role: reviewer_tests
      focus: tests
    - role: reviewer_quality
      focus: code_rules
    - role: reviewer_security
      focus: security
    - role: reviewer_scalability
      focus: scalability
  lead_role: reviewer_lead
  previous_report_required_after_cycle: 1
```

Each aspect reviewer judges the exact same scoped diff (built once via `mb-work-diff.sh`, shared
across the ensemble for consistency), then `lead_role` synthesizes one canonical report:
deduplicating findings, separating blocking issues from backlog candidates, and emitting the
strict JSON the judge step consumes.

## budget / protected_paths / sprint_context_guard — risk controls

```yaml
budget:
  default_limit: null       # null = unlimited; CLI --budget overrides
  warn_at_percent: 80
  stop_at_percent: 100

protected_paths:
  - ".env*"
  - "ci/**"
  - ".github/workflows/**"
  - "Dockerfile*"
  - "k8s/**"
  - "terraform/**"

sprint_context_guard:
  soft_warn_tokens: 150000
  hard_stop_tokens: 190000
```

`protected_paths` is a glob list checked by `mb-work-protected-check.sh` after every implement/fix
dispatch — a `Write`/`Edit` attempt inside one of these globs halts the loop unless
`--allow-protected` was passed. `sprint_context_guard` is a running-spend estimate (character
length of dispatched prompts, ~4 chars/token) that hard-stops a session before it burns through the
context window entirely.

## review_rubric — the fixed-key, extensible checklist

```yaml
review_rubric:
  logic:
    - "Every EARS requirement has at least one assertion in tests"
    - "Edge cases from requirements covered"
  code_rules:
    - "SOLID: SRP — files <300 lines OR <=3 public methods"
    - "No placeholders (TODO/...)"
  security:
    - "Input validation at boundaries"
    - "Private text stays private on every output channel, not only the first one checked"
  scalability:
    - "No N+1 queries introduced"
  tests:
    - "Contract-First and DIP apply only when a second implementation or an external boundary exists: interface → contract tests → code; else use the concrete type"
    - "Integration tests > unit tests (Testing Trophy)"
```

The five top-level keys (`logic`, `code_rules`, `security`, `scalability`, `tests`) are required
and match the reviewer's own category set — `mb-pipeline-validate.sh` errors if any of the five is
missing or not a non-empty list of strings. The bullet list under each key is freely extensible
per project. Generic checks every reviewer walks anyway are left out; the reviewer payload carries
`references/review-checklist.md` (defect classes earlier reviews missed), extended per project in
`<bank>/review-checklist.md`.

## cost tiers and model profiles

```yaml
cost: optimal                         # premium | optimal | economy
cost_tiers:                           # role class → premium | mid, one table for every host
  premium: {implementer: premium, planner: premium, researcher: premium, verifier: premium, reviewer: premium, judge: premium}
  optimal: {implementer: mid, planner: premium, researcher: mid, verifier: mid, reviewer: premium, judge: premium}
  economy: {implementer: mid, planner: mid, researcher: mid, verifier: mid, reviewer: mid, judge: mid}
model_profiles:                       # two model ids per host
  claude-code: {premium: opus, mid: sonnet}
  codex: {premium: gpt-6-astra, mid: gpt-6.1-sol}
  cursor: {premium: claude-opus-5-5, mid: claude-sonnet-5-5}
hosts:                                # optional per-host overrides
  codex: {cost: economy, preset: complex, verify: stage}
```

The tier picks only the model; reasoning effort stays in the agent file. Role classes:
`implementer` (developer, backend, frontend, ios, android, devops, qa, debugger, analyst),
`planner` (architect, planner), `researcher`, `verifier`, `reviewer` (reviewer and every
`reviewer_*`), `judge`. `mb-work-plan.sh` resolves each role, first match wins:

1. `--model <id>` — the item's own role only (`model_source: cli`);
2. `roles.<role>.model` — an item role without one takes `roles.developer.model`, as before (`role`).
   On critical (`extra`) work in `/mb team` and in Claude Code's `/mb work`, one weaker than the premium model does not replace it;
3. `model_profiles[host][cost_tiers[cost][class]]` (`profile`);
4. `inherit` — the dispatch passes no model; a profile with an unset slot warns and inherits.

Cost: `--cost` ▸ `hosts.<host>.cost` ▸ `cost` ▸ `optimal`. Host: `--host` ▸ auto-detect
(`MB_PIPELINE_HOST`, `MB_AGENT`, host environment). `hosts.<host>.preset` sits between `--tier`
and `workflow.default`; `hosts.<host>.verify` between `--verify` and the workflow's
`verify.cadence`. Each JSON line carries `model`, `model_source`, `cost`, `host` and
`step_models` (verifier, reviewer, judge); `discipline` follows the resolved model. A project
block replaces the default key by key (one tier, one host profile). The `claude-code` profile
matches the `mb-agent-caps.sh` claude-agent fallback.

Host templates (`/mb config init --host <host>`; ids from
`.memory-bank/reports/2026-10-07_host-model-matrix.md`):

| Host | premium | mid | Shipped in the default | Applied |
|------|---------|-----|------------------------|---------|
| `claude-code` | `opus` | `sonnet` | yes | per dispatch (`model=`) |
| `codex` | `gpt-6-astra` | `gpt-6.1-sol` | yes | per dispatch; installed `.toml` roles carry the tier model |
| `cursor` | `claude-opus-5-5` | `claude-sonnet-5-5` | yes | static frontmatter, written by install and `config init --host cursor` |
| `pi` | `defaultProvider/defaultModel` from `.pi/settings.json` ▸ `~/.pi/agent/settings.json`, or `--model-premium` | `--model-mid`, same provider | no (any provider) | per dispatch; bare aliases collapse to the parent |
| `opencode` | `model` from `opencode.json` (global ▸ `$OPENCODE_CONFIG` ▸ project ▸ `$OPENCODE_CONFIG_CONTENT`), or `--model-premium` | `--model-mid` (never `small_model`) | no (any provider) | static agent file, written by install and `config init --host opencode` |

`config init --host pi|opencode` exits 2 when no current model is found and `--model-premium` is
missing, when `--model-mid` is missing, when a value is not `provider/id`, or (Pi) when mid uses
another provider. Nothing is written in those cases, so no placeholder reaches `pipeline.yaml`.
`/mb config show` prints what each role will actually get.

Host constraints:

- **Pi** maps `opus`/`sonnet`/`haiku` to the parent model (AGR-056), so a Pi profile needs
  `provider/id` values from one provider; the validator rejects bare aliases.
- **OpenCode, Cursor** take a subagent model only statically (agent file / config), so a tier
  applies when the agents are rendered (`/mb config init`), not per dispatch.
- `dispatch.model_map` and `mb-agent-caps.sh` translate a model for another CLI transport; they
  are not consulted for the host's own model and `/mb work` does not call them.

The validator rejects an unknown tier or role class, a slot other than `premium|mid`, a profile
without both slots, a `mid` model that matches `discipline.strict_models` (no cheapest model),
unknown `hosts.<host>` keys and an undeclared `hosts.<host>.preset`.

## adapt — escalation and ADaPT

`adapt: {enabled: true, escalate_after: 2, verify_fail_cycles: 3, …}`. `escalate_after` (integer >= 1) is the number of
failed attempts (`BLOCKED`, turn limit, red final checks) before a weaker role moves to the stronger model; `1` = the
first failure. `verify_fail_cycles` is raised to `escalate_after + 1` when it is not larger.

`max_turns` (integer >= 10, default 100) is the request limit of an implementer agent (replaying 30 days of logs, 100 saves about 8-10% of implementer spend in a field project with 2% of the runs cut twice; 60 cuts 9% twice and sends them to Opus), **Claude Code only**: run
`mb-pipeline.sh render-agents` and start a new session. A cut-off implementer is continued by a fresh one. Pi, OpenCode,
Codex and Cursor get no limit. All keys: `references/adapt.md`.

## team — `/mb team` presets, review, resources, checkpoints

Read only by the team scripts (`mb_team_config.py`, `mb_team_pipeline.py`); a project that never runs
`/mb team` is unaffected. Nested block mappings and scalar inline lists only, so PyYAML and the stdlib
fallback parser agree.

```yaml
team:
  default_size: standard
  max_parallel: 6
  presets:                  # size -> track pipeline; omitted sizes fall back to the bundled ones
    standard:
      mode: work            # work (direct is retired, REQ-001)
      work: orchestrated    # orchestrated (light is retired)
      tdd: required         # required | optional
      verifier: none        # none | plan-verifier
      review: none          # none | single | lenses
      judge: none           # none | mb-judge (bundled: extra only)
      models: {executor: mid}
      effort: medium        # low | medium | high (the executor)
      review_rounds: 1      # cross-model rounds of the track Workflow when review is not none; unset = external_review.max_rounds
      efforts: {verifier: high, fix: medium, judge: high, wrapper: low}   # per-role efforts (these are the defaults)
  overrides:                # forced on every track after the preset
    tdd: required
  rules:
    - "Go code: gofmt and go vet clean before you report."
  rules_gate: "make lint-new"   # run in the tree before `team commit`; non-zero → the track goes back to fixing
  review:                   # team review cycles, opt-in
    enabled: false
    lenses: [logic, tests, code_rules, security, scalability]
    clean_when: {blocker: 0, major: 0, medium: 0}
    max_cycles: 5
    models: {lenses: premium, lead: premium}
  resources:
    build:
      kind: mutex
      scope: host           # host: one per machine (MB_LOCK_DIR or /tmp/mb-locks-<uid>, 0700, TMPDIR-independent) · bank: <bank>/.locks/res
      preconditions:
        free_disk_gb: 25
        disk_path: /
        check: "test -x ./build.sh"
      stop_threshold:
        free_disk_gb: 12
      maintenance: "./build.sh clean-cache"
      watch_interval_s: 30
  checkpoint:
    dir: backups/team       # bank-relative
    max_untracked_mb: 512
```

Bundled presets: every size runs `mode: work`, `work: orchestrated` (AGR-103: `direct` and `light` are refused);
`standard`, `large` and `extra` add `plan-verifier`, and `large` and `extra` add all five review lenses, `extra` a judge. Any size takes any of these stages, `trivial` too.
A preset may also set `work`, `lenses` (`quality` is an alias of `code_rules`) and `models` keys `executor`,
`verifier`, `reviewer`, `lead`, `lenses`; model values are a slot (`premium`/`mid`), an exact id or `inherit`.
For a resource, `preconditions` gate the start (`check` exit 0 = ok) and `stop_threshold` stops a running
command (`check` non-zero = breached); `maintenance` runs under the lock when preconditions fail.
`checkpoint.extra` is an optional command run after each checkpoint. `rules_gate` (optional string) is the project's
"lint on new code" command; `team commit` runs it, then `mb-rules-check.sh --base <baseline>` per track, and sends a
failing track back to `fixing`. The resource `console` is built in (bank scope). `external_review` (`model`, `effort`,
`max_rounds`, `command` with `{tree} {model} {effort} {prompt} {out}`) drives the cross-model rounds of the
`mb-team-track` Workflow and the `codex-reviewer` model; an empty model falls back to a codex-cli `roles.reviewer.model`,
then `model_profiles.codex.premium`. The Workflow takes its stages from each track's resolved pipeline: `review: none` →
no cross-model review, otherwise one review and one re-check of the fix (a tier runs its own rounds); the judge runs for
`extra` only, every other decision is taken in code after `team commit-check` (the commit's rules gate); `efforts` sets the verifier, fix, judge and `wrapper` (the
codex-reviewer agent that only runs the command) efforts, values `low|medium|high|xhigh`. See [commands/team.md](../commands/team.md).

## qa — acceptance QA inside `/mb work`

`qa.enabled` is `auto` (default), `true` or `false`. `auto`: `/mb plan` and `/mb sdd` declare `qa: on` in the plan for standard, large and extra tiers (small stays off, `--no-qa` opts out) and `/mb work` runs QA for a plan that says `qa: on`; `true`: QA on for every tier and every run; `false`: off. `/mb work --qa` turns it on for one run; `hosts.<host>.qa` overrides keys per host.
Part of verify (AGR-098), not a step of its own, so it works in every preset.

```yaml
qa:
  enabled: auto                  # auto | true | false (see above)
  cadence: plan                  # stage = every item · plan = last item · run = last item of the run
  position: after_review         # after_review (default, AGR-139: after the review/judge gate) | before_review (after verify PASS)
  selector: "all"                # scenario selection, as in /mb qa run
  prepare: ""                    # shell command that refreshes the stand before every QA run
  gate: {critical: 0, major: 0}  # max open bugs of the run per severity; unnamed levels are unlimited
  max_cycles: 3                  # QA fix cycles per item
  on_max_cycles: stop_for_human  # stop_for_human | continue_with_warning
```

The loop ([commands/work.md](../commands/work.md) § 5c2):
1. `prepare` refreshes the stand; a non-zero exit halts the run (environment, not a bug).
2. `mb-qa-runner` walks `selector` against the stand, filing bugs tagged with the run id.
3. `mb-qa-bug.sh gate --run <id>` applies `gate` to that run's open bugs; pass → the chain continues.
4. Fail → the implementer gets the blocking bugs, then verify and QA run again, up to `max_cycles`.
5. Medium/low bugs stay in `qa/bugs.md` and are listed in the run summary; any BLOCKED or SKIP scenario means QA did not finish and halts the run.

## drive — `/mb drive`

```yaml
drive: {parallel: true}   # only a literal `false` turns it off
```

With `parallel: true` (default) `mb-drive.sh next` prints `team <plan> <plan>…` when two or more ready plans have no dependency between them and disjoint declared files, and `work <plan>` otherwise. `false`, like `/mb drive --serial` or `--host-serial`, keeps every dispatch a single `/mb work`.

## Validating a pipeline

```bash
/mb config validate                          # validate the resolved pipeline.yaml
bash scripts/mb-pipeline-validate.sh <file>  # validate an arbitrary file
```

Only document keys the shipped validator actually accepts — `mb-pipeline-validate.sh` is the
source of truth for the schema, this page is a guide to it, not the other way around.

## Related

- [/mb work](mb-work.md) — the consumer of every section above.
- [Reviewer 2.0](reviewer-2.md) — how `review_rubric` and `severity_gate` feed the reviewer payload.
- [Hooks reference](hooks.md) — `protected_paths` and `sprint_context_guard` enforced at the hook
  level, not just inside the `/mb work` loop.
