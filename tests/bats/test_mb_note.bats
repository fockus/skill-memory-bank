#!/usr/bin/env bats

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  SCRIPT="$REPO_ROOT/scripts/mb-note.sh"
  PROJECT="$(mktemp -d)"
  MB="$PROJECT/.memory-bank"
  mkdir -p "$MB/notes"
}

teardown() {
  [ -n "${PROJECT:-}" ] && [ -d "$PROJECT" ] && rm -rf "$PROJECT"
}

@test "mb-note: creates note file with sanitized topic" {
  run bash "$SCRIPT" "Fix Install Flow" "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *"fix-install-flow.md" ]]
  [ -f "$output" ]
  grep -q '^# Fix Install Flow$' "$output"
  grep -q '^## What was done$' "$output"
}

@test "mb-note: second note with same timestamp gets collision suffix" {
  date_bin="$(command -v date)"
  fake_bin="$PROJECT/bin"
  mkdir -p "$fake_bin"
  cat > "$fake_bin/date" <<EOF
#!/bin/sh
exec "$date_bin" '+%Y-%m-%d_%H-%M'
EOF
  chmod +x "$fake_bin/date"

  PATH="$fake_bin:$PATH" bash "$SCRIPT" "Repeated Topic" "$MB" >/dev/null
  run env PATH="$fake_bin:$PATH" bash "$SCRIPT" "Repeated Topic" "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *_2.md ]]
  [ -f "$output" ]
}

@test "mb-note: a Russian topic gives a readable file name" {
  run bash "$SCRIPT" --track "ПЛАГИНЫ" "Щука и объём: поиск v2" "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *_schuka-i-obem-poisk-v2.md ]]
  grep -qx 'track: "ПЛАГИНЫ"' "$output"
  grep -qx '# Щука и объём: поиск v2' "$output"
}

@test "mb-note: an option is not a topic" {
  run bash "$SCRIPT" --help "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == Usage:* ]]
  run bash "$SCRIPT" --title "x" "$MB"
  [ "$status" -eq 2 ]
  [ -z "$(find "$MB/notes" -name '*help*' -o -name '*title*' 2>/dev/null)" ]
}

@test "mb-note: rejects a topic that leaves no file name" {
  run bash "$SCRIPT" "你好" "$MB"
  [ "$status" -ne 0 ]
  [[ "$output" == *"cannot build a filename"* ]]
}
