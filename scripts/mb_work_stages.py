"""Which stages a native `/mb work` run has, and who runs them: pipeline.yaml through mb-workflow.sh (AGR-161).

The project's own choice is followed or refused, never silently replaced: `Refused` with code 3 sends the run to
the script-driven loop, which honours every setting."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from mb_team_config import pipeline_path

SCRIPTS = Path(__file__).resolve().parent
SKILL = SCRIPTS.parent
HOST = "claude-code"
SIZES = ("trivial", "small", "standard", "large", "extra")
BIG = ("large", "extra")
CLAUDE_MODEL = re.compile(r"^(opus|sonnet|haiku|fable|claude-)")


class Refused(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def proc(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kw)


def sh(name: str, *args: str, **kw) -> subprocess.CompletedProcess:
    return proc(["bash", str(SCRIPTS / name), *args], **kw)


def claude_model(value: str | None) -> str:
    return value if value and CLAUDE_MODEL.match(value) else ""


def _maps(project: dict, bundled: dict, size: str) -> bool:
    """Whether the project itself maps this very size; a copy of the bundled table is no choice."""
    own = project.get("effort_tiers") or {}
    return own != bundled["effort_tiers"] and size in own


def _chosen(project: dict, bundled: dict, size: str) -> bool:
    """Whether the project itself picked a pipeline that an estimated size must not replace."""
    if ((project.get("hosts") or {}).get(HOST) or {}).get("preset"):
        return True
    if _maps(project, bundled, size):
        return False
    default = bundled["workflow"]["default"]
    return bool(project.get("stage_pipeline") and not project.get("workflows")) or (
        (project.get("workflow") or {}).get("default") or default) != default


def pipeline(bank: str, project: dict, bundled: dict, args) -> dict:
    """The resolved steps of this run (mb-workflow.sh), refused when only the script-driven loop can honour them."""
    cmd = ["--mb", bank, "--host", HOST, "--json"]
    chosen = _chosen(project, bundled, args.size)
    tier = args.tier or ("" if args.workflow or chosen else args.size)
    if tier == "trivial" and not args.tier and "trivial" not in (project.get("effort_tiers") or {}):
        tier = "small"  # an explicit /mb work on a tiny plan
    cmd += ["--tier", tier] if tier else []
    cmd += ["--workflow", args.workflow] if args.workflow else []
    r = sh("mb-workflow.sh", *cmd)
    if r.returncode != 0:
        raise Refused(r.stderr.strip() or "mb-workflow.sh failed", r.returncode)
    if r.stderr.strip():  # an ignored `adapt:` block is said out loud
        print(r.stderr.strip(), file=sys.stderr)
    flow = json.loads(r.stdout)
    steps, loop = flow["steps"], flow.get("loop") or {}
    gates = {**(bundled["review"]["severity_gate"]), **((project.get("review") or {}).get("severity_gate") or {})}
    unsupported = [
        why for hit, why in (
            ("implement" not in steps, "it implements nothing"),
            (set(steps) - {"implement", "verify", "review", "judge", "fix", "done"}, "it has planning or unknown steps"),
            (flow["verify_cadence"] == "stage", "it verifies every stage (verify.cadence: stage)"),
            (loop.get("approval_required"), "its loop waits for an approval (loop.approval_required)"),
            (loop.get("until") not in (None, "judge_go", "severity_gate_pass"), f"its loop ends on {loop.get('until')}"),
            ((loop.get("max_cycles") or 0) > bundled["review"]["max_cycles"],
             f"it wants up to {loop.get('max_cycles')} fix cycles (loop.max_cycles)"),
            ("review" in steps and gates != bundled["review"]["severity_gate"], "the project set its own review.severity_gate"),
        ) if hit
    ]
    if unsupported:
        raise Refused(f"workflow '{flow['name']}': {'; '.join(unsupported)}: run it through the script-driven loop", 3)
    big = {"review", "judge"} & set(steps) or args.tier in BIG or args.size in BIG
    preset = {**bundled["workflows"], **(project.get("workflows") or {})}.get(flow["name"]) or {}
    return {
        **flow,
        "ensemble": preset.get("review_profile") == "ensemble",
        "route": "workflow" if big else "main",
        "verify": flow["verify_cadence"] != "off",
        "fix": "fix" in steps or "review" not in steps or bool(loop),  # a review without both only reports
        "configured": bool(args.tier or args.workflow or chosen or _maps(project, bundled, args.size)),
    }


def gatekeeper(project: dict, bundled: dict, step: str, model: str) -> dict:
    """The verifier or the judge the project's roles name."""
    agent = ({**bundled["roles"], **(project.get("roles") or {})}.get(step) or {}).get("agent") or ""
    if agent in ("codex-cli", "codex-reviewer"):
        raise Refused(f"roles.{step} is an external CLI: run it through the script-driven loop", 3)
    return {"agent": agent or {"verifier": "plan-verifier", "judge": "mb-judge"}[step], "model": model}


def criteria(bank: str, project: dict) -> list[str]:
    """What every reviewer reads besides the goal: the checklists and the project's own rubric."""
    lists = [SKILL / "references" / "review-checklist.md", Path(bank) / "review-checklist.md"]
    own = [f"review_rubric in {pipeline_path(bank)}"] if project.get("review_rubric") else []
    return [str(p) for p in lists if p.is_file()] + own


def reviewers(project: dict, bundled: dict, flow: dict) -> list[dict]:
    """The reviewers of the resolved pipeline: none, one, or the ensemble."""
    if "review" not in flow["steps"]:
        return []
    roles = {**(bundled.get("roles") or {}), **(project.get("roles") or {})}

    def role(name: str, focus: str) -> dict:
        r = roles.get(name) or {}
        agent = r.get("agent") or "mb-reviewer"
        if agent in ("codex-cli", "codex-reviewer"):  # the wrapper reads the external model itself
            return {"agent": "codex-reviewer", "model": "", "focus": focus, "external": True}
        return {"agent": agent, "model": claude_model(r.get("model")), "focus": focus, "external": False}

    if not flow["ensemble"]:
        return [role("reviewer", "")]
    ensemble = {**(bundled.get("review_ensemble") or {}), **(project.get("review_ensemble") or {})}
    return [role(r["role"], r.get("focus", "")) for r in ensemble.get("reviewers") or []] or [role("reviewer", "")]
