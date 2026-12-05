#!/usr/bin/env python3
"""Pipeline tiers of /mb team tracks by complexity (AGR-223): `team.tiers` of pipeline.yaml.

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_tiers.py tier show                          # effective team.tiers (JSON)
  mb_team_tiers.py tier suggest <ID> [--lines N]      # proposed tier + reasons + split hint (JSON)
  mb_team_tiers.py tier escalate <ID> --reason R      # next tier of the ladder, booked on the board

A tier names the roles of a track: executor and fix (a Claude agent `{model, effort}` or an
external Pi run `{provider, model, thinking, tools}`), verifier (`combined: true` = one external
pass gives check, review and verdict), review (external rounds, `extra_on_blocker`) and judge.
`suggest` only proposes: the orchestrator decides with `track set <ID> --tier <name>`.
Exit: 0 ok · 1 refused · 2 bad input.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mb_pipeline_validate_tiers import check, dropped  # noqa: E402


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def merge(bundled: dict, project: dict) -> dict:
    """Project `team.tiers` over the bundled one: levels role by role (`none` → null, as both parsers
    must agree), suggest/escalate key by key."""
    b, p = _dict(bundled), _dict(project)
    bl, pl = _dict(b.get("levels")), _dict(p.get("levels"))
    levels = {
        name: {
            role: None if dropped(spec) else spec
            for role, spec in {**_dict(bl.get(name)), **_dict(pl.get(name))}.items()
        }
        for name in [*bl, *[n for n in pl if n not in bl]]
    }
    return {
        **b,
        **p,
        "levels": levels,
        "suggest": {**_dict(b.get("suggest")), **_dict(p.get("suggest"))},
        "escalate": {**_dict(b.get("escalate")), **_dict(p.get("escalate"))},
    }


def _external(spec: dict, template: str, tree: str) -> dict:
    tools = str(spec.get("tools") or "").replace(",", " ").split()
    values = {
        "tree": shlex.quote(tree),
        "provider": shlex.quote(str(spec["provider"])),
        "model": shlex.quote(str(spec["model"])),
        "thinking": shlex.quote(str(spec.get("thinking") or "high")),
        "tools": f"--tools {shlex.quote(','.join(tools))}" if tools else "",
    }
    command = template
    for key, value in values.items():
        command = command.replace("{" + key + "}", value)
    return {
        "provider": spec["provider"],
        "model": spec["model"],
        "effort": str(spec.get("thinking") or "high"),
        "command": command,
    }


def _role(spec, template: str, tree: str, agent: str) -> dict | None:
    if dropped(spec):
        return None
    if spec.get("provider"):
        return _external(spec, template, tree)
    return {
        "agent": spec.get("agent") or agent,
        "model": str(spec.get("model") or ""),
        "effort": str(spec.get("effort") or ""),
        "command": "",
    }


def next_tier(tiers: dict, name: str) -> str | None:
    order = list(tiers.get("order") or [])
    i = order.index(name) if name in order else -1
    return order[i + 1] if 0 <= i < len(order) - 1 else None


def resolve(tiers: dict, name: str, tree: str, track_agent: str) -> dict:
    """Roles of one tier for workflow-args; raises ValueError when the tier is unknown or incomplete."""
    level = _dict(tiers.get("levels")).get(name)
    if name not in (tiers.get("order") or []) or not isinstance(level, dict):
        raise ValueError(f"tier '{name}' is not in team.tiers.order {tiers.get('order')}")
    template = str(tiers.get("pi_command") or "")
    errors: list[str] = []
    check(errors.append, {"levels": {name: level}})
    if any(dropped(level.get(r)) for r in ("executor", "fix")):
        errors.append(f"team.tiers.levels.{name}: executor and fix are required")
    verifier = _role(level.get("verifier"), template, tree, "plan-verifier")
    combined = bool(verifier and _dict(level.get("verifier")).get("combined"))
    if dropped(level.get("judge")) and not combined:
        errors.append(
            f"team.tiers.levels.{name}: judge none needs a combined verifier (someone must give the verdict)"
        )
    if errors:
        raise ValueError("; ".join(errors))
    review = None if dropped(level.get("review")) else level["review"]
    escalate = _dict(tiers.get("escalate"))
    return {
        "tier": name,
        "executor": _role(level["executor"], template, tree, track_agent),
        "fix": _role(level["fix"], template, tree, track_agent),
        "verifier": {**verifier, "combined": combined} if verifier else None,
        "review": {
            **_external(review, template, tree),
            "rounds": int(review.get("rounds", 1)),
            "extra_on_blocker": int(review.get("extra_on_blocker", 0)),
        }
        if review and not combined
        else None,
        "judge": None if combined else _role(level.get("judge"), template, tree, "mb-judge"),
        "escalate": {
            "to": next_tier(tiers, name),
            "on_no_go": bool(escalate.get("on_no_go", True)),
            "blocker_rounds": int(escalate.get("blocker_rounds", 2)),
        },
    }


def _under(path: str, globs: list[str]) -> bool:
    return any(
        fnmatch.fnmatch(path, g) or (g.startswith("**/") and fnmatch.fnmatch(path, g[3:]))
        for g in globs
    )


def suggest(tiers: dict, track: dict, lines: int | None) -> dict:
    """A proposed tier with reasons; the orchestrator decides. Markers win over size."""
    order = list(tiers.get("order") or [])
    if not order:
        raise ValueError("team.tiers.order is empty")
    s = _dict(tiers.get("suggest"))
    low, mid, top = order[0], order[min(1, len(order) - 1)], order[-1]
    text = " ".join(
        [
            track.get("title") or "",
            track.get("task") or "",
            *(track.get("dod") or []),
            *(track.get("files") or []),
        ]
    ).lower()
    hits = {
        cat: [w for w in words if str(w).lower() in text]
        for cat, words in _dict(s.get("complex_markers")).items()
    }
    hits = {cat: words for cat, words in hits.items() if words}
    simple_max, medium_max = (
        int(s.get("simple_max_lines", 300)),
        int(s.get("medium_max_lines", 1000)),
    )
    split_at = int(s.get("split_lines", 1500))
    files = track.get("files") or []
    reasons: list[str] = []
    if hits:
        tier = top
        reasons += [f"complex marker {cat}: {', '.join(words)}" for cat, words in hits.items()]
    elif lines is not None and lines > medium_max:
        tier = top
        reasons.append(f"{lines} lines > medium_max_lines {medium_max}")
    elif (
        lines is not None
        and lines <= simple_max
        and (
            (files and all(_under(f, list(s.get("simple_files") or [])) for f in files))
            or any(str(w).lower() in text for w in s.get("simple_markers") or [])
        )
    ):
        tier = low
        reasons.append(
            f"no complex marker, {lines} lines <= simple_max_lines {simple_max}, docs/tests/recipe work"
        )
    else:
        tier = mid
        reasons.append(
            "no complex marker"
            + (f", {lines} lines" if lines is not None else ", size unknown (pass --lines)")
        )
    split = None
    if lines is not None and lines > split_at:
        split = f"above split_lines {split_at}: split into a core ({top}) and satellites ({low}/{mid}) by files"
    elif tier == top and len(order) > 1:
        split = f"consider a {top} core with the marked parts and {low}/{mid} satellites for the rest (ADAPT)"
    return {
        "id": track.get("id"),
        "tier": tier,
        "current": track.get("tier"),
        "lines": lines,
        "reasons": reasons,
        "split": split,
    }


def main(argv: list[str]) -> int:
    import mb_team_state as st  # lazy: mb_team_config imports this module for merge/check
    from mb_team_state import TeamError

    parser = argparse.ArgumentParser(prog="mb_team_tiers.py")
    parser.add_argument("cmd", choices=("tier",))
    parser.add_argument("action", choices=("show", "suggest", "escalate"))
    parser.add_argument("id", nargs="?", default="")
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", default="")
    parser.add_argument("--lines", type=int, default=None)
    parser.add_argument("--reason", default="")
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        tiers = st.configs(bank)[2]["tiers"]
        if args.action == "show":
            print(json.dumps(tiers, ensure_ascii=False, indent=2))
            return 0
        if not args.id:
            raise TeamError(f"tier {args.action}: track id required")
        topic = st.find_topic(bank, args.topic, closed_too=True)
        if args.action == "suggest":
            track = next((t for t in st.load(bank, topic)["tracks"] if t["id"] == args.id), None)
            if track is None:
                raise TeamError(f"unknown track '{args.id}'")
            print(json.dumps(suggest(tiers, track, args.lines), ensure_ascii=False, indent=2))
            return 0
        if not args.reason:
            raise TeamError(
                "tier escalate: --reason is required (e.g. 'NO_GO', '2 blocker rounds')"
            )
        with st.locked(bank, topic) as team:
            track = next((t for t in team["tracks"] if t["id"] == args.id), None)
            if track is None:
                raise TeamError(f"unknown track '{args.id}'")
            old = track.get("tier")
            new = next_tier(tiers, old) if old else None
            if not new:
                raise TeamError(
                    f"track {args.id}: tier {old or '<none>'} has no next tier in {tiers.get('order')}",
                    1,
                )
            track["tier"] = new
        st.board(
            bank,
            "STATUS",
            f"{args.id} escalated: tier {old} -> {new}: {args.reason}",
            track=args.id,
        )
        print(
            json.dumps(
                {
                    "id": args.id,
                    "from": old,
                    "to": new,
                    "next": f"workflow-args --tracks {args.id} --start fix",
                },
                ensure_ascii=False,
            )
        )
    except ValueError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return 2
    except TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main(sys.argv[1:]))
