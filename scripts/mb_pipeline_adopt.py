"""`mb-pipeline.sh pins` / `adopt-defaults`: what a project pipeline.yaml pins above the default.

Edits are spliced into the original text at PyYAML node offsets (no dump), so comments and
formatting survive. Every splice is re-parsed and must change exactly the listed value,
otherwise the item is reported as "change by hand".
"""

from __future__ import annotations

import argparse
import datetime
import os
import shutil
import subprocess
import sys

from mb_work_models import (
    STEP_ROLES,
    load_default,
    resolve_cost,
    resolve_model,
    role_class,
    strength,
)

LADDER = ("simple", "medium", "complex", "governed")
GATES = ("review", "judge")
HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HERE, "..", "references", "pipeline.default.yaml")


def _map(value) -> dict:
    return value if isinstance(value, dict) else {}


def _plain(value):
    """Copy that unshares YAML anchors, so editing one place does not edit its aliases."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return [_plain(v) for v in value] if isinstance(value, list) else value


def _with(cfg: dict, path: tuple, new) -> dict:
    """Copy of cfg with the value at `path` set, or its key removed when new is None."""
    result = _plain(cfg)
    target = result
    for key in path[:-1]:
        target = target[key]
    if new is None:
        target.pop(path[-1], None)
    else:
        target[path[-1]] = new
    return result


def _models(cfg: dict, default: dict, host: str) -> dict:
    """Role → model as /mb work resolves it (item roles fall back to roles.developer.model)."""
    cost = resolve_cost(cfg, default, host)
    return {role: resolve_model(role, cfg, default, host, cost, legacy_developer=(
                role != "planner" and role_class(role) not in STEP_ROLES))[0]
            for role in {**_map(default.get("roles")), **_map(cfg.get("roles"))}}


def _name_changed_roles(cfg: dict, default: dict, host: str, pins: list) -> list:
    """Pins whose label names every role, gates included, that the change moves."""
    named = []
    for path, old, new, label in pins:
        before, cfg = cfg, _with(cfg, path, new)
        if path[-1] == "cost" or path[0] == "roles":
            have, want = _models(before, default, host), _models(cfg, default, host)
            moves: dict = {}
            for role, model in have.items():
                if model != want.get(role, model) and path != ("roles", role, "model"):
                    moves.setdefault(f"{model} → {want[role]}", []).append(role)
            for move, roles in moves.items():
                label += f"; {move}: {', '.join(roles)}"
            if path == ("cost",):
                label += "; hosts without their own cost follow it"
        named.append((path, old, new, label))
    return named


def _weight(name, cfg: dict, default: dict):
    aliases = {**_map(_map(default.get("workflow")).get("aliases")),
               **_map(_map(cfg.get("workflow")).get("aliases"))}
    seen = set()
    while name not in LADDER and name in aliases and name not in seen:
        if name in _map(cfg.get("workflows")) and name not in _map(default.get("workflows")):
            break
        seen.add(name)
        name = aliases[name]
    return LADDER.index(name) if name in LADDER else None


def compare(cfg: dict, default: dict, host: str):
    """Return (pins, skipped). A pin is (path, old, new, label); new None removes the key."""
    pins, skipped = [], []
    cost = resolve_cost({}, default, host)
    profile = _map(_map(default.get("model_profiles")).get(host))
    base = strength(resolve_model("developer", {}, default, host, cost)[0], profile)

    def raised(model: str) -> bool:
        have = strength(model, profile)
        return base is not None and (have is None or have > base)

    project_cost = resolve_cost(cfg, default, host)
    if project_cost != cost:
        model = resolve_model("developer", {}, default, host, project_cost)[0]
        if raised(model):
            path = (("hosts", host, "cost")
                    if _map(_map(cfg.get("hosts")).get(host)).get("cost") else ("cost",))
            pins.append((path, project_cost, cost,
                         f"{'.'.join(path)}: {project_cost} → {cost}"))
    overrides = {k: cfg[k] for k in ("cost_tiers", "model_profiles") if k in cfg}
    model = resolve_model("developer", overrides, default, host, cost)[0]
    if raised(model):
        skipped.append(f"{', '.join(overrides)}: implementers resolve to {model}")

    for role, spec in _map(cfg.get("roles")).items():
        model = str(_map(spec).get("model") or "")
        if not model or role_class(role) != "implementer":
            continue
        # What the role resolves to once its pin and any raising cost are gone.
        shipped = resolve_model(role, overrides, default, host, cost)[0]
        have, want = strength(model, profile), strength(shipped, profile)
        if have is None or want is None:
            skipped.append(f"roles.{role}.model: {model} (default {shipped})")
        elif have > want:
            pins.append((("roles", role, "model"), model, None,
                         f"roles.{role}.model: {model} → {shipped} (default)"))

    routes = [(("effort_tiers", tier), _map(cfg.get("effort_tiers")).get(tier), value)
              for tier, value in _map(default.get("effort_tiers")).items()]
    routes.append((("workflow", "default"), _map(cfg.get("workflow")).get("default"),
                   _map(default.get("workflow")).get("default")))
    # The host preset wins over workflow.default (mb-workflow.sh).
    routes.append((("hosts", host, "preset"),
                   _map(_map(cfg.get("hosts")).get(host)).get("preset"),
                   _map(default.get("workflow")).get("default")))
    for path, old, new in routes:
        if old is None or old == new:
            continue
        have, want = _weight(old, cfg, default), _weight(new, cfg, default)
        if have is None or want is None:
            skipped.append(f"{'.'.join(path)}: {old} (default {new})")
        elif have > want:
            pins.append((path, old, new, f"{'.'.join(path)}: {old} → {new}"))

    shipped_flows = _map(default.get("workflows"))
    for name, spec in _map(cfg.get("workflows")).items():
        steps = _map(spec).get("steps")
        if name not in shipped_flows or not isinstance(steps, list):
            continue
        added = [s for s in steps if s in GATES and s not in shipped_flows[name].get("steps", [])]
        if added:
            new = [s for s in steps if s not in added]
            pins.append((("workflows", name, "steps"), steps, new,
                         f"workflows.{name}.steps: {', '.join(added)} added → "
                         f"[{', '.join(new)}]"))
    return _name_changed_roles(cfg, default, host, pins), skipped


def _splice(text: str, path: tuple, new):
    """Text with the value at `path` replaced (or its key removed when new is None).

    None when the edit is not safe, including when the cut text would hold a comment.
    """
    import yaml

    node = yaml.compose(text, Loader=yaml.SafeLoader)
    for key in path:
        parent = node
        index, (key_node, node) = next(
            (i, kv) for i, kv in enumerate(parent.value) if kv[0].value == key)
    start, end = node.start_mark.index, node.end_mark.index
    if new is not None:
        if isinstance(new, list):
            if not node.flow_style or "#" in text[start:end]:
                return None
            new = f"[{', '.join(new)}]"
        return text[:start] + str(new) + text[end:]
    key_start = key_node.start_mark.index
    if parent.flow_style:
        cut_start, cut_end = key_start, end
        if index + 1 < len(parent.value):
            cut_end = parent.value[index + 1][0].start_mark.index
        elif index:
            cut_start = parent.value[index - 1][1].end_mark.index
        else:
            return None
        if "#" in text[cut_start:cut_end]:
            return None
        return text[:cut_start] + text[cut_end:]
    line_start = text.rfind("\n", 0, key_start) + 1
    line_end = text.find("\n", end) + 1 or len(text)
    indent, rest = text[line_start:key_start], text[end:line_end]
    if "#" in text[key_start:end] or indent.strip() or (rest.strip() and not rest.strip().startswith("#")):
        return None
    comment = indent + rest.lstrip() if rest.strip() else ""
    return text[:line_start] + comment + text[line_end:]


def apply(text: str, pins: list):
    """Return (new_text, applied, by_hand)."""
    import yaml

    expected = _plain(yaml.safe_load(text))
    applied, by_hand = [], []
    for pin in pins:
        path, _old, new, _label = pin
        want = _with(expected, path, new)
        # A loop hanging on a removed step needs a human decision.
        orphan = isinstance(new, list) and _map(
            want[path[0]][path[1]].get("loop")).get("after") not in (None, *new)
        try:
            candidate = None if orphan else _splice(text, path, new)
            safe = candidate is not None and yaml.safe_load(candidate) == want
        except (yaml.YAMLError, StopIteration, TypeError, ValueError, AttributeError):
            safe = False
        if safe:
            text, expected = candidate, want
            applied.append(pin)
        else:
            by_hand.append(pin)
    return text, applied, by_hand


def validate(path: str) -> bool:
    return subprocess.run(["bash", os.path.join(HERE, "mb-pipeline-validate.sh"), path],
                          stdout=sys.stderr).returncode == 0


def backup(path: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target, n = f"{path}.bak-{stamp}", 1
    while os.path.lexists(target):
        target, n = f"{path}.bak-{stamp}-{n}", n + 1
    with open(path, "rb") as src, open(target, "xb") as dst:
        dst.write(src.read())
    shutil.copystat(path, target)
    return target


def write(path: str, text: str):
    """Back up, validate a sibling temp file, then rename over the original. None on refusal."""
    saved = backup(path)
    # No .yaml suffix: in <bank>/pipelines/ every *.yaml is a selectable pipeline.
    tmp = f"{path}.tmp-{os.getpid()}"
    try:
        with open(tmp, "x", encoding="utf-8", newline="") as fh:
            fh.write(text)
        shutil.copymode(path, tmp)
        if not validate(tmp):
            return None
        os.replace(tmp, path)
        return saved
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mb-pipeline")
    parser.add_argument("command", choices=("pins", "adopt-defaults"))
    parser.add_argument("--file", required=True, help="the active pipeline (mb-pipeline.sh path)")
    parser.add_argument("--host", default="claude-code")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    if args.yes and args.command == "pins":
        parser.error("pins is read-only; use adopt-defaults --yes")

    path = os.path.realpath(args.file)
    if path == os.path.realpath(SHIPPED):
        print(f"[pipeline] active file is the shipped default, nothing pinned: {path}")
        return 0
    print(f"[pipeline] active file: {path}")
    try:
        import yaml

        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        cfg = _map(yaml.safe_load(text))
    except ImportError:
        print("[pipeline] PyYAML is required to compare pipeline.yaml", file=sys.stderr)
        return 1
    except (yaml.YAMLError, UnicodeDecodeError, OSError) as exc:
        print(f"[pipeline] cannot read {path}: {exc}", file=sys.stderr)
        return 1
    default = load_default()
    if not default:
        print("[pipeline] shipped default cannot be read", file=sys.stderr)
        return 1

    pins, skipped = compare(cfg, default, args.host)
    for line in skipped:
        print(f"custom, not compared: {line}")
    if not pins:
        print(f"[pipeline] nothing pinned above the default (host {args.host})")
        return 0
    if args.command == "pins":
        for pin in pins:
            print(f"pinned above default: {pin[3]}")
        return 0

    new_text, applied, by_hand = apply(text, pins)
    for pin in applied:
        print(f"{'change' if args.yes else 'would change'}: {pin[3]}")
    for pin in by_hand:
        print(f"change by hand: {pin[3]}")
    if not applied:
        return 0
    if not args.yes:
        print("[pipeline] nothing changed; apply with: mb-pipeline.sh adopt-defaults --yes "
              f"--host {args.host}")
        return 0
    saved = write(path, new_text)
    if saved is None:
        print(f"[pipeline] result fails validation; {path} left as it was", file=sys.stderr)
        return 1
    print(f"[pipeline] updated {path}; previous file: {saved}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
