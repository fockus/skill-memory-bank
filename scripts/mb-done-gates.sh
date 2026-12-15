#!/usr/bin/env bash
# mb-done-gates.sh — /mb done gate set: tests + rules + placeholders (exit 0/2).
# Usage: mb-done-gates.sh [--mb PATH] [--dir REPO] [--force --reason LINE] [--out json|human|both]
# Force: requires --reason; appends NOTE to progress.md + JSON under <mb>/tmp/.
# Config: pipeline.yaml done_gates / done_placeholders (defaults if absent).
# Stubs: MB_TEST_RUNNER_CMD, MB_RULES_CHECK_CMD. Tests via mb-evidence.py (AGR-134): with a git
# remote the change's affected tests (`test --changed-since HEAD`; the full suite runs before a push
# or PR), without one the full suite (`test --full`); a passing record of the tree is reused.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# shellcheck source=_lib.sh
source "$SCRIPT_DIR/_lib.sh"
# Canonical placeholder deny default lives in the rules-check lib (single source).
# shellcheck source=mb_rules_check_lib.sh
source "$SCRIPT_DIR/mb_rules_check_lib.sh"

# ---- args -------------------------------------------------------------------

MB_ARG=""
DIR="."
FORCE=0
REASON=""
REASON_SET=0
OUT="human"

print_help() { sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mb)
      MB_ARG="${2:-}"; shift; [[ $# -gt 0 ]] && shift ;;
    --dir)
      DIR="${2:-.}"; shift; [[ $# -gt 0 ]] && shift ;;
    --force)
      FORCE=1; shift ;;
    --reason)
      # Guard: if --reason is the final arg (no value follows), treat as missing.
      if [[ $# -lt 2 ]]; then
        REASON=""; REASON_SET=1; shift
      else
        REASON="$2"; REASON_SET=1; shift 2
      fi ;;
    --out)
      OUT="${2:-human}"; shift; [[ $# -gt 0 ]] && shift ;;
    --help|-h)
      print_help; exit 0 ;;
    *)
      printf 'unknown arg: %s\n' "$1" >&2; exit 2 ;;
  esac
done

case "$OUT" in
  json|human|both) ;;
  *) printf 'invalid --out: %s (allowed: json|human|both)\n' "$OUT" >&2; exit 2 ;;
esac

MB="$(mb_resolve_path "$MB_ARG")"
MB_U="$(mb_user_dir "$MB")"

# ---- config (pipeline.yaml:done_gates) --------------------------------------

DEFAULT_PIPELINE="$REPO_ROOT/references/pipeline.default.yaml"
# The pipeline the run uses (named pipelines, .mb-config), not only <bank>/pipeline.yaml.
PROJECT_PIPELINE="$(bash "$SCRIPT_DIR/mb-pipeline.sh" path "$MB" 2>/dev/null || true)"
[[ -f "$PROJECT_PIPELINE" && "$PROJECT_PIPELINE" != "$DEFAULT_PIPELINE" ]] || PROJECT_PIPELINE="$MB/pipeline.yaml"
PIPELINE_PATH=""
if [[ -f "$PROJECT_PIPELINE" ]]; then
  PIPELINE_PATH="$PROJECT_PIPELINE"
elif [[ -f "$DEFAULT_PIPELINE" ]]; then
  PIPELINE_PATH="$DEFAULT_PIPELINE"
fi

# read_done_gates_config → enabled, allow_force, deny csv, required csv (TAB-separated).
read_done_gates_config() {
  PIPELINE_PATH="${PIPELINE_PATH:-}" \
  PROJECT_PIPELINE_EXISTS="${PROJECT_PIPELINE_EXISTS:-0}" \
  MB_PLACEHOLDER_DENY_DEFAULT="$MB_PLACEHOLDER_DENY_DEFAULT" python3 - <<'PY'
import os, sys
path = os.environ.get("PIPELINE_PATH", "")
is_project = os.environ.get("PROJECT_PIPELINE_EXISTS", "0") == "1"
enabled, allow_force = "true", "true"
deny = os.environ.get("MB_PLACEHOLDER_DENY_DEFAULT", "")
required = "tests_pass,no_critical_violations,no_placeholders"

data = None  # None = "not attempted" or "parse failed"
if path:
    try:
        import yaml  # type: ignore
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception as exc:
        if is_project:
            # Project config exists but is unparseable → fail closed on force.
            sys.stderr.write(
                f"[mb-done-gates][WARN] project pipeline.yaml parse error: {exc} "
                f"— treating allow_force=false (fail closed)\n"
            )
            # Emit a sentinel that the shell checks separately.
            print("\t".join([enabled, "false", deny, required]))
            sys.exit(0)
        else:
            data = {}

if data is not None:
    dg = data.get("done_gates") or {}
    if isinstance(dg, dict):
        checks, force = dg.get("enabled", True), dg.get("allow_force", True)
        if isinstance(checks, bool) and isinstance(force, bool):
            enabled, allow_force = str(checks).lower(), str(force).lower()
        else:
            sys.stderr.write("[mb-done-gates][WARN] enabled and allow_force must be booleans; "
                             "using enabled=true, allow_force=false\n")
            enabled, allow_force = "true", "false"
        req = dg.get("required")
        if isinstance(req, list) and req:
            required = ",".join(str(r) for r in req)
    dp = data.get("done_placeholders") or {}
    if isinstance(dp, dict):
        d = dp.get("deny")
        if isinstance(d, list) and d:
            deny = ",".join(str(x) for x in d)

print("\t".join([enabled, allow_force, deny, required]))
PY
}

PROJECT_PIPELINE_EXISTS=0
[[ -f "$PROJECT_PIPELINE" ]] && PROJECT_PIPELINE_EXISTS=1

CFG="$(PROJECT_PIPELINE_EXISTS="$PROJECT_PIPELINE_EXISTS" read_done_gates_config)"
GATES_ENABLED="$(printf '%s' "$CFG" | cut -f1)"
ALLOW_FORCE="$(printf '%s' "$CFG" | cut -f2)"
PLACEHOLDER_DENY="$(printf '%s' "$CFG" | cut -f3)"
REQUIRED_CSV="$(printf '%s' "$CFG" | cut -f4)"

# ---- force pre-flight validation --------------------------------------------

if [[ "$FORCE" -eq 1 ]]; then
  if [[ "$ALLOW_FORCE" != "true" ]]; then
    printf '[mb-done-gates] --force rejected: allow_force is disabled in pipeline.yaml\n' >&2
    exit 2
  fi
  if [[ "$REASON_SET" -ne 1 || -z "$REASON" ]]; then
    printf '[mb-done-gates] --force requires --reason "<one-line>"; refusing.\n' >&2
    exit 2
  fi
  # MAJOR #6: --reason must be a single line (no CR or LF). An embedded newline
  # allows injecting fake headings into the append-only progress.md audit log.
  # Reject BEFORE any side-effect (no file writes, no JSON, no progress.md touch).
  if [[ "$REASON" == *$'\n'* || "$REASON" == *$'\r'* ]]; then
    printf '[mb-done-gates] --force rejected: --reason must be a single line (no CR/LF).\n' >&2
    exit 2
  fi
fi

# ---- gate JSON emit helper --------------------------------------------------

GATE_LINES=()      # structured JSON lines, one per gate
FAILED_GATES=()    # names of gates that failed

emit_gate() {
  local gate="$1" pass="$2" detail="$3"
  local line
  line="$(printf '{"gate":"%s","pass":%s,"detail":"%s"}' \
    "$gate" "$pass" "$(json_escape_raw "$detail")")"
  GATE_LINES+=("$line")
  printf '%s\n' "$line"
  [[ "$pass" == "true" ]] || FAILED_GATES+=("$gate")
}

# Minimal JSON string-body escape (no surrounding quotes).
json_escape_raw() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/ }"
  s="${s//$'\r'/ }"
  s="${s//$'\t'/ }"
  printf '%s' "$s"
}

# ---- gate 1: tests ----------------------------------------------------------

run_tests_gate() {
  local runner_cmd="${MB_TEST_RUNNER_CMD:-}"
  local out rc parse_line verdict not_applicable parse_ok not_run selection scope=--full
  set +e
  if [[ -z "$runner_cmd" ]]; then
    # Through the evidence store, so a recorded run of this exact tree is not started again.
    # A project with a remote publishes by push, and the push gate wants the full suite then.
    [[ -z "$(git -C "$DIR" remote 2>/dev/null)" ]] || scope=--changed-since
    if [[ "$scope" == --full ]]; then
      out="$(python3 "$SCRIPT_DIR/mb-evidence.py" --dir "$DIR" --mb "$MB" test --full 2>/dev/null)"
    else
      out="$(python3 "$SCRIPT_DIR/mb-evidence.py" --dir "$DIR" --mb "$MB" test --changed-since HEAD 2>/dev/null)"
    fi
  else
    out="$($runner_cmd 2>/dev/null)"
  fi
  rc=$?
  set -e

  if [[ "$rc" -ne 0 ]]; then
    emit_gate "tests" "false" "runner exited rc=$rc"
    return 0
  fi

  # parse → "<parse_ok> <verdict> <not_applicable> <not_run csv or ->"
  parse_line="$(printf '%s' "$out" | python3 -c \
    'import sys,json
raw=sys.stdin.read().strip()
v=None
na=False
nr=[]
sel="-"
parsed=False
for line in raw.splitlines():
    line=line.strip()
    if not line.startswith("{"):
        continue
    try:
        d=json.loads(line)
    except Exception:
        continue
    parsed=True
    if "tests_pass" in d:
        v=d.get("tests_pass")
    if d.get("not_applicable") is True:
        na=True
    if isinstance(d.get("not_run"), list):
        nr=[str(x) for x in d["not_run"]]
    if d.get("selection"):
        sel=d["selection"]
verdict={True:"true",False:"false"}.get(v,"null")
print("%s %s %s %s %s" % ("true" if parsed else "false", verdict,
      "true" if na else "false", ",".join(nr) or "-", sel))' 2>/dev/null || printf 'false null false - -')"

  read -r parse_ok verdict not_applicable not_run selection <<<"$parse_line"

  if [[ "$parse_ok" != "true" ]]; then
    emit_gate "tests" "false" "runner output not valid JSON"
    return 0
  fi
  if [[ "$selection" == "none" && "$not_run" == "-" ]]; then
    # Passing by owner decision (AGR-134/145), but never mistakable for a tested change.
    emit_gate "tests" "true" "WARN: no test ran for this change (no test maps to the changed files); the full suite runs before a push or PR"
    printf '[mb-done-gates][WARN] no test ran for this change; the full suite runs before a push or PR\n' >&2
    return 0
  fi
  # Missing evidence fails closed. A project without tests drops tests_pass
  # from done_gates.required instead.
  if [[ "$not_run" != "-" ]]; then
    emit_gate "tests" "false" "not_run: ${not_run//,/, } (runner unavailable or zero tests executed)"
    return 0
  fi
  if [[ "$not_applicable" == "true" ]]; then
    emit_gate "tests" "false" "not_run (no tests found; drop tests_pass from done_gates.required if the project has none)"
    return 0
  fi
  if [[ "$verdict" == "true" ]]; then
    emit_gate "tests" "true" "tests_pass=true"
    return 0
  fi
  if [[ "$verdict" == "null" ]]; then
    emit_gate "tests" "false" "tests_pass=null without not_applicable"
    return 0
  fi
  emit_gate "tests" "false" "tests_pass=false"
}

# ---- gate 2: rules (deterministic) ------------------------------------------

changed_files_csv() {
  if git -C "$DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    {
      git -C "$DIR" diff --name-only 2>/dev/null || true
      git -C "$DIR" diff --staged --name-only 2>/dev/null || true
      git -C "$DIR" ls-files --others --exclude-standard 2>/dev/null || true
    } | sort -u | paste -sd, -
  fi
}

run_rules_gate() {
  local rules_cmd="${MB_RULES_CHECK_CMD:-}"
  [[ -z "$rules_cmd" ]] && rules_cmd="bash $SCRIPT_DIR/mb-rules-check.sh"
  local files_csv out rc
  files_csv="$(changed_files_csv)"
  # SRP blocks only for files this uncommitted change pushed over the threshold.
  local base_args=()
  git -C "$DIR" rev-parse --verify -q HEAD >/dev/null 2>&1 && base_args=(--base HEAD)

  set +e
  out="$(cd "$DIR" && $rules_cmd --files "$files_csv" --diff-files "$files_csv" ${base_args[@]+"${base_args[@]}"} --out json 2>/dev/null)"
  rc=$?
  set -e

  # CRITICAL violation present? Check both exit code and JSON severity.
  if [[ "$rc" -ne 0 ]] || printf '%s' "$out" | grep -q '"severity":"CRITICAL"'; then
    emit_gate "rules" "false" "critical rules violation"
  else
    emit_gate "rules" "true" "no critical violations"
  fi
}

# ---- gate 3: placeholders ---------------------------------------------------

run_placeholders_gate() {
  local rules_cmd="${MB_RULES_CHECK_CMD:-}"
  [[ -z "$rules_cmd" ]] && rules_cmd="bash $SCRIPT_DIR/mb-rules-check.sh"
  local files_csv rc
  files_csv="$(changed_files_csv)"

  set +e
  (cd "$DIR" && MB_PLACEHOLDER_DENY="$PLACEHOLDER_DENY" \
    $rules_cmd --placeholders-only --files "$files_csv" --out json) >/dev/null 2>&1
  rc=$?
  set -e

  if [[ "$rc" -ne 0 ]]; then
    emit_gate "placeholders" "false" "placeholder marker found"
  else
    emit_gate "placeholders" "true" "no placeholders"
  fi
}

# ---- run gates --------------------------------------------------------------

if [[ "$GATES_ENABLED" != "true" ]]; then
  printf '[mb-done-gates] done_gates disabled in config — skipping all gates\n' >&2
  exit 0
fi

run_tests_gate
run_rules_gate
run_placeholders_gate

# ---- verdict (only REQUIRED gate failures block) ----
gate_to_required_name() {
  case "$1" in
    tests)        printf 'tests_pass' ;;
    rules)        printf 'no_critical_violations' ;;
    placeholders) printf 'no_placeholders' ;;
    *)            printf '%s' "$1" ;;
  esac
}

is_required() {
  local req_name="$1"
  local IFS=,
  local r
  for r in $REQUIRED_CSV; do
    [[ "${r// /}" == "$req_name" ]] && return 0
  done
  return 1
}

REQUIRED_FAILED_GATES=()
for g in "${FAILED_GATES[@]+"${FAILED_GATES[@]}"}"; do
  if is_required "$(gate_to_required_name "$g")"; then
    REQUIRED_FAILED_GATES+=("$g")
  fi
done

if [[ "${#REQUIRED_FAILED_GATES[@]}" -eq 0 ]]; then
  exit 0
fi

GATES_SUMMARY="$(IFS=,; printf '%s' "${REQUIRED_FAILED_GATES[*]}")"

if [[ "$FORCE" -ne 1 ]]; then
  printf '[mb-done-gates] FAIL — required gates failed: %s (use --force --reason "<line>" to override)\n' \
    "$GATES_SUMMARY" >&2
  exit 2
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)"
TMP_DIR="$MB/tmp"
mkdir -p "$TMP_DIR"
FAILURE_JSON="$TMP_DIR/done-gate-failure-$TS.json"

{
  printf '{"forced_at":"%s","reason":"%s","required_failed_gates":[' "$TS" "$(json_escape_raw "$REASON")"
  for i in "${!REQUIRED_FAILED_GATES[@]}"; do
    (( i > 0 )) && printf ','
    printf '"%s"' "${REQUIRED_FAILED_GATES[$i]}"
  done
  printf '],"all_failed_gates":['
  for i in "${!FAILED_GATES[@]}"; do
    (( i > 0 )) && printf ','
    printf '"%s"' "${FAILED_GATES[$i]}"
  done
  printf '],"gates":['
  for i in "${!GATE_LINES[@]}"; do
    (( i > 0 )) && printf ','
    printf '%s' "${GATE_LINES[$i]}"
  done
  printf ']}\n'
} > "$FAILURE_JSON"

PROGRESS="$MB_U/progress.md"
TODAY="$(date +%Y-%m-%d)"
[[ -f "$PROGRESS" ]] || printf '# Progress\n' > "$PROGRESS"

if ! grep -qF "## $TODAY" "$PROGRESS"; then
  printf '\n## %s\n' "$TODAY" >> "$PROGRESS"
fi
printf '\n### NOTE: /mb done --force — gates failed: %s: %s\n' \
  "$GATES_SUMMARY" "$REASON" >> "$PROGRESS"

printf '[mb-done-gates] FORCED past required failed gates (%s). NOTE appended to progress.md; detail: %s\n' \
  "$GATES_SUMMARY" "$FAILURE_JSON" >&2
exit 0
