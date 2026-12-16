#!/usr/bin/env bats
# Multi-user bank: nick resolution, personal dir, build of shared views, migrate.

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  USERS="$REPO_ROOT/scripts/mb-users.sh"
  PROJECT="$(mktemp -d)"
  MB="$PROJECT/.memory-bank"
  mkdir -p "$MB"
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
  unset MB_USER MB_PATH
  git -C "$PROJECT" init -q
}

teardown() {
  [ -n "${PROJECT:-}" ] && [ -d "$PROJECT" ] && rm -rf "$PROJECT"
}

nick() { bash -c 'source "$1/scripts/_lib.sh"; mb_user_nick "$2"' _ "$REPO_ROOT" "$MB"; }
udir() { bash -c 'source "$1/scripts/_lib.sh"; mb_user_dir "$2"' _ "$REPO_ROOT" "$MB"; }

@test "nick: MB_USER wins over git email" {
  git -C "$PROJECT" config user.email "bob@example.com"
  MB_USER=Alice run nick
  [ "$status" -eq 0 ]
  [ "$output" = "alice" ]
}

@test "nick: git email is looked up in users.json" {
  mkdir -p "$MB/users"
  printf '{"users": {"ant": {"emails": ["Anton@Example.com"]}}}\n' > "$MB/users/users.json"
  git -C "$PROJECT" config user.email "anton@example.com"
  run nick
  [ "$status" -eq 0 ]
  [ "$output" = "ant" ]
}

@test "nick: unknown email derives the local part and records it in users.json" {
  mkdir -p "$MB/users"
  git -C "$PROJECT" config user.email "Oleg.Petrov+mb@corp.io"
  run nick
  [ "$status" -eq 0 ]
  [ "$output" = "oleg-petrov-mb" ]
  run python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["users"]["oleg-petrov-mb"]["emails"][0])' "$MB/users/users.json"
  [ "$output" = "Oleg.Petrov+mb@corp.io" ]
}

@test "nick: derived nick taken by another email gets a numeric suffix" {
  mkdir -p "$MB/users"
  printf '{"users": {"ivan": {"emails": ["ivan@a.io"]}}}\n' > "$MB/users/users.json"
  git -C "$PROJECT" config user.email "ivan@b.io"
  run nick
  [ "$output" = "ivan-2" ]
}

@test "nick: a users.json nick outside [a-z0-9-] is refused, no dir outside users/" {
  mkdir -p "$MB/users"
  printf '{"users": {"../evil": {"emails": ["eve@example.com"]}}}\n' > "$MB/users/users.json"
  git -C "$PROJECT" config user.email "eve@example.com"
  run nick
  [ "$status" -ne 0 ]
  [[ "$output" == *"invalid nick"* ]]
  run udir
  [ "$status" -ne 0 ]
  [ ! -e "$MB/evil" ]
  [ ! -e "$MB/users/../evil" ]
}

@test "user dir: a valid users.json nick still resolves to users/<nick>" {
  mkdir -p "$MB/users"
  printf '{"users": {"eve-2": {"emails": ["eve@example.com"]}}}\n' > "$MB/users/users.json"
  git -C "$PROJECT" config user.email "eve@example.com"
  run udir
  [ "$status" -eq 0 ]
  [ "$output" = "$MB/users/eve-2" ]
  [ -d "$MB/users/eve-2" ]
}

@test "nick: neither MB_USER nor email is a clear error with the export hint" {
  mkdir -p "$MB/users"
  run nick
  [ "$status" -ne 0 ]
  [[ "$output" == *"export MB_USER=<nick>"* ]]
}

@test "user dir: without users/ it is the bank itself (legacy mode)" {
  run udir
  [ "$status" -eq 0 ]
  [ "$output" = "$MB" ]
  [ ! -e "$MB/users" ]
}

@test "user dir: with users/ it is users/<nick>, created on demand" {
  mkdir -p "$MB/users"
  MB_USER=alice run udir
  [ "$output" = "$MB/users/alice" ]
  [ -d "$MB/users/alice" ]
}

@test "mb-note: users mode writes the note into the user's notes/" {
  mkdir -p "$MB/users"
  MB_USER=alice run bash "$REPO_ROOT/scripts/mb-note.sh" "Topic" "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == "$MB/users/alice/notes/"* ]]
  [ ! -d "$MB/notes" ]
}

@test "build: shared status/checklist/roadmap name every line's owner and are byte-stable" {
  mkdir -p "$MB/users/alice" "$MB/users/bob"
  printf '# Status\n\n## Now\n- shipping auth\n' > "$MB/users/alice/status.md"
  printf '# Status\n- fixing CI\n' > "$MB/users/bob/status.md"
  printf '# Checklist\n- [ ] write tests\n- [x] spec\n' > "$MB/users/bob/checklist.md"
  run bash "$USERS" build "$MB"
  [ "$status" -eq 0 ]
  head -1 "$MB/status.md" | grep -q 'mb-users build'
  grep -q '^## @alice$' "$MB/status.md"
  grep -q '^### Now$' "$MB/status.md"
  grep -qF -- '- @alice shipping auth' "$MB/status.md"
  grep -qF -- '- @bob fixing CI' "$MB/status.md"
  grep -qF -- '- [ ] @bob write tests' "$MB/checklist.md"
  grep -qF -- '- [x] @bob spec' "$MB/checklist.md"
  [ -f "$MB/roadmap.md" ]
  before="$(cksum < "$MB/status.md")$(cksum < "$MB/checklist.md")$(cksum < "$MB/roadmap.md")"
  bash "$USERS" build "$MB"
  [ "$before" = "$(cksum < "$MB/status.md")$(cksum < "$MB/checklist.md")$(cksum < "$MB/roadmap.md")" ]
}

@test "build: relative links of a user's file still resolve from the shared view" {
  mkdir -p "$MB/users/alice/plans"
  printf '# Roadmap\n\n- [plan](plans/a.md) · [done](plans/done/b.md#x) · [wiki](../../../llm-wiki/p.md) · [web](https://e.x/p) · [here](#top) · [abs](/etc/x)\n' > "$MB/users/alice/roadmap.md"
  run bash "$USERS" build "$MB"
  [ "$status" -eq 0 ]
  grep -qF '[plan](users/alice/plans/a.md)' "$MB/roadmap.md"
  grep -qF '[done](users/alice/plans/done/b.md#x)' "$MB/roadmap.md"
  grep -qF '[wiki](../llm-wiki/p.md)' "$MB/roadmap.md"
  grep -qF '[web](https://e.x/p)' "$MB/roadmap.md"
  grep -qF '[here](#top)' "$MB/roadmap.md"
  grep -qF '[abs](/etc/x)' "$MB/roadmap.md"
}

@test "build: alice comes before bob regardless of creation order" {
  mkdir -p "$MB/users/zed" "$MB/users/amy"
  printf -- '- z\n' > "$MB/users/zed/status.md"
  printf -- '- a\n' > "$MB/users/amy/status.md"
  bash "$USERS" build "$MB"
  run grep -n '^## @' "$MB/status.md"
  [ "${lines[0]}" = "$(grep -n '^## @amy$' "$MB/status.md")" ]
}

@test "migrate --dry-run prints the plan and changes nothing" {
  printf '# Status\n' > "$MB/status.md"
  mkdir -p "$MB/plans"; printf 'p\n' > "$MB/plans/p.md"
  run bash "$USERS" migrate --user alice --dry-run "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *"status.md -> users/alice/status.md"* ]]
  [[ "$output" == *"plans -> users/alice/plans"* ]]
  [ ! -e "$MB/users" ]
  [ ! -e "$PROJECT/.gitattributes" ]
}

@test "migrate moves personal files, keeps shared ones, sets merge=union, idempotent" {
  printf '# Status\n- s\n' > "$MB/status.md"
  printf '# Progress\n- p\n' > "$MB/progress.md"
  printf '# Agreements\n' > "$MB/agreements.md"
  mkdir -p "$MB/notes" "$MB/specs/x"
  printf 'n\n' > "$MB/notes/n.md"
  run bash "$USERS" migrate --user alice "$MB"
  [ "$status" -eq 0 ]
  [ -f "$MB/users/alice/status.md" ]
  [ -f "$MB/users/alice/progress.md" ]
  [ -f "$MB/users/alice/notes/n.md" ]
  [ -f "$MB/agreements.md" ]
  [ -d "$MB/specs/x" ]
  grep -q '"alice"' "$MB/users/users.json"
  grep -qxF '.memory-bank/progress.md merge=union' "$PROJECT/.gitattributes"
  grep -qxF '.memory-bank/users/*/progress.md merge=union' "$PROJECT/.gitattributes"
  grep -q 'mb-users build' "$MB/status.md"
  snapshot="$(find "$MB" "$PROJECT/.gitattributes" -type f | sort | xargs cksum)"
  run bash "$USERS" migrate --user alice "$MB"
  [ "$status" -eq 0 ]
  [ "$snapshot" = "$(find "$MB" "$PROJECT/.gitattributes" -type f | sort | xargs cksum)" ]
}

@test "migrate keeps relative links of moved files pointing at the same targets" {
  git -C "$PROJECT" config user.email "alice@example.com"
  mkdir -p "$MB/plans" "$MB/reports"
  printf '# Plan\n\nSee [report](../reports/r.md), [roadmap](../roadmap.md#now), [code](../../src/a.ts) and [web](https://e.x).\n' > "$MB/plans/p.md"
  printf '# Roadmap\n\n- [plan](plans/p.md) · [lessons](lessons.md)\n' > "$MB/roadmap.md"
  run bash "$USERS" migrate --user alice "$MB"
  [ "$status" -eq 0 ]
  grep -qF '[report](../../../reports/r.md)' "$MB/users/alice/plans/p.md"
  grep -qF '[roadmap](../roadmap.md#now)' "$MB/users/alice/plans/p.md"
  grep -qF '[code](../../../../src/a.ts)' "$MB/users/alice/plans/p.md"
  grep -qF '[web](https://e.x)' "$MB/users/alice/plans/p.md"
  grep -qF '[plan](plans/p.md)' "$MB/users/alice/roadmap.md"
  grep -qF '[lessons](../../lessons.md)' "$MB/users/alice/roadmap.md"
}

@test "migrate refuses to overwrite an existing personal file" {
  mkdir -p "$MB/users/alice"
  printf 'mine\n' > "$MB/users/alice/status.md"
  printf 'root\n' > "$MB/status.md"
  run bash "$USERS" migrate --user alice "$MB"
  [ "$status" -ne 0 ]
  [ "$(cat "$MB/users/alice/status.md")" = "mine" ]
}

@test "whoami prints the resolved nick" {
  mkdir -p "$MB/users"
  MB_USER=alice run bash "$USERS" whoami "$MB"
  [ "$output" = "alice" ]
}

@test "init --users scaffolds personal files under users/<nick>/ and shared ones in the root" {
  rmdir "$MB"
  MB_USER=alice run bash "$REPO_ROOT/scripts/mb-init-bank.sh" --users --project-root="$PROJECT"
  [ "$status" -eq 0 ]
  [ -f "$MB/users/alice/progress.md" ]
  [ -d "$MB/users/alice/plans/done" ]
  [ -f "$MB/backlog.md" ]
  [ ! -d "$MB/plans" ]
  grep -q 'mb-users build' "$MB/status.md"
  grep -qxF '.memory-bank/users/*/progress.md merge=union' "$PROJECT/.gitattributes"
}

@test "mb-context: users mode shows the user's own status and points at the team view" {
  mkdir -p "$MB/users/alice"
  printf '# S\n- mine\n' > "$MB/users/alice/status.md"
  MB_USER=alice run bash "$REPO_ROOT/scripts/mb-context.sh" "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *"--- users/alice/status.md ---"* ]]
  [[ "$output" == *"Team view"* ]]
}

@test "session-start hook: users mode without a known user does not fail" {
  mkdir -p "$MB/users/alice"
  run bash -c 'cd "$1" && printf "{\"cwd\":\"%s\"}" "$1" | bash "$2/hooks/mb-session-start.sh"' _ "$PROJECT" "$REPO_ROOT"
  [ "$status" -eq 0 ]
}

@test "session-start hook: users mode injects the user's own console" {
  mkdir -p "$MB/users/alice"
  printf '# Console\n\n## Running\n- ALICE-CONSOLE-LINE\n' > "$MB/users/alice/orchestrator-console.md"
  mkdir -p "$MB/session"; printf '## recent\n- x\n' > "$MB/session/_recent.md"
  run bash -c 'cd "$1" && printf "{\"cwd\":\"%s\"}" "$1" | MB_USER=alice bash "$2/hooks/mb-session-start.sh"' _ "$PROJECT" "$REPO_ROOT"
  [ "$status" -eq 0 ]
  [[ "$output" == *"ALICE-CONSOLE-LINE"* ]]
}

@test "mb-console line: users mode writes the user's console" {
  mkdir -p "$MB/users"
  MB_USER=alice run bash "$REPO_ROOT/scripts/mb-console.sh" line T1 running "note" --mb "$MB"
  [ "$status" -eq 0 ]
  grep -q 'T1' "$MB/users/alice/orchestrator-console.md"
  [ ! -f "$MB/orchestrator-console.md" ]
}

@test "users mode: a new plan reaches the user's roadmap and /mb work picks it" {
  rmdir "$MB"
  export MB_USER=alice
  bash "$REPO_ROOT/scripts/mb-init-bank.sh" --users --project-root="$PROJECT" >/dev/null
  plan="$(bash "$REPO_ROOT/scripts/mb-plan.sh" feature login "$MB" | tail -1)"
  [[ "$plan" == "$MB/users/alice/plans/"* ]]
  run bash "$REPO_ROOT/scripts/mb-plan-sync.sh" "$plan" "$MB"
  [[ "$output" == *"plans=1"* ]]
  grep -qF 'login' "$MB/roadmap.md"
  run bash "$REPO_ROOT/scripts/mb-work-resolve.sh" --mb "$MB"
  [ "$status" -eq 0 ]
  [[ "$output" == *"/users/alice/plans/"*"_feature_login.md" ]]
}

@test "init and migrate git-ignore the orchestrator console idempotently" {
  rmdir "$MB"
  MB_USER=alice bash "$REPO_ROOT/scripts/mb-init-bank.sh" --project-root="$PROJECT" >/dev/null
  MB_USER=alice bash "$USERS" migrate "$MB" >/dev/null
  MB_USER=alice bash "$USERS" migrate "$MB" >/dev/null
  [ "$(grep -cxF '.memory-bank/orchestrator-console.md' "$PROJECT/.gitignore")" -eq 1 ]
  [ "$(grep -cxF '.memory-bank/users/*/orchestrator-console.md' "$PROJECT/.gitignore")" -eq 1 ]
}
