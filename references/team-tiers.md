# Team pipeline tiers

Tiers pick a track's pipeline by its complexity (AGR-223), not by size. A track without a tier runs
its size preset exactly as before. All of it is data in `team.tiers` of `pipeline.yaml`
(bundled defaults: `references/pipeline.default.yaml`; `mb-team.sh tier show` prints the effective block).

## Configure

```yaml
team:
  tiers:
    order: [simple, medium, complex]          # names, count and the escalation ladder
    pi_command: perl -e 'alarm 3600; exec @ARGV' pi -p --provider {provider} --model {model} --thinking {thinking} {tools} … < {prompt} > {out} 2>&1
    levels:
      medium:
        executor: {model: sonnet, effort: xhigh}                     # Claude agent of the track role
        fix: {model: sonnet, effort: xhigh}
        verifier: {provider: openai, model: gpt-6.2-sol, thinking: high, tools: read grep find ls bash}
        review: {provider: openai, model: gpt-6.2-astra, thinking: medium, rounds: 1, extra_on_blocker: 1}
        judge: {model: opus, effort: high}
```

- A role is a Claude agent `{model, effort}` (the verifier may name `agent`) or an external Pi run
  `{provider, model, thinking, tools}`; `none` drops verifier, review or judge.
- External executor/fixer: a cheap Claude wrapper writes `<run>-exec.prompt.md` / `-fixN.prompt.md`,
  runs `pi_command`, reads the report's STATUS line and books every stage through `mb-team.sh`.
- `verifier.combined: true`: one external pass checks the DoD, reviews the diff and gives
  `GO | GO_WITH_BACKLOG | NO_GO`; the wrapper runs `commit-check`, records `team verdict`. No review, no judge.
  `NO_GO` → one fix → one re-pass over the fix diff.
- `review.rounds` always run; `extra_on_blocker` more only after a round with a blocker.
- A project block overrides levels role by role, `suggest` and `escalate` key by key.
- Every executor and fixer runs `commit-check`, the project checks `team.checks` (AGR-224, e.g.
  `[uv run lint-imports, uv run pytest -q tests/arch]`) and the brief's linters until green before
  handing in, and returns at most 15 lines; details go to the report (AGR-222). Every verifier, of any
  tier or size preset, reruns `team.checks`.

## Choose: `tier suggest`

`mb-team.sh tier suggest <ID> [--lines N]` proposes a tier with reasons; the orchestrator decides with
`track add|set <ID> --tier <name>`. Rules (`team.tiers.suggest`): any `complex_markers` word (data,
security, concurrency, paid calls) in title, task, DoD or files → the last tier; at most
`simple_max_lines`, no marker and only `simple_files` or a `simple_markers` word → the first tier;
above `medium_max_lines` → the last tier; else the middle one. Above `split_lines`, or for any last-tier
track, it also proposes a split: a complex core plus simple/medium satellites (ADAPT, `adapt.md`).

## Escalate

`team.tiers.escalate`: `on_no_go` (judge or combined NO_GO) and `blocker_rounds` (review rounds in a
row with a blocker; the track stops before fixing again). The Workflow result then carries
`escalate: {to, reason, command[, reviewFile]}` (`decision: ESCALATE` for the blocker rule). Run its
`command` — `mb-team.sh tier escalate <ID> --reason R` moves the track one tier up and posts it on the
board — then relaunch `workflow-args --tracks <ID> --start fix` with `fixes` = the result's `blocking`.
The last tier has no `to`: it keeps fixing as usual.
