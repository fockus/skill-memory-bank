#!/usr/bin/env bats
# One console per track with a computed registry, and a board that keeps what is still true:
# the STATUS of a track with an active console, in any script, and everything below --min-age.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  CONSOLE="$REPO_ROOT/scripts/mb-console.sh"
  COORD="$REPO_ROOT/scripts/mb-coord.sh"
  PROJECT="$(cd "$(mktemp -d)" && pwd -P)"
  MB="$PROJECT/.memory-bank"
  mkdir -p "$MB/session"
  BOARD="$MB/COORDINATION.md"
  export MB_COORD_KEEP_LAST=0
}

teardown() { rm -rf "$PROJECT"; }

entry() { printf '\n## %s · %s · %s\nbody of %s\n' "$1" "$2" "$3" "$3" >> "$BOARD"; }
ctx() {
  printf '# Recent\nsomething\n' > "$MB/session/_recent.md"
  (cd "$PROJECT" && printf '{"cwd":"%s"}' "$PROJECT" | MB_FRESHNESS_BANNER=off bash "$REPO_ROOT/hooks/mb-session-start.sh" |
    jq -r '.hookSpecificOutput.additionalContext')
}

@test "single user: open creates consoles/<name>.md once and git-ignores it" {
  run bash "$CONSOLE" open plugins "ПЛАГИНЫ" --mb "$MB"
  [ "$status" -eq 0 ]
  [ "$output" = "$MB/consoles/plugins.md" ]
  grep -qx 'track: ПЛАГИНЫ' "$MB/consoles/plugins.md"
  echo "my live state" >> "$MB/consoles/plugins.md"
  bash "$CONSOLE" open plugins other --mb "$MB"
  grep -q "my live state" "$MB/consoles/plugins.md"
  grep -qxF '.memory-bank/consoles/' "$PROJECT/.gitignore"
}

@test "users mode: each person has own consoles; the registry lists own first" {
  mkdir -p "$MB/users"
  MB_USER=alice bash "$CONSOLE" open site "САЙТ" --mb "$MB"
  MB_USER=bob bash "$CONSOLE" open site "BOB SITE" --mb "$MB"
  [ -f "$MB/users/alice/consoles/site.md" ] && [ -f "$MB/users/bob/consoles/site.md" ]
  MB_USER=alice run bash "$CONSOLE" list --mb "$MB"
  [[ "${lines[0]}" == "- САЙТ (@alice, active, "*"users/alice/consoles/site.md" ]]
  [[ "${lines[1]}" == "- BOB SITE (@bob, "* ]]
  grep -q САЙТ "$MB/users/alice/consoles/registry.md"
  refute_grep -q "BOB SITE" "$MB/users/alice/consoles/registry.md"
}

@test "archive moves the console out of the registry; a name cannot leave the folder" {
  bash "$CONSOLE" open old --mb "$MB"
  run bash "$CONSOLE" archive old --mb "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == "$MB/archive/consoles/old-"*.md ]] && [ -f "$output" ]
  run bash "$CONSOLE" list --mb "$MB"
  [ "$output" = "no track consoles" ]
  run bash "$CONSOLE" open ../x --mb "$MB"
  [ "$status" -ne 0 ]
  run bash "$CONSOLE" open registry --mb "$MB"
  [ "$status" -ne 0 ]
}

@test "session start: track consoles are listed, no console's text is injected" {
  bash "$CONSOLE" open plugins "ПЛАГИНЫ" --mb "$MB"
  printf '## Running\n- SECRET-OF-ANOTHER-TRACK\n' > "$MB/orchestrator-console.md"
  run ctx
  [[ "$output" == "# Track consoles"* ]]
  [[ "$output" == *"ПЛАГИНЫ (active"* ]]
  [[ "$output" == *"(no track named): orchestrator-console.md"* ]]
  [[ "$output" != *"SECRET-OF-ANOTHER-TRACK"* ]]
}

@test "session start: without track consoles the single console is injected as before" {
  printf '## Running\n- MY-LINE\n' > "$MB/orchestrator-console.md"
  run ctx
  [[ "$output" == "# Orchestrator console"*"MY-LINE"* ]]
}

@test "compact: tracks in Cyrillic and with an addressee keep their own newest STATUS" {
  today="$(date +%Y-%m-%d)"
  entry STATUS "$today" "ПЛАГИНЫ: старое"
  entry STATUS "$today" "ПЛАГИНЫ → всем: новое"
  entry STATUS "$today" "САЙТЫ И ПРЕЗЕНТАЦИИ: в работе"
  bash "$COORD" compact --keep-days 2 --mb "$MB"
  refute_grep -q "ПЛАГИНЫ: старое" "$BOARD"
  grep -q "ПЛАГИНЫ → всем: новое" "$BOARD"
  grep -q "САЙТЫ И ПРЕЗЕНТАЦИИ" "$BOARD"
}

@test "compact: an active console keeps an old STATUS, a paused one does not" {
  entry STATUS 2020-01-01 "ПЛАГИНЫ: занят стенд"
  entry STATUS 2020-01-01 "САЙТ: занят порт"
  bash "$CONSOLE" open plugins "ПЛАГИНЫ" --mb "$MB"
  bash "$CONSOLE" open site "САЙТ" --mb "$MB"
  sed -i.bak 's/^status: active/status: paused/' "$MB/consoles/site.md" && rm "$MB/consoles/site.md.bak"
  bash "$COORD" compact --keep-days 2 --mb "$MB"
  grep -q "занят стенд" "$BOARD"
  refute_grep -q "занят порт" "$BOARD"
  grep -q "занят порт" "$MB/archive/coordination/2020-01.md"
}

@test "compact --min-age keeps every younger entry, COMMITs included" {
  entry COMMIT 2020-01-01 "A: old"
  entry COMMIT "$(date +%Y-%m-%d)" "A: fresh"
  bash "$COORD" compact --min-age 2 --mb "$MB"
  refute_grep -q "A: old" "$BOARD"
  grep -q "A: fresh" "$BOARD"
  bash "$COORD" compact --mb "$MB"
  refute_grep -q "A: fresh" "$BOARD"
  run bash "$COORD" compact --min-age x --mb "$MB"
  [ "$status" -eq 1 ]
}
