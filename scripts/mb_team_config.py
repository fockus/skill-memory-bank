#!/usr/bin/env python3
"""Effective `team:` config of a bank and resource JSON (contract C3).

Usage:
  mb_team_config.py show [--mb <bank>] [--pipeline <file>] [--json]
  mb_team_config.py resource <name> [--mb <bank>] [--pipeline <file>] [--json]
  mb_team_config.py external-review [--mb <bank>]   # {model, effort, max_rounds, command}

`show` prints the effective team block: the project block over the bundled one
(presets size by size and key by key, review/checkpoint key by key, resources and
rules from the project). Output is always JSON.

Exit codes: 0 ok · 2 invalid config or usage (each error names the field) ·
3 unknown resource.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mb_pipeline_validate_team as schema  # noqa: E402
import mb_team_tiers as tiers_mod  # noqa: E402
from mb_pipeline_minimal_yaml import minimal_pipeline_load  # noqa: E402

DEFAULT_PIPELINE = HERE.parent / "references" / "pipeline.default.yaml"
# Built in: every team has it, `team.resources` may redefine it. Serialises orchestrator-console.md writes.
BUILTIN_RESOURCES = {"console": {"scope": "bank"}}
RESOURCE_DEFAULTS = {"kind": "mutex", "scope": "host", "maintenance": None,
                     "watch_interval_s": 30, "poll_s": 5}


class ConfigError(Exception):
    """Invalid pipeline/team config; `errors` name the fields."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def host_lock_root() -> str:
    """Host-wide lock directory: MB_LOCK_DIR or /tmp/mb-locks-<uid> (never TMPDIR), private to this user."""
    root = os.environ.get("MB_LOCK_DIR") or f"/tmp/mb-locks-{os.getuid()}"
    try:
        os.makedirs(root, mode=0o700, exist_ok=True)
        info = os.lstat(root)
    except OSError as exc:
        raise ConfigError([f"lock root {root} is unusable: {exc}"]) from exc
    if os.path.islink(root) or info.st_uid != os.getuid():
        raise ConfigError([f"lock root {root} is a symlink or not owned by this user"])
    return root


def load(path: Path) -> tuple[dict, str]:
    """(config, text) with PyYAML when importable, else the stdlib fallback parser."""
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
    except ImportError:
        return minimal_pipeline_load(text), text
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError([f"{path}: YAML parse error: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError([f"{path}: top-level must be a mapping"])
    return data, text


def pipeline_path(bank: str) -> Path:
    """The pipeline the bank resolves to (`mb-pipeline.sh path`)."""
    out = subprocess.run(["bash", str(HERE / "mb-pipeline.sh"), "path", bank],
                         capture_output=True, text=True, check=False)
    if out.returncode != 0 or not out.stdout.strip():
        raise ConfigError([f"mb-pipeline.sh path failed: {out.stderr.strip()}"])
    return Path(out.stdout.strip())


def _block(cfg: dict, key: str) -> dict:
    value = cfg.get(key)
    return value if isinstance(value, dict) else {}


def _merge_fields(base: dict, top: dict) -> dict:
    merged = {**base, **top}
    if "models" in base or "models" in top:
        models = {**_block(base, "models"), **_block(top, "models")}
        lens = {**_block(_block(base, "models"), "lens"), **_block(_block(top, "models"), "lens")}
        if lens:
            models["lens"] = lens
        merged["models"] = models
    if "efforts" in base or "efforts" in top:
        merged["efforts"] = {**_block(base, "efforts"), **_block(top, "efforts")}
    return merged


def effective_team(project: dict, bundled: dict) -> dict:
    p, b = _block(project, "team"), _block(bundled, "team")
    presets = {size: _merge_fields(_block(_block(b, "presets"), size), _block(_block(p, "presets"), size))
               for size in schema.SIZES}
    review = _merge_fields(_block(b, "review"), _block(p, "review"))
    return {
        "default_size": p.get("default_size", b.get("default_size", "standard")),
        "max_parallel": p.get("max_parallel", b.get("max_parallel", 6)),
        "presets": presets,
        "overrides": {**_block(b, "overrides"), **_block(p, "overrides")},
        "rules": list(p.get("rules") or b.get("rules") or []),
        "rules_gate": p.get("rules_gate", b.get("rules_gate")),
        "review": review,
        "resources": {**BUILTIN_RESOURCES, **_block(b, "resources"), **_block(p, "resources")},
        "checkpoint": {**_block(b, "checkpoint"), **_block(p, "checkpoint")},
        "external_review": {**_block(b, "external_review"), **_block(p, "external_review")},
        "checks": list(p.get("checks") or b.get("checks") or []),
        "adapt": {**_block(b, "adapt"), **_block(p, "adapt"),
                  "on_trouble": {**_block(_block(b, "adapt"), "on_trouble"), **_block(_block(p, "adapt"), "on_trouble")}},
        "tiers": tiers_mod.merge(_block(b, "tiers"), _block(p, "tiers")),
    }


def external_review(project: dict, bundled: dict, team: dict) -> dict:
    """Cross-model reviewer of the mb-team-track Workflow and the codex-reviewer agent.

    model: team.external_review.model ▸ roles.reviewer.model of a codex-cli reviewer ▸
    model_profiles.codex.premium; effort: team.external_review.effort ▸ that reviewer's thinking ▸ high."""
    rv = team["external_review"]
    reviewer = _block(_block(project, "roles"), "reviewer")
    codex_cli = reviewer if reviewer.get("agent") == "codex-cli" else {}
    profile = {**_block(_block(bundled, "model_profiles"), "codex"), **_block(_block(project, "model_profiles"), "codex")}
    return {"model": str(rv.get("model") or codex_cli.get("model") or profile.get("premium") or ""),
            "effort": str(rv.get("effort") or codex_cli.get("thinking") or "high"),
            "max_rounds": int(rv.get("max_rounds", 2)), "command": str(rv.get("command") or "")}


def load_configs(pipeline: str = "", bank: str = "") -> tuple[dict, dict, dict]:
    """(project cfg, bundled cfg, effective team); raises ConfigError on a bad team block."""
    bundled, _ = load(DEFAULT_PIPELINE)
    schema.normalize(bundled.get("team"))
    path = Path(pipeline) if pipeline else pipeline_path(bank) if bank else DEFAULT_PIPELINE
    project, text = load(path)
    errors: list[str] = []
    schema.validate(project.get("team"), errors.append, text)  # normalizes in place
    if errors:
        raise ConfigError(errors)
    team = effective_team(project, bundled)
    tiers = team["tiers"]
    missing = [n for n in tiers.get("order") or [] if not isinstance(tiers["levels"].get(n), dict)]
    if missing:  # checked after the merge: a project order may name bundled levels
        raise ConfigError([f"team.tiers.order: {missing} have no team.tiers.levels entry"])
    return project, bundled, team


def resource_json(team: dict, name: str, bank: str) -> dict:
    """C3 JSON of one resource; KeyError when it is not declared."""
    spec = {**RESOURCE_DEFAULTS, **team["resources"][name]}
    pre = _block(spec, "preconditions")
    stop = _block(spec, "stop_threshold")
    if spec["scope"] == "bank":
        if not bank:
            raise ConfigError([f"team.resources.{name}.scope: bank scope needs --mb <bank>"])
        path = os.path.join(os.path.abspath(bank), ".locks", "res", name)
    else:
        path = os.path.join(host_lock_root(), name)
    return {
        "name": name, "kind": spec["kind"], "scope": spec["scope"], "path": path,
        "preconditions": {k: pre.get(k) for k in ("free_disk_gb", "disk_path", "check")},
        "stop_threshold": {k: stop.get(k) for k in ("free_disk_gb", "check")},
        "maintenance": spec["maintenance"],
        "watch_interval_s": spec["watch_interval_s"], "poll_s": spec["poll_s"],
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_config.py")
    parser.add_argument("command", choices=("show", "resource", "external-review"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("--mb", default="")
    parser.add_argument("--pipeline", default="")
    parser.add_argument("--json", action="store_true", help="accepted; output is always JSON")
    args = parser.parse_args(argv)
    try:
        project, bundled, team = load_configs(args.pipeline, args.mb)
        if args.command == "show":
            result = team
        elif args.command == "external-review":
            result = external_review(project, bundled, team)
        elif not args.name:
            raise ConfigError(["resource: name required"])
        elif args.name not in team["resources"]:
            sys.stderr.write(f"[team] unknown resource '{args.name}'; declared {sorted(team['resources'])}\n")
            return 3
        else:
            result = resource_json(team, args.name, args.mb)
    except ConfigError as exc:
        for msg in exc.errors:
            sys.stderr.write(f"[team] {msg}\n")
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
