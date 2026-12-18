# shellcheck shell=bash
# protected-bash-parse.sh — extract write targets from a Bash command string.

extract_write_targets() {
  local cmd="${1:-}"
  [ -n "$cmd" ] || return 0
  python3 - "$cmd" <<'PY'
import re, shlex, sys

cmd = sys.argv[1]
targets = set()

def add(raw: str) -> None:
    t = raw.strip().strip('"\'')
    if not t or t in {"|", ">&", "/dev/null", "/dev/stderr", "/dev/stdout"}:
        return
    if t.startswith("-") and not t.startswith("./"):
        return
    targets.add(t)

for m in re.finditer(r"(?<![0-9])(>>?)\s*(?![&0-9>\s])([^\s|;&]+)", cmd):
    add(m.group(2))

for m in re.finditer(r"\btee\b(?:\s+-[^\s]+)*\s+([^\s|;&]+)", cmd):
    add(m.group(1))

# sed -i edits every file operand; BSD sed also takes a suffix (`-i ''`), so add all operands.
try:
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    tokens = list(lexer)
except ValueError:
    tokens = cmd.split()
args = None
for token in [*tokens, ";"]:
    if token and set(token) <= set("();<>|&"):
        if args and any(a.startswith(("-i", "--in-place")) for a in args):
            for arg in args:
                add(arg)
        args = None
    elif args is not None:
        args.append(token)
    elif token.rsplit("/", 1)[-1] in {"sed", "gsed"}:
        args = []

for m in re.finditer(r"\b(?:cp|mv|install|truncate)\s+(?:[^\s|;&]+\s+)+([^\s|;&]+)", cmd):
    add(m.group(1))

for m in re.finditer(r"\bdd\b[^|;&]*\bof=([^\s|;&]+)", cmd):
    add(m.group(1))

print("\n".join(sorted(targets)))
PY
}
