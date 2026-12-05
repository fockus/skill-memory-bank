#!/usr/bin/env bash
# mb-supervise.sh — run a role/tool command without a wall-clock cut-off.
#
# Why: a fixed `timeout N` kills productive work (long role sessions), and the
# killed run usually loses its final receipt. What we actually need is to
# distinguish "still working" from "wedged". This supervisor watches *progress*
# (CPU consumed by the process tree, plus growth of the output files) and kills
# only a stalled tree. A total runtime cap exists but is OFF by default.
#
# Usage:
#   mb-supervise.sh [options] -- <command> [args...]
#
# Options:
#   --out DIR              stdout.log / stderr.log / heartbeat.json live here (required)
#   --idle-seconds N        kill when neither CPU nor output grew for N s (default 900; 0 = never)
#   --max-seconds N         hard backstop, whole run; 0 (default) = unlimited
#   --warn-at LIST          soft notices (comma-separated seconds; default 900,1800,3600); never kills
#   --interval N            sampling period in seconds (default 5)
#   --grace N               seconds between TERM and KILL (default 10)
#   --label NAME            recorded in heartbeat.json (default: command basename)
#   --                      end of options; the rest is the command
#
# Output contract:
#   DIR/stdout.log, DIR/stderr.log     the child's streams, streamed as they are produced
#   DIR/heartbeat.json                 {"state","label","pid","elapsed_s","cpu_s","bytes","warns"} —
#                                      poll it instead of blocking on the whole run
#   DIR/supervisor.log                 one line per state change / signal / kill
#
# Exit codes: child's exit code · 124 stalled (TERM/KILL sent) · 125 hard cap ·
#             126 could not start · 2 usage.
#
# Portable on Linux and macOS: uses `set -m` to give the child its own process
# group (no setsid) and `ps -A -o pid=,ppid=,time=` for CPU accounting, so the
# same code supervises Pi, Claude Code or Codex children.
set -euo pipefail

usage() { sed -n '2,32p' "$0" | sed 's/^# \{0,1\}//'; }

OUT="" IDLE=900 MAX=0 WARN_AT="900,1800,3600" INTERVAL=5 GRACE=10 LABEL=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --out) OUT="${2:-}"; shift 2 ;;
    --idle-seconds) IDLE="${2:-}"; shift 2 ;;
    --max-seconds) MAX="${2:-}"; shift 2 ;;
    --warn-at) WARN_AT="${2:-}"; shift 2 ;;
    --interval) INTERVAL="${2:-}"; shift 2 ;;
    --grace) GRACE="${2:-}"; shift 2 ;;
    --label) LABEL="${2:-}"; shift 2 ;;
    --help|-h) usage; exit 0 ;;
    --) shift; break ;;
    *) printf '[supervise] unknown option %s\n' "$1" >&2; exit 2 ;;
  esac
done
[ -n "$OUT" ] || { printf '[supervise] --out is required\n' >&2; exit 2; }
[ "$#" -gt 0 ] || { printf '[supervise] no command given\n' >&2; exit 2; }
case "$IDLE$MAX$INTERVAL$GRACE" in *[!0-9]*) printf '[supervise] numeric options must be integers\n' >&2; exit 2 ;; esac
[ -n "$LABEL" ] || LABEL="$(basename "$1")"

mkdir -p "$OUT"
: > "$OUT/stdout.log"; : > "$OUT/stderr.log"; : > "$OUT/supervisor.log"
HB="$OUT/heartbeat.json"

say() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$OUT/supervisor.log"; }
write_hb() {  # state elapsed cpu bytes
  printf '{"state":"%s","label":"%s","pid":%s,"elapsed_s":%s,"cpu_s":%s,"bytes":%s,"warns":"%s"}\n' \
    "$1" "$LABEL" "${PID:-0}" "$2" "$3" "$4" "$WARNS" > "$HB.tmp"
  mv "$HB.tmp" "$HB"
}

# Sum CPU seconds of the tree rooted at $1 (portable: `time` is [[dd-]hh:]mm:ss[.frac]).
cpu_seconds() {
  ps -A -o pid= -o ppid= -o time= 2>/dev/null | awk -v root="$1" '
    function secs(t,   n,a,i,s,d) {
      d = 0
      if (index(t, "-") > 0) { split(t, a, "-"); d = a[1] * 86400; t = a[2] }
      n = split(t, a, ":"); s = 0
      for (i = 1; i <= n; i++) { sub(/,/, ".", a[i]); s = s * 60 + a[i] }
      return d + s
    }
    { kids[$2] = kids[$2] " " $1; cpu[$1] = secs($3) }
    END {
      total = 0; stack[++top] = root
      while (top > 0) { p = stack[top--]; total += cpu[p]
        n = split(kids[p], c, " "); for (i = 1; i <= n; i++) if (c[i] != "") stack[++top] = c[i] }
      printf "%.2f", total
    }'
}

output_bytes() {  # total size of the streams we asked the child to write
  local total=0 f
  for f in "$OUT/stdout.log" "$OUT/stderr.log"; do
    [ -f "$f" ] && total=$((total + $(wc -c < "$f" | tr -d ' ')))
  done
  printf '%s' "$total"
}

alive() { kill -0 "$1" 2>/dev/null; }

# Own process group for the child, so a stall kill takes its whole tree with it.
set -m
"$@" >> "$OUT/stdout.log" 2>> "$OUT/stderr.log" &
PID=$!
set +m
START=$(date +%s)
LAST_ACT=$(date +%s)
LAST_CPU=0; LAST_BYTES=0; WARNS=""
say "start pid=$PID label=$LABEL idle=${IDLE}s max=${MAX}s"

finish() {  # rc state

  local elapsed=$(( $(date +%s) - START )) cpu="$LAST_CPU"
  alive "$PID" || true
  [ -n "$cpu" ] || cpu=0
  write_hb "$2" "$elapsed" "$cpu" "$(output_bytes)"
  say "exit rc=$1 state=$2 elapsed=${elapsed}s cpu=${cpu}s"
  exit "$1"
}

while alive "$PID"; do
  sleep "$INTERVAL" || true
  alive "$PID" || break
  NOW=$(date +%s); ELAPSED=$((NOW - START))
  CPU=$(cpu_seconds "$PID" 2>/dev/null || echo 0); BYTES=$(output_bytes)
  # Any CPU burn or any new output counts as progress; a quiet agent between two
  # long tool calls still burns CPU, a truly wedged one does neither.
  if [ "$(awk -v a="$CPU" -v b="$LAST_CPU" 'BEGIN{print (a>b)?1:0}')" = 1 ] || [ "$BYTES" -gt "$LAST_BYTES" ]; then
    LAST_ACT=$NOW; LAST_CPU=$CPU; LAST_BYTES=$BYTES
  fi
  for t in ${WARN_AT//,/ }; do
    case ",$WARNS," in *",$t,"*) continue ;; esac
    if [ "$ELAPSED" -ge "$t" ]; then
      WARNS="${WARNS:+$WARNS,}$t"; say "still-running ${ELAPSED}s (soft notice ${t}s, no kill)"
    fi
  done
  write_hb running "$ELAPSED" "$CPU" "$BYTES"
  if [ "$MAX" -gt 0 ] && [ "$ELAPSED" -ge "$MAX" ]; then
    say "hard cap ${MAX}s reached; terminating"; kill -TERM -- -"$PID" 2>/dev/null || kill -TERM "$PID" 2>/dev/null || true
    sleep "$GRACE"; alive "$PID" && { kill -KILL -- -"$PID" 2>/dev/null || kill -KILL "$PID" 2>/dev/null || true; }
    wait "$PID" 2>/dev/null || true; finish 125 "hard-cap"
  fi
  if [ "$IDLE" -gt 0 ] && [ $((NOW - LAST_ACT)) -ge "$IDLE" ]; then
    say "stalled: no CPU/output progress for $((NOW - LAST_ACT))s; terminating (receipt may be missing)"
    kill -TERM -- -"$PID" 2>/dev/null || kill -TERM "$PID" 2>/dev/null || true
    sleep "$GRACE"; alive "$PID" && { kill -KILL -- -"$PID" 2>/dev/null || kill -KILL "$PID" 2>/dev/null || true; }
    wait "$PID" 2>/dev/null || true; finish 124 "stalled"
  fi
done

set +e; wait "$PID"; CHILD_RC=$?; set -e
finish "$CHILD_RC" "finished"
