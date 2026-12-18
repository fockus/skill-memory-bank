#!/usr/bin/env bash
# _test_select.sh — targeted test selection for mb-test-run.sh.
#
# Sourced, functions only. Reads the caller's globals DIR, CHANGED_SINCE,
# FILES_ARG; select_tests sets SELECTION, SELECT_REASON and the
# per-stack arrays SEL_BATS / SEL_PY / SEL_GO.
#
# A changed file maps to: itself when it is a test; tests by naming convention
# (foo.py -> test_foo*.py / foo_test.py, x.sh -> test_x*.bats, x.go -> its
# package dir); tests from a fresh code graph (mb-graph-query.py tests --file).

# shellcheck disable=SC2034  # SELECTION / SELECT_REASON / SEL_* are read by the caller
_TEST_SELECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Test stacks present in DIR, in run order. One candidate runs as before; with
# several, python/go join only when they have test files (mixed repos run all).
detect_test_stacks() {
  local -a cands=()
  local has_py=0 has_go=0
  [[ -n "$(find_bats_files)" ]] && cands+=(bats)
  if [[ "$STACK" == "python" ]]; then has_py=1; fi
  if [[ "$STACK" == "go" ]]; then has_go=1; fi
  if [[ "$STACK" == "multi" ]]; then
    if [[ -f "$DIR/pyproject.toml" || -f "$DIR/requirements.txt" || -f "$DIR/setup.py" ]]; then has_py=1; fi
    if [[ -f "$DIR/go.mod" ]]; then has_go=1; fi
  fi
  (( has_py )) && cands+=(python)
  (( has_go )) && cands+=(go)
  if (( ${#cands[@]} > 1 )); then
    local c
    for c in "${cands[@]}"; do
      case "$c" in
        python) [[ -n "$(find_named_tests 'test_*.py')$(find_named_tests '*_test.py')" ]] || continue ;;
        go) [[ -n "$(find_named_tests '*_test.go')" ]] || continue ;;
      esac
      printf '%s\n' "$c"
    done
  elif (( ${#cands[@]} == 1 )); then
    printf '%s\n' "${cands[0]}"
  fi
}

# Changed paths relative to DIR, one per line. Returns 1 on an invalid ref.
list_changed_files() {
  local f dir_abs
  dir_abs="$(cd "$DIR" 2>/dev/null && pwd -P || printf '%s' "$DIR")"
  if [[ -n "$CHANGED_SINCE" ]]; then
    git -C "$DIR" rev-parse --verify --quiet "${CHANGED_SINCE}^{commit}" >/dev/null 2>&1 || return 1
    git -C "$DIR" diff --name-only --relative "$CHANGED_SINCE" -- 2>/dev/null || return 1
    git -C "$DIR" ls-files --others --exclude-standard 2>/dev/null || true
  fi
  if [[ -n "$FILES_ARG" ]]; then
    printf '%s\n' "$FILES_ARG" | tr ',' '\n' | while IFS= read -r f; do
      f="${f#./}"
      f="${f#"$dir_abs"/}"
      [ -n "$f" ] && printf '%s\n' "$f"
    done
  fi
  return 0
}

# Shared test infrastructure: a change here can affect any test.
is_test_infra() {
  case "$1" in
    tests/lib/*|tests/*/lib/*|*/tests/lib/*|*/tests/*/lib/*) return 0 ;;
    tests/*helpers*|*/tests/*helpers*) return 0 ;;
  esac
  case "${1##*/}" in
    conftest.py|pytest.ini|pyproject.toml|setup.cfg|setup.py|tox.ini) return 0 ;;
    requirements*.txt|poetry.lock|uv.lock|Pipfile|Pipfile.lock) return 0 ;;
    package.json|package-lock.json|yarn.lock|pnpm-lock.yaml|go.mod|go.sum) return 0 ;;
  esac
  return 1
}

is_runnable_test() {
  case "${1##*/}" in
    test_*.py|*_test.py|*.bats|*_test.go) return 0 ;;
  esac
  return 1
}

# git_files [pathspec…] — files git sees under DIR (tracked + untracked, ignored ones skipped),
# existing on disk, fixtures and the bank left out. Exit 1 outside a work tree. Git's view
# keeps out nested worktrees (`.claude/worktrees/…`), whose tests check another checkout.
git_files() {
  git -C "$DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 1
  local f
  git -C "$DIR" ls-files --cached --others --exclude-standard -- "$@" 2>/dev/null |
    while IFS= read -r f; do
      case "/$f" in */fixtures/* | */.memory-bank/*) continue ;; esac
      [ -f "$DIR/$f" ] && printf '%s\n' "$f"
    done
  return 0
}

# Test files under DIR named like $1 (glob), vendored dirs pruned.
find_named_tests() {
  git_files ":(glob)**/$1" && return 0
  local f
  find "$DIR" \( -name .git -o -name .venv -o -name venv -o -name node_modules \
    -o -name .memory-bank -o -name fixtures \) -prune -o -type f -name "$1" -print 2>/dev/null |
    while IFS= read -r f; do printf '%s\n' "${f#"$DIR"/}"; done
}

# Candidate tests for one changed path (relative to DIR), one per line.
# $2 = 1 when the code graph is fresh.
map_changed_file() {
  local path="$1" graph_fresh="$2" base stem s dir
  if is_runnable_test "$path"; then
    [ -f "$DIR/$path" ] && printf '%s\n' "$path"
    return 0
  fi
  base="${path##*/}"
  stem="${base%.*}"
  for s in "$stem" "${stem//-/_}"; do
    case "$base" in
      *.py) find_named_tests "test_${s}*.py"; find_named_tests "${s}_test.py" ;;
      *.sh|*.bash) find_named_tests "test_${s}*.bats" ;;
    esac
  done
  case "$base" in
    *.go)
      dir="$(dirname "$path")"
      if compgen -G "$DIR/$dir/*_test.go" >/dev/null; then printf '%s\n' "$dir"; fi
      ;;
  esac
  if [[ "$graph_fresh" == "1" ]]; then
    python3 "$_TEST_SELECT_DIR/mb-graph-query.py" tests --graph "$DIR/.memory-bank/codebase/graph.json" \
      --file "$path" --json 2>/dev/null |
      python3 -c 'import json,sys
try: print("\n".join(json.load(sys.stdin).get("test_files") or []))
except ValueError: pass' 2>/dev/null |
      while IFS= read -r s; do
        is_runnable_test "$s" && [ -f "$DIR/$s" ] && printf '%s\n' "$s"
      done
  fi
  return 0
}

# package_tests <path> — the runnable tests of the nearest directory above <path> that has any
# (the repository root excluded: that would be the whole suite).
package_tests() {
  local dir="$1" found
  while dir="$(dirname "$dir")" && [[ "$dir" != "." && "$dir" != "/" ]]; do
    found="$({ git_files "$dir" || find "$DIR/$dir" \( -name fixtures -o -name node_modules -o -name .venv \) -prune -o -type f -print 2>/dev/null; } |
      { grep -E '(^|/)(test_[^/]*\.py|[^/]*_test\.py|[^/]*\.bats|[^/]*_test\.go)$' || true; } |
      sort | while IFS= read -r f; do
        f="${f#"$DIR"/}"
        case "$f" in (*.go) dirname "$f" ;; (*) printf '%s\n' "$f" ;; esac
      done | sort -u)"
    if [[ -n "$found" ]]; then printf '%s\n' "$found"; return 0; fi
  done
  return 0
}

# select_tests <stacks> — fill SEL_BATS / SEL_PY / SEL_GO from the changed
# files, keeping only stacks listed in <stacks> (output of detect_test_stacks).
# A targeted request never turns into a full run (AGR-134): a changed file that
# maps to no test, or shared test infrastructure, selects the tests of its
# package (package_tests) and the reason names it. SELECTION=targeted when any
# array is non-empty; otherwise SELECTION=none, nothing runs, and SELECT_REASON
# says why — the full suite runs before a push or PR.
select_tests() {
  local stacks="$1" changed f mapped candidates="" widened="" unmapped="" graph="$DIR/.memory-bank/codebase/graph.json" fresh=0
  local pending="the full suite runs before a push or PR"
  SELECTION="none"
  SEL_BATS=(); SEL_PY=(); SEL_GO=()
  if ! changed="$(list_changed_files)"; then
    SELECT_REASON="invalid ref: $CHANGED_SINCE — no tests selected; $pending"
    return 0
  fi
  changed="$(printf '%s\n' "$changed" | sed '/^$/d' | sort -u)"
  if [[ -z "$changed" ]]; then
    SELECT_REASON="no changed files"
    return 0
  fi
  if [[ -f "$graph" ]] && python3 "$_TEST_SELECT_DIR/mb-graph-query.py" status --graph "$graph" \
      --src-root "$DIR" --json 2>/dev/null | grep -q '"stale": false'; then
    fresh=1
  fi
  while IFS= read -r f; do
    mapped=""
    is_test_infra "$f" || mapped="$(map_changed_file "$f" "$fresh")"
    if [[ -z "$mapped" ]]; then
      mapped="$(package_tests "$f")"
      if [[ -n "$mapped" ]]; then widened="${widened:+$widened, }$f"; else unmapped="${unmapped:+$unmapped, }$f"; fi
    fi
    candidates="$candidates"$'\n'"$mapped"
  done <<< "$changed"
  candidates="$(printf '%s\n' "$candidates" | sed '/^$/d' | sort -u)"
  while IFS= read -r f; do
    case "$f" in
      "") ;;
      *.bats) if [[ "$stacks" == *bats* ]]; then SEL_BATS+=("$f"); fi ;;
      *.py) if [[ "$stacks" == *python* ]]; then SEL_PY+=("$f"); fi ;;
      *) if [[ "$stacks" == *go* && -d "$DIR/$f" ]]; then SEL_GO+=("./$f"); fi ;;
    esac
  done <<< "$candidates"
  if (( ${#SEL_BATS[@]} + ${#SEL_PY[@]} + ${#SEL_GO[@]} == 0 )); then
    SELECT_REASON="no tests mapped to changed files: ${unmapped:-$widened} — nothing ran; $pending"
    return 0
  fi
  SELECTION="targeted"
  [[ -z "$widened" ]] || SELECT_REASON="ran the package tests of: $widened"
  [[ -z "$unmapped" ]] || SELECT_REASON="${SELECT_REASON:+$SELECT_REASON; }no tests mapped to: $unmapped"
  refuse_wide_selection "$stacks"
}

# suite_size <stacks> — how many test files (go: packages) the full run of <stacks> executes.
suite_size() {
  local n=0
  [[ "$1" != *bats* ]] || n=$((n + $(find_bats_files | grep -c . || true)))
  [[ "$1" != *python* ]] || n=$((n + $({ find_named_tests 'test_*.py'; find_named_tests '*_test.py'; } | sort -u | grep -c . || true)))
  [[ "$1" != *go* ]] || n=$((n + $(find_named_tests '*_test.go' | xargs -n1 dirname 2>/dev/null | sort -u | grep -c . || true)))
  printf '%s\n' "$n"
}

# A targeted selection over half of the suite is the full suite in practice, and that
# runs once before a release (AGR-134/142, AGR-145): nothing runs unless ALLOW_FULL=1.
refuse_wide_selection() {
  local picked=$(( ${#SEL_BATS[@]} + ${#SEL_PY[@]} + ${#SEL_GO[@]} )) total
  [[ "${ALLOW_FULL:-0}" != "1" ]] || return 0
  total="$(suite_size "$1")"
  (( picked * 2 > total )) || return 0
  SELECTION="none"
  SEL_BATS=(); SEL_PY=(); SEL_GO=()
  SELECT_REASON="selected $picked of $total test files — effectively the full suite, which runs before a release (AGR-134/142); nothing ran. Run it anyway with --allow-full${SELECT_REASON:+ ($SELECT_REASON)}"
}
