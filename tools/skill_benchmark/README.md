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
python3 tools/skill_benchmark/run.py estimate --tasks 42 --draws 2 --arms none,baseline \
  --cost-none 0.75 --cost-skill 2.19 --sec-none 417 --sec-skill 887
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
      "id": "python-01",
      "repo": "https://github.com/<owner>/<repo>.git",
      "base_commit": "<sha>",
      "statement": "statements/python-01.md",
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
`cmd` is graded outside the agent's machine (see Pilot) and counts as failed until then.
In a check command, `{workdir}` is the clone, `{patch}` the saved diff against `base_commit`, and
`{task}` the task id.

## Task source

The public [`rhiever/superpowers-benchmark`](https://github.com/rhiever/superpowers-benchmark)
pins 42 tasks (30 Longtail-SWE, 12 SWE-bench-Live) in `data/tasks.json` with repository, base commit
and grader image. Its code is MIT, the 12 SWE-bench-Live statements are MIT (Microsoft), and
Longtail-SWE contributions are CC BY 4.0 with attribution. Map each record to the format above:
`id`, `repo`, `base_commit` from the manifest, the statement file, and one required check that runs
the task's published grader on `{patch}` (Docker, linux/amd64 images). Grade every task's empty patch
(must fail) and reference patch (must pass) once before trusting its check.

## Pilot

`pilot/` holds the pilot: Pi with DeepSeek V4.1 Flash on OpenCode Go by default (AGR-149; Sol via
`PILOT_PROVIDER=openai`), layout B (AGR-144), 3 Longtail-SWE tasks in three languages,
1 draw, arms `none` and `head`, optionally `baseline` (`PILOT_ARMS="none baseline head"`). The tasks are Lua
`coder__claudecode.nvim-290`, Julia `ark-ecs__ark.jl-625` and Clojure `kuhumcst__dannet-199`. Each
passes both controls offline on this host: the empty patch scores 0 and the reference patch scores 1.
Two candidates failed the reference control and were replaced:
- Julia `idealgasthermo.jl-11`: the fix needs a package that cannot be installed offline.
- Elixir `lua-285`: its dependencies do not compile under amd64 emulation.

- **Backend.** `run.py --backend pi` runs `pi --mode json -p` (the `team.tiers.pi_command`
  invocation) with the arm's own `--agent-dir` and the tools `read, bash, edit, write, grep, find, ls`.
  - The `none` arm loads no extensions, skills or prompt templates.
  - The skill arms get Memory Bank from `install.sh --clients pi --with-extensions=pi`, plus its
    read-only graph tools; `head` is the working tree as `pilot.sh` builds it, `baseline` the skill at
    `BASELINE_REF` (`4fae61d`). No delegation (`Agent`): the `none` arm cannot have it.
  - Pi's reported cost is a list-price equivalent, not a charge.
- **Agent container** (`pilot/Dockerfile`): Debian with node, Pi 1.10.0, python3, git, the runner, the
  tasks and the skill at both refs. Non-root, all capabilities dropped, no host variable, only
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
- **Driver** (`pilot/pilot.sh`): `login` once (OpenCode Go: Pi asks for the key; Sol: `/login openai`), then `build`, `dry-run`, `stub-run`, `isolation-check`,
  `grade-empty` and `grade-reference` make no model call. `run` uses the subscription. `$PILOT_OUT`
  defaults to `~/skill-benchmark-pilot`; it must be under `$HOME` for the Docker VM to mount it.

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
`scripts/grade-longtail.py`, also MIT. The statements in `pilot/statements/` are the published
instructions of [Longtail-SWE](https://github.com/SWE-rebench/Longtail-SWE) v1.2 (CC BY 4.0, SWE-rebench
/ Nebius); each file matches the SHA-256 pinned in the manifest. Task repositories:
`coder/claudecode.nvim` and `kuhumcst/dannet` are MIT, `ark-ecs/ark.jl` is Apache-2.0.
`pilot/` also uses `scripts/mb_team_ext_usage.py` from this repository for Pi usage.
