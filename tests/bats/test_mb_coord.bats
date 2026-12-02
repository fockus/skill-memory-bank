#!/usr/bin/env bats
# mb-coord.sh — read the coordination board without loading 200 KB of it.
#
# Contract:
#   `active` prints only what a session must act on: active FREEZEs, HANDOVERs
#   with no matching ACK, the last N entries verbatim (default 3), and one
#   `board:` summary line. Entry type comes from the heading tag
#   (`## FREEZE · …` / `LIFT` / `HANDOVER` / `ACK` / `STATUS`); an untagged
#   entry is STATUS unless its body declares a freeze in a **bolded** marker
#   line, in which case it is reported as a legacy-detected freeze (a freeze
#   missed by the reader risks a destructive git op; one extra line does not).
#   Prose that merely mentions a freeze is not a declaration.
#   `append` writes a canonically tagged entry through a locked atomic append,
#   so what it writes is parseable by `active`.

load 'lib/assert'

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  SCRIPT="$REPO_ROOT/scripts/mb-coord.sh"
  TMPDIR_T="$(mktemp -d)"
  BANK="$TMPDIR_T/bank/.memory-bank"
  mkdir -p "$BANK"
  BOARD="$BANK/COORDINATION.md"
}

teardown() {
  [ -n "${TMPDIR_T:-}" ] && rm -rf "$TMPDIR_T"
}

# pad <n> — filler entries appended after the fixture, so the `--tail` window
# is NOT the entries under test. Without them "is it in the FREEZE section?"
# and "is it in the verbatim tail?" are the same assertion.
pad() {
  local i=1
  while [ "$i" -le "$1" ]; do
    printf '\n## STATUS · 2026-09-09 · main · filler %s\nfiller body %s\n' "$i" "$i" >> "$BOARD"
    i=$((i + 1))
  done
}

@test "coord active: untagged legacy entries without a freeze marker are STATUS, never an active freeze" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## 2026-07-15 — legacy plain entry
Prose body, no markers at all.

## 2026-07-15 — legacy prose mentioning a freeze
Despite the FREEZE REQUEST above, I ran a whole-tree `git stash`.
Работа велась AROUND the active adapter-parity FREEZE above.

## STATUS · 2026-09-06 · main · tagged status
Nothing frozen here.
EOF
  pad 3

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'FREEZE (active): 0'
  refute_substring "$output" 'legacy prose mentioning a freeze'
  refute_substring "$output" 'legacy plain entry'
}

@test "coord active: untagged legacy entry with a bolded FREEZE marker is reported as a legacy freeze" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## 2026-07-15 — adapter-parity governed execution (session 36e70e9c)
Running `/mb work adapter-parity`.

**⚠️ FREEZE REQUEST — do NOT `git rebase`, `git reset --hard`, `git checkout .`, or
whole-tree `git stash` on this working tree while adapter-parity T3–T8 are in flight.**

## STATUS · 2026-09-06 · main · unrelated
body
EOF
  pad 3

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'FREEZE (active): 1'
  assert_substring "$output" 'legacy'
  assert_substring "$output" 'adapter-parity governed execution'
  assert_substring "$output" 'FREEZE REQUEST'
}

@test "coord active: FREEZE without LIFT is active; with a matching LIFT it is not" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## FREEZE · 2026-09-06 · scripts/mb-work.sh
Signature in flight.

## FREEZE · 2026-09-06 · docs/mb-work.md
Rewriting the cost ladder.

## LIFT · 2026-09-06 · scripts/mb-work.sh
Signature published, edit freely.
EOF
  pad 3

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'FREEZE (active): 1'
  assert_substring "$output" 'docs/mb-work.md'
  refute_substring "$output" 'FREEZE · 2026-09-06 · scripts/mb-work.sh'
}

@test "coord active: a LIFT written BEFORE its freeze does not cancel it" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## LIFT · 2026-09-05 · scripts/mb-work.sh
Earlier episode closed.

## FREEZE · 2026-09-06 · scripts/mb-work.sh
New freeze, same scope, still in force.
EOF
  pad 3

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'FREEZE (active): 1'
  assert_substring "$output" 'scripts/mb-work.sh'
}

@test "coord active: HANDOVER without ACK is reported; with a matching ACK it is not" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## HANDOVER · 2026-09-06 · Stage 6 mb-coord
Handing Stage 6 over.

## HANDOVER · 2026-09-06 · Stage 7 core-cap
Handing Stage 7 over.

## ACK · 2026-09-06 · Stage 6 mb-coord
Received, picking it up.
EOF
  pad 3

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'HANDOVER (no ACK): 1'
  assert_substring "$output" 'Stage 7 core-cap'
  refute_substring "$output" 'HANDOVER · 2026-09-06 · Stage 6 mb-coord'
}

@test "coord active: --tail 2 prints exactly the last two entries" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## STATUS · 2026-09-01 · main · first
first body

## STATUS · 2026-09-02 · main · second
second body

## STATUS · 2026-09-03 · main · third
third body
EOF

  run bash "$SCRIPT" active --tail 2 --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'Last 2 entries'
  assert_substring "$output" 'second body'
  assert_substring "$output" 'third body'
  refute_substring "$output" 'first body'
}

@test "coord active: board summary line reports entry count, byte size and the full path" {
  cat > "$BOARD" <<'EOF'
# COORDINATION (append-only)

## STATUS · 2026-09-01 · main · one
a

## STATUS · 2026-09-02 · main · two
b
EOF
  size="$(wc -c < "$BOARD" | tr -d ' ')"

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "board: 2 entries, $size bytes"
  assert_substring "$output" "$BOARD"
}

@test "coord append: writes a tagged entry that active parses back" {
  printf '# COORDINATION (append-only)\n\n## STATUS · 2026-09-01 · main · seed\nseed body\n' > "$BOARD"
  printf 'Do not touch scripts/mb-coord.sh until Stage 6 lands.\n' > "$TMPDIR_T/body.md"

  run bash "$SCRIPT" append --type FREEZE --title 'scripts/mb-coord.sh' --body-file "$TMPDIR_T/body.md" --mb "$BANK"
  [ "$status" -eq 0 ]

  # Append-only: the seed entry survives untouched.
  assert_grep -qxF -e '## STATUS · 2026-09-01 · main · seed' "$BOARD"
  assert_grep -qF -e 'FREEZE · ' "$BOARD"

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'FREEZE (active): 1'
  assert_substring "$output" 'scripts/mb-coord.sh'
  assert_substring "$output" 'Do not touch scripts/mb-coord.sh'
}

@test "coord append: a live foreign lock fails loudly and writes nothing" {
  printf '# COORDINATION (append-only)\n\n## STATUS · 2026-09-01 · main · seed\nseed body\n' > "$BOARD"
  snapshot "$BOARD" "$TMPDIR_T/board.before"

  mkdir -p "$BANK/.coord-append.lock"
  printf '%s' "99999-foreign" > "$BANK/.coord-append.lock/owner"

  MB_COORD_LOCK_TIMEOUT=1 run bash "$SCRIPT" append --type STATUS --title 'blocked write' --mb "$BANK"
  [ "$status" -ne 0 ]
  # It must fail BECAUSE of the lock — "command not found" also exits non-zero.
  assert_substring "$output" 'lock'
  assert_unchanged "$BOARD" "$TMPDIR_T/board.before"
}

@test "coord active: output on a 200 KB board stays under 4 KB" {
  {
    printf '# COORDINATION (append-only)\n\n'
    printf '## 2026-07-15 — legacy governed execution (session 36e70e9c)\n'
    printf 'Running a governed pipeline in this shared tree.\n\n'
    printf '**⚠️ FREEZE REQUEST — do NOT `git rebase`, `git reset --hard`, `git checkout .`.**\n\n'
    i=1
    while [ "$i" -le 400 ]; do
      printf '## STATUS · 2026-09-06 · main · synthetic entry %s\n' "$i"
      j=1
      while [ "$j" -le 6 ]; do
        printf 'Filler line %s of synthetic entry %s: scoped git add only, never -A, board read before commit.\n' "$j" "$i"
        j=$((j + 1))
      done
      printf '\n'
      i=$((i + 1))
    done
  } > "$BOARD"

  size="$(wc -c < "$BOARD" | tr -d ' ')"
  [ "$size" -ge 204800 ]

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  out_bytes="$(printf '%s' "$output" | wc -c | tr -d ' ')"
  [ "$out_bytes" -lt 4096 ]
  # Cheap output is worthless if it drops the freeze that makes it necessary.
  assert_substring "$output" 'FREEZE (active): 1'
  assert_substring "$output" 'synthetic entry 400'
}

@test "coord active: missing board exits 0 with a 'no board' line" {
  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'no board'
  [ "${#lines[@]}" -eq 1 ]
}

@test "coord append: no --body-file, and no board yet — creates a headed board with the entry" {
  refute_file "$BOARD"

  run bash "$SCRIPT" append --type STATUS --title 'first ever entry' --mb "$BANK"
  [ "$status" -eq 0 ]

  assert_grep -qF -e '# COORDINATION' "$BOARD"
  assert_grep -qF -e 'mb-coord.sh active' "$BOARD"
  assert_grep -qF -e 'STATUS · ' "$BOARD"
  assert_grep -qF -e 'first ever entry' "$BOARD"

  run bash "$SCRIPT" active --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'board: 1 entries'
  assert_substring "$output" 'first ever entry'
}

# --- track-aware board (BLOCKED / COMMIT / --track / tracks --json) ---------

@test "append --track writes '<ID>: <title>' in the heading" {
  run bash "$SCRIPT" append --mb "$BANK" --track D3 --type STATUS --title "disk 12 GiB"
  [ "$status" -eq 0 ]
  grep -qE '^## STATUS · [0-9-]+ · D3: disk 12 GiB$' "$BOARD"
}

@test "append rejects an invalid track id" {
  run bash "$SCRIPT" append --mb "$BANK" --track 'bad id!' --type STATUS --title t
  [ "$status" -eq 1 ]
  [ ! -f "$BOARD" ]
}

@test "BLOCKED is listed by active until an ACK with the same scope" {
  bash "$SCRIPT" append --mb "$BANK" --track D3 --type BLOCKED --title "disk short"
  run bash "$SCRIPT" active --mb "$BANK" --tail 0
  [[ "$output" == *"BLOCKED (no ACK): 1"* ]] || false
  [[ "$output" == *"D3: disk short"* ]] || false
  bash "$SCRIPT" append --mb "$BANK" --track D3 --type ACK --title "disk short"
  run bash "$SCRIPT" active --mb "$BANK" --tail 0
  [[ "$output" == *"BLOCKED (no ACK): 0"* ]]
}

@test "COMMIT is accepted and never listed as open" {
  run bash "$SCRIPT" append --mb "$BANK" --type COMMIT --title "ba6a8066"
  [ "$status" -eq 0 ]
  run bash "$SCRIPT" active --mb "$BANK" --tail 0
  [[ "$output" == *"BLOCKED (no ACK): 0"* ]]
}

@test "tracks --json reports latest entry per track and ignores legacy entries" {
  printf '# COORDINATION\n\n## some legacy untagged heading\nbody\n\n## STATUS · 2026-09-09 · main · filler\nx\n' > "$BOARD"
  bash "$SCRIPT" append --mb "$BANK" --track A --type STATUS --title "started"
  bash "$SCRIPT" append --mb "$BANK" --track D3 --type BLOCKED --title "disk short"
  bash "$SCRIPT" append --mb "$BANK" --track A --type HANDOVER --title "contract change"
  run bash "$SCRIPT" tracks --mb "$BANK" --json
  [ "$status" -eq 0 ]
  echo "$output" | python3 -c '
import json,sys
d=json.load(sys.stdin)
assert sorted(d["tracks"])==["A","D3"], d["tracks"]
assert d["tracks"]["A"]["type"]=="HANDOVER" and d["tracks"]["A"]["open"] is True
assert d["tracks"]["A"]["title"]=="contract change"
assert d["tracks"]["D3"]["type"]=="BLOCKED" and d["tracks"]["D3"]["open"] is True
assert len(d["open_blocked"])==1 and d["open_blocked"][0]["track"]=="D3"
assert len(d["open_handover"])==1 and d["open_handover"][0]["track"]=="A"
'
}

@test "tracks --json on a missing board is an empty document" {
  run bash "$SCRIPT" tracks --mb "$BANK" --json
  [ "$status" -eq 0 ]
  [ "$output" = '{"tracks":{},"open_blocked":[],"open_handover":[]}' ]
}

# ── compaction: the board keeps open items + recent entries; the rest goes to archive/coordination/ ──

old_board() {
  local today; today="$(date +%Y-%m-%d)"
  cat > "$BOARD" <<EOB
# COORDINATION (append-only)

Header line kept.

## FREEZE · 2020-01-01 · contract:done-wave
## LIFT · 2020-01-02 · contract:done-wave

## FREEZE · 2020-01-03 · contract:open-wave
still frozen

## HANDOVER · 2020-01-04 · A: acked-item
## ACK · 2020-01-05 · A: acked-item

## HANDOVER · 2020-01-06 · B: waiting-item

## BLOCKED · 2020-01-07 · C: owner-proof

## STATUS · 2020-01-08 · A: old noise
noise body

## 2020-01-09 — legacy plain entry
legacy body

## 2020-01-10 — legacy freeze
**⚠️ FREEZE** scripts/x.sh

## STATUS · $today · D: fresh status
EOB
}

@test "coord compact: archives closed and stale-dated entries, keeps open items, recent entries and the header" {
  old_board
  before="$(bash "$SCRIPT" active --tail 0 --mb "$BANK")"

  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --keep-days 3 --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'archived 6'

  board="$(cat "$BOARD")"
  assert_substring "$board" 'Header line kept.'
  for kept in 'contract:open-wave' 'B: waiting-item' 'C: owner-proof' 'legacy freeze' 'D: fresh status'; do
    assert_substring "$board" "$kept"
  done
  for gone in 'contract:done-wave' 'acked-item' 'old noise' 'legacy plain entry'; do
    [[ "$board" != *"$gone"* ]] || { echo "still on board: $gone"; return 1; }
  done

  archive="$(cat "$BANK/archive/coordination/2020-01.md")"
  for moved in '## FREEZE · 2020-01-01 · contract:done-wave' 'A: acked-item' 'noise body' 'legacy body'; do
    assert_substring "$archive" "$moved"
  done

  after="$(bash "$SCRIPT" active --tail 0 --mb "$BANK")"
  [ "${before%%board:*}" = "${after%%board:*}" ] || { diff <(echo "$before") <(echo "$after"); return 1; }
}

@test "coord compact --dry-run reports and writes nothing" {
  old_board
  cp "$BOARD" "$TMPDIR_T/copy"
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --keep-days 3 --dry-run --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'archived 6'
  cmp -s "$BOARD" "$TMPDIR_T/copy"
  [ ! -d "$BANK/archive" ]
}

@test "coord compact: a second run appends to the month archive and archives nothing new" {
  old_board
  MB_COORD_KEEP_LAST=0 bash "$SCRIPT" compact --keep-days 3 --mb "$BANK" >/dev/null
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --keep-days 3 --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'archived 0'
  [ "$(grep -c '^## ' "$BANK/archive/coordination/2020-01.md")" -eq 6 ]
}

@test "coord append: compacts on every write, whatever the board size" {
  old_board
  MB_COORD_KEEP_LAST=1 run bash "$SCRIPT" append --type STATUS --title 'E: new entry' --mb "$BANK"
  [ "$status" -eq 0 ]
  board="$(cat "$BOARD")"
  assert_substring "$board" 'E: new entry'
  assert_substring "$board" 'contract:open-wave'
  [[ "$board" != *"old noise"* ]]
  [ -f "$BANK/archive/coordination/2020-01.md" ]
}

@test "coord active: open items older than MB_COORD_STALE_DAYS are marked stale" {
  old_board
  run bash "$SCRIPT" active --tail 0 --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'contract:open-wave [stale'
  assert_substring "$output" 'B: waiting-item [stale'
  assert_substring "$output" 'stale: 4 open item(s) older than 7d'
}

@test "coord append: auto-compact with nothing to archive stays silent" {
  printf '# COORDINATION\n\n## STATUS · %s · A: recent\n' "$(date +%Y-%m-%d)" > "$BOARD"
  run bash "$SCRIPT" append --type STATUS --title 'E: x' --mb "$BANK"
  [ "$status" -eq 0 ]
  [[ "$output" != *compact* ]]
}

@test "coord compact: CRLF and undecodable bytes reach the archive unchanged" {
  printf '# COORDINATION\n\n## STATUS · 2020-01-08 · A: old\r\nraw \377 byte\r\n' > "$BOARD"
  MB_COORD_KEEP_LAST=0 bash "$SCRIPT" compact --mb "$BANK" >/dev/null
  printf '## STATUS · 2020-01-08 · A: old\r\nraw \377 byte\r\n' > "$TMPDIR_T/want"
  tail -n 2 "$BANK/archive/coordination/2020-01.md" | cmp - "$TMPDIR_T/want"
}

# ── the board is live state, not a journal ──

# team <topic> <closed> <created> <id:status>... — a minimal team.json
team_json() {
  local topic="$1" closed="$2" created="$3"; shift 3
  mkdir -p "$BANK/reports/$topic"
  python3 - "$BANK/reports/$topic/team.json" "$closed" "$created" "$@" <<'PY'
import json, sys
path, closed, created, *tracks = sys.argv[1:]
json.dump({"closed": closed == "true", "created": created, "tracks": [
    dict(zip(("id", "status"), t.split(":")), title="Task " + t.split(":")[0], files=["src/" + t.split(":")[0] + "/**"])
    for t in tracks]}, open(path, "w"))
PY
}

@test "coord compact: only the newest STATUS of a running track stays, whatever its date" {
  local today; today="$(date +%Y-%m-%d)"
  team_json wave false 2026-01-01 A:dispatched
  printf '# COORDINATION\n\n## STATUS · %s · A: first\n\n## STATUS · %s · A: second\n\n## STATUS · %s · A: third\n' \
    "$today" "$today" "$today" > "$BOARD"
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'archived 2'
  assert_substring "$(cat "$BOARD")" 'A: third'
  assert_substring "$(cat "$BANK/archive/coordination/${today%-*}.md")" 'A: first'
}

@test "coord compact: a track finished in team.json leaves no STATUS, and its wave contract stops being frozen" {
  local today; today="$(date +%Y-%m-%d)"
  team_json wave false 2026-01-01 A:done B:done_with_concerns
  printf '# COORDINATION\n\n## FREEZE · %s · contract:wave\n\n## STATUS · %s · A: working\n' "$today" "$today" > "$BOARD"
  run bash "$SCRIPT" active --tail 0 --mb "$BANK"
  assert_substring "$output" 'FREEZE (active): 0'
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --mb "$BANK"
  assert_substring "$output" 'archived 2 entries'
  [ "$(grep -c '^## ' "$BOARD")" -eq 0 ]
}

@test "coord compact: a wave with an unfinished track keeps its contract frozen" {
  team_json wave false 2026-01-01 A:done B:blocked
  printf '# COORDINATION\n\n## FREEZE · 2026-01-01 · contract:wave\n' > "$BOARD"
  MB_COORD_KEEP_LAST=0 bash "$SCRIPT" compact --mb "$BANK" >/dev/null
  assert_substring "$(cat "$BOARD")" 'contract:wave'
}

@test "coord compact: the last MB_COORD_KEEP_LAST entries stay so a sender still sees the ACK" {
  local today; today="$(date +%Y-%m-%d)"
  printf '# COORDINATION\n\n## HANDOVER · %s · A: item\n\n## ACK · %s · A: item\nthe decision\n' "$today" "$today" > "$BOARD"
  run bash "$SCRIPT" compact --mb "$BANK"
  assert_substring "$output" 'archived 0'
  assert_substring "$(cat "$BOARD")" 'the decision'
}

@test "coord active: running tracks come from team.json, finished and broken teams do not" {
  team_json now false 2026-01-02 A:fixing B:done C:blocked
  team_json old true 2026-01-01 X:dispatched
  mkdir -p "$BANK/reports/broken"; echo '{' > "$BANK/reports/broken/team.json"
  printf '# COORDINATION\n' > "$BOARD"
  run bash "$SCRIPT" active --tail 0 --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'Tracks running: 1'
  assert_substring "$output" 'now/A fixing · Task A · src/A/**'
  assert_substring "$output" 'blocked: now/C'
  [[ "$output" != *"old/X"* ]]
}

@test "coord active: a wave whose tracks are all finished but not closed is named" {
  team_json wave false 2026-01-01 A:done
  printf '# COORDINATION\n' > "$BOARD"
  run bash "$SCRIPT" active --tail 0 --mb "$BANK"
  assert_substring "$output" 'finished, not closed: wave'
}

# ── a bank from someone else's repository: symlinks and directory names are untrusted ──

@test "coord compact: a symlink at the old temp path keeps its target, the board is compacted with its mode" {
  old_board
  chmod 640 "$BOARD"
  echo precious > "$TMPDIR_T/outside"
  ln -s "$TMPDIR_T/outside" "$BOARD.compact.tmp"
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --mb "$BANK"
  [ "$status" -eq 0 ]
  [ "$(cat "$TMPDIR_T/outside")" = precious ]
  [ ! -L "$BOARD" ]
  [[ "$(cat "$BOARD")" != *"old noise"* ]]
  [ "$(python3 -c 'import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$BOARD")" = 0o640 ]
}

# refused <path> — compact fails naming <path>; the board and the lock are as before
refused() {
  cp "$BOARD" "$TMPDIR_T/copy"
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --mb "$BANK"
  [ "$status" -ne 0 ] || { echo "not refused: $output"; return 1; }
  assert_substring "$output" "board is unchanged"
  assert_substring "$output" "$1"
  [[ "$output" != *Traceback* && "$output" != *"archived "* ]] || { echo "$output"; return 1; }
  cmp "$BOARD" "$TMPDIR_T/copy"
  [ ! -e "$BANK/.coord-append.lock" ]
}

@test "coord compact: a symlinked archive file is refused before any month is written" {
  old_board
  printf '\n## STATUS · 2019-12-01 · A: earlier month\n' >> "$BOARD"
  mkdir -p "$BANK/archive/coordination"
  echo precious > "$TMPDIR_T/outside"
  ln -s "$TMPDIR_T/outside" "$BANK/archive/coordination/2020-01.md"
  refused "$BANK/archive/coordination/2020-01.md"
  [ "$(cat "$TMPDIR_T/outside")" = precious ]
  [ ! -e "$BANK/archive/coordination/2019-12.md" ]
}

@test "coord compact: a symlinked archive directory is refused at either level" {
  old_board
  mkdir "$TMPDIR_T/outside"
  ln -s "$TMPDIR_T/outside" "$BANK/archive"
  refused "$BANK/archive"
  rm "$BANK/archive"; mkdir "$BANK/archive"
  ln -s "$TMPDIR_T/outside" "$BANK/archive/coordination"
  refused "$BANK/archive/coordination"
  [ -z "$(ls -A "$TMPDIR_T/outside")" ]
}

@test "coord compact: an unwritable archive path fails with a message and keeps the board" {
  old_board
  echo 'a file' > "$BANK/archive"
  refused "$BANK/archive"
}

@test "coord compact: a hard-linked archive file or a FIFO is refused before any month is written" {
  old_board
  printf '\n## STATUS · 2019-12-01 · A: earlier month\n' >> "$BOARD"
  mkdir -p "$BANK/archive/coordination"
  local month="$BANK/archive/coordination/2020-01.md"
  echo precious > "$TMPDIR_T/outside"
  ln "$TMPDIR_T/outside" "$month"
  refused "$month"
  [ "$(cat "$TMPDIR_T/outside")" = precious ]
  [ ! -s "$BANK/archive/coordination/2019-12.md" ]
  rm "$month"; mkfifo "$month"
  # A reader that gives up, so an unguarded open fails the test instead of hanging it.
  (sleep 5; cat "$month" >/dev/null 2>&1) 3>&- & local reader=$!
  refused "$month"
  kill "$reader" 2>/dev/null || true
  [ ! -s "$BANK/archive/coordination/2019-12.md" ]
}

@test "coord compact: a new archive file is not more open than the board" {
  old_board
  chmod 600 "$BOARD"
  umask 022
  MB_COORD_KEEP_LAST=0 bash "$SCRIPT" compact --mb "$BANK" >/dev/null
  [ "$(python3 -c 'import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$BANK/archive/coordination/2020-01.md")" = 0o600 ]
}

@test "coord append: a refused archive keeps the published entry and warns" {
  old_board
  mkdir "$TMPDIR_T/outside"
  ln -s "$TMPDIR_T/outside" "$BANK/archive"
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" append --type STATUS --title 'E: new entry' --mb "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" 'auto-compact failed; the entry was written'
  assert_substring "$(cat "$BOARD")" 'E: new entry'
  assert_substring "$(cat "$BOARD")" 'old noise'
  [ -z "$(ls -A "$TMPDIR_T/outside")" ]
}

@test "coord compact: a bank reached through a symlink works" {
  old_board
  ln -s "$BANK" "$TMPDIR_T/linked"
  MB_COORD_KEEP_LAST=0 run bash "$SCRIPT" compact --mb "$TMPDIR_T/linked"
  [ "$status" -eq 0 ]
  [ -f "$BANK/archive/coordination/2020-01.md" ]
  [[ "$(cat "$BOARD")" != *"old noise"* ]]
}

@test "coord append and compact: quotes in the bank path stay data and the lock is released" {
  local name
  for name in "it's" "a'; touch marker; '"; do
    BANK="$TMPDIR_T/$name/.memory-bank"; BOARD="$BANK/COORDINATION.md"
    mkdir -p "$BANK"
    cd "$TMPDIR_T/$name"
    run bash "$SCRIPT" append --type STATUS --title 'E: x' --mb "$BANK"
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    [ ! -e "$BANK/.coord-append.lock" ]
    run bash "$SCRIPT" compact --mb "$BANK"
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    [ ! -e "$BANK/.coord-append.lock" ]
    [ ! -e marker ]
  done
}
