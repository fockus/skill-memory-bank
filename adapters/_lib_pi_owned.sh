# shellcheck shell=bash
# adapters/_lib_pi_owned.sh — ownership ledger for files the opt-in Pi installer
# writes under $PI_AGENT_DIR (sourced by _lib_pi_extensions.sh).
#
# Ledger: $PI_AGENT_DIR/.mb-pi-native-owned.json
#   {"files": {"<abs path>": {"sha256": "...", "preimage": "<abs path>|null"}},
#    "settings": {...}}
# Rollback ownership is recorded before publishing managed writes, so an
# interrupted install can still be removed precisely. Teardown restores foreign
# files we moved to the preimage store. A file whose content no longer matches
# its recorded hash was edited by the user and is never overwritten or removed.

_pi_ledger() { printf '%s\n' "$PI_AGENT_DIR/.mb-pi-native-owned.json"; }
_pi_preimage_dir() { printf '%s\n' "$PI_AGENT_DIR/.mb-pi-preimages"; }

_pi_sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

# _pi_ledger_update <jq filter> [jq args...] — atomic rewrite of the ledger.
_pi_ledger_update() {
  local ledger tmp filter="$1"
  shift
  ledger="$(_pi_ledger)"
  tmp="$(mktemp "$ledger.XXXXXX")" || return 1
  if { if [ -f "$ledger" ]; then cat "$ledger"; else printf '{"files": {}, "settings": {}}\n'; fi; } |
      jq "$@" "$filter" > "$tmp" && mv -f -- "$tmp" "$ledger"; then
    return 0
  fi
  rm -f -- "$tmp"
  return 1
}

_pi_owned_sha() {
  local ledger
  ledger="$(_pi_ledger)"
  [ -f "$ledger" ] || return 0
  jq -r --arg p "$1" '.files[$p].sha256 // empty' "$ledger"
}

# _pi_owned_put <prepared tmp file> <dest>: consumes the temp file and
# returns 0 for an applied or previously owned edited file, 2 for a kept link,
# and 1 for an apply failure. Call with validated metadata and ancestors.
_pi_owned_put() (
  local src="$1" dest="$2" new_sha recorded current preimage foreign=0
  trap 'rm -f -- "$src"' EXIT
  if [ -L "$dest" ]; then
    echo "[pi-adapter] keeping replacement link $dest" >&2
    return 2
  fi
  new_sha="$(_pi_sha256 - < "$src")" && [ -n "$new_sha" ] || return 1
  recorded="$(_pi_owned_sha "$dest")" || return 1
  preimage="$(jq -r --arg p "$dest" '.files[$p].preimage // empty' "$(_pi_ledger)")" || return 1
  if [ -e "$dest" ]; then
    [ -f "$dest" ] || return 1
    current="$(_pi_sha256 - < "$dest")" && [ -n "$current" ] || return 1
    if [ -z "$recorded" ]; then
      foreign=1
      preimage="$(_pi_preimage_dir)/${dest#"$PI_AGENT_DIR"/}"
      if [ -L "$preimage" ] || [ -e "$preimage" ]; then
        echo "[pi-adapter] refusing to replace saved preimage $preimage" >&2
        return 1
      fi
      mkdir -p -- "${preimage%/*}" || return 1
    elif [ "$current" != "$recorded" ] && [ "$current" != "$new_sha" ]; then
      echo "[pi-adapter] keeping user-edited $dest" >&2
      return 0
    fi
  fi
  # Record the rollback before moving either leaf. If a foreign move fails,
  # the absent preimage tells teardown to leave the original destination alone.
  # shellcheck disable=SC2016  # jq variables, not shell
  _pi_ledger_update '.files[$p] = {sha256: $s, preimage: (if $pre == "" then null else $pre end)}' \
    --arg p "$dest" --arg s "$new_sha" --arg pre "$preimage" || return 1
  if [ "$foreign" = 1 ]; then
    mv -- "$dest" "$preimage" || return 1
  fi
  if ! mv -f -- "$src" "$dest"; then
    if [ -n "$recorded" ]; then
      # shellcheck disable=SC2016  # jq variables, not shell
      _pi_ledger_update '.files[$p].sha256 = $s' --arg p "$dest" --arg s "$recorded"
    fi
    return 1
  fi
)

# _pi_owned_copy <src> <dest> [mode]: verbatim copy through _pi_owned_put.
_pi_owned_copy() {
  local tmp
  mkdir -p -- "${2%/*}" || return 1
  tmp="$(mktemp "$2.mbtmp.XXXXXX")" || return 1
  if ! cp "$1" "$tmp" || ! chmod "${3:-644}" "$tmp"; then
    rm -f -- "$tmp"
    return 1
  fi
  _pi_owned_put "$tmp" "$2"
}

# Print 0 or 1 using the full installer's trusted manifest reader, never the
# presence of an adapter ledger. Only records predating the dedicated field
# use successful Pi opt-in as the legacy cleanup marker.
_pi_full_record_owned() {
  PYTHONSAFEPATH=1 PYTHONPATH="$1/adapters" \
    "${MB_PY:-python3}" "$1/adapters/pi_ownership.py" full-record-owned "$2"
}

# Read-only preflight. Output `absent` or validated relative TSV entries;
# an empty valid ledger is not the same as a missing or unreadable ledger.
_pi_owned_read() {
  local adapter_dir="${BASH_SOURCE[0]%/*}"
  PYTHONSAFEPATH=1 PYTHONPATH="$adapter_dir" \
    "${MB_PYTHON:-python3}" "$adapter_dir/pi_ownership.py" \
    "$PI_AGENT_DIR" "$(_pi_ledger)" "$(_pi_preimage_dir)" "$PI_TINTIN_PACKAGE" "${1:-remove}"
}

# Consume only the validated entries, checking each filesystem operation.
_pi_owned_remove_all() {
  local rel path recorded action current preimage
  while IFS=$'\t' read -r rel recorded action; do
    [ -n "$rel" ] && [ "$action" != keep ] || continue
    path="$PI_AGENT_DIR/$rel"
    if [ -L "$path" ]; then
      echo "[pi-adapter] keeping replacement link $path" >&2
      continue
    fi
    if [ -e "$path" ]; then
      current="$(_pi_sha256 - < "$path")" || return 1
      if [ "$current" != "$recorded" ]; then
        echo "[pi-adapter] keeping user-edited $path" >&2
        continue
      fi
    fi
    rm -f -- "$path" || return 1
    if [ "$action" = restore ] && [ ! -L "$path" ] && [ ! -e "$path" ]; then
      preimage="$(_pi_preimage_dir)/$rel"
      mkdir -p -- "${path%/*}" || return 1
      mv -- "$preimage" "$path" || return 1
    fi
  done <<< "$1"
}
