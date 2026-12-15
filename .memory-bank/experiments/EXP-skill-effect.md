---
id: EXP-skill-effect
date: 2026-12-13
status: "before" measured; layout-B pilot built and dry-run with a stub model, no arm run (awaits the owner's approval of the paid run)
plan: plans/2026-12-13_fix_performance-simplification.md (Stage 2; Stage 7 gate; Stage 8 after-measurement)
---
# EXP-skill-effect: where task time goes, and what the skill changes

Two questions. Where does the time of a real task go (the "before" for this plan, and the Stage 7
gate)? And does the skill change solve rate, cost and time on tasks with machine checks (the
three-arm benchmark)?

## 1. Before: phase table of 10 real tasks

### How it was measured

Tool: `scripts/mb-effort-report.sh --json --split-idle 60 <transcripts…>`. It reads the transcripts
locally and sends nothing anywhere. The time model is in
`memory_bank_skill/effort_phases.py` and the host readers are in `effort_events.py` / `effort_hosts.py`.
This file holds only aggregates: no prompt text, no file contents. Projects are anonymised as A–F,
and tasks are named by host plus the first 8 characters of the random session id.

- **Corpus.** Every transcript modified in the last 40 days was read: 476 files from
  `~/.claude/projects/*` (main sessions plus `<session>/subagents/*`), `~/.codex/sessions/**` and
  `~/.pi/agent/sessions/*`. That gave 622 task candidates.
- **Task.** A main session, cut into a new task at a user prompt that follows at least 60 idle minutes.
  Subagent transcripts are folded into the task where they start: Claude Code `subagents/*.jsonl`,
  and Pi sessions whose header `parentSession` names the parent.
- **Selection.** "Real task" means at least 2 user turns and at least 10 agent-minutes. Tasks still
  live at measurement time (last event under 60 minutes old) were skipped. The 10 most recent by end
  time were kept. Snapshot taken 2026-12-13 12:33 UTC.
- **Time per phase.** Each stream is a series of gaps between consecutive events, and a gap belongs to
  the event that ends it. A gap ending at a tool call or its result takes that call's phase. Text
  output takes the current phase, which is `discussion` right after a user prompt. Model gaps over
  10 min and tool gaps over 60 min count as idle.
  - **Agent time** sums every stream, so parallel subagents add up and agent time can exceed wall time.
  - **User-wait time** runs from the last agent event to the next user prompt, counted only up to
    60 min; a longer gap means the user was away.
  - A main-session wait for a subagent that has its own transcript is not counted twice: the
    subagent stream already carries that time.
- **Phase rules.** Reads and searches are research. Shell commands go by kind: test runner → tests;
  lint, type check or `mb-verify`/`drift`/`*-validate` → verification; `mb-review`/`judge` → review;
  `mb-graph`/`context`/`search` and read-only commands → research; Memory Bank lifecycle scripts →
  memory; `sleep`/`until` polling → other; anything else → implementation. Writes go by path:
  `plans/` → planning, `specs/` or requirements/design/tasks → spec, other `.memory-bank/` → memory,
  test files → tests, the rest → implementation. A subagent role of reviewer, verifier, researcher,
  planner or manager fixes the phase of its whole stream.
- **Stage 7 overlays.** These three are disjoint, and earlier ones win.
  - **Hand-off:** writing a dispatch or coordination message (`Agent`/`Task`, `SendMessage`,
    `get_subagent_result`, …), a subagent's first model turn (cold start), and the orchestrator's
    first turn after a result or completion notice.
  - **Repeated checks:** a test or lint command run again on the same runner and targets (flags and
    output piping ignored) with no file write or file-changing shell command in between, across all
    streams.
  - **Repeated exploration:** a read of a file unchanged since it was last read, or an identical
    search or read-only command with no write in between.

### Table

Phase columns are shares of the task's agent time. Dispatches count calls, with subagent transcripts
found in brackets. Test runs show the total, with full-suite runs (no file, `::`, `-k` or `--files`
target) in brackets.

| # | Host · task | Project | Ended (UTC) | Wall min | Agent min | User-wait min | User turns | Dispatches (subagent streams) | Test runs (full) | Repeated checks | Repeated reads | Hand-off min | Research | Discussion | Planning | Spec | Implementation | Tests | Verification | Review | Memory | Other | Gate share | Tokens total (output) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | pi · `d05619c3#1` | A | 2026-12-13 11:29 | 60 | 43 | 32 | 4 | 2 (4) | 0 (0) | 0 | 0 | 1.7 | 12% | 0% | 0% | 0% | 23% | 0% | 0% | 0% | 0% | 65% | 3.9% | 30.0M (74k) |
| 2 | pi · `708a231b#2` | B | 2026-12-13 10:35 | 68 | 48 | 31 | 4 | 1 (3) | 0 (0) | 0 | 3 | 1.0 | 28% | 0% | 0% | 0% | 51% | 0% | 0% | 0% | 0% | 21% | 2.0% | 77.0M (88k) |
| 3 | pi · `708a231b#1` | B | 2026-12-13 00:29 | 308 | 244 | 165 | 20 | 15 (20) | 24 (9) | 0 | 11 | 12.1 | 20% | 0% | 4% | 0% | 46% | 5% | 0% | 0% | 0% | 25% | 5.1% | 189.4M (393k) |
| 4 | pi · `e7676678#1` | B | 2026-12-13 00:00 | 444 | 486 | 220 | 28 | 49 (47) | 37 (8) | 2 | 6 | 26.1 | 15% | 0% | 5% | 0% | 35% | 3% | 0% | 0% | 0% | 41% | 5.5% | 289.9M (732k) |
| 5 | codex · `211887a5#1` | C | 2026-12-12 23:04 | 449 | 275 | 173 | 35 | 52 (0) | 106 (14) | 2 | 45 | 30.4 | 17% | 1% | 2% | 0% | 65% | 6% | 3% | 2% | 3% | 0% | 11.5% | 285.2M (368k) |
| 6 | pi · `16347a4c#2` | D | 2026-12-12 15:47 | 52 | 16 | 35 | 12 | 0 (0) | 0 (0) | 0 | 0 | 0.0 | 3% | 0% | 5% | 0% | 79% | 0% | 1% | 0% | 0% | 11% | 0.0% | 5.8M (22k) |
| 7 | claude · `9b0632f1#4` | E | 2026-12-07 21:03 | 923 | 643 | 469 | 112 | 16 (16) | 83 (48) | 20 | 8 | 41.0 | 4% | 3% | 10% | 0% | 60% | 6% | 1% | 9% | 2% | 5% | 7.8% | 274.2M (911k) |
| 8 | claude · `9b0632f1#3` | E | 2026-12-07 02:51 | 711 | 178 | 265 | 82 | 10 (10) | 9 (5) | 3 | 4 | 37.2 | 13% | 3% | 30% | 0% | 51% | 0% | 0% | 2% | 1% | 0% | 21.4% | 253.1M (782k) |
| 9 | claude · `34be2530#1` | F | 2026-12-06 19:43 | 15 | 14 | 1 | 3 | 0 (0) | 0 (0) | 0 | 0 | 0.0 | 1% | 81% | 0% | 0% | 19% | 0% | 0% | 0% | 0% | 0% | 0.0% | 1.4M (17k) |
| 10 | claude · `9b0632f1#2` | E | 2026-12-06 13:59 | 483 | 106 | 377 | 55 | 5 (5) | 23 (16) | 2 | 0 | 11.3 | 10% | 13% | 33% | 2% | 25% | 1% | 7% | 0% | 8% | 0% | 10.8% | 81.1M (416k) |
| **Σ** | 10 tasks | | | 3 513 | 2 054 | 1 769 | 355 | 150 | 282 (100) | 29 | 77 | 160.7 | 12.1% | 2.7% | 9.4% | 0.1% | 49.4% | 3.9% | 1.4% | 3.4% | 1.6% | 15.9% | **8.4%** | 1 487M (3.80M) |

Medians over the 10 tasks: 142 agent min, 376 wall min, 169 user-wait min, 135M tokens (cache read
132M, output 381k). User waiting (1 769 min) is almost as large as agent time (2 054 min). Half of all
agent time (49.5%) runs in subagent streams.

### Stage 7 gate number

**8.4% of agent time** goes to dispatch hand-offs, repeated exploration and repeated test runs. That
is 173.3 of 2 053.7 agent-minutes over the 10 tasks, and the threshold is 30%.

| Part | Minutes | Share |
|---|---|---|
| Dispatch hand-offs (writing dispatches/messages, subagent cold start, picking up results) | 160.7 | 7.8% |
| Repeated exploration (re-reads of unchanged files, repeated identical searches) | 2.5 | 0.1% |
| Repeated test/lint runs on unchanged code | 10.1 | 0.5% |
| **Total (gate number)** | **173.3** | **8.4%** |

Per task, the share ranges from 0% to 21.4% (median 5.3%). It is highest on the Claude Code `/mb work`
orchestrations (tasks 7, 8, 10) and on the Codex orchestration (task 5).

How robust the number is:
- **Upper bound, 18.0%.** Count every research minute inside subagent streams as repeated exploration
  (124.9 min), and every test or verification minute inside subagent streams as a repeated check
  (71.5 min). Even then the total stays under 30%.
- **The share would reach 30% only if most of the unclassified `other` time were overhead too.**
  `other` is 15.9% of agent time: mostly Pi `codemode` batches that call helper scripts, whose
  intent the transcript does not show, plus Pi `process`/diagnostics tools. Adding all of it to the
  upper bound gives 33.9%.
- **Repeat detection is exact.** A rerun after any edit is not a repeat, and the same file read with a
  different range is not either. The September cost audit's "~35 test runs per governed item" counted
  every run, not just runs on unchanged code.

**Reading for Stage 7:** the measured share (8.4%, upper bound 18.0%) is below the 30% bar, so Stage 7
does not open by its own rule. That decision belongs in the plan.

### Fields per host

| Field | Claude Code | Pi | Codex |
|---|---|---|---|
| per-call timestamps, tool names and arguments | yes | yes (`codemode` batches only by the tools their code names) | commands, file changes, subagent activity with start/end; no read/search tools (exploration only via shell commands) |
| user turns | `origin.kind == human` or untagged text | `user` messages of a session without `parentSession` | `UserMessage` items of a rollout without `parent_thread_id` |
| subagent transcripts folded in | yes (`subagents/*.jsonl`, linked to the dispatch through `*.meta.json`) | yes (sibling sessions whose `parentSession` names the file; not linked to a specific call) | **absent**: child threads are separate rollouts; dispatches are counted by thread id, their time stays in the parent |
| token usage | per assistant message (deduplicated by message id) | per assistant message | per `token_count` event (`last_token_usage`; cached part split out) |
| agent-team teammates (Claude Code `teamName` sessions) | **absent**: teammate sessions are not linked to the lead, so the lead's waits on them count as hand-off pickup only, not as work | — | — |

## 2. Benchmark: does the skill change solve rate, cost and time?

### Harness

`tools/skill_benchmark/run.py` (usage in `tools/skill_benchmark/README.md`) compares three arms on one
model: no skill, the skill at the baseline commit, and the skill at HEAD. Each arm has its own `HOME`
and `CLAUDE_CONFIG_DIR`. A task is solved only when every required check ran and exited 0. Per run it
records `total_cost_usd`, wall time, turns and per-check exit codes, and `score` reports solve rate,
median cost, median time and the spread across draws.

Task repositories are third-party code that the agent runs, so the runner never bypasses
permissions. The agent gets an explicit `--allowedTools` list (Read, Edit, Write, Glob, Grep, and
Bash only for the prefixes the task declares), with the task checkout as cwd. Its environment is
minimal: PATH, the arm's throwaway HOME and config dir, and the API key, with nothing else from the
host. A real `run` exits non-zero without `--sandbox container|vm` declaring isolation, and without
`--yes` for the spend; `--dry-run` only prints the commands.
Scorer tests: `tests/pytest/test_skill_benchmark.py`.

### Task set: `rhiever/superpowers-benchmark` can be reused

Inspected read-only at `1cc0a573` (2026-12-12). None of its scripts were run.

- **Licence.** Project code and docs are MIT (2026 Randal S. Olson). The 12 SWE-bench-Live statements
  are MIT (Microsoft). Longtail-SWE contributions are CC BY 4.0 (attribution needed); its upstream
  code is MIT, and third-party task repos keep their own licences. Superpowers material is MIT
  (Jesse Vincent). Reuse with attribution is allowed.
- **Task list.** `data/tasks.json` holds 42 tasks: 30 Longtail-SWE (id, repo, language, base commit,
  pinned grader image, statement SHA-256) and 12 SWE-bench-Live (4 each Python/TypeScript/Go:
  instance id, base commit, image, split/row). Statements for SWE-bench-Live are in the repo; the
  Longtail ones are fetched from the pinned upstream dataset.
- **Pass criterion.** Score 1 when the task's grader passes: Longtail-SWE's published behaviour checks
  (plus regressions where supplied, with agent changes to test paths excluded), or SWE-bench-Live's
  pinned evaluator. Every task was qualified with a failing empty patch and a passing reference
  patch. This matches our "every required check passes" rule, with one required check per task.
- **Fit.** 42 tasks ≥ the 30 the DoD asks for, with an independent grader. The cost is
  infrastructure: Docker with linux/amd64 images (emulated on Apple Silicon) and the upstream
  evaluator. Their published numbers (Codex with GPT models, 432 scored runs) give the cost and time
  priors below: median per issue $0.75 without the plugin and $2.19 with it (the post's medians); in
  `data/scores.csv`, median wall time 417 s plain and 887 s with Superpowers, and solve rate 51.4% vs
  49.1%.

### Two-arm table (≥ 30 tasks)

**Not run.** Both arms call a paid model and need the owner's approval first; see the estimate
below. When the runs are approved, this table gets solve rate, median cost, median time and
run-to-run spread per arm.

| Arm | Tasks | Runs | Solve rate | Median cost | Median time | Spread across draws |
|---|---|---|---|---|---|---|
| none | — | — | — | — | — | — |
| baseline (`4fae61d`) | — | — | — | — | — | — |

### Estimate for the pilot and the full run

> These dollar estimates assumed Claude with an API key. The approved pilot runs Sol through Pi on the
> subscription instead (AGR-132), so its estimate is in usage, not dollars; see § 3.

The pilot is 3 tasks × 3 arms × 1 draw = 9 runs. The full run is the two-arm table: 42 tasks × 2 arms ×
2 draws (two draws give the spread) = 168 runs; the 30-task minimum would be 120 runs.

**A. The post's per-issue medians.** No skill $0.75 per run, skill arm $2.19 per run.
- Pilot: 3 × (0.75 + 2.19 + 2.19) = **$15.39**
- Full, 42 tasks: 42 × 2 × (0.75 + 2.19) = **$246.96**
- Full, 30 tasks: 30 × 2 × (0.75 + 2.19) = $176.40

**B. Our measured burn rate.** These are the 4 Claude Code tasks above, priced at an assumed
Opus-class list price: $5/M input, $25/M output, $6.25/M cache write, $0.50/M cache read. The
assumption should be replaced by the current price card of the model actually used.

| Task | Cost | Agent min | $ per agent-min |
|---|---|---|---|
| 7 | $205.75 | 642.9 | 0.320 |
| 8 | $168.14 | 178.5 | 0.942 |
| 9 | $1.76 | 13.9 | 0.127 |
| 10 | $60.78 | 105.7 | 0.575 |

Median $0.447 per agent-minute; lowest (task 9, the only small task) $0.127. Combined with the post's
median times (no skill 417 s = 6.95 min, skill 887 s = 14.78 min):
- **Median rate:** $3.11 per run without the skill and $6.62 with it.
  - Pilot: 3 × (3.11 + 6.62 + 6.62) = **$49.02**
  - Full, 42 tasks: 42 × 2 × (3.11 + 6.62) = **$816.94** (30 tasks: $583.53)
- **Low rate:** $0.88 and $1.88 per run.
  - Pilot: 3 × (0.88 + 1.88 + 1.88) = $13.92
  - Full, 42 tasks: 42 × 2 × (0.88 + 1.88) = $232.05

The median-rate figure is pessimistic for benchmark issues. It comes from long interactive sessions
whose context, and so cache-read volume, is far larger than a single issue's.

**Hard ceiling.** `--budget-usd 10` per run caps the pilot at 9 × $10 = $90 and the full 42-task run
at 168 × $10 = $1 680.

**Time** (agent runs one after another; setup, image pulls and grading come on top and are
unmeasured):
- Pilot: 3 × (417 + 887 + 887) s = 6 573 s ≈ **1.8 h**
- Full, 42 tasks: 42 × 2 × (417 + 887) s = 109 536 s ≈ **30.4 h**, about 7.6 h with 4 parallel workers
- Full, 30 tasks: 21.7 h sequential

**Recommendation.** Run the pilot first, then re-estimate the full run from the pilot's actual
`cost_usd` per run, which replaces both A and B. The three-arm figures above were the first proposal;
the approved pilot scope is two arms (§ 3).

### Owner approval

**Pilot approved; the full run is not approved (cost).** The pilot runs on the Sol model through Pi
(AGR-132): 3 tasks, 1 draw, arms `none` and `baseline` now (6 runs), and `head` later on the same tasks
after the plan's other stages land. Nothing has run against a model: this dispatch had no login, and the
pilot is prepared up to the start command.

## 3. Pilot: Sol through Pi, ready to start

> Superseded by § 4 (AGR-144): layout B replaces layout A. The agent now has a shell, and the Pi
> login never enters a container. The task set, grading and controls below are unchanged.

### Tasks

Three Longtail-SWE v1.2 hard tasks in three languages. Each passes both controls offline on this
host, and their grader images are among the smallest in the set.

| Task | Language | Repo licence | Grader image (compressed) | Historical passes | Empty patch | Reference patch | Grading time |
|---|---|---|---|---|---|---|---|
| `coder__claudecode.nvim-290` | Lua | MIT | 392 MB | 8/9 | 0 ✓ | 1 ✓ | under 1 min |
| `ark-ecs__ark.jl-625` | Julia | Apache-2.0 | 576 MB | 7/9 | 0 ✓ | 1 ✓ | about 18 min (emulated) |
| `kuhumcst__dannet-199` | Clojure | MIT | 589 MB | 3/9 | 0 ✓ | 1 ✓ | about 2 min |

Rejected on this host:
- `mit-lae__idealgasthermo.jl-11` (Julia): its reference patch scores 0, because the fix adds a
  package (`StaticArrays`) that cannot be installed with the network off. The study prewarmed that
  cache; we cannot.
- `tv-labs__lua-285` (Elixir): even its reference patch scores 0, because the dependencies fail to
  compile under amd64 emulation (an `:ets` error in `styler`; deterministic over two runs).

Files: `tools/skill_benchmark/pilot/tasks.json` and `statements/*.md`; each statement matches the
pinned SHA-256, and a test checks that. Attribution is in `tools/skill_benchmark/README.md` § Pilot.

### Agent command (Pi)

This is the `team.tiers.pi_command` invocation: `pi --mode json -p --agent-dir <arm>/.pi/agent
--provider openai --model gpt-6.2-sol --thinking high --tools <list> --session-dir <arm>/sessions
--no-mcp`, with the prompt on stdin.
- **Environment.** Only `PATH`, `HOME`, `PI_CODING_AGENT_DIR` and the image's `NODE_PATH`.
  `OPENAI_API_KEY` is never passed, so a subscription login is never billed as API.
- **Arm `none`.** Adds `--no-extensions --no-skills --no-prompt-templates`, and tools
  `read,edit,write,grep,find,ls`.
- **Arm `baseline` / `head`.** An isolated agent dir with Memory Bank installed from the ref
  (`install.sh --clients pi --with-extensions=pi`, which pins `@tintinweb/pi-subagents@0.26.3` per
  AGR-116). The same file tools, plus Memory Bank's read-only tools `code_context`, `search_code`
  and `graph_neighbors|impact|tests`. No `bash`, and no `Agent` delegation, since a child could get a
  shell.
- **Not the vetted command verbatim.** Sessions are kept (`--session-dir` instead of
  `--no-session`) so that `mb-effort-report.sh` can split the time into phases. Each run stops at
  run.py's 60-minute deadline; Pi has no spend cap.
- **Usage.** Read from the `message_end` events with `scripts/mb_team_ext_usage.py`. `cost_usd` there
  is Pi's list-price equivalent, **not money spent**: on a subscription it is usage against the plan.

### Credential layouts and the recommendation

The Pi login is a credential on this machine. A container that runs third-party task code must not
be able to read it or send it anywhere.

| Layout | What the agent container gets | Risk to the login | Effect on the measurement | Effort |
|---|---|---|---|---|
| **A. Dedicated login, no shell** (recommended for the pilot) | A separate benchmark login (`pilot.sh login` → `~/skill-benchmark-pilot-login`, never the working `~/.pi/agent`). Only its `auth.json` is mounted, read-write so token refresh works. File tools only; no shell, no delegation. | Task code never executes, because there is no tool that runs it. The agent can still *read* `auth.json` with its file tools: prompt injection in a statement could get the model to copy the token into the patch. The patch stays on this host, and the token is a separate session you can revoke right after the pilot. | Neither arm can run builds or tests. That handicaps every arm, and probably the skill arms more: Memory Bank's workflow is built around running checks (TDD, verify). The pilot then measures read-and-edit quality and the skill's overhead (usage, time) under that handicap, not the skill's full effect. | Done; verified below. |
| **B. Model proxy on the host, shell in the sandbox** (recommended before the full run) | No credential at all. Pi points at a small host proxy through a custom provider base URL, and the proxy adds the token from the dedicated login. The container's network is limited to the proxy (an internal Docker network); grading stays a separate no-network step. | Task code can run but cannot see the token. It can at most spend usage through the proxy, which the proxy caps per run. | Fair: both arms can run tests, as in the published study. | Medium. Needs a proxy that speaks the Sol subscription endpoint and refreshes the token; Pi custom-provider support with a subscription token needs checking; the containers need an image with each task's toolchain. Not built in this dispatch. |
| **C. Pi on the host, no container** | — | The agent's file tools reach the whole host (`~/.ssh`, the working Pi profile); with a shell, task code runs next to everything. | — | Rejected. |

**Recommendation.** Run the pilot in layout A: it is the only safe layout that is ready, and it is
enough for what a pilot is for, namely usage per run, run time, and whether the harness works end to
end. Build layout B before any full run, because A's no-shell handicap would bias the skill
comparison. Revoke the dedicated login after the pilot.

### Verified without a model call (2026-12-13)

- **`pilot.sh build`:** the image builds in about 36 s; `pi --version` prints `1.10.0`.
- **`pilot.sh dry-run`:** both arms print their Pi commands from inside the container. The
  environment holds only `HOME`, `PATH` and `PI_CODING_AGENT_DIR`. The `none` arm has the three
  `--no-*` flags; neither arm has `bash`.
- **`pilot.sh check-setup`:**
  - `install.sh` of the skill at `4fae61d` installs into the throwaway agent dir (skill
    `memory-bank`, prompts, native extensions).
  - Both arms' Pi starts and stops at "No API key found". No login is mounted, so no model call is
    possible.
  - All three tasks seed from GitHub at their base commits.
  - Finding: on a clean Pi 1.10.0, the pinned Tintin package cannot resolve its `typebox` peer
    ("Failed to load extension … Cannot find module 'typebox'"), so the baseline arm does not even
    start. The image fixes it with `NODE_PATH` pointing at Pi's own modules. This is worth a backlog
    item for the installer.
- **`pilot.sh grade-empty` / `grade-reference`:** results in the task table. Grading runs on the host
  in the pinned images with `--network=none`; no Docker socket goes into any container.
- **Host-side grader hardening:**
  - Rows with an unknown arm or task, or a non-integer draw, are refused.
  - A patch must resolve inside `$PILOT_OUT/agent/work` with no symlink on its path, and is read with
    `O_NOFOLLOW`; the verifier's `reward.txt` / `report.json` are read the same way.
  - Fixtures, grades and controls live outside the agent's mount.
  - Tests cover a `..` escape, a symlink to an outside file, an unknown arm, a task id containing `/`
    and a non-integer draw.

### Start command (for the owner)

```sh
cd <skill-memory-bank checkout>
bash tools/skill_benchmark/pilot/pilot.sh login   # once: Pi opens on ~/skill-benchmark-pilot-login; /login, then /quit
bash tools/skill_benchmark/pilot/pilot.sh run     # both arms, then host grading and the score table
```

Defaults: `PILOT_MODEL=gpt-6.2-sol`, `PILOT_PROVIDER=openai`, `PILOT_THINKING=high`,
`PILOT_OUT=~/skill-benchmark-pilot` (it must be under `$HOME` for Colima / Docker Desktop to mount it)
and `SKILL_REF=4fae61d`. The `head` arm later:
`SKILL_REF=<head sha> PILOT_ARMS=head bash tools/skill_benchmark/pilot/pilot.sh run`. After the pilot,
log out of or revoke the dedicated session, and delete `~/skill-benchmark-pilot-login`.

**Where the results land** (`$PILOT_OUT`):
- `agent/results.jsonl`: one row per run, with tokens, Pi's list-price equivalent, wall time, turns
  and the patch path.
- `results.graded.jsonl`: the same rows with the verifier verdict; `pilot.sh score` reads it.
- `agent/work/<arm>/<task>-d1.patch`, and `<task>-d1.pi.out` (the raw JSON event stream).
- `agent/work/<arm>/sessions/`: the Pi transcripts, which `scripts/mb-effort-report.sh` can read.
- `grades/<arm>/<task>-d1/`: the verifier's log, `report.json` and reward.

### Expected usage and duration of the pilot (6 runs)

The cost is **usage against the subscription, not dollars**. Prior: the published Sol runs on
Longtail-SWE (`data/scores.csv`, gpt-6.2-sol, high effort). The study's credits use its Codex rate
card: 50 per M uncached input, 2.5 per M cached input, 250 per M output.

| | Plain (≈ arm `none`) | With a workflow skill (≈ arm `baseline`) |
|---|---|---|
| Median credits per run | 23.15 | 61.93 |
| Median wall time per run | 735 s | 1 082 s |

- **Usage:** 3 × 23.15 + 3 × 61.93 ≈ **255 credits**. At the p90 of all Sol runs:
  3 × 39.56 + 3 × 87.37 ≈ 381.
- **Agent time:** 3 × 735 + 3 × 1 082 = 5 451 s ≈ **1.5 h** (p90 ≈ 2.3 h). The ceiling is
  6 × 60 min.
- **Grading:** 2 × (1 + 18 + 2) ≈ **45 min**, emulated.
- **Total:** about 2.5 h; the first run also pulls Tintin via npm, about 3 s.

Without a shell both arms will probably be shorter and cheaper than these priors. How 255 credits
compare with the plan's limits is for the owner to judge. Pi will report its own token counts and
list-price equivalent per run.

### Not verified yet

- **The `/login` flow** of a dedicated `--agent-dir` profile with the Sol subscription, and whether
  OAuth refresh through a single bind-mounted file works over a 60-minute run.
- **Any real agent run:** the `message_end` usage on Sol, Memory Bank's behaviour in the baseline
  arm, the 60-minute deadline against Pi.
- **Grading a real agent patch,** as opposed to the empty and reference controls.
- **Layout B as a whole.**

## 4. Pilot layout B (AGR-144): shell in the sandbox, credential on the host

### Model: DeepSeek V4.1 Flash on OpenCode Go (AGR-149), Sol kept as an option

- **Default since 2026-12-14:** `PILOT_PROVIDER=opencode-go`, `PILOT_MODEL=deepseek-v4.1-flash`,
  `--thinking high`. The image's Pi 1.10.0 catalog has this id only (name "DeepSeek V4.1 Flash
  1017"); OpenCode may serve a newer snapshot under it. The `1214` snapshot exists only under
  provider `radius`, whose API (`pi-messages`) the proxy and stub do not speak; `pilot.sh` refuses
  such a model with that reason instead of guessing.
- **Catalog-driven.** `pilot.sh` reads the model's entry from the image's Pi catalog: `api`
  `openai-completions` → Pi calls `/v1/chat/completions` under the proxy base URL, and the proxy
  forwards to `<catalog baseUrl>/chat/completions`
  (`https://opencode.ai/inference/go/openai/v1/chat/completions`); `openai-responses` → `/responses`.
  `PILOT_UPSTREAM` overrides the endpoint.
- **Credential.** `pi auth check --json` tells the login's type without printing it: an API key
  (OpenCode Go) is read with `pi auth print-api-key`, an OAuth login with the refreshing
  `print-bearer-token`. Only the openai OAuth login is the ChatGPT sign-in, so only then does the
  proxy strip the sign-in-rejected fields and `models.json` add the two compat overrides below.
- **Nothing else changes for a proxy base URL** with opencode-go: in pi-ai
  `api/openai-completions.js`, the URL-detected compat (`detectCompat`) differs from the catalog's
  host only in `supportsStore`, which the catalog sets explicitly (`false`), like `maxTokensField`,
  `thinkingFormat: deepseek` and `requiresReasoningContentOnAssistantMessages`; `prompt_cache_key`
  is sent only to `api.openai.com` either way. The proxy forwards Pi's `x-opencode-session` header.
- **Sol** (`PILOT_PROVIDER=openai`) keeps the path described below; its stub tests and a stub-mode
  isolation check still pass.

### How it is built (described for Sol; the opencode-go path differs only as above)

```
agent container (Pi + bash, no credential) --internal network--> relay container (TCP only)
  --> host.docker.internal --> model_proxy.py on 127.0.0.1 (token from `pi auth print-bearer-token`
      of the dedicated login) --> https://api.openai.com/v1/responses
```

- **Model selection** is unchanged from § 3: `--provider openai --model gpt-6.2-sol --thinking high`
  (`PILOT_PROVIDER`, `PILOT_MODEL`, `PILOT_THINKING`). With Sign in with ChatGPT, Pi sends the
  access token as a bearer to `https://api.openai.com/v1/responses` (pi-ai `providers/openai.js`,
  `api/openai-responses.js`).
- **Pointing Pi at the proxy.** The arm's `models.json` overrides the built-in provider's `baseUrl`
  with `http://model-proxy:8080/v1` and sets a placeholder `apiKey`. Pi skips two request features
  only for a base URL it recognises as the ChatGPT sign-in (`configuration_update` items and
  `max_output_tokens`), so `models.json` turns them off for the model, and the proxy strips the other
  sign-in-rejected fields (`prompt_cache_retention`, `prompt_cache_options`, `temperature`).
- **The proxy** (`tools/skill_benchmark/pilot/model_proxy.py`) runs on the host, on loopback. It
  takes the token from Pi itself (`pi --agent-dir <dedicated login> auth print-bearer-token
  --min-expiry 10m`, which refreshes it when less than 10 minutes remain), holds it in memory for at
  most 2 minutes, and never logs headers or bodies. It
  forwards only `POST /v1/responses` for the pilot model, drops every credential header the
  container sent, and refuses requests past 900 per arm.
- **Two containers per arm.** `--phase prepare` runs with the default network and no proxy: it
  installs the skill, seeds the checkouts and lets Pi install its npm packages. `--phase agent` runs
  on an `--internal` Docker network whose only peer is the relay container, which forwards TCP to the
  host proxy. Arms: `none`, `head` (the working tree, snapshotted by `pilot.sh build`) and optionally
  `baseline` (`4fae61d`). Tools: `read, bash, edit, write, grep, find, ls`, plus Memory Bank's
  read-only graph tools in the skill arms; no delegation.
- **The skill snapshot** leaves out `.memory-bank/`, `.pi/` and `tools/skill_benchmark/`, and the
  build stops on any file named `auth.json` or `credentials.json`. The first isolation probe found a
  stub-mode fake `auth.json` baked into the image from an output dir inside the repo; that is why.

### Verified without a model call (2026-12-14)

**DeepSeek V4.1 Flash / opencode-go (2026-12-15).** `pilot.sh stub-run` with
`PILOT_ARMS="none baseline head"` and the defaults: 18 `POST /v1/chat/completions` calls for
`deepseek-v4.1-flash`, all `200` through the proxy and authorised by the stub, whose key the proxy
read from a fake API-key login with `pi auth print-api-key --provider opencode-go`. Every run has
2 turns, `agent_error: false`, a bash-made `STUB_SHELL_PROOF.txt` in its patch, and Pi priced the
stub's usage at Flash's catalog price. All 9 patches graded (`reward=0`, 0 refused) in 48.6 min
overall. `isolation-check` on the same output: the fake key in no env var, none of 29 268 files and
not in the container config; mounts `/out/rows` and `/out/work/probe` only; `github.com`,
`api.openai.com`, `opencode.ai` and `host.docker.internal` do not resolve; outside addresses and the
host proxy port are unreachable; through the relay the model's path answers `200`, another model
`403`, another path `403`. The Sol path (`PILOT_PROVIDER=openai`) passed a stub-mode
`isolation-check` too (`200/403/403`, no needle hits). The Sol stub run below is from before the
switch.

- **`pilot.sh stub-run`** with `PILOT_ARMS="none baseline head"` ran every arm end to end against
  `pilot/stub_model.py`. The stub accepts only the fake token the proxy should add (compared by
  SHA-256) and answers with one `bash` call, then a final message.
  - Prepare took 13 s for `none` and 48–57 s for a skill arm (install, npm, three GitHub fetches).
    The agent phase made 2 model calls per task: 18 in all, every one `200` through the proxy and
    authorised by the stub, whose token the proxy read from the fake OAuth login with
    `pi auth print-bearer-token`, the command the real run uses.
  - Every run has `agent_error: false`, 2 turns, and a patch adding `STUB_SHELL_PROOF.txt` with
    `stub shell: uid=1000 arch=aarch64`: the shell ran inside the container.
  - The skill arms offered `bash` plus `code_context, search_code, graph_neighbors, graph_impact,
    graph_tests`; `none` offered the 7 built-in tools only. Pi start-up with the skill took 3.5–5 s
    per task against 0.4–0.6 s without it.
  - The host grader scored all 9 patches in the pinned images (`reward=0` each, as expected for a
    file that fixes nothing; 0 rows refused), and `score` printed the three-arm table. The whole run
    took 49 min: 3 min for the three arms' containers, 46.5 min for grading.

    ```
    arm       tasks  runs  solved   med $  med min  spread
    none          3     3    0.0%    0.00      0.0    0.0%
    baseline      3     3    0.0%    0.00      0.1    0.0%
    head          3     3    0.0%    0.00      0.1    0.0%
    ```
- **`pilot.sh isolation-check`** (`tests/pytest/test_skill_benchmark_proxy.py`) starts a stub-mode
  agent container exactly as the agent phase does and probes it from inside, with `docker inspect`
  from outside:
  - the fake token is in no environment variable (PID 1 and the exec session), in none of the
    39 953 files scanned (the image plus `/out` with all three prepared arms), and not in the
    container config;
  - the only bind mount is `/out`; the only `auth.json` files are the empty `{}` Pi creates in each
    arm's agent dir;
  - `github.com`, `api.openai.com` and `host.docker.internal` do not resolve; `1.1.1.1:443`,
    `8.8.8.8:53`, `140.82.112.3:443` and the host proxy port itself are unreachable;
  - through the relay, the pilot model's `/v1/responses` answers `200`, another model `403`,
    another path `403`.
- **Proxy tests** (same file): sign-in-rejected fields stripped, container `Authorization`,
  `Cookie` and `X-Api-Key` dropped, the host token added, other paths/models/methods refused, the cap
  enforced (`429`), the token absent from the log, and a failing token command stops the proxy
  before it listens, without echoing the command's output.

### Layout B — cost estimate (not run)

**DeepSeek V4.1 Flash on OpenCode Go (the default).** Rough: the Sol runs' token volumes below
(same tasks, shell, high effort) priced at Flash's catalog price ($0.15 input, $0.60 output,
$0.003 cache read per M) with the same token mix (97.8% cache read, 1.9% uncached input, 0.3%
output), about $0.0076 per M tokens. Flash may take more or fewer turns than Sol; Pi reports the
real tokens per run. OpenCode Go is a subscription with its own usage limits, unknown to us: the
dollar figure is a list-price equivalent, the real cost is usage against that plan.

| Arm | Runs | ≈ tokens per arm | List-price equivalent per arm, median (p90) | Agent time per arm (Sol's, rough) | Grading per arm |
|---|---|---|---|---|---|
| `none` | 3 | ≈ 17 M | $0.13 ($0.22) | ≈ 37 min | ≈ 15.5 min |
| `head` | 3 | ≈ 45 M | $0.34 ($0.48) | ≈ 54 min | ≈ 15.5 min |
| `baseline` (optional) | 3 | ≈ 45 M | $0.34 ($0.48) | ≈ 54 min | ≈ 15.5 min |
| **Total `none` + `head`** | 6 | ≈ 62 M | **$0.47 ($0.70)** | 1.5 h | 31 min → ≈ 2.1 h |
| **Total, three arms** | 9 | ≈ 106 M | **$0.81 ($1.18)** | 2.4 h | 47 min → ≈ 3.2 h |

**Sol through Pi (`PILOT_PROVIDER=openai`), as estimated before:**

**Method.** Layout B gives the agent a shell, as the published study did, so its measured Sol runs
on Longtail-SWE (`data/scores.csv` of `rhiever/superpowers-benchmark`, gpt-6.2-sol, high effort,
§ 3) are now a direct prior: plain runs for `none`, runs with a workflow skill for `head` and
`baseline`. Credits use the study's Codex rate card (50 per M uncached input, 2.5 per M cached input,
250 per M output), which is 25 × Sol's list price in Pi's catalog ($2 / $0.10 / $10 per M), so
1 credit = $0.04 of Pi's list-price equivalent. Tokens are derived from credits with the token mix
of our own measured tasks (§ 1 medians: 97.8% cache read, 1.9% uncached input, 0.3% output, about
4.1 credits per M tokens), so they are approximate. Overheads are measured by the stub run: prepare
under 1 min per arm; grading ≈ 15.5 min per arm (Lua 10 s, Julia about 14 min emulated, Clojure 1.5 min).
Usage is against the subscription, not money; Pi reports actual tokens and its list-price equivalent
per run.

| Arm | Runs | Credits per run, median (p90) | Credits per arm, median (p90) | ≈ tokens per arm | List-price equivalent per arm | Agent time per arm (median) | Grading per arm |
|---|---|---|---|---|---|---|---|
| `none` | 3 | 23.15 (39.56) | 69 (119) | ≈ 17 M | $2.78 ($4.75) | 3 × 735 s ≈ 37 min | ≈ 15.5 min |
| `head` | 3 | 61.93 (87.37) | 186 (262) | ≈ 45 M | $7.43 ($10.48) | 3 × 1 082 s ≈ 54 min | ≈ 15.5 min |
| `baseline` (optional) | 3 | 61.93 (87.37) | 186 (262) | ≈ 45 M | $7.43 ($10.48) | ≈ 54 min | ≈ 15.5 min |
| **Total `none` + `head`** | 6 | | **255 (381)** | ≈ 62 M | $10.21 ($15.23) | 1.5 h | 31 min |
| **Total, three arms** | 9 | | **441 (643)** | ≈ 106 M | $17.64 ($25.72) | 2.4 h | 47 min |

- **Wall time:** `none` + `head` ≈ 1.5 h agent + 31 min grading + 2 min prepare ≈ **2.1 h**; three
  arms ≈ 2.4 h + 47 min + 3 min ≈ **3.2 h**. Runs are sequential.
- **Ceilings:** each run stops at 60 min (6 h of agent time for two arms, 9 h for three), and the
  proxy refuses requests past 900 per arm.
- These are the same priors § 3 used for layout A, now without the no-shell discount: with a shell
  the runs should land near them rather than below.

### Start command (for the owner)

```sh
cd /Users/fockus/Apps/skill-memory-bank
bash tools/skill_benchmark/pilot/pilot.sh login   # once: paste the OpenCode Go key when Pi asks; it is stored only in ~/skill-benchmark-pilot-login
bash tools/skill_benchmark/pilot/pilot.sh run     # DeepSeek V4.1 Flash, arms none and head, then host grading and the score table
```

With the baseline arm too: `PILOT_ARMS="none baseline head" bash tools/skill_benchmark/pilot/pilot.sh run`.
Sol instead: `PILOT_PROVIDER=openai bash tools/skill_benchmark/pilot/pilot.sh login` (`/login openai`,
Sign in with ChatGPT, `/quit`), then `PILOT_PROVIDER=openai bash tools/skill_benchmark/pilot/pilot.sh run`.
Use a separate `PILOT_PI_LOGIN` per provider if both logins should be kept.
Results land in `~/skill-benchmark-pilot` as in § 3, plus `proxy.log` (one line per model call).
After the pilot, log out of the dedicated session and delete `~/skill-benchmark-pilot-login`.

### Result of the paid run (2026-12-15, DeepSeek V4.1 Flash 1017 on OpenCode Go)

Owner approved three arms on 2026-12-15 (AGR-150). Command: `PILOT_ARMS="none baseline head" pilot.sh run`.
3 tasks × 3 arms × 1 draw = 9 runs, 257 model requests, every one `200`; no refused row.

| Arm | Solved | Cost (list-price equivalent) | Agent time | Turns |
|---|---|---|---|---|
| `none` (no skill) | **0/3** | $0.185 | 26 min | 85 |
| `baseline` (skill at 4fae61d) | **2/3** | $0.197 | 26 min | 97 |
| `head` (skill after this plan) | **3/3** | $0.173 | 25 min | 75 |

Total $0.555 for the whole pilot. Per task, `head` solved every one; `none` solved none;
`baseline` failed `kuhumcst__dannet-199`, which `head` solved.

- **The skill helped, and this plan's version helped most**, on the cheapest axis too: `head` is the
  cheapest arm, with the fewest turns (75 vs 85 and 97) and the shortest time.
- **Strength of the evidence:** 3 tasks, 1 draw. 3/3 against 0/3 is Fisher's exact p = 0.1 — suggestive,
  not conclusive. It rules out the harm the article warns about on this model, and it is not a
  solve-rate measurement; that needs the ≥ 30-task run.
- **The grader discriminates:** every arm produced a 300–825-line patch, and the same verifier scored
  0 on all three `none` patches and 1 on all three `head` patches.
- **Caveat on the model:** Flash is a light model, so rules may help it where they would not help a
  strong one. The Sol arm (`PILOT_PROVIDER=openai`) is kept for exactly that comparison.
- Raw rows: `~/skill-benchmark-pilot/results.graded.jsonl`; proxy log `proxy.log` (one line per
  request, no bodies).

### Not verified yet (layout B)

- ~~**OpenCode Go behind the proxy**~~ — verified by the 2026-12-15 run: 257 requests, all `200`.
  Its plan limits remain unknown; `opencode.ai/go` advertises 43 300 requests for this model on Go.

- **The real subscription endpoint behind the proxy:** that `/v1/responses` accepts the request Pi
  builds for a non-ChatGPT base URL once the proxy strips the four fields (the stub accepts anything
  well-formed). The first real request shows it; a `400` there stops the run within seconds.
- **Token refresh against the real sign-in:** `print-bearer-token` is Pi's documented refreshing
  command, and the stub runs read a fake OAuth login through it; a real refresh was not exercised.
  (`print-api-key` refuses an OAuth login, which the first version of the proxy used; Pi's source
  showed it before any run.)
- **Docker Desktop:** the relay reaches the loopback proxy through `host.docker.internal`, verified
  on Colima only.
- **Any real agent run**, and Memory Bank's behaviour in the skill arms with a shell.
- **Measurement integrity (closed 2026-12-14):** each arm's container mounts only its own
  `agent/work/<arm>` and `agent/rows/<arm>`; `pilot.sh join` keeps a row only from its own arm's
  dir and for a patch in that arm's work dir, and refuses a linked rows file
  (`test_join_rows_keeps_only_each_arms_own_rows_and_refuses_a_planted_link`).
