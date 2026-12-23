"""Which git and GitHub calls of a shell command the gates see (hooks/lib/git_commands.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from hooks.lib.git_commands import calls

LIB = Path(__file__).resolve().parents[2] / "hooks" / "lib"


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git commit -m x", [("commit", "/r")]),
        ("git add -A && /usr/bin/git -c core.pager=cat commit -am x", [("commit", "/r")]),
        ("git -C a commit -m x && git -C '/b c' push", [("commit", "/r/a"), ("publish", "/b c")]),
        ("gh pr create --fill", [("publish", "/r")]),
        ("gh pr merge 42 --squash", [("merge", "/r")]),
        ("gh api repos/owner/name/pulls/42/merge --method=PUT", [("merge", "/r")]),
        ("git push 2>&1 | tail -3", [("publish", "/r")]),
        ("echo a # don't\ngit push\necho 'b'", [("publish", "/r")]),
        ("echo it\\'s; git push", [("publish", "/r")]),
        ("bash -lc 'cd x && git push'", [("publish", "/r")]),
        ("bash <<EOF\ngit commit -m x\nEOF", [("commit", "/r")]),
        ("A=1 . /dev/stdin <<EOF\ngit commit -m x\nEOF", [("commit", "/r")]),
        ("builtin source /dev/stdin <<< 'git push'", [("publish", "/r")]),
        ("cat <<'EOF' | sh\ngit push\nEOF", [("publish", "/r")]),
        ("cat > f <<EOF && git push\nbody\nEOF", [("publish", "/r")]),
        ("cat > f <<EOF\nbody\nEOF\ngit push", [("publish", "/r")]),
        ("git commit -m \"$(cat <<'EOF'\nit's about git push\nEOF\n)\"", [("commit", "/r")]),
        ("cat <<< x; git push", [("publish", "/r")]),
        ("echo 'open; git push", [("publish", "/r")]),
        ('x="$(git push)"', [("publish", "/r")]),
        ('echo "a `git push` b"', [("publish", "/r")]),
        ('echo "$(echo "$(git push)")"', [("publish", "/r")]),
        ("echo $((1 << 2))\ngit push\n2))", [("publish", "/r")]),
        ('echo "$((1 << 2))"\ngit push', [("publish", "/r")]),
        ("echo $((1 << $(git push)))", [("publish", "/r")]),
        ('echo "$((1 + $(git push)))"', [("publish", "/r")]),
        ('bash -c "bash -c \\"git push\\""', [("publish", "/r")]),
        ("cat <<EOF\n$(git push)\nEOF", [("publish", "/r")]),
        ("cat <<EOF\n$(git push)\n$(open\nEOF", [("publish", "/r")]),
        ('echo "`bash -c \\"git push\\"`"', [("publish", "/r")]),
        ("cat <<EOF | xargs -0 fish -c\ngit push\nEOF", [("publish", "/r")]),
        ("cat <<EOF\ngit push", [("publish", "/r")]),
        ('cat <<E"O"F\nbody\nEOF\ngit push', [("publish", "/r")]),
        ('"$(' * 40 + "\ngit push", [("publish", "/r")]),
    ],
)
def test_a_git_call_is_seen_in_its_own_repository(command, expected):
    assert calls(command, "/r") == expected


@pytest.mark.parametrize(
    "command",
    [
        "git log --grep commit",
        "git stash push",
        "git push --delete origin x",
        "git status",
        "echo 'git push'",
        'echo "first\ngit commit -m x\nlast"',
        "cat > f <<EOF\ngit push\nEOF",
        "echo x # git push",
        "gh pr view",
        "gh api repos/owner/name/pulls/42/merge",
        "gh pr merge --help",
        'grep -n "git commit" README.md',
        'echo "$(cat <<\'EOF\'\nsay "git push"; git push (now\nEOF\n)"',
        "cat <<E'O'F\ngit push\nEOF",
        "cat <<'EOF'\n$(git push)\nEOF",
    ],
)
def test_text_and_other_git_commands_are_no_call(command):
    assert calls(command, "/r") == []


@pytest.mark.parametrize("payload", ["{", "[]", '{"tool_input": {"command": []}}'])
def test_invalid_hook_payload_is_ignored(payload):
    out = subprocess.run(
        [sys.executable, str(LIB / "git_commands.py")],
        input=payload,
        text=True,
        capture_output=True,
        timeout=5,
    )
    assert (out.returncode, out.stdout, out.stderr) == (0, "", "")


def test_a_command_nested_beyond_the_parser_still_counts():
    event = json.dumps(
        {"cwd": "/r", "tool_input": {"command": '"$(' * 3000 + "git push" + ')"' * 3000}}
    )
    out = subprocess.run(
        [sys.executable, str(LIB / "git_commands.py")], input=event, text=True, capture_output=True
    )
    assert out.stdout == "publish\t/r\n"


@pytest.mark.parametrize(
    "command",
    [
        "gh -R o/r pr merge 4",
        "gh pr --repo o/r merge 4",
        "gh --repo=o/r pr merge 4",
        "gh pr merge -R o/r 4",
        "gh api graphql -F query=@merge.graphql",
        'gh api graphql -f query="$Q"',
        "gh api graphql --input body.json",
        'gh api graphql -f query="mutation { $M(input: {}) { x } }"',
        'gh api graphql -f query="{ $Q }"',
        'gh api graphql -f query="query { $(cat q) }"',
        "gh api /graphql -f query='mutation { enqueuePullRequest(input: {}) { clientMutationId } }'",
        "gh api https://api.github.com/graphql -f query='mutation { mergePullRequest(input: {}) { x } }'",
        "gh api -t -R -X PUT repos/o/r/pulls/4/merge",
        "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
        "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }'",
    ],
)
def test_a_merge_is_seen_behind_options_and_graphql(command: str) -> None:
    assert ("merge", "/r") in calls(command, "/r")


def test_a_merge_in_a_shell_string_belongs_to_the_directory_before_it(tmp_path: Path) -> None:
    found = calls(f"cd {tmp_path} && bash -c 'gh pr merge 4'", "/r")
    assert ("merge", str(tmp_path)) in found


def test_reading_a_pull_request_is_no_merge() -> None:
    assert calls("gh -R o/r pr view 4; gh api graphql -f query='{ viewer { login } }'", "/r") == []
    paged = "gh api graphql -F n=3 -f query='query($n: Int!) { viewer { repositories(first: $n) { totalCount } } }'"
    assert calls(paged, "/r") == []
