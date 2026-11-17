#!/usr/bin/env bats
# Tests for hooks/file-change-log.sh and hooks/block-dangerous.sh.

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  FC_LOG="$REPO_ROOT/hooks/file-change-log.sh"
  BD="$REPO_ROOT/hooks/block-dangerous.sh"

  TMPHOME="$(mktemp -d)"
  export HOME="$TMPHOME"
  mkdir -p "$HOME/.claude"

  command -v jq >/dev/null || skip "jq required for hooks"
}

teardown() {
  [ -n "${TMPHOME:-}" ] && [ -d "$TMPHOME" ] && rm -rf "$TMPHOME"
}

# Build a PostToolUse JSON payload.
payload_write() {
  local path="$1"
  jq -n --arg p "$path" '{tool_name:"Write",tool_input:{file_path:$p}}'
}

# Build a PreToolUse JSON payload for bash.
payload_bash() {
  local cmd="$1"
  jq -n --arg c "$cmd" '{tool_input:{command:$c}}'
}

# Run a hook, capturing stdout+stderr into $output and exit code into $status.
# The subshell captures its own exit code via echo appended as the last line.
run_hook() {
  local hook="$1" input="$2"
  local raw
  raw=$(printf '%s' "$input" | bash "$hook" 2>&1; printf '\n__EXIT__%s' "$?")
  status="${raw##*__EXIT__}"
  output="${raw%$'\n'__EXIT__*}"
}

# ═══════════════════════════════════════════════════════════════
# file-change-log — placeholder detection
# ═══════════════════════════════════════════════════════════════

@test "file-change-log: warns on TODO in code" {
  file="$TMPHOME/sample.py"
  printf 'def foo():\n    # TODO: implement\n    return 1\n' > "$file"
  run_hook "$FC_LOG" "$(payload_write "$file")"
  [[ "$output" == *"TODO"* || "$output" == *"Placeholder"* ]]
}

@test "file-change-log: does NOT warn on bare pass (v1 false-positive)" {
  file="$TMPHOME/empty_impl.py"
  cat > "$file" <<'EOF'
class Foo:
    def __init__(self):
        pass

    def ok(self):
        return True
EOF
  run_hook "$FC_LOG" "$(payload_write "$file")"
  ! [[ "$output" == *"Placeholder"* ]]
}

@test "file-change-log: does NOT warn on TODO inside Python docstring" {
  file="$TMPHOME/doc_only.py"
  cat > "$file" <<'EOF'
def foo():
    """Brief summary.

    TODO(user): not really — just discussed in the doc.
    """
    return 42
EOF
  run_hook "$FC_LOG" "$(payload_write "$file")"
  # TODO in docstring should not trigger a warning
  ! [[ "$output" == *"Placeholder"* ]]
}

@test "file-change-log: still warns on FIXME in trailing comment" {
  file="$TMPHOME/real_code.py"
  cat > "$file" <<'EOF'
def compute():
    result = 0
    result = 999  # FIXME: wire real value
    return result
EOF
  run_hook "$FC_LOG" "$(payload_write "$file")"
  [[ "$output" == *"FIXME"* || "$output" == *"Placeholder"* ]]
}

# ═══════════════════════════════════════════════════════════════
# file-change-log — log rotation
# ═══════════════════════════════════════════════════════════════

@test "file-change-log: rotates log when over 10 MB" {
  log="$HOME/.claude/file-changes.log"
  dd if=/dev/zero of="$log" bs=1048576 count=11 2>/dev/null
  size=$(stat -f%z "$log" 2>/dev/null || stat -c%s "$log")
  [ "$size" -gt 10485760 ]

  file="$TMPHOME/trigger.py"
  echo "x = 1" > "$file"
  run_hook "$FC_LOG" "$(payload_write "$file")"
  [ "$status" -eq 0 ]

  [ -f "$log.1" ]
  new_size=$(stat -f%z "$log" 2>/dev/null || stat -c%s "$log")
  [ "$new_size" -lt 10485760 ]
}

@test "file-change-log: does NOT rotate under 10 MB" {
  log="$HOME/.claude/file-changes.log"
  echo "small log" > "$log"

  file="$TMPHOME/x.py"
  echo "x = 1" > "$file"
  run_hook "$FC_LOG" "$(payload_write "$file")"

  [ ! -f "$log.1" ]
}

@test "file-change-log: exact 10 MB boundary does NOT rotate" {
  log="$HOME/.claude/file-changes.log"
  dd if=/dev/zero of="$log" bs=1048576 count=10 2>/dev/null
  size=$(stat -f%z "$log" 2>/dev/null || stat -c%s "$log")
  [ "$size" -eq 10485760 ]

  file="$TMPHOME/boundary.py"
  echo "x = 1" > "$file"
  run_hook "$FC_LOG" "$(payload_write "$file")"
  [ "$status" -eq 0 ]
  [ ! -f "$log.1" ]
}

# ═══════════════════════════════════════════════════════════════
# block-dangerous — MB_ALLOW_NO_VERIFY bypass
# ═══════════════════════════════════════════════════════════════

@test "block-dangerous: blocks --no-verify by default" {
  run_hook "$BD" "$(payload_bash "git commit --no-verify -m test")"
  [ "$status" -eq 2 ]
  [[ "$output" == *"BLOCKED"* || "$output" == *"--no-verify"* ]]
}

@test "block-dangerous: error message hints at MB_ALLOW_NO_VERIFY" {
  run_hook "$BD" "$(payload_bash "git commit --no-verify -m test")"
  [[ "$output" == *"MB_ALLOW_NO_VERIFY"* ]]
}

@test "block-dangerous: MB_ALLOW_NO_VERIFY=1 allows --no-verify" {
  input="$(payload_bash "git commit --no-verify -m test")"
  raw=$(printf '%s' "$input" | MB_ALLOW_NO_VERIFY=1 bash "$BD" 2>&1; printf '\n__EXIT__%s' "$?")
  status="${raw##*__EXIT__}"
  [ "$status" -eq 0 ]
}

@test "block-dangerous: still blocks rm -rf / even with bypass" {
  input="$(payload_bash "rm -rf /")"
  raw=$(printf '%s' "$input" | MB_ALLOW_NO_VERIFY=1 bash "$BD" 2>&1; printf '\n__EXIT__%s' "$?")
  status="${raw##*__EXIT__}"
  [ "$status" -eq 2 ]
}

@test "block-dangerous: plain git commit not blocked" {
  run_hook "$BD" "$(payload_bash "git commit -m message")"
  [ "$status" -eq 0 ]
}

# Each line of stdin is one command; every one must end with the wanted exit code.
expect_exit() {
  local want="$1" cmd
  while IFS= read -r cmd; do
    run_hook "$BD" "$(payload_bash "$cmd")"
    [ "$status" -eq "$want" ] || { echo "want $want, got $status: $cmd"; return 1; }
  done
}

@test "block-dangerous: blocks a force push to main in every flag position" {
  expect_exit 2 <<'CMDS'
git push --force origin main
git push -f origin main
git push origin main --force
git push origin master -f
git push -uf origin main
git push --force origin "main"
git push --force origin HEAD:main
git push origin +main
git -C /tmp/repo push -f origin main
cd repo && git push -f origin main
sh -c 'git push --force origin main'
echo "$(git push --force origin main)"
git commit -m "fix" && git push --force origin main "x"
git push 2>&1 --force origin main
git push --force origin main>/tmp/log
\git push --force origin main
CMDS
}

@test "block-dangerous: blocks commands that discard the whole working tree" {
  expect_exit 2 <<'CMDS'
git reset --hard
git reset --hard HEAD~1
git reset --hard abc123
git -C repo reset --hard
git checkout .
git checkout -- .
git checkout HEAD -- .
git restore .
git restore --staged --worktree .
CMDS
}

@test "block-dangerous: ordinary git commands pass" {
  expect_exit 0 <<'CMDS'
git push origin main
git push -u origin main
git push --follow-tags origin main
git push --force origin feature/x
git push --force origin feature/x && git checkout main
git reset HEAD file.txt
git reset --soft HEAD~1
git checkout main
git checkout -- src/app.py
git checkout .github
git restore --staged .
git restore src/app.py
curl -sL https://example.com/a.tgz | shasum -a 256
CMDS
}

@test "block-dangerous: a git command quoted as text is data" {
  expect_exit 0 <<'CMDS'
git commit -m "docs: never run git push --force origin main"
grep -n 'git reset --hard HEAD~1' README.md
git commit -m "hooks: explain git commit --no-verify"
git commit -m 'the `sh` wrapper no longer runs git reset --hard'
CMDS
  run_hook "$BD" "$(payload_bash "$(printf "python3 - <<'E'\nfor c in ['git push --force origin main']:\n  print(c)\nE")")"
  [ "$status" -eq 0 ]
}

@test "block-dangerous: quoted SQL and quoted shell code are still checked" {
  expect_exit 2 <<'CMDS'
psql -c "DROP TABLE users"
bash -lc "git reset --hard"
bash -o pipefail -c "git reset --hard"
echo "git reset --hard" | bash
bash <<< "git push --force origin main"
bash<<<"git reset --hard"
echo "git reset --hard" | sh; true
(echo "git reset --hard" | sh)
x="$(bash -c 'git reset --hard')"
x="`sh -c 'git reset --hard'`"
bash -c "bash -c \"git reset --hard\""
g'i't reset --hard
python3 -c "import os; os.system('git reset --hard')"
CMDS
}

@test "block-dangerous: an apostrophe in a comment or a here-document hides nothing" {
  for cmd in "$(printf "# don't\ngit reset --hard\necho 'x'")" \
    "$(printf "cat <<EOF\nit's\nEOF\ngit reset --hard\necho 'x'")" \
    "$(printf 'echo it\\'"'"'s; git reset --hard; echo x')" \
    "$(printf 'git push \\\n --force origin main')"; do
    run_hook "$BD" "$(jq -n --arg c "$cmd" '{tool_input: {command: $c}}')"
    [ "$status" -eq 2 ] || { echo "passed: $cmd"; return 1; }
  done
}

@test "block-dangerous: without the parser the raw text is checked" {
  cp "$BD" "$BATS_TEST_TMPDIR/block-dangerous.sh"
  run_hook "$BATS_TEST_TMPDIR/block-dangerous.sh" "$(payload_bash "true;git 'reset' --hard")"
  [ "$status" -eq 2 ]
}

# ═══════════════════════════════════════════════════════════════
# block-dangerous — rm flag order and spelling
# ═══════════════════════════════════════════════════════════════

# The block used to match the literal token "-rf", so the same command spelled
# with the flags in another order or form passed with exit 0.
@test "block-dangerous: blocks rm on / ~ /* . whatever the recursive/force flag spelling" {
  local cmd
  for cmd in "rm -fr /" "rm -r -f /" "rm -f -r /" "rm --recursive --force /" \
    "rm -Rf ~" "rm -fR /*" "rm -rf -- /" "rm -r --force ~/" "rm -fr ." "sudo rm -fr /"; do
    run_hook "$BD" "$(payload_bash "$cmd")"
    [ "$status" -eq 2 ] || { echo "not blocked: $cmd (exit $status)"; return 1; }
    [[ "$output" == *"BLOCKED"* ]] || { echo "no BLOCKED message: $cmd"; return 1; }
  done
}

@test "block-dangerous: rm without both recursive and force, or on a subpath, is not blocked" {
  local cmd
  for cmd in "rm -f /" "rm -r ./build" "rm -fr ./build" "rm -rf /tmp/foo" \
    "rm --force file.txt" "rm -i -r ." "git rm -r --cached src/"; do
    run_hook "$BD" "$(payload_bash "$cmd")"
    [ "$status" -eq 0 ] || { echo "wrongly blocked: $cmd (exit $status)"; return 1; }
  done
}

@test "block-dangerous: warns on rm -fr / rm -r -f the same as rm -rf" {
  local cmd
  for cmd in "rm -rf ./build" "rm -fr ./build" "rm -r -f ./build" "rm --recursive --force ./build"; do
    run_hook "$BD" "$(payload_bash "$cmd")"
    [ "$status" -eq 0 ] || { echo "unexpected exit: $cmd (exit $status)"; return 1; }
    [[ "$output" == *"WARNING: rm -rf detected"* ]] || { echo "no warning: $cmd"; return 1; }
  done
}
