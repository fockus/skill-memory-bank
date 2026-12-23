"""What a native `/mb work` run needs before it starts: lanes, waves, stages and reviewers (mb_work_workflow.py args).

Its stages: mb_work_stages.py. `Refused` with code 3 sends the run to the script-driven loop."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import mb_team_script_sha as script_sha  # noqa: E402
import mb_work_items as items_mod  # noqa: E402
import mb_work_models as models  # noqa: E402
import mb_work_waves as waves_mod  # noqa: E402
from mb_agent_turns import note as turns_note  # noqa: E402
from mb_team_config import load_configs  # noqa: E402
from mb_work_stages import (  # noqa: E402
    SKILL,
    Refused,
    claude_model,
    criteria,
    gatekeeper,
    pipeline,
    proc,
    reviewers,
    sh,
)

SCRIPT = SKILL / "workflows" / "mb-work.js"

def tree_root() -> str:
    top = proc(["git", "rev-parse", "--show-toplevel"])
    if top.returncode != 0:
        raise Refused("not a git work tree: the run has no baseline to diff against", 3)
    return top.stdout.strip()


def parallel_env() -> dict:
    return {**os.environ, "MB_WORK_PARALLEL": "1"}


def _open_runs(bank: str) -> dict[tuple[str, int], str]:
    """(source path, item) → run id of every item some run still holds open."""
    r = sh("mb-work-state.sh", "status", "--all", "--mb", bank, env=parallel_env())
    try:
        runs = json.loads(r.stdout or "[]")
    except ValueError:
        runs = []
    return {
        (os.path.realpath(x["source_path"]), int(x["item_no"])): x["run_id"]
        for x in runs
        if isinstance(x, dict) and x.get("phase") != "done" and x.get("source_path") and x.get("run_id")
    }


def _plan_lines(bank: str, target: str, rng: str) -> list[dict]:
    cmd = ["--verify=off", "--host", "claude-code", "--mb", bank]
    cmd += ["--target", target] if target else []
    cmd += ["--range", rng] if rng else []
    r = sh("mb-work-plan.sh", *cmd)
    if r.returncode != 0:
        raise Refused(r.stderr.strip() or f"mb-work-plan.sh exit {r.returncode}", r.returncode)
    return [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]


def _quality_dod(bank: str, spec: Path, run: str) -> str:
    """Path of the rendered Quality DoD of a spec, "" for a spec older than that section. A declared rule source
    that is missing stops the run."""
    spec = spec.parent if spec.is_file() else spec
    r = sh("mb-quality-dod.sh", "--spec", str(spec), "--mb", bank)
    if re.search(r"quality_dod_malformed=(section_absent|design_unreadable)", r.stderr):
        return ""
    if r.returncode != 0:
        raise Refused(r.stderr.strip() or "mb-quality-dod.sh failed")
    out = Path(bank) / "tmp" / f"quality-dod-{run[:8]}-{spec.name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(r.stdout, encoding="utf-8")
    return str(out)


def ledger(bank: str) -> Path:
    """Items closed by a Workflow whose final checks have not passed yet: one {source, item, files} per line."""
    return Path(bank) / ".work-state" / "unchecked.jsonl"


def unchecked(bank: str) -> list[dict]:
    try:
        return [json.loads(x) for x in ledger(bank).read_text(encoding="utf-8").splitlines() if x]
    except (OSError, ValueError):
        return []


def ladder(project: dict, bundled: dict, route: str) -> tuple[dict | None, dict | None]:
    """(escalate, split): the stronger model a failed item moves to, and who splits it after that. Only the Workflow
    climbs it, so the `main` route runs without a Claude premium model."""
    profile = models.merged(project, bundled, "model_profiles").get("claude-code") or {}
    premium = claude_model(profile.get("premium"))
    if not premium and route != "workflow":
        return None, None
    if not premium:
        raise Refused("model_profiles.claude-code.premium names no Claude model: a failed item has nowhere to escalate")
    planner = (project.get("roles") or {}).get("planner") or {}
    return ({"model": premium, "effort": "medium"},
            {"agent": "mb-architect", "model": claude_model(planner.get("model")) or premium, "effort": "high"})


def _lane(bank: str, target: str, rng: str, resume: bool, held: dict, run: str, lane_no: int, critical: dict | None,
          profile: dict) -> tuple[dict, list[set]] | None:
    lines = _plan_lines(bank, target, rng)
    pending = [x for x in lines if x["status"] != "done"]
    if not pending:
        return None
    path = Path(pending[0]["source_path"])
    bodies = {i.item_no: items_mod._work_item_to_dict(i) for i in items_mod.parse_work_items(path)}
    waves: dict[int, list[dict]] = {}
    scopes: list[set] = []
    for x in pending:
        n, item = x["item_no"], bodies[x["item_no"]]
        body = item.get("body", "")
        if re.search(r"^\s*\*\*Layer:\*\*\s*contract", body, re.M | re.I):
            raise Refused(f"item {n} is a contract task: run it through the script-driven loop", 3)
        owner = held.get((os.path.realpath(path), n))
        if owner and not resume:
            raise Refused(f"item {n} of {path.name} is open in run {owner}: another session works on it, or a run "
                          "was interrupted; add --resume to continue it here", 4)
        model, effort = claude_model(x.get("model")), x.get("thinking")
        # On a critical run `--model` wins, a role model only when it is not weaker than the premium one (AGR-184).
        if critical and x.get("model_source") != "cli" and (
                x.get("model_source") != "role" or models.weaker(model, critical["model"], profile)):
            model, effort = critical["model"], effort or critical["effort"]
        if not model:
            raise Refused(f"item {n}: {x['agent']} has no named model (got {x.get('model')!r}); set roles.<role>.model "
                          "or model_profiles.claude-code.mid in pipeline.yaml")
        optional = {
            "model": model,
            "effort": effort,
            "files": sorted(f for f in waves_mod.declared_files(item) if not f.startswith(("/", "../", "~"))),
            "strict": x.get("discipline") == "strict",
            "eval": bool(re.search(r"^\s*\*\*Eval:\*\*\s*(?!none)\S", body, re.M | re.I)),
        }
        waves.setdefault(x["wave"], []).append({
            "n": n,
            "heading": x["heading"],
            "agent": x["agent"],
            "run_id": owner or f"{run}-{lane_no}-{n}",
            **{k: v for k, v in optional.items() if v},
        })
        scopes.append(waves_mod.declared_files(item))
    first = pending[0]
    prior = [x for x in unchecked(bank) if x["source"] == os.path.realpath(path)]
    if prior:  # an item open now, in the range or outside it, is not a closed one to check
        todo = {x["item_no"] for x in (_plan_lines(bank, target, "") if rng else lines) if x["status"] != "done"}
        prior = [x for x in prior if x["item"] not in todo]
    spec = first.get("spec_path") or (str(path) if first["kind"] == "task" else "")
    lane = {
        "id": path.parent.name if first["kind"] == "task" else path.stem,
        "source": str(path),
        "kind": first["source"],
        "topic": first["source_topic"],
        "marker": "mb-task" if first["kind"] == "task" else "mb-stage",
        "spec": spec,
        "plan": first.get("plan_path") or "",
        "quality_dod": _quality_dod(bank, Path(spec), run) if spec else "",
        "verifier": {"agent": "plan-verifier", "model": claude_model(first["step_models"].get("verifier"))},
        "judge_model": claude_model(first["step_models"].get("judge")),
        "waves": [waves[w] for w in sorted(waves)],
    }
    if prior:  # closed by a run that never reached its final checks: this run checks them too
        lane["prior"] = {"items": sorted({x["item"] for x in prior}), "files": sorted({f for x in prior for f in x["files"]})}
    return lane, scopes


def _changed(pathspec: str) -> list[str]:
    found = []
    for cmd in (["diff", "--name-only", "--relative", "-z", "HEAD"], ["ls-files", "-o", "--exclude-standard", "-z"]):
        r = proc(["git", *cmd, "--", pathspec])
        if r.returncode:
            raise Refused(f"git {cmd[0]} {pathspec}: {r.stderr.strip()}")
        found += filter(None, r.stdout.split("\0"))
    return found


def csv_paths(value: str) -> list[str]:
    """Tree-relative paths, once each: agents report the same file absolute and relative. A `:(top)` pathspec (the
    declared files of an item whose attempt died, mb-work.js) stands for the files it matches that differ from HEAD."""
    tree = os.path.realpath(".")
    out = {}
    for raw in filter(None, (p.strip() for p in value.split(","))):
        if raw.startswith(":(top)"):
            out.update(dict.fromkeys(_changed(raw)))
            continue
        rel = os.path.relpath(os.path.join(os.path.realpath(os.path.dirname(raw) or "."), os.path.basename(raw)), tree)
        if rel.startswith("../"):
            raise Refused(f"{raw} is outside the repository {tree}", 2)
        out[rel] = None
    return list(out)


def _baseline(bank: str, lanes: list[dict], head: str) -> str:
    """HEAD, or what it was before the first unchecked item: the owner may commit between the stages of a step run.
    After a rebase or amend that is the last commit both histories share."""
    if len(lanes) == 1:
        source = os.path.realpath(lanes[0]["source"])
        for row in unchecked(bank):
            if row["source"] != source:
                continue
            base = proc(["git", "merge-base", row.get("head") or "", head])
            if base.returncode == 0:
                return base.stdout.strip()
            print(f"note: item {row['item']} was closed unchecked and its starting commit is unknown: changes of it "
                  "that are committed already are not in the diff the checks read", file=sys.stderr)
    return head


def build(args) -> dict:
    bank, tree = os.path.abspath(args.mb), tree_root()
    project, bundled, team = load_configs(bank=bank)
    flow = pipeline(bank, project, bundled, args)
    run = sh("mb-work-state.sh", "new-run-id", env=parallel_env()).stdout.strip()
    held = _open_runs(bank)
    escalate, split = ladder(project, bundled, flow["route"])
    profile = models.merged(project, bundled, "model_profiles").get("claude-code") or {}
    critical = escalate if (args.tier or args.size) == "extra" else None
    found = [_lane(bank, t, args.range, args.resume, held, run, k, critical, profile) for k, t in enumerate(args.target or [""], 1)]
    lanes, scopes = [x[0] for x in found if x], [x[1] for x in found if x]
    for lane in lanes if flow["verify"] else []:
        lane["verifier"] = gatekeeper(project, bundled, "verifier", lane["verifier"]["model"])
    if not lanes:
        raise Refused("nothing pending: every item of the target is done")
    step = "stage" if args.step else "off" if args.auto else flow["pause"]
    remaining = 0
    if step == "stage":  # one item per run, on both routes: the next /mb work starts at the next pending one
        lanes, scopes = lanes[:1], scopes[:1]
        remaining = sum(map(len, lanes[0]["waves"])) - 1  # above 0: close --unchecked, the last run checks the plan
        lanes[0]["waves"], scopes[0] = [lanes[0]["waves"][0][:1]], scopes[0][:1]
    for a in range(len(lanes)):
        for b in range(a + 1, len(lanes)):
            if any(waves_mod.conflicts(x, y) for x in scopes[a] for y in scopes[b]):
                raise Refused(f"{lanes[a]['id']} and {lanes[b]['id']} share files (or declare none): run them one "
                              "after the other")
    if args.files:  # what the stopped run had changed, its fix included (`files` of its result)
        if len(lanes) != 1:
            raise Refused("--files belongs to one --target", 2)
        prior = lanes[0].setdefault("prior", {"items": [], "files": []})
        prior["files"] = sorted({*prior["files"], *csv_paths(args.files)})
    head = proc(["git", "rev-parse", "HEAD"], cwd=tree).stdout.strip()
    if note := turns_note(Path(tree), flow["adapt"]["max_turns"]):
        print(note, file=sys.stderr)
    return {
        "run": run,
        "bank": bank,
        "tree": tree,
        "skill": str(SKILL),
        "workflow": flow["name"],
        "route": flow["route"],
        "pause": step,
        "remaining": remaining,
        "baseline": _baseline(bank, lanes, head),
        "budget": args.budget,
        "notes": args.notes,
        "allow_protected": args.allow_protected,
        "max_parallel": team["max_parallel"],
        "configured": flow["configured"],
        "verify": flow["verify"],
        "fix": flow["fix"],
        "reviewers": reviewers(project, bundled, flow),
        "criteria": criteria(bank, project),
        "judge": gatekeeper(project, bundled, "judge", lanes[0]["judge_model"]) if "judge" in flow["steps"] else None,
        "escalate": escalate,
        "escalate_after": flow["adapt"]["escalate_after"],
        "split": split,
        "script_sha": script_sha.digest(SCRIPT.read_text(encoding="utf-8")),
        "lanes": lanes,
    }
