#!/usr/bin/env bats
# install.sh --scope project: skill inside the project's agent dirs, nothing global.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  PROJECT="$(mktemp -d)"
  FAKE_HOME="$(mktemp -d)"
  git -C "$PROJECT" init -q
}

teardown() {
  rm -rf "$PROJECT" "$FAKE_HOME"
}

install_project() {
  env HOME="$FAKE_HOME" XDG_CONFIG_HOME="$FAKE_HOME/.config" CODEX_HOME="$FAKE_HOME/.codex" \
    bash "$REPO_ROOT/install.sh" --scope project --project-root "$PROJECT" --non-interactive "$@"
}

@test "project scope: skill, commands and AGENTS.md block land in the project, nothing in HOME" {
  run install_project --clients claude-code,pi,codex
  [ "$status" -eq 0 ]
  [ -f "$PROJECT/.claude/skills/memory-bank/SKILL.md" ]
  [ -f "$PROJECT/.agents/skills/memory-bank/SKILL.md" ]
  [ -f "$PROJECT/.claude/commands/mb.md" ]
  [ -f "$PROJECT/.pi/prompts/mb.md" ]
  grep -qF "$PROJECT/.claude/skills/memory-bank" "$PROJECT/.claude/commands/agree.md"
  refute_grep -F '$HOME/.claude/skills/memory-bank' "$PROJECT/.claude/commands/agree.md"
  grep -qF "$PROJECT/.agents/skills/memory-bank" "$PROJECT/.pi/prompts/agree.md"
  grep -qF '<!-- memory-bank:start -->' "$PROJECT/AGENTS.md"
  grep -qF '.agents/skills/memory-bank/rules/RULES.md' "$PROJECT/AGENTS.md"
  [ -z "$(find "$FAKE_HOME" -mindepth 1 -print -quit)" ]
}

@test "project scope: installed paths are git-ignored, re-run is idempotent" {
  install_project --clients claude-code,pi,codex
  run git -C "$PROJECT" check-ignore .claude/skills/memory-bank .agents/skills/memory-bank .claude/commands/mb.md .pi/prompts/mb.md
  [ "$status" -eq 0 ]
  [ "${#lines[@]}" -eq 4 ]
  before="$(cksum < "$PROJECT/.gitignore")$(cksum < "$PROJECT/AGENTS.md")"
  run install_project --clients claude-code,pi,codex
  [ "$status" -eq 0 ]
  [ "$before" = "$(cksum < "$PROJECT/.gitignore")$(cksum < "$PROJECT/AGENTS.md")" ]
  [ "$(grep -c 'memory-bank:start' "$PROJECT/AGENTS.md")" -eq 1 ]
}

@test "project scope: existing .gitignore and AGENTS.md content is kept" {
  printf 'node_modules/\n' > "$PROJECT/.gitignore"
  printf '# Team rules\nkeep me\n' > "$PROJECT/AGENTS.md"
  install_project --clients codex
  grep -qxF 'node_modules/' "$PROJECT/.gitignore"
  grep -qxF 'keep me' "$PROJECT/AGENTS.md"
  [ ! -e "$PROJECT/.claude" ]
}

@test "project scope: a client without project skills is refused" {
  run install_project --clients cursor
  [ "$status" -eq 2 ]
  [[ "$output" == *"claude-code, pi, codex, hermes"* ]]
  [ -z "$(find "$FAKE_HOME" -mindepth 1 -print -quit)" ]
}

@test "project scope: a symlink on a target path is refused and its target left untouched" {
  outside="$(mktemp -d)"
  printf 'precious\n' > "$outside/agree.md"
  mkdir -p "$PROJECT/.claude"
  ln -s "$outside" "$PROJECT/.claude/commands"
  run install_project --clients claude-code
  [ "$status" -ne 0 ]
  [[ "$output" == *"symlink"* ]]
  [ "$(cat "$outside/agree.md")" = "precious" ]
  rm -rf "$outside"
}

@test "project scope: hermes gets the shared skill, an /mb skill and the trust hint" {
  run install_project --clients hermes
  [ "$status" -eq 0 ]
  [ -f "$PROJECT/.agents/skills/memory-bank/SKILL.md" ]
  [ -f "$PROJECT/.hermes/skills/mb/SKILL.md" ]
  [ ! -L "$PROJECT/.hermes/skills/mb/SKILL.md" ]
  grep -q '^description:' "$PROJECT/.hermes/skills/mb/SKILL.md"
  grep -qF '<!-- memory-bank:start -->' "$PROJECT/AGENTS.md"
  [[ "$output" == *"hermes skills trust"* ]]
  run git -C "$PROJECT" check-ignore .hermes/skills/mb/SKILL.md
  [ "$status" -eq 0 ]
  [ -z "$(find "$FAKE_HOME" -mindepth 1 -print -quit)" ]
}

@test "project scope: the orchestrator console is git-ignored once" {
  install_project --clients codex
  install_project --clients codex
  [ "$(grep -cxF '.memory-bank/orchestrator-console.md' "$PROJECT/.gitignore")" -eq 1 ]
  [ "$(grep -cxF '.memory-bank/users/*/orchestrator-console.md' "$PROJECT/.gitignore")" -eq 1 ]
}
