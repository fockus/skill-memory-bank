# shellcheck shell=bash
# adapters/_lib_pi_global.sh — Pi global provisioning helpers (sourced by pi.sh).
#
# Extracted from adapters/pi.sh to keep that adapter under the file-size / SRP
# threshold. These functions install the Pi global AGENTS.md managed section and
# register the memory-bank skill in ~/.pi/agent/settings.json without clobbering
# user content.
#
# Expects the sourcing script to have defined these globals beforehand (they are
# resolved at call time): PI_START_MARKER, PI_END_MARKER, PI_AGENT_DIR, SKILL_DIR —
# and to have sourced _lib_agents_md.sh (mb_emit_rules_file, mb_upsert_marked_block).
# install.sh and adapters/pi.sh both use this file, so the Pi section has one source.
#
# Usage (from pi.sh):
#   # shellcheck source=./_lib_pi_global.sh
#   . "$(dirname "$0")/_lib_pi_global.sh"

# Short host header + the compact rules core. The Key rules block above it is
# written by install.sh Step 5.5 (mb-rules.sh sync --scope=user); detailed rules
# stay in the skill's rules/RULES.md (AGR-063, AGR-066).
pi_global_agents_section() {
  cat <<EOF
$PI_START_MARKER

# Memory Bank — Pi Global Entry Point

Pi loads this file at startup and injects it into the agent prompt. Skill: \`~/.pi/agent/skills/memory-bank/SKILL.md\`; prompts (\`/mb\`, \`/start\`, …): \`~/.pi/agent/prompts/\`.

### \`/mb work\` gate

The gate applies when the request refers to an existing plan or spec in the bank. Without one, size the task (SKILL.md § Task routing); small tasks run inline. Otherwise:
1. Workflow: \`mb-workflow.sh\` on \`<bank>/pipeline.yaml\`; target: \`mb-work-resolve.sh\` + \`mb-work-plan.sh\`. Spec tasks \`<!-- mb-task:N -->\` are the source of truth; fix a wrapper plan without \`linked_spec\`/\`mb-stage\` first.
2. Run the resolved steps exactly; complete only after the gates pass.
3. Dispatch roles by name: \`mb_dispatch_subagent(role=<agent>, task=…)\`; set \`model\`/\`thinking\` only if the JSON line does.

Persistence: inside an approved plan keep calling tools until a gate or blocker; no status-note turn endings. Retry a transient dispatch failure once.

Planned work runs inline only when the user asks to skip \`/mb work\`; tests and verification still apply.

EOF
  # In standalone skill mode the discovery alias contains only SKILL.md.
  printf 'In root sessions without the session-memory extension, check once: `MB_AUTO_UPDATE=off bash %q`. Relay a notice (versions, exact command, offer of help) in your next visible reply; silence needs no announcement.\n\n' "$SKILL_DIR/hooks/mb-update-notify.sh"
  mb_emit_rules_file "$SKILL_DIR/rules/CLAUDE-GLOBAL.md" \
    | sed '/MB_AUTO_UPDATE=off bash .*mb-update-notify\.sh/d; s#~/.claude/RULES.md#~/.pi/agent/skills/memory-bank/rules/RULES.md#g; s#~/.claude/skills/memory-bank#~/.pi/agent/skills/memory-bank#g'
  cat <<EOF

$PI_END_MARKER
EOF
}

# Prints created|refreshed|merged (mb_upsert_marked_block in _lib_agents_md.sh).
install_pi_global_agents() {
  local section
  section="$(mktemp)"
  pi_global_agents_section > "$section"
  mb_upsert_marked_block "$PI_AGENT_DIR/AGENTS.md" "$PI_START_MARKER" "$PI_END_MARKER" "$section"
  rm -f "$section"
}

install_pi_settings_skill() { _pi_settings_edit skill-add; }
remove_pi_settings_skill() { _pi_settings_edit skill-remove; }

# Native Pi installs this exact package but does not discover its factory a
# second time. The installer only changes a uniquely attributable exact entry.
PI_TINTIN_PACKAGE="npm:@tintinweb/pi-subagents@0.26.3"

# check | add | remove | remove-full | available; add prints the ownership kind.
pi_settings_tintin() { _pi_settings_edit "$1"; }

_pi_settings_edit() {
  local preflight=settings
  [ "$1" != available ] || preflight=available
  _pi_owned_read "$preflight" >/dev/null || return 1
  # Keep the writer on stdin so the publication boundary probes exercise it directly.
  local adapter_dir="${BASH_SOURCE[0]%/*}"
  SETTINGS_FILE="$PI_AGENT_DIR/settings.json" LEDGER="$(_pi_ledger)" ACTION="$1" SOURCE="$PI_TINTIN_PACKAGE" \
    ROLLBACK="$(_pi_preimage_dir)" PYTHONSAFEPATH=1 PYTHONPATH="$adapter_dir" \
    "${MB_PYTHON:-python3}" < "$adapter_dir/pi_settings_writer.py"
}
