"""Schema of `team.tiers` in pipeline.yaml (mb_team_tiers.py); each error names its field.

Types are strict: a string "false" is not a boolean, a boolean is not an int, so a typo never
silently flips a policy. `check` runs on the project block and on the bundled one."""

from __future__ import annotations

ROLES = ("executor", "fix", "verifier", "review", "judge", "wrapper")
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
    "verdict",
}
_TOP_KEYS = ("order", "pi_command", "levels", "suggest", "escalate")
_SUGGEST_KEYS = (
    "simple_max_lines",
    "medium_max_lines",
    "split_lines",
    "split_top_tier",
    "simple_files",
    "simple_markers",
    "complex_markers",
)
_ESCALATE_KEYS = ("on_no_go", "blocker_rounds")
PLACEHOLDERS = ("{prompt}", "{out}")


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def dropped(spec) -> bool:
    """`none` (PyYAML) and null (the stdlib parser reads `none` as null) both drop a role."""
    return spec is None or spec == "none"


def is_int(value, minimum: int = 0) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _mapping(err, field: str, value) -> dict:
    if value is not None and not isinstance(value, dict):
        err(f"{field}: must be a mapping")
        return {}
    return value or {}


def check_pi_command(err, value) -> None:
    """A non-empty command with both file placeholders: an external role exchanges files only."""
    if not isinstance(value, str) or not value.strip():
        err("team.tiers.pi_command: must be a non-empty command")
    elif not all(p in value for p in PLACEHOLDERS):
        err(f"team.tiers.pi_command: must contain {' and '.join(PLACEHOLDERS)}")


def check(err, block) -> None:
    """Schema of a `team.tiers` block (project or bundled); each error names its field."""
    if not isinstance(block, dict):
        err("team.tiers: must be a mapping")
        return
    for key in block:
        if key not in _TOP_KEYS:
            err(f"team.tiers.{key}: unknown key; allowed {list(_TOP_KEYS)}")
    order = block.get("order")
    if order is not None and (not _strings(order) or not order):
        err("team.tiers.order: must be a non-empty list of tier names")
    elif order is not None and len(set(order)) != len(order):
        err(f"team.tiers.order: duplicate tier names in {order}")
    if block.get("pi_command") is not None:
        check_pi_command(err, block["pi_command"])
    for name, level in _mapping(err, "team.tiers.levels", block.get("levels")).items():
        if not isinstance(level, dict):
            err(f"team.tiers.levels.{name}: must be a mapping of roles {list(ROLES)}")
            continue
        for role, spec in level.items():
            field = f"team.tiers.levels.{name}.{role}"
            if role not in ROLES:
                err(f"{field}: unknown role; allowed {list(ROLES)}")
            elif dropped(spec):
                if role in ("executor", "fix", "wrapper"):
                    err(f"{field}: cannot be none")
            elif not isinstance(spec, dict):
                err(f"{field}: must be a mapping or none")
            else:
                _check_role(err, field, role, spec)
    _check_suggest(err, _mapping(err, "team.tiers.suggest", block.get("suggest")))
    for key, value in _mapping(err, "team.tiers.escalate", block.get("escalate")).items():
        if key not in _ESCALATE_KEYS:
            err(f"team.tiers.escalate.{key}: unknown key; allowed {list(_ESCALATE_KEYS)}")
        elif key == "blocker_rounds" and not is_int(value):
            err("team.tiers.escalate.blocker_rounds: must be int >= 0")
        elif key == "on_no_go" and not isinstance(value, bool):
            err("team.tiers.escalate.on_no_go: must be true or false")
        elif value:  # ponytail: the Workflow's climb path stays unreachable until MBPIPE-2
            err(f"team.tiers.escalate.{key}: automatic escalation comes in MBPIPE-2; "
                "the orchestrator escalates with `mb-team.sh tier escalate <ID>`")


def _check_suggest(err, suggest: dict) -> None:
    for key, value in suggest.items():
        field = f"team.tiers.suggest.{key}"
        if key not in _SUGGEST_KEYS:
            err(f"{field}: unknown key; allowed {list(_SUGGEST_KEYS)}")
        elif key.endswith("_lines") and not is_int(value):
            err(f"{field}: must be int >= 0")
        elif key == "split_top_tier" and not isinstance(value, bool):
            err(f"{field}: must be true or false")
        elif key == "complex_markers" and (
            not isinstance(value, dict) or not all(_strings(v) for v in value.values())
        ):
            err(f"{field}: must map a category to a list of words")
        elif key in ("simple_files", "simple_markers") and not _strings(value):
            err(f"{field}: must be a list of strings")


def _check_role(err, field: str, role: str, spec: dict) -> None:
    for key in spec:
        if key not in _ROLE_KEYS:
            err(f"{field}.{key}: unknown key; allowed {sorted(_ROLE_KEYS)}")
    if not isinstance(spec.get("model"), str) or not spec["model"]:
        err(f"{field}.model: required string")
    for key in ("provider", "thinking", "tools", "agent", "effort"):
        if key in spec and not isinstance(spec[key], str):
            err(f"{field}.{key}: must be a string")
    if role == "review" and not spec.get("provider"):
        err(f"{field}: review runs an external model; set provider (and thinking)")
    if role in ("judge", "wrapper") and spec.get("provider"):
        err(f"{field}.provider: the {role} is a Claude agent; an external {role} is not supported")
    if "verdict" in spec and (role != "review" or not isinstance(spec["verdict"], bool)):
        err(f"{field}.verdict: true or false, of the review role only")
    elif spec.get("verdict") and any(k in spec for k in ("rounds", "extra_on_blocker")):
        err(f"{field}: a verdict review is one pass (and a re-pass after a fix); drop rounds/extra_on_blocker")
    if "combined" in spec and not isinstance(spec["combined"], bool):
        err(f"{field}.combined: must be true or false")
    elif spec.get("combined"):  # ponytail: verifier-as-verdict is not shipped; review.verdict covers it
        err(f"{field}.combined: not supported; give the verdict with `review: {{…, verdict: true}}` and `judge: none`")
    elif spec.get("combined") and (role != "verifier" or not spec.get("provider")):
        err(f"{field}.combined: only an external verifier (with provider) can be combined")
    for key in ("rounds", "extra_on_blocker"):
        if key in spec and (role != "review" or not is_int(spec[key])):
            err(f"{field}.{key}: an int >= 0 of the review role only")


ADAPT_ACTIONS = ("split", "escalate")
_TROUBLES = ("not_converging", "no_go")


def check_adapt(err, block) -> None:
    """`team.adapt` (AGR-226): review_rounds and the reaction per trouble."""
    if not isinstance(block, dict):
        err("team.adapt: must be a mapping")
        return
    for key, value in block.items():
        if key == "review_rounds":
            if not is_int(value, 1):
                err("team.adapt.review_rounds: must be int >= 1")
        elif key == "on_trouble":
            for trouble, action in _mapping(err, "team.adapt.on_trouble", value).items():
                if trouble not in _TROUBLES:
                    err(f"team.adapt.on_trouble.{trouble}: unknown trouble; allowed {list(_TROUBLES)}")
                elif action not in ADAPT_ACTIONS:
                    err(f"team.adapt.on_trouble.{trouble}: {action!r} not in {list(ADAPT_ACTIONS)}")
        else:
            err(f"team.adapt.{key}: unknown key; allowed ['review_rounds', 'on_trouble']")
