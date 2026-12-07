# Team pipeline tiers

## Contents

- [What is supported](#what-is-supported)
- [For agents](#for-agents)
- [Choose a tier](#choose-a-tier)
- [Configure](#configure)
- [How a tier runs](#how-a-tier-runs)
- [Escalation](#escalation)
- [ADaPT in tracks](#adapt-in-tracks)
- [Limits and backlog](#limits-and-backlog)

A tier chooses a track's pipeline by its complexity (AGR-223): who executes and fixes, who verifies,
how many review rounds and who judges. It is chosen per track, not by size. Everything is data in
`team.tiers` of `pipeline.yaml`. Bundled defaults are in `references/pipeline.default.yaml`, and
`mb-team.sh tier show` prints the effective block.

**Backward compatibility.** A track without `--tier` runs its size preset (`team.presets`) exactly as before.

## What is supported

**Works (MBPIPE-1 + MBPIPE-2):**
- Tiers as data, each with roles from `workflow-args`; `tier show`, `tier suggest`, a manual `tier escalate`.
- `track add|set --tier`; a tier change drops the track's verdict. The verdict is bound to the tier
  and its policy revision.
- `team.checks` (AGR-224); mandatory review rounds, a further one only after a blocker (AGR-222 (7)).
- An external executor/fix through Pi, **in a sandbox**, started only by the trusted launcher (below).
- A tier without a judge: `review: {…, verdict: true}` + `judge: none` — the LAST review round gives
  the verdict, recorded with `verdict --evidence` (AGR-264 `simple`).
- The wrapper model per tier (`wrapper: {model, effort}`).

**Not supported (the validator refuses):** automatic escalation (`escalate.on_no_go`,
`escalate.blocker_rounds`) — the orchestrator runs `tier escalate`; a `combined` key of any value —
use `review.verdict`; a `pi_command` with shell operators (`&&`, `;`, `|`).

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

Bundled default levels (AGR-264):

| Tier | Executor / fixer | Verifier | Review | Judge | Wrapper |
|---|---|---|---|---|---|
| `simple` | Pi DeepSeek flash high (sandbox) | Pi DeepSeek flash max | Sol high, **gives the verdict** | none | Sonnet medium |
| `medium` | Pi DeepSeek flash max (sandbox) | Sonnet high | Astra medium, 1 round, +1 on blocker | Opus medium | Opus low |
| `complex` | Sonnet xhigh | Sol medium | Astra medium, 2 rounds | Opus high | Opus low |

The model ids are **examples**: override them, the roles and the rounds in the project's `pipeline.yaml`.
A project block overrides levels role by role, and `suggest` / `escalate` key by key.

```yaml
team:
  checks: [uv run lint-imports, uv run pytest -q tests/arch]   # AGR-224, every tier and size
  tiers:
    order: [simple, medium, complex]        # names, count and the escalation ladder
    pi_command: perl -e 'alarm 3600; exec @ARGV' env -u OPENAI_API_KEY pi --mode json -p --provider {provider} --model {model} --thinking {thinking} {tools} --no-session < {prompt} > {out} 2>&1
    levels:
      simple:
        executor: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: high, tools: read bash edit write grep find ls}
        fix: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: high, tools: read bash edit write grep find ls}
        verifier: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: max, tools: read grep find ls bash}
        review: {provider: openai, model: gpt-6.2-sol, thinking: high, tools: read grep find ls bash, verdict: true}
        judge: none
        wrapper: {model: sonnet, effort: medium}
      medium:
        executor: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: max, tools: read bash edit write grep find ls}
        fix: {provider: opencode-go, model: deepseek-v4.1-flash, thinking: max, tools: read bash edit write grep find ls}
        verifier: {model: sonnet, effort: high}             # Claude agent; optional `agent`
        review: {provider: openai, model: gpt-6.2-astra, thinking: medium, tools: read grep find ls, rounds: 1, extra_on_blocker: 1}
        judge: {model: opus, effort: medium}
        wrapper: {model: opus, effort: low}
    suggest: {simple_max_lines: 300, medium_max_lines: 1000, split_lines: 1500}
```

**Roles**
- Executor, fix and verifier: a Claude agent `{model, effort}` (optional `agent`) or an external Pi run
  `{provider, model, thinking, tools}`. The review is always an external run. Judge and wrapper are
  Claude agents only.
- `none` drops the verifier or the review. `judge: none` goes with `review.verdict: true`: exactly one
  role gives the verdict.
- `wrapper` — the Claude agent that drives the tier's external runs; without it, the judge's model,
  else a Claude verifier's, else the team default (effort low).

**Launcher and sandbox.** Every external role of a tier runs through `scripts/mb_team_pi_run.py`; the
Workflow args name only the role (`launch`), never a command or a claim of isolation. The launcher:
- reads provider, model, thinking, tools and `pi_command` from the bank's config for the track's tier;
- runs `pi_command` as ONE argv command (it must end with `< {prompt} > {out}`, optionally `2>&1`;
  the launcher opens those files itself, so no shell runs around Pi);
- confines it with macOS `/usr/bin/sandbox-exec` (`references/sandbox/pi-writer.sb` plus per-run rules,
  `scripts/mb_team_sandbox.py`). No other backend and no environment override exist;
- gives each run a private temp dir as `TMPDIR` (removed after the run); writes elsewhere in temp fail.
  Tool caches that live in HOME or the tree go there too: `UV_CACHE_DIR=<TMPDIR>/uv-cache` and
  `PYTEST_ADDOPTS` gets `-p no:cacheprovider` (the caller's options kept); every role gets
  `TMP`/`TEMP` = the same temp, `UV_OFFLINE=1` and `UV_NO_SYNC=1` (the ready .venv, no network, no write
  to the tree or its lock file), so any role can run `uv run pytest`. macOS `mktemp` ignores `TMPDIR`:
  the prompts tell the model to pass a template, `mktemp -d "$TMPDIR/work.XXXXXX"`. Read-only prompts tell the model not to add write blockers of its own.

What a run may write:
- An executor/fix writes only the files of its track's globs (another track's files stay closed even
  in the same tree); outside them only its report, the run's temp and Pi's lock directories
  (`<pi dir>/<file>.lock`: Pi locks a file such as `trust.json` with an empty directory next to it, at
  every start; only a directory of that name directly in Pi's dir, nothing inside it). Pi's dir is
  `PI_CODING_AGENT_DIR` resolved once by the launcher (relative and `~` resolved) and passed to Pi;
  `--agent-dir` in `pi_command` is refused. Pi's dir stays closed even when a writer glob covers it. Pi's own files (`auth.json`, `settings.json`, `trust.json`) stay read-only, so an
  expired login fails the run loudly. Before every run the launcher checks the login OUTSIDE the
  sandbox (`pi auth check --provider P --model M --json`, which refreshes an expired OAuth token and
  prints only a status) with the same Pi binary (one absolute path), environment, cwd and TMPDIR as the
  run; only exit 0 with status `ready` lets the run start, anything else blocks it with a reason built
  from known codes (`scripts/mb_team_pi_login.py`). So `pi_command` must have one of the supported
  shapes: `[perl -e 'alarm N; exec @ARGV'] [env -u NAME …] pi …` (a bare `pi`; `-u` may not drop PATH,
  HOME, TMPDIR or PI_CODING_AGENT_DIR; the check's timeout never exceeds the alarm). A run whose model call fails still exits 0 with an empty
  answer: the acceptance books it BLOCKED ("empty answer"). It never writes `.git` or the bank,
  even when the bank lies inside the repository. A track without globs cannot run a Pi writer.
- Globs become anchored regexes with every character escaped but `*`, `**`, `?`; a glob with `..`, an
  absolute path or a double quote is refused (BLOCKED). Symlinks are resolved by the kernel: a link out
  of the globs (into the bank too) is refused like any other path. The directories of a glob's literal
  prefix may only be created as directories (mkdir) — no file, rename or removal there.
- The report must be a regular `.md` file under the bank's `reports/`, never a symlink; a `reports/`
  that is itself a link (elsewhere, or to the bank) is refused, never a root of trust.
- The launcher command is built inside the Workflow script from the skill path; args only say which
  slot a role fills, and a role naming another slot is refused. The run's artifacts (`.out.md`,
  `.out.md.run.json`, `.err.txt`) are created relative to the checked review dir (no symlink, inside
  the bank) with `O_EXCL|O_NOFOLLOW`: an existing name stops the run. The prompt is opened with
  `O_NONBLOCK|O_NOFOLLOW` and must be a regular file (a FIFO or device is refused).
- The process's stderr always goes to `.err.txt`, apart from the model's answer, even when
  `pi_command` says `2>&1`.
- A write the sandbox refuses never happens. The run is booked BLOCKED for it only when the refusal
  shows on the process's own stderr (shell errors, Pi's own failures): the launcher then appends the
  refused paths to the report under "Sandbox refusal" with STATUS: BLOCKED (creating the report safely
  when there is none; the BLOCKED stands even if that write fails) and books the track blocked. A real
  Pi reports a refused tool write inside its tool result (stdout JSON), which the launcher keeps as a
  `diagnostic` only; the missing work is then caught by the acceptance, the verifier and the verdict.
  The globs are never widened by the run; the orchestrator decides (`track set --add-files` or another
  track).
- A read-only role (verifier, review, verdict) writes only its temp. Devices: `/dev/null`, `/dev/tty`,
  `/dev/fd`.
- Secrets in HOME (`.ssh`, `.aws`, `.gnupg`, `.config/gh`, `.docker`, `.kube`, `.codex`, `.claude`,
  Keychains, `.netrc`) are unreadable.
- Network: outbound TCP to port 443 and DNS. **Limit:** sandbox-exec filters neither by host nor by
  protocol, so any host is reachable on 443, also without TLS. Closing that needs a forwarding proxy
  with a provider allow-list; it is not part of this.
- Without sandbox-exec (not macOS) a writer is refused and the track booked blocked; a read-only role
  runs unconfined as before (read-only tools, the wrapper's tree-hash guard).

The launcher accepts a writer's run itself and books the track blocked otherwise: exit code 0, a
non-empty final answer, a report this run APPENDED to (an earlier report kept verbatim) whose new part
ends with a STATUS line as its last line (a fix: exactly one new heading line "Fix <start>-<tag>"; the
section ends at the next heading of the same or a higher level — its sub-headings and `#` lines in code
blocks stay in it — and its own last line is the STATUS; another section's never counts). STATUS: BLOCKED is booked blocked too. Every run
leaves `<out>.run.json` (track, role, `--begin` attempt, exit code, output sha256, format). Tokens come
from `--mode json` (`track usage-collect --external`).

**Verdict review (`review.verdict: true`).** The tier keeps its `rounds`: all but the last run as plain
review rounds, the LAST one is the verdict review, which ends with `VERDICT: GO|GO_WITH_BACKLOG|NO_GO`.
A GO of an earlier round never ends the track. The wrapper reruns `team.checks` and `commit-check`,
then records `verdict --begin --tier --policy` and `--decision … --evidence <out>`, confirms it with
`verdict --check <decision>` and only then returns it. The command refuses GO unless the launcher's run
record belongs to this track and the current `--begin` attempt, the output is unchanged since the run,
the run exited 0 and its final answer holds ONE ISSUES block (empty or "none", also inline:
`ISSUES: none`; a header in any dressing — case, bold, a space before the colon — counts, and one in a
code block refuses the GO) and one VERDICT line,
the last. Only a NO_GO with a blocker gets a fix and a re-pass over the fix diff, up to
`extra_on_blocker` times (only blocking items count, never the rationale); a NO_GO with majors only
stays NO_GO. A technical failure of the run (launcher exit, no final answer) records no verdict: the
track is booked blocked and the decision is BLOCKED, never a NO_GO or a re-pass. Then NO_GO stays: the orchestrator decides (`tier escalate` or ADaPT). The verdict keeps the tier and
policy revision: `team commit` refuses it when the config changed since (re-run the verdict).

**Validation**
- Types are strict: `on_no_go: 'false'` is an error, not a silent policy flip.
- `order` holds unique names, each defined in `levels` after the merge.
- `pi_command` must contain `{prompt}` and `{out}` and be one command (no shell operators).
- `review.verdict: true` needs `rounds` ≥ 1.

**Pi tools.** The reviewer only reads (`read grep find ls`). The verifier also gets `bash` for tests.

**`pi_command`**
- The launcher splits it into argv and fills `{provider} {model} {thinking} {tools} {tree}` per
  argument, so a value is never parsed by a shell.
- The bundled template runs Pi with `--mode json`, and the bundled external review runs `codex exec --json`.
  Their outputs keep the model's usage and cost, so `mb-team.sh track usage-collect --external` records
  external tokens in `track.usage` (AGR-254). The Workflow reads the answer through
  `scripts/mb_team_ext_usage.py text`: for JSON output only the last finished reply counts (none → exit
  1, no answer). A text-mode command still works, but its tokens are not counted.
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
- `escalate.on_no_go` / `escalate.blocker_rounds` (the automatic climb) are not supported yet: the validator refuses them.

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

## Limits and backlog

Known limits of MBPIPE-2, accepted for now (each is a later part):
- **Trusted launcher path.** The Workflow builds the launcher command from `args.skill`; whoever
  writes the args could point it at another script. Closing it needs a launcher path fixed outside
  the args (a runner outside the agent).
- **Intermediate directory race.** The review dir is checked (no link, inside the bank) and then
  opened; `O_NOFOLLOW` guards only the last component, so swapping an intermediate directory between
  the check and the open is not caught.
- **Pi login store.** `auth.json` is read-only inside the sandbox, so an expired login fails the run
  (BLOCKED). The fix is a per-run login store and a token refresh by the launcher before the run,
  outside the sandbox.
- **Network.** Port 443 without host or protocol filter (see "Launcher and sandbox"); a forwarding
  proxy with a provider allow-list closes it.
- **Verdict runner.** The wrapper still runs `verdict --evidence` and `--check` by instruction; a
  runner outside the agent that records the gate result itself is the full fix.
- **Trust of the Pi binary.** The login check runs `pi` OUTSIDE the sandbox: `pi_command` may name only a
  bare `pi`, resolved on the launcher's own PATH. pipeline.yaml and the orchestrator's PATH are trusted
  (no track writes them); whoever can change either can run any program as the orchestrator anyway.
- **Pi token expiring mid-run.** `pi auth check` refreshes only an expired token and has no minimum
  lifetime option (`print-bearer-token --min-expiry` does not resolve the openai login). A token that
  expires during a run makes Pi fail inside the read-only sandbox ("Credential store modify failed"):
  the run is BLOCKED with that reason, and running it again refreshes first.
- **Pi lock directories.** The rule for `<pi dir>/<x>.lock` allows any write op on such a DIRECTORY,
  so a run may also chmod it or rename it to another `*.lock` name in Pi's dir. sandbox-exec has no
  narrower op that still lets proper-lockfile set the lock's mtime (create/unlink/times alone fail on
  the real Pi), and no rename-specific op. It cannot replace `auth.json` or link to it.
- **Pi tool results.** A sandbox refusal Pi reports in a tool result (stdout JSON) does not block the
  run; parsing those events would turn it into a booked BLOCKED with the path.
- **Bad-input exits.** A launcher refusal with exit 2 (`TeamError`: bad stem, existing artifact, no
  prompt) does not book the track blocked; the wrapper reports it.
- **`adapt split` dependencies.** Parts that share files get no deps between them automatically; it
  caused three NO_GOs from bookkeeping (ORCH-MIN21, MIN221, RUNWAVE2).
