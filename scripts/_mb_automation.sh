# shellcheck shell=bash
# User-level opt-in. Never evaluate shell code from project or user settings.
mb_automation_enabled() {
  local profile="${HOME:-}/.config/memory-bank/automation"
  [ -n "${HOME:-}" ] && [ -f "$profile" ] && [ "$(cat "$profile")" = on ]
}

mb_commit_enabled() {
  case "${MB_AUTO_COMMIT:-}" in
    1) return 0 ;;
    '') mb_automation_enabled ;;
    *) return 1 ;;
  esac
}

# These files are local coordination state, not project history.
mb_bank_paths() {
  # shellcheck disable=SC2034 # consumed by both sourcing scripts
  MB_BANK_PATHS=("$1" ":(exclude,glob)$1/session/.codex-*.lock"
    ":(exclude,glob)$1/**/.env" ":(exclude,glob)$1/**/.env.*" ":(exclude,glob)$1/**/*.pem" ":(exclude,glob)$1/**/*.key")
}
