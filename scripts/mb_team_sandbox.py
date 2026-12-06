"""The sandbox an external (Pi) run of a track uses (MBPIPE-2): writes only into the track's tree (never
its .git, never the bank) and its report, Pi's auth file, temp; secrets in HOME unreadable; network
only HTTPS. macOS: sandbox-exec with references/sandbox/pi-writer.sb. Elsewhere no
sandbox is known: `tool()` is None and workflow-args refuses the role instead of running it unconfined.
MB_TEAM_SANDBOX_EXEC names another sandbox-exec-compatible tool (`-f PROFILE -D K=V … CMD`)."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

PROFILE = Path(__file__).resolve().parent.parent / "references" / "sandbox" / "pi-writer.sb"


def tool() -> str | None:
    explicit = os.environ.get("MB_TEAM_SANDBOX_EXEC")
    if explicit:
        return None if explicit == "none" else explicit  # "none": no sandbox on purpose → refuse
    return shutil.which("sandbox-exec") if sys.platform == "darwin" else None


def prefix_args(
    tree: str,
    report: str,
    tool: str,
    tmp: str | None = None,
    bank: str | None = None,
    home: str | None = None,
) -> list[str]:
    """argv before the command; paths resolved (sandbox-exec matches real paths). bank: closed for writes
    but for the report; a read-only role passes report=/dev/null."""
    real = os.path.realpath
    pi_dir = os.environ.get("PI_CODING_AGENT_DIR") or os.path.expanduser("~/.pi/agent")
    params = {
        "HOME": real(home or os.path.expanduser("~")),
        "TREE": real(tree),
        "REPORT": os.path.join(real(os.path.dirname(report) or "."), os.path.basename(report)),
        "BANK": real(bank or os.path.dirname(report) or "."),
        "TMP": real(tmp or tempfile.gettempdir()),
        "PI_AUTH": os.path.join(real(pi_dir), "auth.json"),
    }
    argv = [tool, "-f", str(PROFILE)]
    for key, value in params.items():
        argv += ["-D", f"{key}={value}"]
    return argv


def prefix(
    tree: str, report: str, tool: str, tmp: str | None = None, bank: str | None = None
) -> str:
    return " ".join(shlex.quote(a) for a in prefix_args(tree, report, tool, tmp, bank))
