# Skill benchmark

`run.py` measures what the Memory Bank skill changes on coding tasks with machine checks: solve
rate, cost and wall time per task, for three arms on one model.

| Arm | What the agent sees |
|---|---|
| `none` | no skill |
| `baseline` | the skill exported at `--baseline-ref` (`git archive`) and installed with `install.sh` |
| `head` | the same at `--head-ref` (default `HEAD`) |

Each arm gets its own throwaway `HOME` and `CLAUDE_CONFIG_DIR` under `--work-root`, so nothing from
the operator's `~/.claude` (skills, hooks, memory, settings) reaches the agent. Because the config dir
is empty, authenticate with `ANTHROPIC_API_KEY` in the environment. `--backend pi` runs Pi
instead, with no credential at all: its provider points at a host model proxy (see Pilot).

A task is **solved only when every required check ran and exited 0**. A check that timed out or
never ran counts as failed, and a task with no required check is never solved.

## Isolation, permissions and cost

Task repositories and issue statements are third-party input: the agent reads them and runs their
code. The runner therefore:

- **requires a declared sandbox.** A real `run` exits non-zero unless `--sandbox container` or
  `--sandbox vm` states that it runs inside a disposable container or VM, with no access to the
  operator's files, credentials or network beyond the model API. The flag is a declaration; the
  runner does not build the sandbox for you. `--dry-run` prints the commands and runs nothing, and
  needs no sandbox.
- **never bypasses permissions.** The agent runs `claude -p` with the task checkout as cwd and an
  explicit `--allowedTools` list: `Read, Edit, Write, Glob, Grep`, plus `Bash(<prefix>:*)` only for
  the command prefixes the task declares in `bash_allow` (for example `pytest`). Other tools are
  refused.
- **passes a minimal environment.** The agent gets `PATH`, the arm's throwaway `HOME` and
  `CLAUDE_CONFIG_DIR`, and `ANTHROPIC_API_KEY` if it is set, and nothing else from the host. Task
  setup and checks get the same environment without the API key.
- **asks for consent to spend.** `run` also needs `--yes`. `--budget-usd` (default 10) caps each agent
  run, and `--deadline-sec` (default 3600) stops it.

Price a plan before running it; `estimate` makes no model calls:

```sh
python3 tools/skill_benchmark/run.py estimate --tasks 3 --draws 1 --arms none,baseline,head
python3 tools/skill_benchmark/run.py estimate --tasks 30 --draws 1 --arms none,baseline,head \
  --cost-none 0.0617 --cost-skill 0.0617 --sec-none 520 --sec-skill 510   # the pilot's measured figures
```

## Running

```sh
python3 tools/skill_benchmark/run.py run --tasks tasks.json --arm none --model <model-id> \
  --out results.jsonl --dry-run                      # check the commands first
python3 tools/skill_benchmark/run.py run --tasks tasks.json --arm none --model <model-id> \
  --out results.jsonl --draws 2 --sandbox container --yes
python3 tools/skill_benchmark/run.py run --tasks tasks.json --arm baseline \
  --baseline-ref <commit> --model <model-id> --out results.jsonl --draws 2 --sandbox container --yes
python3 tools/skill_benchmark/run.py score results.jsonl
```

Each run appends one JSON line: task, arm, draw, model, `solved`, per-check exit codes, `wall_sec`,
`cost_usd` (from `claude -p --output-format json`), turns, and the path of the saved patch.
`score` prints, per arm, the solve rate, median cost, median wall time and the spread of the
solve rate across draws. The agent transcripts stay in the arm's config dir, so
`scripts/mb-effort-report.sh` can split their time into phases.

## Task file

```json
{
  "tasks": [
    {
      "id": "<owner>__<repo>-<issue>",
      "repo": "https://github.com/<owner>/<repo>.git",
      "base_commit": "<sha>",
      "statement": "statements/<id>.md",
      "setup": ["<optional shell command run in the clone before the agent>"],
      "bash_allow": ["pytest"],
      "checks": [
        {"name": "acceptance", "cmd": "<grader command>", "required": true, "timeout": 1800}
      ]
    }
  ]
}
```

`repo` and `statement` may be paths relative to the task file. `bash_allow` lists the shell command
prefixes the agent may run (default: none, so no Bash). The agent gets the base tree as a fresh
one-commit repository: no remote, and no later commit that could hold the answer. A check without
`cmd` is graded outside the agent's machine (see Pilot) and counts as failed until then; its task
then carries a `grader` block (suite, pinned image, workdir, Harbor revision, statement digest).
In a check command, `{workdir}` is the clone, `{patch}` the saved diff against `base_commit`, and
`{task}` the task id.

`--only a,b` runs the named tasks and `--shard I/N` every Nth task starting at I, so one arm of a
long run splits across several machines or several sequential runs. Both also exist on
`pilot/grade.py` (`--only`), which additionally takes `--jobs N` (patches graded at a time).

## Task source

The public [`rhiever/superpowers-benchmark`](https://github.com/rhiever/superpowers-benchmark)
pins 42 tasks in `data/tasks.json`: 30 Longtail-SWE and 12 SWE-bench-Live. `port_tasks.py` maps the
30 Longtail-SWE records into `tasks.json` and fetches each statement from the task's Harbor record,
refusing a payload whose SHA-256 differs from the one the manifest pins:

```sh
git clone --depth 1 https://github.com/rhiever/superpowers-benchmark.git /tmp/sb   # outside this tree
python3 tools/skill_benchmark/port_tasks.py --manifest /tmp/sb/data/tasks.json --commit <sha>
```

`tasks.json` records the upstream commit it was ported from. The upstream repository is read as
data; nothing in it is executed outside a container.

**The 12 SWE-bench-Live tasks are not ported.** Grading them needs the pinned
`microsoft/SWE-bench-Live` evaluator with its RepoLaunch submodule and the answer-data split of the
dataset, which builds and drives its own containers; this repository implements only the
Longtail-SWE verifier, and substituting another grader would not measure the published task. A task
in the roster that no grader here can score would only invite paid agent runs whose result cannot be
scored, so the roster holds the 30 that can be graded.

## Admission

A task is trusted only once its own grading path is proven on this host **and its source can still
be fetched**: `git ls-remote` must answer for the repository, the empty patch must score 0 and the
task's published reference patch must score 1. The remote is asked first and costs a second: a
control is graded inside the pinned image, where the sources already are, but the agent clones the
public repository in `--phase prepare`, so a task whose repository has been deleted passes both
controls and then kills the run. An unreachable source is not a proven verdict — the repository may
come back — so it is asked again on the next sweep rather than carried over. One grader owns one output directory: it
takes an exclusive `flock` on it and refuses to start if another grader holds it, because controls
write their verdict and their evidence into the same `controls/<task>` directory and two graders
there can record a reward that disagrees with the log beside it. `grade.py admit` runs both controls per
task on one image pull, grades `--jobs` tasks at a time, replaces
`$PILOT_OUT/controls/admit.json` with the whole snapshot after each verdict (one atomic step, so a
reader never catches it half-written), and exits non-zero if any task failed either control:

```sh
PILOT_RUN=admit PILOT_TASKS=all PILOT_JOBS=2 bash tools/skill_benchmark/pilot/pilot.sh grade-admit
PILOT_RUN=admit PILOT_TASKS=all PILOT_RESUME=1 bash .../pilot.sh grade-admit   # continue, keeping verdicts
```

**A verdict belongs to the backend that measured it.** `PILOT_BACKEND` (`rosetta`, `qemu`,
`native`) is stored with every verdict, and a record never holds two: a sweep stops if it would add
verdicts to a record measured on another backend, if it would add labelled verdicts to an unlabelled
record, or — `--resume` or not — if it would overwrite another backend's record wholesale, which
would destroy it just as quietly as merging it. `PILOT_ASSUME_BACKEND` declares what an older record's unlabelled
verdicts were measured on. Neither is guessed from the host: a wrong label is worse than none.
A control measures the backend as much as the task, in both directions — Swift `tuikit-53` is
rejected under QEMU and admitted under Rosetta, Julia `flexichains.jl-229` the other way round — so
**re-run the controls after any host change and keep the sets apart.**

Each verdict is written to the record as it lands, so `PILOT_RESUME=1` continues an interrupted
sweep instead of regrading what is already proven. The record is the only stored answer: the
admitted ids are read back out of it, never kept in a second file that could disagree with it.

```sh
PILOT_RUN=admitrosetta bash tools/skill_benchmark/pilot/pilot.sh admitted   # every admitted id
PILOT_RUN=full PILOT_ARMS="none baseline head" \
  PILOT_TASKS="$(PILOT_RUN=admitrosetta bash tools/skill_benchmark/pilot/pilot.sh admitted)" \
  bash tools/skill_benchmark/pilot/pilot.sh run
```

`admitted` prints the whole record and ignores `PILOT_TASKS` on purpose; `grade.py ids` refuses
`--only` outright. It used to intersect the record with the selected tasks, so the command above
quietly resolved to the three pilot ids and would have run the benchmark on three tasks while
reporting that it took the list from the authoritative record.

Each task image is ~2.3 GB under amd64 emulation, so `admit` drops an image again after grading it
unless the host already had it or `--keep-images` is passed; `--jobs` needs roughly 3 GB of free
image space per worker — on a 100 GB Docker VM with other images already on it, that is what caps
the pool, not the CPU. Three R images carry no `python3`: the grader downloads
the standalone CPython the manifest pins, checks its digest and mounts it read-only at
`/opt/benchmark/py`. The one Swift task also excludes the acceptance fixtures the suite excludes.
`grade-empty` and `grade-reference` still run one control on its own, for re-checking a single task
(`--only <id>`); neither drops an image, so the re-check of the other control does not pull it again.

On this arm64 host the roster came out **19 admitted of 30 under Rosetta** (`rosetta: true`,
AGR-153), of which **18 run**: F# 8/8, R 3/3, Lua 2/2, OCaml 2/2, Clojure 1/1, Haskell 1/1,
Julia 1/5, Elixir 0/6, Erlang 0/1, and Swift 1/1 admitted but unrunnable — `phranck/tuikit` has been
deleted from GitHub, so the agent cannot clone its base tree. Only two things fail the controls
there: the BEAM virtual machine, which segfaults on either backend, and four Julia tasks, three of
which need the network the grader denies them.

The same roster came out **9 admitted of 30 under QEMU**, and the 11 extra rejections were compiler
crashes (`dotnet build` aborting on every F# task, the Swift compiler taking SIGILL, a gcc internal
compiler error, a GHC build killed for memory) — every one of them came back under Rosetta. Under
QEMU the backend decided admission more often than the task did; under Rosetta the task decides
again. The two records are kept apart, never merged.
`.memory-bank/experiments/EXP-skill-effect.md` § 4 carries both tables.

**`prepare` survives a task it cannot seed.** It reports `UNSEEDABLE <task>` and leaves it out
instead of ending the run, the agent phase skips what has no seed, and the run stops only if no task
could be seeded at all. Every arm skips the same tasks, so the comparison stays on the ones that ran.

A task whose controls do not come out 0 and 1 **on this host** is not necessarily a broken task: the
images are `linux/amd64` and emulated on an arm64 host, and several toolchains (notably BEAM) crash
there. Such a task is excluded from the run and the reason recorded, not substituted.

**Confirm a rejection serially.** Workers compete for the emulated CPU, and some acceptance suites
are timing-sensitive, so a parallel sweep can fail a task that passes on its own. Re-check every
rejection with one worker before recording it:

```sh
PILOT_RUN=recheck PILOT_JOBS=1 PILOT_TASKS="<the rejected ids>" bash .../pilot.sh grade-admit
```

Each control keeps `console.log`, the verifier's `report.json` (which required tests passed) and
`applied-paths.txt` (which of the patch's files the exclusion rules let through) next to its
`reward.txt`, so a 0 can be read rather than guessed at.

## Pilot

`pilot/` drives the benchmark: Pi with DeepSeek V4.1 Flash on OpenCode Go by default (AGR-150; Sol
via `PILOT_PROVIDER=openai`), layout B (AGR-144), 1 draw, arms `none` and `head`, optionally
`baseline` (`PILOT_ARMS="none baseline head"`). By default it runs the 3-task pilot subset of
`tasks.json` — Lua `coder__claudecode.nvim-290`, Julia `ark-ecs__ark.jl-625` and Clojure
`kuhumcst__dannet-199`, one task per language; `PILOT_TASKS=all` runs the whole admitted roster and
`PILOT_TASKS="<ids>"` any subset of it. Every run is named: `PILOT_RUN` scopes the output directory,
the internal network and the relay container, so shards and arms can run side by side —

```sh
PILOT_RUN=s1 PILOT_SHARD=1/4 PILOT_TASKS=all pilot.sh run    # & the same with s2 2/4, s3 3/4, s4 4/4
```

`PILOT_SHARD=I/N` gives this run every Nth task, `PILOT_JOBS` sets how many patches are graded at a
time (default 4). An arm is sequential inside a run, so parallelism comes from shards; each shard
writes its own `results.graded.jsonl`, so `cat` them together before `run.py score`. On a 6-vCPU /
12-GiB Docker VM two shards are the practical maximum — one agent container alone asks for
`--cpus=4` and `--memory=8g`.

The two candidates the pilot had to replace — Julia `idealgasthermo.jl-11` (the fix needs a package
that cannot be installed offline) and Elixir `lua-285` (its dependencies do not compile under amd64
emulation) — are in the roster now and the admission sweep rejects them for the same reasons.

- **Backend.** `run.py --backend pi` runs `pi --mode json -p` (the `team.tiers.pi_command`
  invocation) with the arm's own `--agent-dir` and the tools `read, bash, edit, write, grep, find, ls`.
  - The `none` arm loads no extensions, skills or prompt templates.
  - The skill arms get Memory Bank from `install.sh --clients pi --with-extensions=pi`, plus its
    read-only graph tools; `head` is the working tree as `pilot.sh` builds it, `baseline` the skill at
    `BASELINE_REF` (`4fae61d`). No delegation (`Agent`): the `none` arm cannot have it.
  - Pi's reported cost is a list-price equivalent, not a charge.
- **Agent container** (`pilot/Dockerfile`): Debian with node, Pi 1.10.0, python3, git, the runner,
  `tasks.json` with `statements/`, and the skill at both refs. Non-root, all capabilities dropped, no host variable, only
  its own arm's `$PILOT_OUT/agent/work/<arm>` and `agent/rows/<arm>` mounted; the host joins
  each arm's own rows into `agent/results.jsonl`. `NODE_PATH` lets the pinned Tintin package find Pi's peer modules.
- **Grading** (`pilot/grade.py`) is a separate step on the host, after the agent container has exited.
  - Each saved patch is applied to the task's pinned `linux/amd64` image (emulated on arm64) with
    `--network=none` and no capabilities, and the task's published verifier runs there.
  - The verifier files are fetched from the task's Harbor record into `$PILOT_OUT/fixtures`, outside
    the agent's mount (`$PILOT_OUT/agent`).
  - `results.jsonl` and the patches are untrusted input: rows with an unknown arm or task, or a
    non-integer draw, are refused and count as unsolved; a patch must resolve inside
    `$PILOT_OUT/agent/work`, with no symlink on its path, and is read with `O_NOFOLLOW`.
  - Patches are graded `--jobs` at a time; the fixtures and the pinned runtime are fetched before
    the pool starts, so no two workers race on one cache entry.
- **Driver** (`pilot/pilot.sh`): `login` once (OpenCode Go: Pi asks for the key; Sol: `/login openai`), then `build`, `dry-run`, `stub-run`, `isolation-check`,
  `grade-empty`, `grade-reference` and `grade-admit` make no model call. `run` uses the subscription.
  `$PILOT_OUT` defaults to `~/skill-benchmark-pilot/$PILOT_RUN`; it must be under `$HOME` for the
  Docker VM to mount it.

### Layout B: shell in the sandbox, credential on the host

```
agent container (Pi + bash, no credential) --internal network--> relay container (TCP only)
  --> host.docker.internal --> model_proxy.py on 127.0.0.1 (key from `pi auth print-api-key`, or
      `print-bearer-token` for an OAuth login, of the dedicated login)
  --> https://opencode.ai/inference/go/openai/v1/chat/completions  (Sol: api.openai.com/v1/responses)
```

- Each arm runs in two containers. `--phase prepare` (default network, no proxy, no credential)
  installs the skill, seeds the checkouts and lets Pi install its packages. `--phase agent` runs on
  an `--internal` network whose only peer is the relay; DNS and every other address fail there.
- `pilot.sh` reads the model's API and endpoint from the image's Pi catalog (`openai-completions` or
  `openai-responses`; other APIs are refused). The arm's `models.json` points the provider at
  `http://model-proxy:8080/v1` with a placeholder key; for Sol it also turns off the two request
  features Pi only skips for a recognised ChatGPT sign-in.
- `pilot/model_proxy.py` listens on loopback, forwards only `POST` on the model's one path for the
  pilot model, drops every credential header from the container, adds the host credential (for the
  ChatGPT sign-in it also strips the fields that endpoint rejects), and refuses requests past `PILOT_MAX_REQUESTS` (900) per arm. Its log has
  no headers or bodies. The login never enters any container; revoke it after the pilot.
- `stub-run` runs every arm end to end against `pilot/stub_model.py`, which accepts only the fake
  token the proxy should add and answers with one `bash` call, then a final message.
  `isolation-check` probes a stub-mode agent container (`pilot/probe.py`): env, mounts and every file
  for the fake token, and DNS, outside addresses and the host proxy port for egress.
  `tests/pytest/test_skill_benchmark_proxy.py` asserts on its report.

### Attribution

The task list comes from [rhiever/superpowers-benchmark](https://github.com/rhiever/superpowers-benchmark)
(MIT, (c) 2026 Randal S. Olson), commit `1cc0a573`. `pilot/grade.py` adapts its
`scripts/grade-longtail.py` and `port_tasks.py` its `scripts/prepare.py`, both MIT. The statements in
`statements/` are the published instructions of
[Longtail-SWE](https://github.com/SWE-rebench/Longtail-SWE) v1.2 (CC BY 4.0, SWE-rebench / Nebius);
each file matches the SHA-256 the upstream manifest pins, and `tasks.json` records every task's
`source_license` — the licence of the repository the task patches.
`pilot/` also uses `scripts/mb_team_ext_usage.py` from this repository for Pi usage.
