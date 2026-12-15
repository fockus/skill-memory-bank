"""What phase an agent action belongs to — shell-command and file-path rules.

Shared by `mb-effort-report.sh` (test-run counters) and ``effort_phases`` (time per
phase). Phases: research, discussion, planning, spec, implementation, tests,
verification, review, memory (Memory Bank upkeep), other.
"""

from __future__ import annotations

import re

from memory_bank_skill.effort_events import Event

PHASES = tuple(
    ["research", "discussion", "planning", "spec", "implementation", "tests", "verification", "review", "memory", "other"]
)
_PREFIX = (
    r"^[\s(]*(?:\w+=\S*\s+)*"
    r"(?:(?:timeout\s+\d+\w?|uv\s+run(?:\s+-q)?|poetry\s+run|npx|pnpm\s+exec|bash|sh|rtk"
    r"|\S*python[\d.]*\s+-m)\s+)*(?:\S*/)?"
)
# A runner counts only at command position of a shell segment, so `pgrep pytest`
# or a heredoc line that mentions a runner is not a run.
SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||[;|\n]|\$\(")
TEST_RUNNER_RE = re.compile(
    _PREFIX + r"(pytest|bats|go\s+test|cargo\s+test|vitest|jest|mb-test-run\.sh|make\s+test"
    r"|(?:npm|pnpm|yarn)(?:\s+run)?\s+test|ya\s+make\s+-t)(?=\s|$)"
)
# ponytail: one Bash call = one run; `pytest a.py && bats tests/` is one (full) run.
TARGETED_RE = re.compile(
    r"::|\s-k\s|\s-run\s|--filter|--files|--changed-since"
    r"|\S+\.(py|bats|go|ts|tsx|js|jsx|rs|swift|kt)\b"
)
TEST_FILE_RE = re.compile(
    r"(^|/)(test_[^/]*\.py|[^/]*_test\.(py|go)|[^/]*\.bats|[^/]*\.(test|spec)\.[^/]+"
    r"|[^/]*Tests?\.(swift|kt|java))$"
)
_CHECK_RE = re.compile(
    _PREFIX + r"(ruff|mypy|pyright|eslint|tsc|shellcheck|golangci-lint|black|prettier"
    r"|pre-commit|swiftlint|ktlint|go\s+vet|cargo\s+clippy)(?=\s|$)"
)
_MB_SCRIPT_RE = re.compile(r"mb-([a-z0-9-]+)\.(?:sh|py)")
# First match wins, so `spec-validate` is a check and `work-plan` is planning.
_MB_KINDS = (
    ("check", "verify drift rules-check spec-validate pipeline-validate bank-lint"),
    ("review", "review judge verdict"),
    ("spec", "sdd spec discuss brief"),
    ("planning", "plan work-plan estimate"),
    ("explore", "graph code-context context search recall rag coord"),
    (
        "memory",
        "done progress checklist agree index compact note backlog status roadmap"
        " traceability work-checkbox session catchup history",
    ),
)
_EXPLORE_WORDS = frozenset(
    ["cat", "head", "tail", "less", "grep", "rg", "ag", "find", "fd", "ls", "tree", "wc", "awk", "jq", "file", "stat", "diff", "pwd", "which", "du", "nl", "cut", "sort", "uniq", "date", "test", "ps", "echo", "printf", "basename", "dirname", "realpath"]
)
_GIT_READ_RE = re.compile(
    r"^git\s+(?:-C\s+\S+\s+)?(log|show|diff|status|blame|grep|ls-files|rev-parse|branch)\b"
)
_REDIRECT_RE = re.compile(r"(?<![0-9&])>(?!&|\s*/dev/null)")
_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?([^\n]*)\n.*?\n\s*\1[ \t]*(?=\n|$)", re.S)
_WAIT_RE = re.compile(r"^(?:sleep\b|(?:until|while)\b.*\bsleep\b)", re.S)
_MUTATE_RE = re.compile(
    r"(?:^|[\s;&|(])(?:sed\s+-i|mv|cp|rm|rmdir|mkdir|touch|tee|patch|apply_patch|chmod|ln|make"
    r"|git\s+(?:checkout|reset|apply|stash|pull|merge|rebase|restore|switch|cherry-pick|am)"
    r"|(?:pip|uv\s+pip|npm|pnpm|yarn)\s+(?:install|add|ci|sync)|uv\s+sync|go\s+build|cargo\s+build)\b"
    r"|open\([^)]*['\"][wa]['\"]|\.write_text\(|\.write_bytes\("
)
_NOOP_SEG_RE = re.compile(r"^(?:(?:cd|export|source|set)\b|\w+=\S*$)")
_BASH_PHASE = {
    "test": "tests", "check": "verification", "review": "review", "spec": "spec",
    "planning": "planning", "memory": "memory", "explore": "research", "wait": "other", "other": "implementation",
}  # fmt: skip
_ROLE_PHASES = (
    ("review judge audit", "review"),
    ("verif", "verification"),
    ("research explore web-fetch search scout", "research"),
    ("plan architect analyst", "planning"),
    ("spec sdd", "spec"),
    ("manager memory", "memory"),
    ("qa test", "tests"),
)
_SPEC_FILES = frozenset(("requirements.md", "design.md", "tasks.md", "brief.md"))


def _strip_heredocs(command: str) -> str:
    return _HEREDOC_RE.sub(lambda m: f"<<{m.group(1)}{m.group(2)}", command)


def shell_segments(command: str) -> list[str]:
    """Meaningful shell segments: no heredoc bodies, `cd`/`export` or bare assignments."""
    segs = (s.strip() for s in SEGMENT_SPLIT_RE.split(_strip_heredocs(command)))
    return [s for s in segs if s and not _NOOP_SEG_RE.match(s)]


def bash_kind(command: str) -> str:
    """test | check | review | spec | planning | memory | explore | wait | other."""
    segs = shell_segments(command)
    if segs and _WAIT_RE.match(_strip_heredocs(command).strip()):
        return "wait"
    if any(TEST_RUNNER_RE.match(s) for s in segs):
        return "test"
    if any(_CHECK_RE.match(s) for s in segs):
        return "check"
    for name in _MB_SCRIPT_RE.findall(command):
        for kind, prefixes in _MB_KINDS:
            if name.startswith(tuple(prefixes.split())):
                return kind
    if segs and all(_is_explore(s) for s in segs):
        return "explore"
    return "other"


def _is_explore(seg: str) -> bool:
    if _REDIRECT_RE.search(seg):
        return False
    words = seg.split()
    words[0] = words[0].rsplit("/", 1)[-1]
    if words[0] == "rtk" and len(words) > 1:
        words = words[1:]
    if words[0] == "sed":
        return "-i" not in words
    return words[0] in _EXPLORE_WORDS or bool(_GIT_READ_RE.match(" ".join(words)))


def mutates(command: str) -> bool:
    """Whether a shell command may change files (a redirect, an in-place edit, an install …)."""
    plain = _strip_heredocs(command)
    return bool(_MUTATE_RE.search(command) or any(_REDIRECT_RE.search(s) for s in shell_segments(plain)))


def check_key(command: str) -> str:
    """What a test/lint command checks: runner + targets, without flags or output plumbing."""
    parts = []
    for seg in shell_segments(command):
        found = TEST_RUNNER_RE.match(seg) or _CHECK_RE.match(seg)
        if found:
            args = [w for w in seg[found.end() :].split() if not w.startswith("-") and not re.search(r"[<>&]", w)]
            parts.append(" ".join([" ".join(found.group(1).split()), *sorted(args)]))
    return " ; ".join(parts)


def role_phase(role: str) -> str:
    """Phase fixed by a subagent's role, or "" when its own tool calls decide."""
    low = role.lower()
    for needles, phase in _ROLE_PHASES:
        if any(n in low for n in needles.split()):
            return phase
    return ""


def write_phase(path: str) -> str:
    p = f"/{path}"
    if "/plans/" in p:
        return "planning"
    if "/specs/" in p or p.rsplit("/", 1)[-1] in _SPEC_FILES:
        return "spec"
    if "/.memory-bank/" in p:
        return "memory"
    return "tests" if TEST_FILE_RE.search(path) else "implementation"


def tool_phase(ev: Event, stream_role: str) -> str:
    fixed = role_phase(stream_role)
    if fixed:
        return fixed
    if ev.tool == "bash":
        return _BASH_PHASE[bash_kind(ev.arg)]
    if ev.tool == "write":
        return write_phase(ev.arg)
    if ev.tool == "dispatch":
        return role_phase(ev.arg) or "implementation"
    if ev.tool == "coord":
        return ""  # passing work between agents: the current phase, counted as hand-off
    simple = {"read": "research", "search": "research", "ask": "discussion", "todo": "planning"}
    return simple.get(ev.tool, "other")
