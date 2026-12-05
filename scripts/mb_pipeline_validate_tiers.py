"""Schema of `team.tiers` in pipeline.yaml (mb_team_tiers.py); each error names its field."""

from __future__ import annotations

ROLES = ("executor", "fix", "verifier", "review", "judge")
_ROLE_KEYS = {
    "provider",
    "model",
    "thinking",
    "tools",
    "agent",
    "effort",
    "combined",
    "rounds",
    "extra_on_blocker",
}
_TOP_KEYS = ("order", "pi_command", "levels", "suggest", "escalate")
_SUGGEST_KEYS = (
    "simple_max_lines",
    "medium_max_lines",
    "split_lines",
    "simple_files",
    "simple_markers",
    "complex_markers",
)
_ESCALATE_KEYS = ("on_no_go", "blocker_rounds")


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def dropped(spec) -> bool:
    """`none` (PyYAML) and null (the stdlib parser reads `none` as null) both drop a role."""
    return spec is None or spec == "none"


def check(err, block) -> None:
    """Schema of a `team.tiers` block (project or bundled); each error names its field."""
    if not isinstance(block, dict):
        err("team.tiers: must be a mapping")
        return
    for key in block:
        if key not in _TOP_KEYS:
            err(f"team.tiers.{key}: unknown key; allowed {list(_TOP_KEYS)}")
    levels = _dict(block.get("levels"))
    order = block.get("order")
    if order is not None and (
        not isinstance(order, list) or not order or not all(isinstance(n, str) and n for n in order)
    ):
        err("team.tiers.order: must be a non-empty list of tier names")
    if block.get("pi_command") is not None and not isinstance(block["pi_command"], str):
        err("team.tiers.pi_command: must be a string")
    for name, level in levels.items():
        if not isinstance(level, dict):
            err(f"team.tiers.levels.{name}: must be a mapping of roles {list(ROLES)}")
            continue
        for role, spec in level.items():
            field = f"team.tiers.levels.{name}.{role}"
            if role not in ROLES:
                err(f"{field}: unknown role; allowed {list(ROLES)}")
            elif dropped(spec):
                if role in ("executor", "fix"):
                    err(f"{field}: cannot be none")
            elif not isinstance(spec, dict):
                err(f"{field}: must be a mapping or none")
            else:
                _check_role(err, field, role, spec)
    for key, value in _dict(block.get("suggest")).items():
        if key not in _SUGGEST_KEYS:
            err(f"team.tiers.suggest.{key}: unknown key; allowed {list(_SUGGEST_KEYS)}")
        elif key.endswith("_lines") and (not isinstance(value, int) or value < 0):
            err(f"team.tiers.suggest.{key}: must be int >= 0")
        elif key == "complex_markers" and not all(
            isinstance(v, list) for v in _dict(value).values()
        ):
            err("team.tiers.suggest.complex_markers: must map a category to a list of words")
        elif key in ("simple_files", "simple_markers") and not isinstance(value, list):
            err(f"team.tiers.suggest.{key}: must be a list")
    for key, value in _dict(block.get("escalate")).items():
        if key not in _ESCALATE_KEYS:
            err(f"team.tiers.escalate.{key}: unknown key; allowed {list(_ESCALATE_KEYS)}")
        elif key == "blocker_rounds" and (not isinstance(value, int) or value < 0):
            err("team.tiers.escalate.blocker_rounds: must be int >= 0")


def _check_role(err, field: str, role: str, spec: dict) -> None:
    for key in spec:
        if key not in _ROLE_KEYS:
            err(f"{field}.{key}: unknown key; allowed {sorted(_ROLE_KEYS)}")
    if not spec.get("model"):
        err(f"{field}.model: required")
    if role == "review" and not spec.get("provider"):
        err(f"{field}: review runs an external model; set provider (and thinking)")
    if spec.get("combined") and (role != "verifier" or not spec.get("provider")):
        err(f"{field}.combined: only an external verifier (with provider) can be combined")
    for key in ("rounds", "extra_on_blocker"):
        if key in spec and (role != "review" or not isinstance(spec[key], int) or spec[key] < 0):
            err(f"{field}.{key}: an int >= 0 of the review role only")
