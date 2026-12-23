"""Per-role model resolution for /mb work: cost tiers × host profiles (AGR-074).

Used by mb-work-plan.sh (role detection, resolution, discipline) and mb_pipeline_validate_core.py
(schema). Per role, first match wins:

    cli (`--model`, item role only) ▸ roles.<role>.model ▸
    model_profiles[host][cost_tiers[cost][class]] ▸ "inherit"

Cost: `--cost` ▸ hosts.<host>.cost ▸ `cost` ▸ "optimal". For cost_tiers,
model_profiles and hosts a project block replaces the default key by key.
"""

from __future__ import annotations

import fnmatch
import os
import re
import sys

TIERS = ("premium", "optimal", "economy")
SLOTS = ("premium", "mid")
FAMILIES = ("haiku", "sonnet", "opus", "fable")  # weakest first
HOST_KEYS = ("cost", "preset", "verify", "qa")
CADENCES = ("stage", "plan", "run", "off")
CLASSES = ("implementer", "planner", "researcher", "verifier", "reviewer", "judge")
_ROLE_CLASS = {
    **dict.fromkeys(
        ("developer", "backend", "frontend", "ios", "android", "devops", "qa", "debugger", "analyst"),
        "implementer"),
    "architect": "planner",
    "planner": "planner",
    "researcher": "researcher",
    "verifier": "verifier",
    "reviewer": "reviewer",
    "judge": "judge",
}
STEP_ROLES = ("verifier", "reviewer", "judge")


# Role of a plan stage without a **Role:** line: a keyword in its heading (lowercased);
# first match wins (mb-work-plan.sh).
ROLE_RULES = [
    ("ios",       [r"\bios\b", r"\bswift\b", r"\bswiftui\b", r"\bcombine\b", r"\bxcode\b"]),
    ("android",   [r"\bandroid\b", r"\bkotlin\b", r"\bjetpack\b", r"\bcompose\b"]),
    ("frontend",  [r"\breact\b", r"\bvue\b", r"\bui component\b", r"\btailwind\b", r"\bcss\b", r"\b ui\b"]),
    ("backend",   [r"\bapi\b", r"\bfastapi\b", r"\bdjango\b", r"\bpydantic\b", r"\bsqlalchemy\b", r"\bendpoint\b"]),
    ("devops",    [r"\bdocker\b", r"\bdockerfile\b", r"\bk8s\b", r"\bkubernetes\b", r"\bci\b", r"\bcd\b", r"\binfrastructure\b", r"\bterraform\b"]),
    ("debugger",  [r"\bbugs?\b", r"\bdebug(ging)?\b", r"\bflaky\b", r"\bcrash(es|ing)?\b", r"\bfix(es)? (a |the )?regression\b", r"\bfix(es)? failing\b", r"\broot cause\b"]),
    ("qa",        [r"\bred tests\b", r"\bpytest\b", r"\bbats\b", r"\btest cases\b", r"\bcoverage\b", r"\bedge case\b"]),
    ("architect", [r"\barchitecture\b", r"\badr\b", r"\bdesign doc\b", r"\bdomain model\b", r"\binterfaces\b"]),
    ("researcher", [r"\bresearch\b", r"\binvestigate\b", r"\bsource extraction\b", r"\bbenchmark\b", r"\bcomparison\b", r"\btrade[- ]off\b", r"\boption matrix\b"]),
    ("analyst",   [r"\bmetric\b", r"\bsql\b", r"\banalytics\b", r"\bdata pipeline\b", r"\bdashboard\b"]),
]


def detect_role(heading: str) -> str:
    blob = heading.lower()
    for role, patterns in ROLE_RULES:
        for pat in patterns:
            if re.search(pat, blob):
                return role
    return "developer"


def role_class(role: str):  # -> str | None (python3.9 hosts: no PEP 604)
    if role.startswith("reviewer_"):
        return "reviewer"
    return _ROLE_CLASS.get(role)


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def merged(cfg: dict, default_cfg: dict, key: str) -> dict:
    return {**_mapping(default_cfg.get(key)), **_mapping(cfg.get(key))}


def resolve_cost(cfg: dict, default_cfg: dict, host: str, cli_cost: str = "") -> str:
    host_cost = _mapping(merged(cfg, default_cfg, "hosts").get(host)).get("cost")
    return str(cli_cost or host_cost or cfg.get("cost") or default_cfg.get("cost") or "optimal")


def _role_model(roles: dict, role: str) -> str:
    return str(_mapping(roles.get(role)).get("model") or "")


def resolve_model(role, cfg, default_cfg, host, cost, cli_model="", legacy_developer=False):
    """Return (model, source) with source in cli | role | profile | inherit.

    `legacy_developer`: an item role without its own model takes
    roles.developer.model (pre-AGR-074 behaviour, still source `role`).
    """
    if cli_model:
        return cli_model, "cli"
    roles = _mapping(cfg.get("roles"))
    model = _role_model(roles, role) or (_role_model(roles, "developer") if legacy_developer else "")
    if model:
        return model, "role"
    profile = merged(cfg, default_cfg, "model_profiles").get(host)
    slot = _mapping(merged(cfg, default_cfg, "cost_tiers").get(cost)).get(role_class(role) or "")
    if isinstance(profile, dict) and slot:
        if profile.get(slot):
            return str(profile[slot]), "profile"
        sys.stderr.write(f"[work-plan] model_profiles.{host}.{slot} unset: {role} inherits\n")
    return "inherit", "inherit"


def strength(model: str, profile: dict):
    """Rank of a model id, or None when unknown."""
    if not re.search("|".join(FAMILIES), model):
        # A host whose ids carry no Claude family (codex): rank by the profile slot.
        for slot, family in (("premium", "opus"), ("mid", "sonnet")):
            if model == profile.get(slot):
                return FAMILIES.index(family)
    match = re.fullmatch(r"(?:claude-)?(%s)(?:-[\d-]+)?" % "|".join(FAMILIES), model)
    return FAMILIES.index(match.group(1)) if match else None


def weaker(model: str, than: str, profile: dict) -> bool:
    """True only when both ranks are known: an unknown id is the project's own choice."""
    have, want = strength(model, profile), strength(than, profile)
    return have is not None and want is not None and have < want


def strict_models(cfg: dict, default_cfg: dict) -> list:
    for source in (cfg, default_cfg):
        block = _mapping(source.get("discipline"))
        if isinstance(block.get("strict_models"), list):
            return [str(p).lower() for p in block["strict_models"]]
    return []


# Appended to the dispatch prompt of a `calm` item (AGR-126); a `strict` item gets
# agents/mb-discipline-strict.md instead. Canon: rules/RULES.md § Autonomy.
AUTONOMY_CONTRACT = (
    "Autonomy: you are bound by the constraints (data safety, permissions, secrets, scope, honest "
    "evidence) and by the outcome (the DoD, the Files: you own). The method is yours: order of work, "
    "decomposition, test first or after, which search tool, and leaving the stage's \"What to do\" "
    "steps when another route meets the DoD - report the deviation in one line and go on. Stop to ask "
    "only before an irreversible or outward-facing action, or when two readings of the item lead to "
    "materially different results."
)


def autonomy_for(discipline: str) -> dict:
    """The JSON Line field carrying the autonomy contract: only for `calm` items."""
    return {"autonomy": AUTONOMY_CONTRACT} if discipline == "calm" else {}


def discipline_for(model: str, patterns: list) -> str:
    name = model.strip().lower()
    if not name or name == "inherit":
        return "calm"
    candidates = {name, name.rsplit("/", 1)[-1]}
    hit = any(fnmatch.fnmatchcase(c, pat) for c in candidates for pat in patterns)
    return "strict" if hit else "calm"


def load_default() -> dict:
    """The shipped pipeline.default.yaml, or {} without PyYAML (fail-open)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references",
                        "pipeline.default.yaml")
    try:
        import yaml  # type: ignore

        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    except Exception:
        return {}


def validate(cfg: dict, err, workflow_names=None, default_cfg=None) -> None:
    """Schema for cost / cost_tiers / model_profiles / hosts; reports through err()."""
    cost = cfg.get("cost")
    if cost is not None and cost not in TIERS:
        err(f"cost: '{cost}' not in {list(TIERS)}")
    tiers = cfg.get("cost_tiers")
    if tiers is not None and not isinstance(tiers, dict):
        err("cost_tiers: must be a mapping")
    for tier, classes in _mapping(tiers).items():
        if tier not in TIERS:
            err(f"cost_tiers.{tier}: unknown tier; allowed {list(TIERS)}")
            continue
        if not isinstance(classes, dict):
            err(f"cost_tiers.{tier}: must be a mapping of role class → premium|mid")
            continue
        for cls, slot in classes.items():
            if cls not in CLASSES:
                err(f"cost_tiers.{tier}.{cls}: unknown role class; allowed {list(CLASSES)}")
            elif slot not in SLOTS:
                err(f"cost_tiers.{tier}.{cls}: '{slot}' not in {list(SLOTS)}")
        missing = [c for c in CLASSES if c not in classes]
        if missing:
            err(f"cost_tiers.{tier}: missing role class(es) {missing}")
    profiles = cfg.get("model_profiles")
    if profiles is not None and not isinstance(profiles, dict):
        err("model_profiles: must be a mapping")
    strict = strict_models(cfg, default_cfg or {})
    for host, profile in _mapping(profiles).items():
        if not isinstance(profile, dict) or set(profile) != set(SLOTS):
            err(f"model_profiles.{host}: needs exactly {list(SLOTS)} (got {profile!r})")
            continue
        for slot, model in profile.items():
            if not isinstance(model, str) or not model:
                err(f"model_profiles.{host}.{slot}: must be a non-empty model id")
            elif host == "pi" and "/" not in model:
                err(f"model_profiles.pi.{slot}: '{model}' needs provider/id (Pi maps aliases to the parent model, AGR-056)")
            elif slot == "mid" and discipline_for(model, strict) == "strict":
                err(f"model_profiles.{host}.mid: '{model}' matches discipline.strict_models (no cheapest model, AGR-074)")
    hosts = cfg.get("hosts")
    if hosts is not None and not isinstance(hosts, dict):
        err("hosts: must be a mapping")
    for host, spec in _mapping(hosts).items():
        unknown = sorted(set(_mapping(spec)) - set(HOST_KEYS))
        if not isinstance(spec, dict) or unknown:
            err(f"hosts.{host}: must be a mapping with keys {list(HOST_KEYS)} (unknown: {unknown})")
            continue
        if "cost" in spec and spec["cost"] not in TIERS:
            err(f"hosts.{host}.cost: '{spec['cost']}' not in {list(TIERS)}")
        if "verify" in spec and spec["verify"] is not False and spec["verify"] not in CADENCES:  # YAML: off = false
            err(f"hosts.{host}.verify: '{spec['verify']}' not in {list(CADENCES)}")
        if "preset" in spec and workflow_names is not None and spec["preset"] not in workflow_names:
            err(f"hosts.{host}.preset: workflow '{spec['preset']}' is not declared")
