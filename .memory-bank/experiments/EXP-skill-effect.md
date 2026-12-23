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
cd ~/Apps/skill-memory-bank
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

### Full task set ported and admitted (2026-12-15)

AGR-152: the full run uses the 42 tasks of `rhiever/superpowers-benchmark`, each admitted only after
its empty patch scores 0 and its reference patch 1. Ported from upstream commit
`1cc0a573e4700533eeca04646363320146aaa9bd` (`data/tasks.json`, read as data, nothing executed
outside a container).

**Ported: 30 of 42.** `tools/skill_benchmark/port_tasks.py` maps every Longtail-SWE record into
`tools/skill_benchmark/tasks.json` and fetches each statement from the task's Harbor record, refusing
any payload whose SHA-256 differs from the pinned one; all 30 matched. The pilot's 3 statements are
byte-identical to the ported ones, so `pilot/tasks.json` and `pilot/statements/` are gone: the pilot
is now the subset `PILOT_TASKS` selects from the one roster (default: the same 3 tasks).

**Not ported: the 12 SWE-bench-Live tasks.** Their published grading path is the pinned
`microsoft/SWE-bench-Live` evaluator with its RepoLaunch submodule plus the dataset's answer-data
split; it builds and drives its own containers and so cannot run inside this grader's hardened
container (`--network=none`, `--cap-drop=ALL`, read-only inputs), and its empty control needs a
procedure of its own. Writing a replacement grader would no longer measure the published task
(AGR-152's admission rule), so the 12 are excluded rather than approximated. Porting them later is a
task of its own: an evaluator venv, `pyarrow`, a parquet download and a second trust boundary.

**Admission run.** `PILOT_RUN=admit PILOT_TASKS=all PILOT_JOBS=2 pilot.sh grade-admit` — both
controls per task on one image pull, a worker pool, the verdict of each task written to
`$PILOT_OUT/controls/admit.json` as it lands (`PILOT_RESUME=1` continues an interrupted sweep).

**Cost and time of the full run** (AGR-152: arms `none` + `baseline` + `head`, 1 draw), from the
pilot's measured per-run figures — $0.0617 / 8.7 min for a `none` run, $0.0657 / 8.7 min for
`baseline`, $0.0577 / 8.3 min for `head`, 28.6 model requests per run:

| | Per task (3 arms) | **18 runnable (the plan)** | 30 tasks (the roster) |
|---|---|---|---|
| Agent runs | 3 | **54** | 90 |
| List-price equivalent | $0.185 | **$3.33** | $5.55 |
| Model requests | ≈ 86 | ≈ 1 545 (515 per arm) | ≈ 2 570 (860 per arm) |
| Agent wall time, 1 shard | 25.7 min | **7.7 h** | 12.8 h |
| Agent wall time, 2 shards | — | 3.9 h | 6.4 h |
| Patches to grade | 3 | 54 → 2.0 h (**1.0 h on 2 workers**) | 90 → 3.3 h (1.7 h on 2 workers) |
| Ceiling (`--deadline-sec` 3600) | 3 h | 54 h | 90 h |

**Grading is no longer the expensive half — Rosetta made it cheap.** Measured from the admission
sweep's own artifacts (`console.log` created to `reward.txt` written, 60 patches under Rosetta
against 50 under QEMU):

| Backend | Median per patch | Mean | Slowest | 57 patches |
|---|---|---|---|---|
| QEMU | 4.4 min | 15.2 min | 82.7 min (hit the 1 h timeout) | ≈ 13.7 h |
| **Rosetta** | **1.5 min** | **2.8 min** | 14.3 min | **2.5 h** |

The paid run's patches resemble the reference patch (they change source), and across the admitted
tasks a Rosetta reference control took a median of 1.6 min and a mean of 2.2 min, so 54 patches are
≈ 2.0 h of container time, ≈ 1.0 h on two workers. The whole run on one shard is therefore
**≈ 8.7 h**, on two shards **≈ 4.9 h**.

- **The third arm is a third of the total.** On the 18 runnable tasks it adds $1.18 and 2.6 h over a
  two-arm plan, and it buys the one comparison two
  arms cannot make — whether this plan's skill beats the skill at `4fae61d`, which is the only
  place the pilot saw a difference (`baseline` 2/3 against `head` 3/3).
- **Cost stays the easy part.** Even the full 30 would be $5.55 — exactly 10× the paid pilot's
  $0.555 for 10× the tasks on the same three arms. The real limit is OpenCode Go's plan allowance,
  not money.
- **Grading is now the larger half:** 3 patches per task instead of 2, and ~9 min each on this host.
- **Request cap.** `pilot.sh` sizes `PILOT_MAX_REQUESTS` as 300 × the tasks the run selects, per arm
  (9 000 for the whole roster against ~860 actually spent). The old fixed 900 would have cut each
  30-task arm short around its 29th task — a silently truncated measurement.

**How much of this can run at once on this host.** Colima is the ceiling: 6 vCPU, 12 GiB, 100 GB
disk. One agent container asks for `--cpus=4` and `--memory=8g`, and one grader for `--cpus=2` and
`--memory=8g`, so the honest numbers are:

- **One run at a time is the safe configuration.** Its three arms are sequential by design
  (`run_arms` loops them), so a 30-task run is 12.8 h of agent time plus 6.8 h of grading.
- **Two shards are the practical maximum**, and they already oversubscribe: 2 × 4 = 8 vCPU of 6 and
  2 × 8 = 16 GiB of 12. Memory is a cap rather than a reservation and Pi itself uses ~1–2 GiB, so
  two hold; a third shard competes with the owner's own containers. Beyond two, give the VM more
  cores and memory rather than adding shards.
- **Do not overlap an agent phase with grading.** `pilot.sh run` grades only after its arms finish,
  but two parallel shards can land one shard's grading on top of another's agent phase; that is the
  configuration most likely to produce a timing-flaky verdict.
- **Each shard writes its own `results.graded.jsonl`.** Join them before scoring:
  `cat ~/skill-benchmark-pilot/full*/results.graded.jsonl > all.jsonl && run.py score all.jsonl`.

**Start command for the full run** (after admission, three arms, 1 draw):

```sh
cd ~/Apps/skill-memory-bank
bash tools/skill_benchmark/pilot/pilot.sh login            # once, if the dedicated login is gone
PILOT_RUN=full PILOT_ARMS="none baseline head" \
  PILOT_TASKS="$(PILOT_RUN=admitrosetta bash tools/skill_benchmark/pilot/pilot.sh admitted)" \
  bash tools/skill_benchmark/pilot/pilot.sh run            # USES THE SUBSCRIPTION
```

Two shards side by side (each its own output dir, network and relay), then one score over both:

```sh
ids="$(PILOT_RUN=admitrosetta bash tools/skill_benchmark/pilot/pilot.sh admitted)"
for n in 1 2; do
  PILOT_RUN="full$n" PILOT_SHARD="$n/2" PILOT_ARMS="none baseline head" PILOT_TASKS="$ids" \
    bash tools/skill_benchmark/pilot/pilot.sh run &
done; wait
cat ~/skill-benchmark-pilot/full*/results.graded.jsonl > /tmp/all.jsonl
python3 tools/skill_benchmark/run.py score /tmp/all.jsonl
```

`PILOT_TASKS=all` would include any task the controls rejected, so the run is started from
`pilot.sh admitted`, which reads the ids out of the admission record, not with `all`.

**Grading, not the network, is the second half of the run.** A 2 GB task image lands in ~70 s, so
pulls are noise; the verifiers are the cost. The admission sweep ran on `vmType: vz` with
`rosetta: false`, so every `linux/amd64` verifier went through QEMU user-mode emulation on 6 vCPUs
shared with the operator's other containers: ~9 min per patch with 2 workers, in line with the pilot
(Lua 10 s, Clojure 1.5 min, Julia 14 min). Sixty control patches were therefore ≈ 4.5 h with 2
workers. **Rosetta has since been turned on** (AGR-153, 2026-12-15 08:14: `rosetta: true`, the
`rosetta` binfmt handler enabled and `qemu-x86_64` disabled), so the per-patch figure above is the
QEMU baseline and the re-run measures the new one.

- **Ceiling.** The verifier's own `timeout 3600` caps a patch at 1 h, so a task whose suite hangs
  costs 2 h for its two controls.
- **What caps `--jobs` moved.** Task images are 1.6–6.3 GB and `admit` drops each one again after
  grading it, but `--jobs` of them are in flight at once; with ~19 GB free, four workers took the
  Docker VM down to 7 GB, close enough to breaking the operator's other containers that the sweep
  went back to two. After the build cache was cleared there is ~36 GB free, so disk is no longer the
  limit — the 12 GiB of VM memory against `--memory=8g` per grader is, and whether to raise it is
  the owner's call.
- **An admission is only valid on the backend it was measured on, and the grader now enforces it.**
  Every verdict stores its `backend`, and a sweep refuses to add verdicts to a record measured on
  another one, to add labelled verdicts to an unlabelled record, or — with or without `--resume` —
  to overwrite another backend's record wholesale. `PILOT_BACKEND` sets the label
  and `PILOT_ASSUME_BACKEND` adopts a record written before the label existed; neither is guessed
  from the host, because a wrong label is worse than none. The `flexichains.jl-229` episode is the
  mistake this prevents, in miniature: a QEMU result "confirmed" by a Rosetta one.
- **A rejection from a parallel sweep is not final.** Workers compete for the emulated CPU and some
  acceptance suites are timing-sensitive, so every rejection is re-checked with `PILOT_JOBS=1`
  before it is recorded (README § Admission). Each control keeps `console.log`, the verifier's
  `report.json` and `applied-paths.txt`, so a 0 can be read rather than guessed at.

**What the ported roster does not make comparable.** Three limits on reading the full run's numbers,
none of which the arms differ in:

- The run covers 30 of upstream's 42 tasks, minus whatever the controls reject, so its solve rate is
  not upstream's 42-task figure. The comparison that holds is arm against arm on the same tasks.
- The 11 rejections are not spread evenly across languages: every Elixir and Erlang task is out and
  four of five Julia tasks, so the set leans towards F# (8 of 19). A per-language reading of the
  result is not available; a per-task one is, and admission records the reason for each.
- The agent container carries `bash, git, jq, node, python3` and nothing else, so for most of these
  ten languages the agent cannot build or test the repository and edits blind. Both arms are equally
  blind, which keeps the comparison fair, but the absolute solve rate is below what the published
  study measured, where the coder worked from the task's own image. The pilot's `head` arm still
  solved 3/3 that way.

### The admitted set: 18 of 30, measured under Rosetta

**Authoritative record:** `~/skill-benchmark-pilot/admitrosetta/controls/admit.json` — 30 verdicts,
19 admitted under Rosetta, of which **18 are runnable**: `phranck__tuikit-53` passed both controls
and is out anyway, because `github.com/phranck/tuikit` no longer exists and the agent cannot clone
the base tree. Admission now asks the remote before grading (below), so that cannot recur silently.
Every one of the other 18 base commits was confirmed present. The QEMU record under `PILOT_RUN=admit` is the
backend's history and is never merged into it; `grade.py` refuses to put two backends in one record.
The ids come out of the record, not out of this document:

```sh
PILOT_RUN=admitrosetta bash tools/skill_benchmark/pilot/pilot.sh admitted
```

| Admitted | | Admitted | | Rejected | Why |
|---|---|---|---|---|---|
| ~~`phranck__tuikit-53`~~ | Swift | `almartin82__njschooldata-278` | R | `agentjido__jido-153` | Elixir: `mix compile` segfaults |
| `jeong-sik__masc-4997` | OCaml | `pharmaverse__admiraldev-548` | R | `agentjido__req_llm-887` | Elixir: 0/147 required tests |
| `jeong-sik__masc-1250` | OCaml | `ohdsi__cohortconstructor-696` | R | `agentjido__req_llm-543` | Elixir: 0/159 required tests |
| `brandonchinn178__kdl-hs-20` | Haskell | `sudo-tee__opencode.nvim-367` | Lua | `agentjido__req_llm-898` | Elixir: 0/459 required tests |
| `frank-fs__frank-179` | F# | `coder__claudecode.nvim-290` | Lua | `jvoegele__bond-48` | Elixir: segfaults |
| `scottarbeit__grace-173` | F# | `kuhumcst__dannet-199` | Clojure | `tv-labs__lua-285` | Elixir: 0/84 required tests |
| `scottarbeit__grace-136` | F# | `ark-ecs__ark.jl-625` | Julia | `widgrensit__asobi-259` | Erlang: 5/42 required tests |
| `scottarbeit__grace-800` | F# | | | `mit-lae__idealgasthermo.jl-11` | Julia: needs `StaticArrays`, absent offline |
| `fsprojects__fsharp.control.taskseq-380` | F# | | | `tulipaenergy__tulipaenergymodel.jl-1653` | Julia: the build needs network |
| `neftedollar__fslangmcp-202` | F# | | | `garrekstemo__transfermatrix.jl-111` | Julia: the build needs network |
| `razzmatazz__csharp-language-server-346` | F# | | | `penelopeysm__flexichains.jl-229` | Julia: fails to precompile under Rosetta |
| `tw0po1nt__fshttp.studio-111` | F# | | | | |

By language, of the 18 that run: **F# 8/8, R 3/3, Lua 2/2, OCaml 2/2, Clojure 1/1, Haskell 1/1,
Julia 1/5, Swift 0/1** (admitted but unrunnable), **Elixir 0/6, Erlang 0/1.**

**Admission did not prove a task was runnable, and now it does.** A control is graded inside the
pinned image, where the sources already are; the agent instead clones the public repository in
`--phase prepare`. `phranck__tuikit-53` scored 0 and 1 like any admitted task and then failed the
paid run's first `git fetch` with `Repository not found`. Two fixes, both tested:

- **Admission asks the remote first.** `git ls-remote` on the task's repository, before any image is
  pulled: an unreachable source is recorded as `source: unreachable: …`, not admitted, and not
  graded. It is not treated as a proven verdict — the repository may come back — so the next sweep
  asks again rather than carrying a stale rejection
  (`test_an_unreachable_source_is_not_admitted_and_is_not_graded`,
  `test_an_unreachable_source_is_asked_again_on_the_next_sweep`).
- **`prepare` survives a task it cannot seed.** It prints `UNSEEDABLE <task>`, leaves the task out,
  and the agent phase skips whatever has no seed; the run stops only if nothing could be seeded.
  One dead link used to cost a restart of every arm — the price of this one was a full restart of
  the paid run (`test_prepare_leaves_out_a_task_whose_repository_is_gone`,
  `test_the_agent_phase_skips_a_task_that_was_never_seeded`).

**Under Rosetta only two things fail, and neither is the emulator.** The BEAM virtual machine
segfaults whatever the backend, and four Julia tasks fall over — three because the grader denies
them the network their build wants, one (`flexichains.jl-229`) because Rosetta itself cannot
precompile its packages. Everything QEMU killed with a compiler crash came back, without a single
exception: all eight F#, Swift, the second OCaml task, Haskell.

**That is the finding of the admission phase.** Under QEMU the host backend was the dominant
variable of admission — it decided 11 of 30 tasks on its own, and it decided them by crashing
compilers rather than by anything about the task. Under Rosetta the task is the variable again:
what fails now fails for a reason the task carries (a VM that segfaults, a dependency that is not
in the image). A control therefore measures the backend as much as the task, in both directions, and
a verdict is only meaningful with its backend attached — which is why `grade.py` now stores it and
refuses to mix two.

**QEMU baseline, 2026-12-15 — all 30 decided: 9 admitted, 21 rejected.** Each task's two controls,
`empty` must be 0 and `reference` 1. Record: `~/skill-benchmark-pilot/admit/controls/admit.json`
(`pilot.sh admitted` reads the ids out of it), now labelled `backend: qemu` so a Rosetta sweep
cannot overwrite it. The authoritative record for the set is the Rosetta one under
`PILOT_RUN=admitrosetta`, covering all 30; this one stays as the backend's history and is never
merged into it.

| Admitted under QEMU | Language | | Rejected under QEMU | Language | Why |
|---|---|---|---|---|---|
| `almartin82__njschooldata-278` | R | | `agentjido__jido-153` | Elixir | `mix compile` segfaults (139) |
| `pharmaverse__admiraldev-548` | R | | `jvoegele__bond-48` | Elixir | same segfault (139) |
| `ohdsi__cohortconstructor-696` | R | | `tv-labs__lua-285` | Elixir | 0/84 required tests |
| `jeong-sik__masc-1250` | OCaml | | `agentjido__req_llm-887` | Elixir | 0/147 required tests |
| `sudo-tee__opencode.nvim-367` | Lua | | `agentjido__req_llm-543` | Elixir | 0/159 required tests |
| `coder__claudecode.nvim-290` | Lua | | `agentjido__req_llm-898` | Elixir | 0/459 required tests |
| `kuhumcst__dannet-199` | Clojure | | `widgrensit__asobi-259` | Erlang | 5/42 required tests |
| `ark-ecs__ark.jl-625` | Julia | | `frank-fs__frank-179` | F# | `dotnet build` aborts (134) |
| `penelopeysm__flexichains.jl-229` | Julia | | `neftedollar__fslangmcp-202` | F# | same abort (134) |
| | | | `fsprojects__fsharp.control.taskseq-380` | F# | same abort (134) |
| | | | `razzmatazz__csharp-language-server-346` | F# | same abort (134) |
| | | | `tw0po1nt__fshttp.studio-111` | F# | same abort (134) |
| | | | `scottarbeit__grace-136` | F# | same abort (134) |
| | | | `scottarbeit__grace-800` | F# | same abort (134) |
| | | | `scottarbeit__grace-173` | F# | 0/266 required tests |
| | | | `phranck__tuikit-53` | Swift | the compiler takes SIGILL |
| | | | `jeong-sik__masc-4997` | OCaml | `gcc: internal compiler error` |
| | | | `brandonchinn178__kdl-hs-20` | Haskell | `cabal build` killed at the suite's 8 GB cap (137); the serial re-check confirmed the symptom, **not the cause** — see below |
| | | | `mit-lae__idealgasthermo.jl-11` | Julia | needs `StaticArrays`, absent offline |
| | | | `tulipaenergy__tulipaenergymodel.jl-1653` | Julia | the build needs network (`--network=none`) |
| | | | `garrekstemo__transfermatrix.jl-111` | Julia | the build needs network (`--network=none`) |

By language under QEMU: R 3/3, Lua 2/2, Clojure 1/1, Julia 2/5, OCaml 1/2 admitted; Elixir 0/6,
Erlang 0/1, F# 0/8, Swift 0/1, Haskell 0/1.

**Rosetta re-graded 22 tasks — the 21 QEMU rejections plus `flexichains.jl-229` — and 11 of them
came out admitted.** Back: Swift `tuikit-53`, OCaml `masc-4997`, Haskell `kdl-hs-20` and all eight
F# tasks — the manifest labels `razzmatazz__csharp-language-server-346` F# whatever its repository
name says. Every toolchain whose QEMU failure was a crash came back; 1 + 1 + 1 + 8 = 11.
Still rejected: the seven BEAM tasks (six Elixir, one Erlang) and four Julia tasks — three for
offline dependencies the grader cannot fetch, and `flexichains.jl-229`, which fails to precompile
under Rosetta although it passed under QEMU.

**Rosetta changes the set in both directions**, which is exactly why a verdict now carries its
backend: it returns the crashes and it takes `flexichains.jl-229` away, independently re-graded in a
clean directory on the right backend. The 9 QEMU admissions were then re-taken under Rosetta —
8 actually graded, `flexichains.jl-229` already having its Rosetta verdict — and all 8 passed, so
the set landed at the ceiling of 19. The authoritative composition is the section above.

- **Every rejection is the host, not the task.** `applied-paths.txt` shows each gold patch applying
  in full, so nothing was rejected because the grader stripped its fix. The causes are QEMU (BEAM
  segfaults, .NET aborts, Swift SIGILL, a gcc ICE, and a GHC build killed for memory) and two
  offline-dependency failures the pilot had already found.
- **A confirmed symptom is not a confirmed cause.** `kdl-hs-20` was recorded as hitting the suite's
  own 8 GB cap, and a same-backend serial re-check reproduced the kill — but it is admitted under
  Rosetta at the same 8 GB, so what exhausted the cap was QEMU's own memory overhead, not the
  task's build. The re-check proved the task really did die; it could not say why, and the write-up
  named a cause it had not measured. Same shape as the `flexichains` mistake: the evidence was read
  one step further than it went.
- **Language is not the unit.** `masc-1250` (OCaml) is admitted and `masc-4997` (OCaml) rejected,
  `ark.jl-625` (Julia) admitted and three other Julia tasks rejected. Admission stays per task.
- **The port is faithful.** All three pilot tasks reproduce their admission through the new roster
  and grader, and both candidates the pilot rejected reproduce their rejection.

**Integrity note — one verdict was recorded against its own evidence, and the record has been
rebuilt.** For `penelopeysm__flexichains.jl-229` the record said `reference=0` while the control's
own `reward.txt`, `exit.txt` and `report.json` beside it said reward 1, `resolved: true`,
`passed 13/13 required tests`. What happened, from the timestamps:

- **07:15:39** — a grading of that reference control wrote reward 1 into `admit/controls/`, under
  QEMU. Two grader processes were sharing that one `$PILOT_OUT` (a sweep was restarted under the
  same `PILOT_RUN` before the previous one had actually exited), and controls write their verdict
  and their evidence into the same `controls/<task>` directory. One process recorded 0, the other
  wrote the files, and the record and the files beside it then described different runs.
- **08:14:27** — `rosetta: true` (AGR-153); the VM restarted.
- **08:24:46** — the "serial re-check" scored 0 with Julia precompile failures. **It ran ten minutes
  after the backend changed, so it confirmed nothing**: it measured Rosetta against a QEMU result.
  Calling it a confirmation was an error in this write-up, now corrected.

The record was rebuilt from the artifacts on disk, task by task, preferring the admission run's own
`controls/`: 25 verdicts came from `admit/`, 5 from `admit2/` (seeded across output directories
during the consolidation — their evidence still lives there, which is what a disk cross-check of
`admit/` alone will flag). Exactly one task had conflicting artifacts, the one above; `admit/` wins,
so it is admitted on its QEMU evidence and the `admitrosetta` re-run settles it independently.
Admitted is 9, not 8.

Four fixes came out of it, all tested:

- **One grader owns one output directory.** `grade.py` takes an exclusive `flock` on it for the life
  of the process and refuses to start if another grader holds it
  (`test_two_graders_cannot_share_one_output_dir`).
- **One stored answer.** The admitted-id list is no longer a second file; it is read back out of the
  record (`grade.py ids`, `pilot.sh admitted`). Two files holding the same answer cannot be replaced
  in one step, so a reader between the two writes saw them disagree — which is how a run printed one
  count while the list beside it held another. A test that hammered the old pair from a reader
  thread caught that window, and it is what retired the file
  (`test_the_admitted_ids_are_read_back_out_of_the_record`).
- **The record is replaced atomically** (temp file + `os.replace`), so no reader parses a
  half-written snapshot (`test_a_reader_during_the_sweep_never_sees_a_half_written_record`).
- **`--resume` no longer carries over a control that scored neither 0 nor 1.** The first re-check of
  this task returned `error` because the Docker daemon was briefly unreachable across the Rosetta
  restart; a resume would have frozen that infrastructure failure into the record as a decided
  verdict (`test_resume_does_not_carry_over_a_control_that_never_scored`).

Twenty-four verdicts across eight concurrent workers now land without loss, and the count a run
prints is the list it wrote rather than a second derivation of it
(`test_concurrent_workers_lose_no_verdict_and_leave_the_pair_agreeing`).

- **18 tasks can show a moderate effect, not only a landslide.** At 18 tasks with 1 draw, 4/18
  against 11/18 is Fisher's exact p ≈ 0.04 and 2/18 against 8/18 is p ≈ 0.05, so a difference of the
  size the pilot hinted at would register. It is still 18 of AGR-152's 42, and the 12 tasks that are
  out are recorded with their reasons rather than dropped; one draw also means a task that flips on
  rerun counts as a whole task. A second draw would double the cost to $6.66 and is the obvious next
  lever if the first run lands ambiguous.
