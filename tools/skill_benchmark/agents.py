"""Agent backends of the skill benchmark: environment, command line and usage per backend.

claude  `claude -p --output-format json`, authenticated by ANTHROPIC_API_KEY.
pi      `pi --mode json -p` (the invocation of `team.tiers.pi_command`). The arm's agent dir holds no
        login: its `models.json` points the provider at the host model proxy (pilot/model_proxy.py),
        which adds the credential outside the sandbox. Usage comes from the `message_end` events
        (scripts/mb_team_ext_usage.py); its `cost` is a list-price equivalent, not a charge.

Both get a minimal environment (PATH, the arm's throwaway HOME and config dir) and an
explicit tool allowlist. Pi gets a shell (`bash`): the agent container has no credential and
reaches nothing but the proxy (tools/skill_benchmark/README.md § Pilot).
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

BACKENDS = ("claude", "pi")
CLAUDE_KEY = "ANTHROPIC_API_KEY"
CLAUDE_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep")
PI_TOOLS = ("read", "bash", "edit", "write", "grep", "find", "ls")
# Memory Bank's own read-only Pi tools. Delegation (Agent) stays off: the none arm cannot have it.
PI_MB_TOOLS = ("code_context", "search_code", "graph_neighbors", "graph_impact", "graph_tests")
PI_BARE = ("--no-extensions", "--no-skills", "--no-prompt-templates")
# Placeholder key for the proxy provider; the host proxy drops it and adds the real credential.
PROXY_API_KEY = "host-proxy-adds-the-credential"
# Compat a proxy base URL needs per provider. openai (Sol): with Sign in with ChatGPT, Pi sends no
# configuration_update items and no max_output_tokens (api/openai-responses.js isChatGPTSignIn); a
# proxy base URL hides the sign-in, so models.json turns both off and model_proxy.py strips the other
# sign-in-rejected fields. opencode-go: the catalog sets every URL-detected compat field explicitly
# (api/openai-completions.js detectCompat), so a proxy URL changes nothing.
PROXY_COMPAT = {"openai": {"supportsMidConvoEffort": False, "supportsMaxOutputTokens": False}}


def pi_agent_dir(home: Path) -> Path:
    return home / ".pi" / "agent"  # where install.sh --clients pi puts Memory Bank under HOME


def arm_env(home: Path, base: dict | None = None, credential: bool = True,
            backend: str = "claude") -> dict:  # fmt: skip
    """Minimal explicit environment; no host variable but PATH (and the Claude key if asked)."""
    host = os.environ if base is None else base
    env = {"PATH": host.get("PATH", "/usr/bin:/bin"), "HOME": str(home)}
    if backend == "pi":
        env["PI_CODING_AGENT_DIR"] = str(pi_agent_dir(home))
        env["PI_OFFLINE"] = "1"  # no startup requests to pi.dev: the sandbox reaches only the proxy
        if host.get("NODE_PATH"):  # the image's Pi peers (typebox …) for the pinned Tintin package
            env["NODE_PATH"] = host["NODE_PATH"]
        return env
    env["CLAUDE_CONFIG_DIR"] = str(home / ".claude")
    if credential and host.get(CLAUDE_KEY):
        env[CLAUDE_KEY] = host[CLAUDE_KEY]
    return env


def claude_command(prompt: str, model: str, budget_usd: float, bash_allow: list[str]) -> list[str]:
    """`claude -p` with an explicit tool allowlist; Bash only for the task's declared prefixes."""
    tools = [*CLAUDE_TOOLS, *(f"Bash({prefix}:*)" for prefix in bash_allow)]
    return ["claude", "-p", prompt, "--output-format", "json", "--model", model,
            "--max-budget-usd", str(budget_usd), "--allowedTools", ",".join(tools)]  # fmt: skip


def pi_command(arm: str, home: Path, provider: str, model: str, thinking: str,
               session_dir: Path) -> list[str]:  # fmt: skip
    """`pi --mode json -p` (prompt on stdin) with a tool allowlist; the `none` arm loads nothing extra."""
    tools = [*PI_TOOLS, *(() if arm == "none" else PI_MB_TOOLS)]
    return ["pi", "--mode", "json", "-p", "--agent-dir", str(pi_agent_dir(home)),
            "--provider", provider, "--model", model, "--thinking", thinking,
            "--tools", ",".join(tools), "--session-dir", str(session_dir), "--no-mcp",
            *(PI_BARE if arm == "none" else ())]  # fmt: skip


def write_proxy_models(home: Path, provider: str, model: str, base_url: str) -> Path:
    """Point `provider` at the model proxy in the arm's models.json; no credential is written."""
    path = pi_agent_dir(home) / "models.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    config = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    entry = {"baseUrl": base_url, "apiKey": PROXY_API_KEY}
    if provider in PROXY_COMPAT:
        entry["modelOverrides"] = {model: {"compat": dict(PROXY_COMPAT[provider])}}
    config.setdefault("providers", {})[provider] = entry
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def _usage_module():
    here = Path(__file__).resolve().parent
    for candidate in (
        here / "mb_team_ext_usage.py",
        here.parents[1] / "scripts" / "mb_team_ext_usage.py",
    ):
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location("mb_team_ext_usage", candidate)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise FileNotFoundError("mb_team_ext_usage.py not found next to the runner or in scripts/")


def parse_report(backend: str, stdout: str) -> dict:
    """{cost_usd, tokens, turns, is_error} from the agent's stdout."""
    if backend == "claude":
        try:
            report = json.loads(stdout or "{}")
        except ValueError:
            return {"cost_usd": None, "tokens": None, "turns": None, "is_error": True}
        usage = report.get("usage") or {}
        tokens = sum(v for v in usage.values() if isinstance(v, int)) or None
        return {"cost_usd": report.get("total_cost_usd"), "tokens": tokens,
                "turns": report.get("num_turns"), "is_error": bool(report.get("is_error"))}  # fmt: skip
    ext = _usage_module()
    usage = ext.parse(stdout or "")
    events = [e for e in ext._events(stdout or "") if e.get("type") == "message_end"]
    turns = sum(1 for e in events if (e.get("message") or {}).get("role") == "assistant")
    return {"cost_usd": usage and usage["cost_usd"], "tokens": usage and usage["tokens"],
            "turns": turns or None, "is_error": usage is None or not ext.final_text(stdout)}  # fmt: skip
