#!/usr/bin/env bats
# One definition of "the active plan" (scripts/_lib_plans.sh: frontmatter
# `status: in_progress` first, then the roadmap mb-active-plans block), read the
# same way by mb-context.sh, mb-work-resolve.sh, mb-roadmap-sync.sh and
# mb-compact.sh; and `/mb context` never shows an archived note as the latest.

load lib/assert

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/../.." && pwd)"
  TMP="$(mktemp -d)"
  BANK="$TMP/proj/.memory-bank"
  mkdir -p "$BANK/plans/done" "$BANK/notes/archive"
  printf -- '---\nstatus: queued\n---\n# Old\n' > "$BANK/plans/2026-01-01_feature_old.md"
  printf -- '---\nstatus: in_progress\n---\n# Live\n' > "$BANK/plans/2026-02-01_feature_live.md"
  printf -- '---\nstatus: done\n---\n# Closed\n' > "$BANK/plans/done/2026-03-01_feature_closed.md"
  # The roadmap block links only the queued plan: frontmatter must win over it.
  cat > "$BANK/roadmap.md" <<'EOF'
# Roadmap

<!-- mb-roadmap-auto -->
<!-- /mb-roadmap-auto -->

<!-- mb-active-plans -->
- [2026-01-01] `queued` [2026-01-01_feature_old.md](plans/2026-01-01_feature_old.md) — feature — Old
<!-- /mb-active-plans -->
EOF
  printf '# Status\n' > "$BANK/status.md"
  printf '# Checklist\n' > "$BANK/checklist.md"
  printf '# Backlog\n' > "$BANK/backlog.md"
}

teardown() { [ -n "${TMP:-}" ] && rm -rf "$TMP"; }

@test "active plan: the four callers name the same plan on one bank" {
  local want="plans/2026-02-01_feature_live.md"

  run bash -c "source '$REPO_ROOT/scripts/_lib.sh' && mb_active_plan '$BANK'"
  [ "$status" -eq 0 ]
  [ "$output" = "$want" ]

  run bash "$REPO_ROOT/scripts/mb-context.sh" "$BANK"
  [ "$status" -eq 0 ]
  section="$(printf '%s\n' "$output" | awk '/^--- Active plans ---$/{f=1;next} /^---/{f=0} f')"
  [ "$section" = "  - 2026-02-01_feature_live.md" ]

  run bash "$REPO_ROOT/scripts/mb-work-resolve.sh" "" "$BANK"
  [ "$status" -eq 0 ]
  [ "$output" = "$(cd "$BANK" && pwd -P)/$want" ] || [ "$output" = "$BANK/$want" ]

  run bash "$REPO_ROOT/scripts/mb-roadmap-sync.sh" "$BANK"
  [ "$status" -eq 0 ]
  now="$(awk '/^## Now/{f=1;next} /^## /{f=0} f' "$BANK/roadmap.md")"
  assert_substring "$now" "$want"
  refute_substring "$now" "2026-01-01_feature_old.md"

  run bash "$REPO_ROOT/scripts/mb-compact.sh" --dry-run "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "active_plan=$want"
}

@test "active plan: without an in_progress plan the first open roadmap link wins" {
  printf -- '---\nstatus: paused\n---\n# Live\n' > "$BANK/plans/2026-02-01_feature_live.md"
  run bash -c "source '$REPO_ROOT/scripts/_lib.sh' && mb_active_plan '$BANK'"
  [ "$status" -eq 0 ]
  [ "$output" = "plans/2026-01-01_feature_old.md" ]
}

@test "latest note: a note under notes/archive/ is never the latest note" {
  printf -- '---\nimportance: low\n---\nfresh body\n' > "$BANK/notes/2026-01-01_fresh.md"
  printf -- '---\nimportance: low\n---\narchived body\n' > "$BANK/notes/archive/2026-12-31_old.md"
  run bash "$REPO_ROOT/scripts/mb-context.sh" "$BANK"
  [ "$status" -eq 0 ]
  assert_substring "$output" "--- Latest note: 2026-01-01_fresh.md ---"
  refute_substring "$output" "archived body"
}
