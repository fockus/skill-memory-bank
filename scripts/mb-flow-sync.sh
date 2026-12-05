#!/usr/bin/env bash
# mb-flow-sync.sh — regenerate the `mb-flow` runtime fence in status.md (dynamic-flow Task 3).
#
# Usage:
#   mb-flow-sync.sh [mb_path] [--route R] [--phase k/n] [--phases a,b,c]
#                   [--checks JSON] [--gate PASS|FAIL]
#                   [--last-verify-sha SHA] [--stall-count N]
#                   [--stop-reason REASON]
#
# Effects (REQ-DF-030/031/032; design ADR-5 + L4 Interfaces):
#   - Between `<!-- mb-flow -->` and `<!-- /mb-flow -->` fences in status.md, emit ONLY
#     the genuinely-new runtime fields: route, current_phase, phases, checks{8}, gate,
#     last_verify_sha, stall_count, stop_reason. Everything else stays a POINTER to its SSOT — no
#     goal/DoD/tasks are duplicated into the fence.
#   - First write CREATES the fence (appended to status.md; status.md is created if absent).
#   - Re-write is IDEMPOTENT: same inputs → byte-identical status.md.
#   - Content OUTSIDE the fence is preserved byte-for-byte (including CRLF line endings).
#   - A PARTIAL write MERGES: fields (and individual `checks` keys) not named on
#     the command line keep their current fence value. The fence has several
#     independent producers — mb-flow-route.sh writes --route, the verify step
#     writes --checks/--gate, mb-drive-stop.sh writes --stop-reason — so a
#     regenerate-from-defaults write would let each producer erase the others.
#     A field that IS named always wins, including when it is set back to `-`.
#   - Unset fields with nothing to preserve render as the `-` placeholder; they
#     are never dropped.
#   - Fence markers inside Markdown code blocks (``` or ~~~, CommonMark style:
#     0-3 leading spaces, ≥3 of same char; closer ≥ opener length, same char)
#     are ignored; only real (non-code-fenced) markers are the runtime fence.
#   - Malformed marker state (orphan open, orphan close, duplicate pairs) causes a
#     non-zero exit and leaves status.md completely unchanged.
#   - goal.md is NEVER opened for writing (durable-only, REQ-DF-031).
#   - No standalone flow-state.json is authored as primary state (REQ-DF-032); the fence
#     in status.md is the only runtime store.
#
# Flags (all optional; first-write defaults fill the rest with `-`):
#   --route R              chosen route name (e.g. code-change|bugfix|arch|migration|research)
#   --phase k/n            current phase as "k/n"
#   --phases a,b,c         phase names (CSV) → rendered flow-style `[a, b, c]`
#   --checks JSON          object with any of: tests rules lint build mb_updated no_todo
#                          diff_scope acceptance (missing keys render as `-`)
#   --gate PASS|FAIL       firewall gate verdict
#   --last-verify-sha SHA  sha of the last mb-flow-verify run
#   --stall-count N        consecutive no-progress iterations
#   --stop-reason REASON   why the drive loop stopped, one line (drive-loop
#                          Task 4 / REQ-DR-033). Closed vocabulary, written by
#                          scripts/mb-drive-stop.sh: success | budget |
#                          human:check-broke[:<check>] | human:max-cycle |
#                          human:stall | human:undecidable. Unset keeps the
#                          current fence value (`-` when there is none).
#
# Portability:
#   - single-writer lock is mkdir-based (macOS bash 3.2 has no flock)
#   - bash 3.2 safe: empty array expansion guarded with ${#arr[@]} > 0 check
#   - byte-preservation uses binary-mode read/write (newline="") to keep CRLF intact
#   - bank resolution goes through _lib.sh::mb_resolve_path
#
# Exit: 0 OK, 1 bad bank / malformed fence / write error, 2 lock timeout / internal error.

set -euo pipefail

# Use BASH_SOURCE so the script resolves its own dir even when sourced by tests.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck source=_lib.sh
source "$SCRIPT_DIR/_lib.sh"

LOCK_TIMEOUT="${MB_FLOW_LOCK_TIMEOUT:-10}"
LOCK_TTL="${MB_FLOW_LOCK_TTL:-120}"

# Atomic mkdir lock (mirrors mb-handoff.sh::_lock_acquire). Breaks a lock older than TTL.
# On acquire, writes a unique owner token and echoes it for ownership-proof at release.
_lock_acquire() {
  local lock="$1" timeout="$2" ttl="$3" waited=0 age now token
  token="$$-${RANDOM:-0}"
  while true; do
    if mb_mkdir_excl "$lock"; then
      printf '%s' "$token" > "$lock/owner" 2>/dev/null || true
      printf '%s' "$token"
      return 0
    fi
    age="$(mb_mtime "$lock")"
    if [ -n "$age" ]; then
      now="$(date +%s)"
      if [ "$((now - age))" -gt "$ttl" ]; then
        rm -rf "$lock" 2>/dev/null || true
        continue
      fi
    fi
    if [ "$waited" -ge "$timeout" ]; then
      return 1
    fi
    sleep 1
    waited=$((waited + 1))
  done
}

# Release a lock ONLY if we still own it (token compare guards against a newer writer).
_lock_release() {
  local lock="$1" token="${2:-}" current
  [ -z "$token" ] && return 0
  current="$(cat "$lock/owner" 2>/dev/null || true)"
  if [ "$current" = "$token" ]; then
    rm -rf "$lock" 2>/dev/null || true
  fi
}

usage() {
  sed -n '2,50p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

# Regenerate the fence under a single-writer lock with copy-then-atomic-rename.
# FIX-CYCLE1 Defect 1: called without extra args when pass_through is empty, so
# we never expand an empty array under set -u (bash 3.2 "unbound variable" bug).
sync_flow() {
  local mb="$1"; shift
  # open-Q2 WRITER-BOUNDARY guard (DoD#3): the <!-- mb-flow --> fence is written
  # ONCE, serially, by the INITIATOR — NEVER by a fan-out branch. mb-fanout.sh
  # exports MB_FANOUT_BRANCH_INDEX into every branch, so its presence here means a
  # branch reached the fence WRITER directly — via this script's CLI, via
  # mb-flow-route.sh, or via the mb-flow-branch-sink.sh wrapper. Refuse at the
  # writer itself so the guard is airtight regardless of entry path. We return
  # BEFORE acquiring the lock or touching status.md. The initiator has no such var
  # and is unaffected; this is a no-op in every non-fan-out flow.
  if [ -n "${MB_FANOUT_BRANCH_INDEX:-}" ]; then
    printf '[mb-flow-sync] refusing to write the mb-flow fence from a fan-out branch context (MB_FANOUT_BRANCH_INDEX=%s) — the fence is initiator-only, written once serially (open-Q2/DoD#3)\n' "$MB_FANOUT_BRANCH_INDEX" >&2
    return 1
  fi
  local status_file="$MB_U/status.md"
  local lock="$mb/.flow.lock"

  mkdir -p "$mb"

  local token
  if ! token="$(_lock_acquire "$lock" "$LOCK_TIMEOUT" "$LOCK_TTL")"; then
    printf '[mb-flow-sync] could not acquire lock %s within %ss\n' "$lock" "$LOCK_TIMEOUT" >&2
    return 2
  fi
  HELD_LOCK="$lock" HELD_TOKEN="$token" # globals: the trap runs after the locals are gone
  trap '_lock_release "$HELD_LOCK" "$HELD_TOKEN"' EXIT

  local tmp="$mb/.status.flow.tmp.$$"
  # Render into a temp file; Python handles fence detection, byte-preservation, and
  # CRLF-safe I/O. status.md is the ONLY file this script writes; goal.md is never opened.
  if ! MB_FLOW_STATUS="$status_file" MB_FLOW_TMP="$tmp" \
        "${MB_PYTHON:-python3}" - "$@" <<'PY'
import json
import os
import re
import sys

status_path = os.environ["MB_FLOW_STATUS"]
tmp_path = os.environ["MB_FLOW_TMP"]

PLACEHOLDER = "-"
CHECK_KEYS = [
    "tests", "rules", "lint", "build",
    "mb_updated", "no_todo", "diff_scope", "acceptance",
]
FENCE_OPEN  = "<!-- mb-flow -->"
FENCE_CLOSE = "<!-- /mb-flow -->"

# ---------------------------------------------------------------------------
# Flag parser
# ---------------------------------------------------------------------------
args = sys.argv[1:]
opts = {
    "route": None,
    "phase": None,
    "phases": None,
    "checks": None,
    "gate": None,
    "last-verify-sha": None,
    "stall-count": None,
    "stop-reason": None,
}
i = 0
while i < len(args):
    a = args[i]
    if a.startswith("--"):
        key = a[2:]
        if key not in opts:
            print(f"[mb-flow-sync] unknown flag: {a}", file=sys.stderr)
            sys.exit(1)
        if i + 1 >= len(args):
            print(f"[mb-flow-sync] flag {a} needs a value", file=sys.stderr)
            sys.exit(1)
        opts[key] = args[i + 1]
        i += 2
    else:
        print(f"[mb-flow-sync] unexpected argument: {a}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Field renderers
# ---------------------------------------------------------------------------
def render_scalar(v):
    v = (v or "").strip()
    return v if v else PLACEHOLDER


def render_phases(raw):
    if raw is None:
        return PLACEHOLDER
    items = [p.strip() for p in raw.split(",") if p.strip()]
    if not items:
        return PLACEHOLDER
    return "[" + ", ".join(items) + "]"


def parse_checks_arg(raw):
    """Decode --checks JSON into a {key: rendered_value} merge-map.

    FIX-CYCLE2 MAJOR-1: keyed on PRESENCE, not truthiness. A key named with an
    empty/null value is an explicit RESET, so it must enter the merge-map as the
    placeholder — dropping it would let the previous verdict survive a write that
    deliberately cleared it ("a passed flag always wins" holds per check key too).
    """
    parsed = {}
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[mb-flow-sync] --checks is not valid JSON: {exc}", file=sys.stderr)
            sys.exit(1)
        if not isinstance(parsed, dict):
            print("[mb-flow-sync] --checks must be a JSON object", file=sys.stderr)
            sys.exit(1)
    out = {}
    for k in CHECK_KEYS:
        if k not in parsed:
            continue
        val = parsed[k]
        val = "" if val is None else str(val).strip()
        out[k] = val if val else PLACEHOLDER
    return out


def render_checks(values):
    parts = [f"{k}: {values.get(k) or PLACEHOLDER}" for k in CHECK_KEYS]
    return "{ " + ", ".join(parts) + " }"


# ---------------------------------------------------------------------------
# FIX-CYCLE2: CommonMark-compliant fenced-code-block detector.
#
# A code fence opener is: 0-3 leading spaces, then a run of ≥3 of the SAME
# character (all backticks OR all tildes).  A closer must use the SAME char
# and a run of AT LEAST the opener length (trailing whitespace allowed).
# A line of a DIFFERENT char, or a SHORTER run, does NOT close the fence.
# Markers are "real" only when found OUTSIDE any open code fence.
#
# Returns a list of (line_index, marker_type) tuples where marker_type is
# "open" or "close", only for markers that are NOT inside a code block.
# ---------------------------------------------------------------------------
def find_real_fence_markers(lines):
    """Return list of (lineno, 'open'|'close') for markers outside code blocks."""
    # opener_re captures: up to 3 leading spaces, then the fence char and run.
    opener_re = re.compile(r"^( {0,3})(`{3,}|~{3,})")
    in_code = False
    code_char = ""
    code_len = 0
    result = []
    for idx, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        m = opener_re.match(bare)
        if not in_code:
            if m:
                fence_run = m.group(2)
                after = bare[m.end():]
                # CommonMark: a BACKTICK fence's info string may NOT contain a
                # backtick (tilde fences are exempt). A line like ```js`weird is
                # therefore NOT a valid opener — treat it as ordinary text so any
                # real mb-flow markers that follow are not hidden inside phantom code.
                if not (fence_run[0] == "`" and "`" in after):
                    code_char = fence_run[0]
                    code_len = len(fence_run)
                    in_code = True
                    continue  # opener line: never a marker
        else:
            # Inside a code block: look for a closing fence.
            # Closer: 0-3 leading spaces, ≥ opener-length of the SAME char,
            # then only optional trailing whitespace.
            if m:
                fence_run = m.group(2)
                if fence_run[0] == code_char and len(fence_run) >= code_len:
                    # Trailing content after the fence run must be whitespace only.
                    after = bare[m.end():]
                    if not after.strip():
                        in_code = False
                        code_char = ""
                        code_len = 0
                        continue  # closer line: never a marker
            # Still inside: skip marker check.
            continue
        # Outside a code block: check for runtime markers (exact match after
        # stripping line endings; leading/trailing spaces are NOT stripped
        # because the markers themselves must appear verbatim at the line start).
        if bare == FENCE_OPEN:
            result.append((idx, "open"))
        elif bare == FENCE_CLOSE:
            result.append((idx, "close"))
    # `in_code` is still True iff EOF was reached inside an unterminated fence —
    # the caller treats that as "no safe insertion point outside code".
    return result, in_code


def validate_markers(markers):
    """
    Validate that markers are either:
      - [] (no fence yet — first write)
      - [(i,'open'), (j,'close')] with i < j (exactly one well-formed pair)
    Returns (is_valid, error_message_or_none, open_lineno_or_None, close_lineno_or_None).
    """
    if not markers:
        return True, None, None, None
    if len(markers) == 2:
        (i, t1), (j, t2) = markers
        if t1 == "open" and t2 == "close" and i < j:
            return True, None, i, j
    # Any other count or order is malformed.
    types = [t for _, t in markers]
    msg = (
        f"[mb-flow-sync] malformed fence state in status.md: found {len(markers)} "
        f"real marker(s) {types}; expected 0 or exactly one open/close pair. "
        "Fix status.md manually and re-run."
    )
    return False, msg, None, None


# ---------------------------------------------------------------------------
# FIX-CYCLE2 FIX-1: read the CURRENT fence body so a partial write can merge
# instead of regenerating every field from defaults. Values are read back in
# their already-rendered form (`code-change`, `[a, b]`, `{ tests: pass, ... }`),
# so preserving one is a straight copy — no re-parsing of our own output.
# ---------------------------------------------------------------------------
FIELD_RE = re.compile(r"^([A-Za-z_]+):[ \t]?(.*)$")


def parse_existing_fence(lines, open_idx, close_idx):
    """Return {fence_field: rendered_value} for the current body ({} if no fence)."""
    prev = {}
    if open_idx is None:
        return prev
    for line in lines[open_idx + 1:close_idx]:
        m = FIELD_RE.match(line.rstrip("\r\n"))
        if m:
            prev[m.group(1)] = m.group(2).strip()
    return prev


def parse_rendered_checks(rendered):
    """Split a rendered `{ tests: pass, ... }` blob back into a key→value map.

    Splitting on a lookahead of the KNOWN keys keeps a value that itself
    contains ", " from swallowing the next pair.

    FIX-CYCLE2 MAJOR-2: the alternation MUST be grouped — `(?=a|b|c:)` binds the
    colon to the last branch only, so every other key matched bare and tore
    values like "fail, rules pending" in half (the tail was then dropped).

    Known ceiling: a value containing a LITERAL ", <check-key>: " is
    indistinguishable from a real pair boundary in the rendered form, so it
    re-splits there. Check verdicts are short tokens (pass/fail/skip), and the
    round-trip only runs when a writer passes --checks again (an absent --checks
    copies the line verbatim), so this stays theoretical. Upgrade path if it ever
    bites: escape ", " on render instead of parsing the rendered form back.
    """
    out = {}
    inner = (rendered or "").strip()
    if inner.startswith("{"):
        inner = inner[1:]
    if inner.endswith("}"):
        inner = inner[:-1]
    inner = inner.strip()
    if not inner:
        return out
    lookahead = "(?:" + "|".join(CHECK_KEYS) + "):"
    for part in re.split(rf",\s*(?={lookahead})", inner):
        k, sep, v = part.partition(":")
        k = k.strip()
        v = v.strip()
        if sep and k in CHECK_KEYS and v and v != PLACEHOLDER:
            out[k] = v
    return out


# ---------------------------------------------------------------------------
# FIX-CYCLE1 Defect 3: Read in binary mode (newline="") so CRLF bytes are
# preserved exactly. We work with the raw bytes for the outside regions and
# only touch the fence span.
# ---------------------------------------------------------------------------
if os.path.exists(status_path):
    with open(status_path, "rb") as fh:
        raw_bytes = fh.read()
else:
    raw_bytes = b""

# Decode as UTF-8 text (keeping line endings intact via splitlines(keepends=True))
# for line-aware fence detection, then reconstruct bytes from slices.
text = raw_bytes.decode("utf-8")
lines = text.splitlines(keepends=True)

markers, eof_in_code = find_real_fence_markers(lines)
valid, err_msg, open_idx, close_idx = validate_markers(markers)
if not valid:
    print(err_msg, file=sys.stderr)
    sys.exit(1)
if eof_in_code and open_idx is None:
    # No existing mb-flow pair to update in place, AND status.md ends inside an
    # unterminated Markdown code fence: appending the fence at EOF would bury it
    # INSIDE that open code block (breaking idempotency on the next run). There is
    # no safe insertion point — fail loud, leave status.md byte-unchanged.
    # (When a real pair DOES exist we update it in place and the trailing content,
    # broken fence included, is preserved verbatim — so that case is allowed.)
    print(
        "[mb-flow-sync] status.md ends inside an unterminated Markdown code "
        "fence — no safe place to write the mb-flow fence. Fix status.md and re-run.",
        file=sys.stderr,
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# Build the replacement fence block (always LF line endings — it's newly
# generated). Every field is either RENDERED from the flag that was passed or
# PRESERVED from the existing fence; with no fence yet, preservation yields the
# `-` placeholder, so a first write is unchanged.
# ---------------------------------------------------------------------------
prev = parse_existing_fence(lines, open_idx, close_idx)


def resolve(opt_key, field, renderer):
    if opts[opt_key] is not None:
        return renderer(opts[opt_key])
    kept = prev.get(field, "")
    return kept if kept else PLACEHOLDER


route     = resolve("route", "route", render_scalar)
phase     = resolve("phase", "current_phase", render_scalar)
phases    = resolve("phases", "phases", render_phases)
gate      = resolve("gate", "gate", render_scalar)
last_sha  = resolve("last-verify-sha", "last_verify_sha", render_scalar)
stall     = resolve("stall-count", "stall_count", render_scalar)
stop      = resolve("stop-reason", "stop_reason", render_scalar)

# checks merge per KEY: --checks names only the checks that just ran, so the
# keys it omits keep their previous verdict instead of resetting to `-`.
# When --checks is absent entirely there is nothing to merge, so the previous
# line is copied VERBATIM — same as every scalar field, and no round-trip
# through the renderer that a writer never asked for.
if opts["checks"] is None:
    checks = prev.get("checks", "") or render_checks({})
else:
    check_values = parse_rendered_checks(prev.get("checks", ""))
    check_values.update(parse_checks_arg(opts["checks"]))
    checks = render_checks(check_values)

body = "\n".join([
    f"route: {route}",
    f"current_phase: {phase}",
    f"phases: {phases}",
    f"checks: {checks}",
    f"gate: {gate}",
    f"last_verify_sha: {last_sha}",
    f"stall_count: {stall}",
    f"stop_reason: {stop}",
])
new_block_str = f"{FENCE_OPEN}\n{body}\n{FENCE_CLOSE}\n"
new_block_bytes = new_block_str.encode("utf-8")

if open_idx is None:
    # --- First write: append a fresh fence, preserving prior bytes exactly. ---
    if raw_bytes == b"":
        new_bytes = new_block_bytes
    elif raw_bytes.endswith(b"\n\n"):
        new_bytes = raw_bytes + new_block_bytes
    elif raw_bytes.endswith(b"\n"):
        new_bytes = raw_bytes + b"\n" + new_block_bytes
    else:
        new_bytes = raw_bytes + b"\n\n" + new_block_bytes
else:
    # --- Replace exactly the open→close span (byte offsets), preserving everything
    # outside in raw binary form.
    # Compute byte offset of the start of the open-marker line.
    prefix_bytes = "".join(lines[:open_idx]).encode("utf-8")
    # Byte offset of end of the close-marker line (including its trailing newline).
    suffix_start_line = close_idx + 1
    if suffix_start_line < len(lines):
        suffix_bytes = "".join(lines[suffix_start_line:]).encode("utf-8")
    else:
        suffix_bytes = b""
    new_bytes = prefix_bytes + new_block_bytes + suffix_bytes

# Write to tmp; the shell does the atomic rename.
with open(tmp_path, "wb") as fh:
    fh.write(new_bytes)
PY
  then
    rm -f "$tmp" 2>/dev/null || true
    _lock_release "$lock" "$token"
    trap - EXIT
    printf '[mb-flow-sync] fence render failed\n' >&2
    return 1
  fi

  # Atomic replace: the old status.md stays intact until this rename succeeds.
  mv -f "$tmp" "$status_file"

  _lock_release "$lock" "$token"
  trap - EXIT

  printf '[mb-flow-sync] status=%s\n' "$status_file"
  return 0
}

main() {
  local mb_arg=""
  # FIX-CYCLE1 Defect 1: Use an explicit counter instead of relying on an array
  # that may be empty, which triggers "unbound variable" under bash 3.2 set -u.
  # We still collect into pass_through[] but guard the call site with ${#} > 0.
  local pass_through
  pass_through=()

  while [ "$#" -gt 0 ]; do
    case "$1" in
      -h|--help)
        usage
        return 0
        ;;
      --route|--phase|--phases|--checks|--gate|--last-verify-sha|--stall-count|--stop-reason)
        if [ "$#" -lt 2 ]; then
          printf '[mb-flow-sync] flag %s needs a value\n' "$1" >&2
          return 1
        fi
        pass_through+=("$1" "$2")
        shift 2
        ;;
      --)
        shift
        ;;
      -*)
        printf '[mb-flow-sync] unknown flag: %s\n' "$1" >&2
        usage >&2
        return 1
        ;;
      *)
        if [ -z "$mb_arg" ]; then
          mb_arg="$1"
        else
          printf '[mb-flow-sync] unexpected argument: %s\n' "$1" >&2
          return 1
        fi
        shift
        ;;
    esac
  done

  local mb
  mb="$(mb_resolve_path "$mb_arg")"
  MB_U="$(mb_user_dir "$mb")"
  if [ ! -d "$mb" ]; then
    printf '[mb-flow-sync] .memory-bank not found at: %s\n' "$mb" >&2
    return 1
  fi

  # FIX-CYCLE1 Defect 1: Guard expansion of pass_through — bash 3.2 raises
  # "unbound variable" for "${empty_array[@]}" under set -u. By checking the
  # count first, we never expand an empty array.
  if [ "${#pass_through[@]}" -gt 0 ]; then
    sync_flow "$mb" "${pass_through[@]}"
  else
    sync_flow "$mb"
  fi
}

main "$@"
