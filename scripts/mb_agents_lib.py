"""Shared plumbing for the skill-side agents-board scripts (`mb-agents.sh`, `mb-inbox.sh`).

The board, its render and the inbox belong to the Hermes **agents-board plugin**. These scripts
must never reimplement that storage: they locate the installed plugin and import its own modules
(`registry`, `scrub`, `inbox`, `peek`, `frame`) as one synthetic package, then call the same
`Board` / `Inbox` / `Peeker` the Hermes hooks and tools use.

Why a synthetic package instead of `sys.path.insert`: the plugin modules import each other
relatively (`from .scrub import clean`), so a flat import would fail. The package `__init__` is
deliberately **not** executed — an external CLI needs the storage modules only, and the hooks
module is the one that reaches into the Hermes core.

Runtime dependency (documented in `references/coordination.md`): the plugin directory must exist.
Resolution order — `$AGENTS_BOARD_PLUGIN_DIR`, `$HERMES_HOME/plugins/agents-board`,
`~/.hermes/plugins/agents-board`, the deployed live plugin directory. A missing or broken plugin
is exit code 3 with a clear message, never a fallback implementation.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import types
from collections.abc import Iterable
from pathlib import Path

EXIT_PLUGIN = 3

# The surface these scripts call. An old plugin may import cleanly and still lack it; the
# first mutating command would then die with an AttributeError traceback. Check at load time
# and report a dependency error (exit 3) naming the missing symbol and the supported release.
REQUIRED_API = {
    "registry": ("Board.external_session", "Board.start_session", "Board.finish_session",
                 "STATUSES", "STOP_STATUSES"),
}
REQUIRED_TURN_DELIVERY = ("TurnDelivery.stage", "TurnDelivery.request", "TurnDelivery.received")
PLUGIN_HINT = ("install the current agents-board plugin release from fockus/hermes-workbench "
               "(the reviewed snapshot with Board.external_session and turn_delivery)")


class PluginMissing(RuntimeError):
    """The agents-board plugin is absent or incomplete; the caller reports it and exits 3."""


def _resolve(module: types.ModuleType, dotted: str):
    value = module
    for part in dotted.split("."):
        value = getattr(value, part, None)
        if value is None:
            return None
    return value


def _require(plugin: Path, loaded: dict[str, types.ModuleType], required: dict[str, tuple[str, ...]]) -> None:
    missing = []
    for name, paths in required.items():
        module = loaded.get(name)
        if module is None:
            continue
        missing.extend("%s.%s" % (name, path) for path in paths if _resolve(module, path) is None)
    if missing:
        raise PluginMissing("the agents-board plugin at %s is too old: it lacks %s; %s"
                            % (plugin, ", ".join(missing), PLUGIN_HINT))


def plugin_dir() -> Path:
    """The plugin package directory an external client should import (may not exist)."""
    override = os.environ.get("AGENTS_BOARD_PLUGIN_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    candidates = []
    hermes_home = os.environ.get("HERMES_HOME", "").strip()
    if hermes_home:
        candidates.append(Path(hermes_home).expanduser() / "plugins" / "agents-board")
    candidates.append(Path.home() / ".hermes" / "plugins" / "agents-board")
    candidates.append(Path.home() / ".local" / "share" / "hermes-mac-plugins"
                      / "hermes-plugins-live" / "agents-board" / "plugin")
    for candidate in candidates:
        if (candidate / "registry.py").is_file():
            return candidate
    return candidates[-1]


def load_modules(plugin: Path, names: Iterable[str]) -> dict[str, types.ModuleType]:
    """Import ``names`` from the plugin as one synthetic package; raise ``PluginMissing``."""
    if not (plugin / "registry.py").is_file():
        raise PluginMissing(
            "the agents-board plugin was not found at %s; install the plugin or set "
            "AGENTS_BOARD_PLUGIN_DIR to its directory" % plugin)
    package_name = "_mb_agents_board"
    package = types.ModuleType(package_name)
    package.__path__ = [str(plugin)]
    sys.modules[package_name] = package
    loaded: dict[str, types.ModuleType] = {}
    for name in names:
        source = plugin / ("%s.py" % name)
        if not source.is_file():
            raise PluginMissing("the agents-board plugin at %s is incomplete (%s.py is missing)"
                                % (plugin, name))
        spec = importlib.util.spec_from_file_location("%s.%s" % (package_name, name), str(source))
        if spec is None or spec.loader is None:
            raise PluginMissing("the agents-board plugin at %s is incomplete (%s.py cannot be "
                                "loaded as a module)" % (plugin, name))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as error:  # noqa: BLE001 - a broken install is a clear exit 3
            raise PluginMissing("the agents-board plugin at %s could not be loaded: %s"
                                % (plugin, error)) from error
        loaded[name] = module
    _require(plugin, loaded, REQUIRED_API)
    if "registry" in loaded and "turn_delivery" not in loaded:
        # The turn receipt is part of the contract the reviewed release ships; an older plugin
        # has no turn_delivery.py at all, so name that too instead of failing on first use.
        try:
            loaded["turn_delivery"] = load_modules(plugin, ("turn_delivery",))["turn_delivery"]
        except PluginMissing as error:
            raise PluginMissing("the agents-board plugin at %s is too old: it lacks turn_delivery "
                                "(%s); %s" % (plugin, error, PLUGIN_HINT)) from error
        _require(plugin, loaded, {"turn_delivery": REQUIRED_TURN_DELIVERY})
    return loaded


def hermes_home() -> Path:
    """The Hermes home that owns the board (``$HERMES_HOME``, else ``~/.hermes``)."""
    return Path(os.environ.get("HERMES_HOME", "").strip() or (Path.home() / ".hermes")).expanduser()


def board_root(registry: types.ModuleType, agents_dir: str = "", mb: str = "") -> Path:
    """The agents directory to use: explicit ``--agents-dir``, ``--mb <bank>``, ``$MB_AGENTS_DIR``,
    then the plugin's own default root under the Hermes home."""
    if agents_dir:
        return Path(agents_dir).expanduser()
    if mb:
        return Path(mb).expanduser() / "agents"
    override = os.environ.get("MB_AGENTS_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return registry.default_root(hermes_home())
