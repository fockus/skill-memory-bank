"""The skill's external-client scripts must fail clearly on an older agents-board plugin.

A plugin that imports but predates the API the scripts call used to fail later with an
``AttributeError`` traceback from the first mutating command. The loader now checks the
required surface at load time and reports a dependency error (exit 3), never a traceback.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
LIB_PATH = REPO_ROOT / "scripts" / "mb_agents_lib.py"
AGENTS = REPO_ROOT / "scripts" / "mb-agents.sh"
INBOX = REPO_ROOT / "scripts" / "mb-inbox.sh"


def load_lib():
    spec = importlib.util.spec_from_file_location("mb_agents_lib_compat", LIB_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def older_plugin(root: Path) -> Path:
    """A plugin whose modules import cleanly but predate Board.external_session/turn_delivery."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "registry.py").write_text(
        "class Board:\n"
        "    def __init__(self, root):\n"
        "        self.root = root\n"
        "    def read(self):\n"
        "        return {'agents': {}}\n", encoding="utf-8")
    (root / "scrub.py").write_text("def clean(value, limit=None):\n    return str(value or '')[:limit]\n",
                                   encoding="utf-8")
    (root / "peek.py").write_text("class Peeker:\n    pass\n", encoding="utf-8")
    (root / "frame.py").write_text("def messages(records, remaining=0, skipped=0):\n    return None\n",
                                   encoding="utf-8")
    (root / "inbox.py").write_text("class Inbox:\n    pass\n", encoding="utf-8")
    return root


def test_the_loader_names_the_missing_api_instead_of_an_attribute_error(tmp_path):
    lib = load_lib()
    plugin = older_plugin(tmp_path / "old-plugin")
    with pytest.raises(lib.PluginMissing) as caught:
        lib.load_modules(plugin, ("scrub", "registry", "peek", "frame"))
    message = str(caught.value)
    assert "too old" in message
    assert "external_session" in message
    assert "hermes-workbench" in message


def live_plugin_available() -> bool:
    """The positive contract needs a real installed plugin, not a fixture.

    CI runners have no agents-board plugin until the job that installs the pinned
    release lands (owner approval pending); skip there instead of failing.
    """
    return (load_lib().plugin_dir() / "registry.py").is_file()


@pytest.mark.skipif(
    not live_plugin_available(),
    reason=(
        "live plugin not installed — set AGENTS_BOARD_PLUGIN_DIR or run in the environment "
        "with the agents-board plugin; the CI job that installs the pinned plugin is pending "
        "owner approval"
    ),
)
def test_the_loader_accepts_the_current_plugin():
    lib = load_lib()
    loaded = lib.load_modules(lib.plugin_dir(), ("scrub", "registry", "peek", "frame"))
    assert "turn_delivery" in loaded
    assert hasattr(loaded["registry"].Board, "external_session")


def run_script(script: Path, plugin: Path, home: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "AGENTS_BOARD_PLUGIN_DIR": str(plugin), "HERMES_HOME": str(home)}
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True,
                          env=env, timeout=30)


def test_mb_agents_exits_3_with_the_hint_for_an_older_plugin(tmp_path):
    plugin = older_plugin(tmp_path / "old-plugin")
    result = run_script(AGENTS, plugin, tmp_path / "home", "status")
    assert result.returncode == 3, (result.stdout, result.stderr)
    assert "external_session" in result.stderr
    assert "Traceback" not in result.stderr


def test_mb_inbox_reports_the_missing_plugin_package_without_a_traceback(tmp_path):
    # mb-inbox imports the package entry point directly; an old plugin misses newer submodules
    # there too. It must still be a clear failure, never an uncaught import traceback.
    plugin = tmp_path / "broken-plugin"
    plugin.mkdir()
    (plugin / "__init__.py").write_text("from .registry import Board\n", encoding="utf-8")
    (plugin / "registry.py").write_text("class Board:\n    pass\n", encoding="utf-8")
    result = run_script(INBOX, plugin, tmp_path / "home", "read", "someone")
    assert result.returncode != 0
    assert "Traceback" not in result.stderr
