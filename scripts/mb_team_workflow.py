#!/usr/bin/env python3
"""Args of the mb-team-track Workflow (workflows/mb-team-track.js): `mb-team.sh workflow-args`.

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_workflow.py workflow-args --tracks A,B [--start execute|verify|fix|fix-review|judge] [--topic T]

Prints one JSON object the orchestrator passes verbatim as the Workflow tool's `args`: the bank,
tree, skill and topic paths, the bookkeeping and rules-gate command prefixes, team.max_parallel,
the review settings (team.external_review), and per track — from its resolved pipeline (size
preset) — the executor, verifier, fix, judge and review-wrapper roles (agent, model, effort) and
`review_rounds`: 0 when the pipeline says `review: none`, else `review_rounds` (unset = all)
capped by team.external_review.max_rounds. A workflow script cannot read files, so everything it
needs is resolved here; `script_sha` is the digest of this skill's workflow script.
Exit: 0 ok · 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_sandbox as sandbox  # noqa: E402
import mb_team_script_sha as script_sha  # noqa: E402
import mb_team_state as st  # noqa: E402
import mb_team_tiers as tiers_mod  # noqa: E402
import mb_work_models as models_mod  # noqa: E402
from mb_team_config import external_review  # noqa: E402
from mb_team_pipeline import EFFORT_DEFAULTS  # noqa: E402
from mb_team_state import TeamError  # noqa: E402

SKILL = st.HERE.parent
STARTS = ("execute", "verify", "fix", "fix-review", "judge")


def agent_effort(agent: str) -> str:
    path = SKILL / "agents" / f"{agent}.md"
    m = (
        re.search(r"^effort:\s*(\w+)", path.read_text(encoding="utf-8"), re.M)
        if path.is_file()
        else None
    )
    return m.group(1) if m else ""


def _model(value: str | None) -> str:
    return "" if not value or value == "inherit" else value


def review_rounds(pipe: dict, rv: dict) -> int:
    """Cross-model rounds of one track: none for `review: none` or no reviewer command."""
    if pipe.get("review", "none") == "none" or not rv["command"]:
        return 0
    wanted = pipe.get("review_rounds")
    return min(rv["max_rounds"], rv["max_rounds"] if wanted is None else int(wanted))


def _sandboxed(
    role: dict | None, t: dict, ctx: dict, name: str, writer: bool = True
) -> dict | None:
    """An external executor/fix writes files: it runs only inside the sandbox (MBPIPE-2). A read-only
    external role (verifier, review, verdict) is confined too when a sandbox exists, with no report to write."""
    if not role or not role.get("provider"):
        return role
    tool = sandbox.tool()
    if not tool:
        if not writer:
            return role  # as before MBPIPE-2: its tools are read-only and the tree-hash guard checks it
        raise TeamError(
            f"track {t['id']}: the external {name} ({role['model']}) needs a sandbox (macOS "
            "sandbox-exec or MB_TEAM_SANDBOX_EXEC); none here, refusing to run it unconfined"
        )
    report = os.path.join(ctx["bank"], t["report"]) if writer else "/dev/null"
    pre = sandbox.prefix(ctx["tree"], report, tool, bank=ctx["bank"])
    # a placeholder, not text: the Workflow fills {sandbox} with the others in its one pass
    return {
        **role,
        "cmd_template": "{sandbox} " + role["cmd_template"],
        "command": f"{pre} {role['command']}",
        "cmd_values": {**role["cmd_values"], "sandbox": pre},
        "sandboxed": True,
    }


def tier_roles(tiers: dict, t: dict, tier: str, ctx: dict) -> dict:
    """Track fields of a tiered track (AGR-223); they replace the size-preset roles.

    ctx: tree, team_cmd, template, wrapper (the team default), team, bank. The wrapper is the tier's
    `wrapper`, else takes the tier judge's model, else a Claude verifier's, else the default. escalate.next carries the next tier's fields,
    so the Workflow script climbs without reading the config."""
    try:
        r = tiers_mod.resolve(tiers, tier, ctx["tree"], t["agent"])
    except ValueError as exc:
        raise TeamError(f"track {t['id']}: {exc}") from exc
    ex, review, verifier = _sandboxed(r["executor"], t, ctx, "executor"), r["review"], r["verifier"]
    claude = r["judge"] or (verifier if verifier and not verifier["command"] else None)
    wrapper = (
        {**ctx["wrapper"], **r["wrapper"]}
        if r["wrapper"]  # the tier names it (AGR-264)
        else {**ctx["wrapper"], "model": claude["model"]}
        if claude and claude["model"]
        else ctx["wrapper"]
    )
    nxt = r["escalate"]["to"]
    return {
        "tier": r["tier"],
        "policy": tiers_mod.policy(
            ctx["team"], r["tier"]
        ),  # `verdict --begin` binds the judge to it
        "model": ex["model"],
        "effort": ex["effort"],
        "command": ex["command"],
        "cmd_template": ex.get("cmd_template", ""),
        "cmd_values": ex.get("cmd_values", {}),
        "provider": ex["provider"],  # the backend: external Pi when set, else a Claude agent
        "sandboxed": bool(ex.get("sandboxed")),
        "agent": ex.get("agent") or t["agent"],  # a tier may name the Claude executor agent
        "verifier": _sandboxed(verifier, t, ctx, "verifier", writer=False),
        "fix": _sandboxed(r["fix"], t, ctx, "fix"),
        "judge": r["judge"],
        # review.verdict: that external pass gives the verdict, judge none
        "verdict": _sandboxed(r["verdict"], t, ctx, "verdict review", writer=False),
        "wrapper": wrapper,
        "review_rounds": review["rounds"] if review else 0,
        "review_extra": review["extra_on_blocker"] if review else 0,
        "review": {
            **_sandboxed(review, t, ctx, "review", writer=False),
            "template": ctx["template"],
        }
        if review
        else None,
        "escalate": {
            **r["escalate"],
            "command": f"{ctx['team_cmd']} tier escalate {shlex.quote(t['id'])}",
            "next": tier_roles(tiers, t, nxt, ctx) if nxt else None,
        },
    }


def build(bank: str, topic: str, ids: list[str], start: str) -> dict:
    team = st.load(bank, topic)
    by_id = {t["id"]: t for t in team["tracks"]}
    if not st.TOPIC_RE.fullmatch(topic):
        raise TeamError(f"topic '{topic}' must match {st.TOPIC_RE.pattern}")
    bad = [i for i in ids if not st.ID_RE.fullmatch(i)]
    if bad:
        raise TeamError(f"--tracks: invalid track ids {bad}; ids match {st.ID_RE.pattern}")
    unknown = [i for i in ids if i not in by_id]
    if unknown or not ids:
        raise TeamError(f"--tracks: unknown {unknown or 'empty'}; tracks {list(by_id)}")
    project, bundled, cfg = st.configs(bank)
    host = team.get("host") or "claude-code"
    cost = models_mod.resolve_cost(project, bundled, host)
    judge_model = _model(models_mod.resolve_model("judge", project, bundled, host, cost)[0])
    rv = external_review(project, bundled, cfg)
    values = {
        k: shlex.quote(v)
        for k, v in (("tree", team["tree"]), ("model", rv["model"]), ("effort", rv["effort"]))
    }
    rv = {
        **rv,
        "command": tiers_mod.fill(rv["command"], values),
        "cmd_template": rv["command"],
        "cmd_values": values,
    }
    q = shlex.quote
    team_cmd = f"bash {q(str(SKILL / 'scripts' / 'mb-team.sh'))} --mb {q(bank)} --topic {q(topic)}"
    template = str(SKILL / "workflows" / "mb-team-track.review.md")
    tracks = []
    for tid in ids:
        t, pipe = by_id[tid], by_id[tid]["pipeline"] or {}
        root = os.path.realpath(bank)
        # the Workflow writes its artifacts to reports/<topic>/<id>-review: symlinks resolved, all inside the bank
        for key, rel in (
            ("prompt", t["prompt"]),
            ("report", t["report"]),
            ("review dir", os.path.join("reports", topic, f"{tid}-review")),
        ):
            path = os.path.realpath(os.path.join(bank, rel))
            if os.path.commonpath([root, path]) != root:
                raise TeamError(f"track {tid}: {key} {rel} leaves the bank")
        models = pipe.get("models") or {}
        # Tracks resolved before per-role efforts existed carry none: the defaults apply.
        efforts = {**EFFORT_DEFAULTS, **(pipe.get("efforts") or {})}
        executor = _model(models.get("executor"))
        verifier = None
        if pipe.get("verifier", "none") != "none":
            verifier = {
                "agent": pipe["verifier"],
                "model": _model(models.get("verifier")),
                "effort": efforts["verifier"],
            }
        tracks.append(
            {
                "id": tid,
                "start": start,
                "status": t["status"],
                "size": pipe.get("size") or t.get("size"),
                "agent": t["agent"],
                "model": executor,
                "effort": pipe.get("effort") or agent_effort(t["agent"]),
                "verifier": verifier,
                "review_rounds": review_rounds(pipe, rv),
                "fix": {"agent": t["agent"], "model": executor, "effort": efforts["fix"]},
                "judge": {"agent": "mb-judge", "model": judge_model, "effort": efforts["judge"]},
                "wrapper": {
                    "agent": "codex-reviewer",
                    "model": judge_model,
                    "effort": efforts["wrapper"],
                },
                "prompt": os.path.join(bank, t["prompt"]),
                "report": os.path.join(bank, t["report"]),
                "files": t["files"],
            }
        )
        if t.get("tier"):
            ctx = {
                "tree": team["tree"],
                "team_cmd": team_cmd,
                "template": template,
                "wrapper": tracks[-1]["wrapper"],
                "team": cfg,
                "bank": bank,
            }
            tracks[-1].update(tier_roles(cfg["tiers"], t, t["tier"], ctx))
    return {
        "topic": topic,
        "run": st.now()
        .replace("-", "")
        .replace(":", ""),  # prefixes review/fix files: runs never overwrite
        "bank": bank,
        "tree": team["tree"],
        "skill": str(SKILL),
        "team": team_cmd,
        "gate": f"{team_cmd} commit-check --tracks",
        "brief": os.path.join(bank, team["brief"]),
        "checks": cfg["checks"],
        "adapt": cfg[
            "adapt"
        ],  # AGR-226: not-converging review rounds and the reaction per trouble  # AGR-224: project checks of the executor gate and every verifier
        "max_parallel": team.get("max_parallel") or cfg["max_parallel"],
        # The script refuses to run when this differs from its own SCRIPT_SHA (a stale cached copy).
        "script_sha": script_sha.digest(script_sha.SCRIPT.read_text(encoding="utf-8")),
        "review": {**rv, "template": template},
        "tracks": tracks,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_workflow.py")
    parser.add_argument("cmd", choices=("workflow-args",))
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", default="")
    parser.add_argument("--tracks", required=True)
    parser.add_argument("--start", choices=STARTS, default="execute")
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        ids = [x.strip() for x in args.tracks.split(",") if x.strip()]
        print(
            json.dumps(
                build(bank, st.find_topic(bank, args.topic, closed_too=True), ids, args.start),
                ensure_ascii=False,
                indent=2,
            )
        )
    except TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
