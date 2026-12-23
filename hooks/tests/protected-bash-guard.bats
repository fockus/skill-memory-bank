#!/usr/bin/env bats
# Security: Bash write targets must go through protected-path guard.

setup() {
  HOOK="$(cd "$BATS_TEST_DIRNAME/.." && pwd)/mb-protected-paths-guard.sh"
  SANDBOX="$(mktemp -d)"
  REPO="$SANDBOX/repo"
  mkdir -p "$REPO/.memory-bank"
  cat > "$REPO/.memory-bank/pipeline.yaml" <<'YAML'
protected_paths:
  - ".env*"
  - "ci/**"
  - "*.pem"
YAML
  export MB_PROJECT_ROOT="$REPO"
  command -v jq >/dev/null 2>&1 || skip "jq required"
}

teardown() {
  [ -n "${SANDBOX:-}" ] && [ -d "$SANDBOX" ] && rm -rf "$SANDBOX"
}

_guard() {
  ( cd "$REPO" && printf '%s' "$1" | bash "$HOOK" )
}

@test "bash_guard: blocks tee into env" {
  run _guard '{"tool_name":"Bash","tool_input":{"command":"tee .env <<<X"}}'
  [ "$status" -eq 0 ]
  echo "$output" | grep -q 'permissionDecision'
}

@test "bash_guard: blocks sed inplace protected" {
  run _guard '{"tool_name":"Bash","tool_input":{"command":"sed -i s/a/b/ ci/deploy.sh"}}'
  [ "$status" -eq 0 ]
  echo "$output" | grep -q 'permissionDecision'
}

@test "bash_guard: blocks redirect into pem" {
  run _guard '{"tool_name":"Bash","tool_input":{"command":"echo k > secret.pem"}}'
  [ "$status" -eq 0 ]
  echo "$output" | grep -q 'permissionDecision'
}

@test "bash_guard: blocks redirect without a space" {
  run _guard '{"tool_name":"Bash","tool_input":{"command":"echo k >.env"}}'
  [ "$status" -eq 0 ]
  echo "$output" | grep -q 'permissionDecision'
}

@test "bash_guard: blocks BSD sed inplace with an empty suffix" {
  run _guard "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"sed -i '' 's|a|b|' .env\"}}"
  [ "$status" -eq 0 ]
  echo "$output" | grep -q 'permissionDecision'
}

@test "bash_guard: allows stderr redirects and sed without inplace" {
  run _guard '{"tool_name":"Bash","tool_input":{"command":"sed -n 1,5p .env.example >/dev/null 2>&1"}}'
  [ "$status" -eq 0 ]
  [ "$output" = "{}" ]
}

@test "bash_guard: allows plain read command" {
  run _guard '{"tool_name":"Bash","tool_input":{"command":"cat README.md"}}'
  [ "$status" -eq 0 ]
  [ "$output" = "{}" ] || [ -z "$output" ]
}

@test "bash_guard: blocks sed inplace in flag clusters, quoted code and after a hash" {
  for cmd in "sed -Ei 's/a/b/' .env" "bash -c \"sed -i 's/a/b/' .env\"" "echo a#b; sed -i 's/a/b/' .env" \
    "bash -c \"sed -E -i.bak -e 's/a b/c/' .env\"" "x=\"\$(sed -E -i s/a/b/ .env)\"" \
    "x=\"\$(sed -E -i s/a/b/ .env)\" # don't" \
    "sed -i 's/a b;c/d/' .env # don't" \
    "# don't"$'\n'"sed -i '' .env" "# don't"$'\n'"sed -i 's/a/b/' .env"; do
    run _guard "$(jq -n --arg c "$cmd" '{tool_name: "Bash", tool_input: {command: $c}}')"
    [ "$status" -eq 0 ]
    echo "$output" | grep -q 'permissionDecision' || { echo "passed: $cmd"; return 1; }
  done
}

@test "bash_guard: many write targets cost one checker run, and a protected one among them is named" {
  cmd=""
  for i in $(seq 1 12); do cmd="$cmd echo x > out$i.txt;"; done
  shim="$SANDBOX/bin"
  mkdir -p "$shim"
  printf '#!/bin/sh\ncase "$*" in *protected-check*) echo run >> "%s" ;; esac\nexec %s "$@"\n' \
    "$SANDBOX/runs" "$(command -v bash)" > "$shim/bash"
  chmod +x "$shim/bash"
  payload="$(jq -n --arg c "$cmd" '{tool_name: "Bash", tool_input: {command: $c}}')"
  PATH="$shim:$PATH" run _guard "$payload"
  [ "$output" = "{}" ]
  [ "$(wc -l < "$SANDBOX/runs")" -eq 1 ]
  run _guard "$(jq -n --arg c "$cmd echo k > .env" '{tool_name: "Bash", tool_input: {command: $c}}')"
  [[ "$output" == *'permissionDecision'*'.env'* ]]
}
