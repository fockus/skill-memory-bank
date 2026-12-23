#!/usr/bin/env bash
# Skill-benchmark pilot, layout B: 3 Longtail-SWE tasks, 1 draw, the agent has a shell in a
# container that holds no credential; model calls go through a proxy on this host.
#
#   pilot.sh login            once, on the host: store the provider's login in the dedicated profile
#   pilot.sh build            build the agent image (skill at BASELINE_REF and the working tree baked in)
#   pilot.sh dry-run          print each arm's commands from inside the container (no spend)
#   pilot.sh stub-run         every arm end to end against the stub model, then grade (no spend)
#   pilot.sh isolation-check  probe a stub-mode agent container for credentials and egress (no spend)
#   pilot.sh grade-empty      grade an empty patch per task on the host; every one must score 0 (no spend)
#   pilot.sh grade-reference  grade the published reference patch; every one must score 1 (no spend)
#   pilot.sh grade-admit      both controls per task, one image at a time; admits the roster (no spend)
#   pilot.sh admitted         print every admitted task id in this run's record, ignoring PILOT_TASKS
#   pilot.sh run              USES THE SUBSCRIPTION: every arm through the proxy, then grade and score
#   pilot.sh join             join the arms' rows into $PILOT_OUT/agent/results.jsonl (run does it)
#   pilot.sh grade            grade $PILOT_OUT/agent/results.jsonl into $PILOT_OUT/results.graded.jsonl
#   pilot.sh score            solve rate / median cost / median time per arm
#
# Every run is named: PILOT_RUN scopes the output dir, the internal network and the relay
# container, so shards and arms can run side by side. Shard a long run by giving each its own
# name and task list, for example PILOT_RUN=s1 PILOT_TASKS="$(...)" pilot.sh run.
#
# Env: PILOT_RUN (default "default"; [A-Za-z0-9][A-Za-z0-9_.-]{0,39}),
#      PILOT_TASKS (default: the 3 pilot task ids; "all" for every task in tasks.json),
#      PILOT_JOBS (patches graded at a time, default 4), PILOT_RESUME=1 (grade-admit: keep the
#        verdicts already recorded and grade only the rest),
#      PILOT_BACKEND: the host's amd64 emulation backend (rosetta, qemu, native) stored with every
#        verdict; a record never mixes two. PILOT_ASSUME_BACKEND declares what an older record's
#        unlabelled verdicts were measured on. Neither is guessed: a wrong label is worse than none.
#      PILOT_PROVIDER: opencode-go (default; DeepSeek V4.1 Flash on the OpenCode Go subscription,
#        an API key) or openai (Sol through Sign in with ChatGPT, an OAuth login),
#      PILOT_MODEL (default deepseek-v4.1-flash, or gpt-6.2-sol for openai), PILOT_THINKING (high),
#      PILOT_UPSTREAM: the endpoint the host proxy forwards to (default: from the model's entry in
#        the image's Pi catalog, which also picks the API; openai-completions or openai-responses),
#      PILOT_PI_LOGIN: the dedicated Pi agent dir the proxy takes the key from (default
#        ~/skill-benchmark-pilot-login; never the working ~/.pi/agent profile),
#      PILOT_OUT (default ~/skill-benchmark-pilot/$PILOT_RUN; must be under $HOME for the Docker VM),
#      PILOT_ARMS (default "none head"; add baseline for the skill at BASELINE_REF),
#      BASELINE_REF (default the plan's baseline 4fae61d),
#      PILOT_MAX_REQUESTS (per arm; default 300 x the number of tasks the run selects, which is the
#        pilot's 900 for its 3 tasks — the pilot spent ~29 requests per run).
# Pi has no spend cap flag: each agent run stops at run.py's 60-minute deadline, and the proxy
# refuses requests past PILOT_MAX_REQUESTS per arm.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH="$(cd "$HERE/.." && pwd)"
REPO="$(cd "$BENCH/../.." && pwd)"
RUN="${PILOT_RUN:-default}"
case "$RUN" in
  [A-Za-z0-9]*) [ "${#RUN}" -le 40 ] && [ -z "${RUN//[A-Za-z0-9_.-]/}" ] || RUN="" ;;
  *) RUN="" ;;
esac
[ -n "$RUN" ] || { echo "pilot.sh: PILOT_RUN must match [A-Za-z0-9][A-Za-z0-9_.-]{0,39}" >&2; exit 2; }
export PILOT_RUN="$RUN"   # the `grade`/`score` subprocesses must resolve the same run
OUT="${PILOT_OUT:-$HOME/skill-benchmark-pilot/$RUN}"
PROVIDER="${PILOT_PROVIDER:-opencode-go}"
case "$PROVIDER" in openai) DEFAULT_MODEL=gpt-6.2-sol ;; *) DEFAULT_MODEL=deepseek-v4.1-flash ;; esac
MODEL="${PILOT_MODEL:-$DEFAULT_MODEL}"
THINKING="${PILOT_THINKING:-high}"
LOGIN="${PILOT_PI_LOGIN:-$HOME/skill-benchmark-pilot-login}"
BASELINE_REF="${BASELINE_REF:-4fae61d018f0064534d87e66eedf94158a40aaa4}"
ARMS="${PILOT_ARMS:-none head}"
MAX_REQUESTS="${PILOT_MAX_REQUESTS:-}"   # empty: sized from the task count in stack_up
IMAGE="mb-skill-bench-pilot:layout-b"
NET="mb-skill-bench-int-$RUN"
RELAY="mb-skill-bench-relay-$RUN"
PROXY_URL="http://model-proxy:8080/v1"
TASKS=/opt/bench/tasks.json            # in the image; statements resolve next to it
HOST_TASKS="$BENCH/tasks.json"
JOBS="${PILOT_JOBS:-4}"
BACKEND=(${PILOT_BACKEND:+--backend "$PILOT_BACKEND"}
         ${PILOT_ASSUME_BACKEND:+--assume-backend "$PILOT_ASSUME_BACKEND"})
PILOT_SUBSET="coder__claudecode.nvim-290,ark-ecs__ark.jl-625,kuhumcst__dannet-199"
case "${PILOT_TASKS-}" in
  all) ONLY=() ;;
  "") ONLY=(--only "$PILOT_SUBSET") ;;
  *) ONLY=(--only "$(echo "$PILOT_TASKS" | tr -s " ," ",,")") ;;
esac
PROXY_PID=""
STUB_PID=""

# How many tasks this run selects, through run.py's own selector so the cap cannot drift from it.
selected_tasks() {
  python3 -c '
import json, sys
sys.path.insert(0, sys.argv[1])
from run import select_tasks
doc = json.load(open(sys.argv[2], encoding="utf-8"))
print(len(select_tasks(doc["tasks"], sys.argv[3] or None, sys.argv[4] or None)))
' "$BENCH" "$HOST_TASKS" "${ONLY[1]-}" "${PILOT_SHARD-}"
}

# The proxy cap must grow with the task count: the pilot spent ~29 requests per run, and a cap
# sized for 3 tasks would cut a 30-task arm short instead of failing it loudly.
request_cap() {
  local count
  if [ -z "$MAX_REQUESTS" ]; then
    count="$(selected_tasks)" || { echo "pilot.sh: cannot count the selected tasks" >&2; return 2; }
    MAX_REQUESTS=$(( 300 * count ))
  fi
}

build() {
  local ctx
  ctx="$(mktemp -d)"
  trap 'rm -rf "$ctx"' RETURN
  # The project's memory (.memory-bank, .pi) and this benchmark (its outputs may sit in the tree)
  # are not part of the skill: keep them out of the image. A credential-named file stops the build.
  git -C "$REPO" archive --format=tar -o "$ctx/skill-baseline.tar" "$BASELINE_REF" -- . \
    ':(exclude).memory-bank' ':(exclude).pi' ':(exclude)tools/skill_benchmark'
  (cd "$REPO" && git ls-files -co --exclude-standard -z) | (cd "$REPO" && python3 -c '
import os, sys, tarfile
names = [n for n in sys.stdin.buffer.read().decode().split("\0") if n]
skip = (".memory-bank/", ".pi/", "tools/skill_benchmark/")
names = [n for n in names if not n.startswith(skip) and os.path.isfile(n) and not os.path.islink(n)]
creds = [n for n in names if os.path.basename(n) in ("auth.json", "credentials.json", ".credentials.json")]
if creds:
    sys.exit(f"pilot.sh build: refusing to snapshot credential-named files: {creds}")
with tarfile.open(sys.argv[1], "w") as tar:
    for name in names:
        tar.add(name)
' "$ctx/skill-head.tar")
  cp "$BENCH/run.py" "$BENCH/agents.py" "$BENCH/scoring.py" "$REPO/scripts/mb_team_ext_usage.py" "$ctx/"
  mkdir -p "$ctx/pilot"
  cp -R "$BENCH/tasks.json" "$BENCH/statements" "$ctx/"
  cp -R "$HERE/relay.py" "$HERE/probe.py" "$ctx/pilot/"
  docker build -q -f "$HERE/Dockerfile" --build-arg "BASELINE_REF=$BASELINE_REF" \
    ${PI_VERSION:+--build-arg "PI_VERSION=$PI_VERSION"} -t "$IMAGE" "$ctx"
}

# The agent container of arm "$1": no host path but that arm's own work and rows dirs (an arm
# cannot touch another arm's patches), no Docker socket, no host variable, no credential.
# Extra docker flags (the network) come first in the rest of "$@".
container() {
  local arm="$1"; shift
  mkdir -p "$OUT/agent/work/$arm" "$OUT/agent/rows/$arm"
  docker run --rm --cap-drop=ALL --security-opt=no-new-privileges --memory=8g --cpus=4 \
    --pids-limit=4096 --mount "type=bind,src=$OUT/agent/work/$arm,dst=/out/work/$arm" \
    --mount "type=bind,src=$OUT/agent/rows/$arm,dst=/out/rows" "$@"
}

# The grader reads one results file: join the arms' rows on the host. A row counts only from its
# own arm's dir and only for a patch in that arm's work dir; a planted link is refused.
join_rows() {
  # shellcheck disable=SC2086  # ARMS is a space-separated list, split on purpose
  python3 - "$OUT/agent" $ARMS <<'PY'
import json, os, sys
agent, arms = sys.argv[1], sys.argv[2:]
with open(os.path.join(agent, "results.jsonl"), "w", encoding="utf-8") as out:
    for arm in arms:
        path = os.path.join(agent, "rows", arm, "results.jsonl")
        if not os.path.lexists(path):
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as exc:
            print(f"pilot.sh: refusing {path}: {exc.strerror}", file=sys.stderr)
            continue
        with os.fdopen(fd, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    row = None
                patch = row.get("patch") if isinstance(row, dict) else None
                if row is None or row.get("arm") != arm or not isinstance(patch, str) \
                        or not patch.startswith(f"/out/work/{arm}/"):
                    print(f"pilot.sh: refusing a {arm} row: not this arm's own result", file=sys.stderr)
                    continue
                out.write(json.dumps(row) + "\n")
PY
}

# The model's catalog entry in the image's Pi sets the API and the real endpoint: API_PATH is what
# Pi calls under the proxy base URL, UPSTREAM where the proxy sends it (PILOT_UPSTREAM overrides).
resolve_model() {
  local api base
  read -r api base < <(docker run --rm --network none --entrypoint python3 "$IMAGE" -c '
import json, sys
data = "/usr/local/lib/node_modules/@earendil-works/pi-coding-agent/node_modules/@earendil-works/pi-ai/dist/providers/data/"
try:
    catalog = json.load(open(data + sys.argv[1] + ".json"))
except OSError:
    sys.exit(f"pilot.sh: Pi has no provider {sys.argv[1]!r}")
for models in catalog.values():
    entry = models.get("chat:" + sys.argv[2])
    if entry:
        print(entry["api"], entry["baseUrl"])
        sys.exit(0)
sys.exit(f"pilot.sh: Pi has no model {sys.argv[2]!r} for provider {sys.argv[1]!r}")
' "$PROVIDER" "$MODEL")
  case "$api" in
    openai-completions) API_PATH=/v1/chat/completions; UPSTREAM="${PILOT_UPSTREAM:-$base/chat/completions}" ;;
    openai-responses) API_PATH=/v1/responses; UPSTREAM="${PILOT_UPSTREAM:-$base/responses}" ;;
    *) echo "pilot.sh: $PROVIDER/$MODEL uses API '$api'; the proxy and stub speak only openai-completions and openai-responses" >&2
       exit 2 ;;
  esac
}

arm_args() {  # sets the global array ARGS (bash 3.2 has no mapfile)
  ARGS=(run --tasks "$TASKS" --arm "$1" --backend pi --provider "$PROVIDER" --model "$MODEL"
    --thinking "$THINKING" --out /out/rows/results.jsonl --work-root /out/work
    --skill-repo /opt/skill-repo --baseline-ref baseline --head-ref head --model-proxy "$PROXY_URL"
    ${ONLY[@]+"${ONLY[@]}"} ${PILOT_SHARD:+--shard "$PILOT_SHARD"})
}

stack_down() {
  [ -n "$PROXY_PID" ] && kill "$PROXY_PID" 2>/dev/null || true
  docker rm -f "$RELAY" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  PROXY_PID=""
}

all_down() {
  docker rm -f "$RELAY-probe" >/dev/null 2>&1 || true  # first: it holds the network
  stack_down
  [ -n "$STUB_PID" ] && kill "$STUB_PID" 2>/dev/null || true
}

wait_port() {  # wait_port <ready file> <pid>: prints the port once the server listens
  local _
  for _ in $(seq 1 100); do
    if [ -s "$1" ]; then cat "$1"; return 0; fi
    kill -0 "$2" 2>/dev/null || { echo "pilot.sh: server exited before listening" >&2; return 1; }
    sleep 0.2
  done
  echo "pilot.sh: server did not start" >&2
  return 1
}

# Host proxy (holds the token command) + relay container + internal network for one arm.
# The proxy asks Pi for the credential of the login dir "$1" and forwards to the endpoint "$2".
# `pi auth check` reports only the login's type (no credential): an OAuth login is read with the
# refreshing `print-bearer-token`, an API key with `print-api-key`. An OAuth login of the openai
# provider is the ChatGPT sign-in, whose rejected fields the proxy strips.
stack_up() {
  local login="$1" upstream="$2" port auth_type token_args proxy_flags=()
  request_cap
  auth_type="$(PI_OFFLINE=1 pi --agent-dir "$login" auth check --provider "$PROVIDER" --json \
    | python3 -c 'import json, sys; print(json.load(sys.stdin).get("authType", ""))')"
  case "$auth_type" in
    oauth) token_args=(auth print-bearer-token --provider "$PROVIDER" --min-expiry 10m)
      [ "$PROVIDER" = openai ] && proxy_flags=(--chatgpt-sign-in) ;;
    api_key) token_args=(auth print-api-key --provider "$PROVIDER") ;;
    *) echo "pilot.sh: no $PROVIDER login in $login (run 'pilot.sh login')" >&2; return 2 ;;
  esac
  rm -f "$OUT/proxy.port"
  python3 "$HERE/model_proxy.py" --path "$API_PATH" --upstream "$upstream" --model "$MODEL" \
    --max-requests "$MAX_REQUESTS" --ready-file "$OUT/proxy.port" --log "$OUT/proxy.log" \
    ${proxy_flags[@]+"${proxy_flags[@]}"} -- pi --agent-dir "$login" "${token_args[@]}" &
  PROXY_PID=$!
  port="$(wait_port "$OUT/proxy.port" "$PROXY_PID")"
  docker network inspect "$NET" >/dev/null 2>&1 || docker network create --internal "$NET" >/dev/null
  docker run -d --rm --name "$RELAY" --cap-drop=ALL --security-opt=no-new-privileges --memory=256m \
    --entrypoint python3 "$IMAGE" /opt/bench/pilot/relay.py 8080 host.docker.internal "$port" >/dev/null
  docker network connect --alias model-proxy "$NET" "$RELAY"
  PROXY_PORT="$port"
}

# Stub mode: a fake login of the provider's credential type holding a random token (an API key, or
# an OAuth login far from expiry so Pi never refreshes it), read by the same Pi command as the real
# login, and the stub model that only accepts that token.
stub_up() {
  local token port
  mkdir -p "$OUT/stub-login" && chmod 700 "$OUT/stub-login"
  token="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  python3 -c 'import json, sys, time
provider, token = sys.argv[1:]
cred = {"type": "api_key", "key": token} if provider != "openai" else {"type": "oauth", "access": token,
    "refresh": "stub-refresh", "expires": int(time.time() + 365 * 86400) * 1000, "clientId": "stub-client",
    "scopes": ["chatgpt.tokens.use.direct"]}
print(json.dumps({provider: cred}))' "$PROVIDER" "$token" > "$OUT/stub-login/auth.json"
  chmod 600 "$OUT/stub-login/auth.json"
  rm -f "$OUT/stub.port"
  python3 "$HERE/stub_model.py" --expect-token-sha256 "$(printf %s "$token" | shasum -a 256 | cut -d' ' -f1)" \
    --ready-file "$OUT/stub.port" --log "$OUT/stub.jsonl" &
  STUB_PID=$!
  port="$(wait_port "$OUT/stub.port" "$STUB_PID")"
  STUB_UPSTREAM="http://127.0.0.1:$port$API_PATH"
  NEEDLE="${token:0:16}"
}

# Every arm: prepare online (install, seed; no credential, no proxy), then the agent offline on
# the internal network, its only peer the relay to the host proxy.
run_arms() {
  local login="$1" upstream="$2" arm
  for arm in $ARMS; do
    arm_args "$arm"
    container "$arm" "$IMAGE" "${ARGS[@]}" --phase prepare --sandbox container
    stack_up "$login" "$upstream"
    container "$arm" --network "$NET" "$IMAGE" "${ARGS[@]}" --phase agent --sandbox container --yes \
      ${PILOT_DEADLINE_SEC:+--deadline-sec "$PILOT_DEADLINE_SEC"}
    stack_down
  done
  join_rows
}

cmd="${1:-}"
case "$cmd" in
  build) build ;;
  dry-run)
    build
    for arm in $ARMS; do
      arm_args "$arm"
      container "$arm" --network none "$IMAGE" "${ARGS[@]}" --dry-run
    done ;;
  stub-run)
    build
    resolve_model
    trap all_down EXIT
    stub_up
    run_arms "$OUT/stub-login" "$STUB_UPSTREAM"
    "$0" grade || echo "pilot.sh: some result rows were refused; see REFUSED lines above" >&2
    "$0" score ;;
  isolation-check)
    build
    resolve_model
    trap all_down EXIT
    stub_up
    stack_up "$OUT/stub-login" "$STUB_UPSTREAM"
    mkdir -p "$OUT/isolation"
    container probe --network "$NET" --name "$RELAY-probe" -d --entrypoint sleep "$IMAGE" 600 >/dev/null
    host_ip="$(docker exec "$RELAY" python3 -c 'import socket; print(socket.gethostbyname("host.docker.internal"))')"
    docker exec "$RELAY-probe" python3 /opt/bench/pilot/probe.py --needle "$NEEDLE" \
      --proxy-url "${PROXY_URL%/v1}" --path "$API_PATH" --model "$MODEL" --host-ip "$host_ip" --host-port "$PROXY_PORT" \
      > "$OUT/isolation/probe.json"
    docker inspect "$RELAY-probe" > "$OUT/isolation/inspect.json"
    echo "isolation report: $OUT/isolation/probe.json, $OUT/isolation/inspect.json" ;;
  grade-empty) python3 "$HERE/grade.py" empty --tasks "$HOST_TASKS" --out "$OUT" --jobs "$JOBS" ${BACKEND[@]+"${BACKEND[@]}"} ${ONLY[@]+"${ONLY[@]}"} ;;
  admitted) python3 "$HERE/grade.py" ids --tasks "$HOST_TASKS" --out "$OUT" ;;  # the whole record, never narrowed
  grade-admit) python3 "$HERE/grade.py" admit --tasks "$HOST_TASKS" --out "$OUT" --jobs "$JOBS" ${BACKEND[@]+"${BACKEND[@]}"} \
      ${PILOT_RESUME:+--resume} ${ONLY[@]+"${ONLY[@]}"} ;;
  grade-reference) python3 "$HERE/grade.py" reference --tasks "$HOST_TASKS" --out "$OUT" --jobs "$JOBS" ${BACKEND[@]+"${BACKEND[@]}"} ${ONLY[@]+"${ONLY[@]}"} ;;
  join) join_rows ;;
  grade) python3 "$HERE/grade.py" results --tasks "$HOST_TASKS" --out "$OUT" --jobs "$JOBS" ${ONLY[@]+"${ONLY[@]}"} ;;
  score) python3 "$BENCH/run.py" score "$OUT/results.graded.jsonl" ;;
  login)
    case "$(cd "$LOGIN" 2>/dev/null && pwd)" in "$HOME/.pi/agent"|"$HOME/.pi") echo "refusing: use a dedicated dir, not the working Pi profile" >&2; exit 2 ;; esac
    mkdir -p "$LOGIN" && chmod 700 "$LOGIN"
    if [ "$PROVIDER" = openai ]; then
      echo "Pi opens with the dedicated profile $LOGIN; run /login openai, choose Sign in with ChatGPT, then /quit."
      pi --agent-dir "$LOGIN" --no-extensions --no-skills --no-prompt-templates --no-session
    else  # an API-key provider: Pi asks for the key and stores it in $LOGIN/auth.json
      echo "Paste the OpenCode Go key (opencode.ai) when Pi asks; it is stored only in $LOGIN."
      pi --agent-dir "$LOGIN" auth login "$PROVIDER" --api-key
    fi ;;
  run)
    if [ ! -f "$LOGIN/auth.json" ]; then
      echo "pilot.sh run: no $LOGIN/auth.json; run 'pilot.sh login' first" >&2
      exit 2
    fi
    build
    resolve_model
    trap all_down EXIT
    run_arms "$LOGIN" "$UPSTREAM"
    "$0" grade || echo "pilot.sh: some result rows were refused; see REFUSED lines above" >&2
    "$0" score ;;
  *) sed -n '2,38p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
