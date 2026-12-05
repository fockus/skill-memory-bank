"""Exercise detached rollback through the real standalone and full uninstall commands."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from test_pi_native_install import (
    agent_dir,
    box,  # noqa: F401 - pytest fixture
    full_pi_install,
    full_pi_uninstall,
    pi_sh,
    stop_tintin_writer,  # noqa: F401 - pytest fixture
)

InterruptedDetach = tuple[Path, Path, Path, dict[str, object], Path, tuple[Path, Path], Path, Path]


@pytest.fixture
def interrupted_detach(
    box: tuple[Path, Path],  # noqa: F811 - pytest fixture
    stop_tintin_writer: Callable[[str], dict[str, str]],  # noqa: F811 - pytest fixture
    request: pytest.FixtureRequest,
) -> InterruptedDetach:
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    rollback = agent / ".mb-pi-preimages"
    native = (agent / ".mb-pi-native-owned.json", agent / ".mb-global-extensions-manifest.json")
    user = {"theme": "original", "packages": ["npm:foreign"], "skills": ["~/foreign"]}
    settings.write_text(json.dumps(user))
    full_pi_install(home, project, native=True)
    before = settings.read_bytes(), settings.stat().st_ino
    native_bytes = [leaf.read_bytes() for leaf in native]
    existing = set(rollback.iterdir())
    foreign = rollback / "settings-foreign0"
    foreign.mkdir(mode=0o700)
    (foreign / "witness").write_bytes(b"not ours")

    phase = getattr(request, "param", "before")
    boundary = f"detached-receipt-{phase}"
    failed = pi_sh(home, project, "uninstall-global-extensions", extra={
        **stop_tintin_writer(boundary), "TEST_SETTINGS_ACTION": "remove",
    })
    assert failed.returncode != 0 and f"stopped settings writer {boundary}" in failed.stderr
    assert (settings.read_bytes(), settings.stat().st_ino) == before
    assert [leaf.read_bytes() for leaf in native] == native_bytes
    assert (rollback / "detached-settings.json").exists() == (phase == "after")
    new = set(rollback.iterdir()) - existing - {foreign}
    staged, = (leaf for leaf in new if leaf.is_dir())
    candidate = staged / "candidate"
    assert candidate.samefile(staged / "witness")
    assert json.loads(candidate.read_bytes())["theme"] == user["theme"]
    return home, project, settings, user, rollback, native, staged, foreign


@pytest.mark.parametrize("interrupted_detach,recovery", [
    ("before", "full"), ("before", "standalone"), ("after", "full"),
    ("before", "replacement"),
], indirect=["interrupted_detach"], ids=[
    "before-full", "before-standalone-retry", "after-full", "same-name-foreign-candidate",
])
def test_abrupt_detached_receipt_recovery(interrupted_detach: InterruptedDetach, recovery: str) -> None:
    home, project, settings, user, rollback, native, staged, foreign = interrupted_detach
    replacement = staged / "candidate"
    if recovery == "replacement":
        replacement.unlink()
        replacement.write_bytes(b"foreign same-name leaf")
        replacement_inode = replacement.stat().st_ino
    if recovery == "standalone":
        standalone = pi_sh(home, project, "uninstall-global-extensions")
        assert standalone.returncode == 0, standalone.stderr + standalone.stdout
        assert not any(leaf.exists() for leaf in native)
        assert json.loads(settings.read_bytes()) == {
            **user, "skills": ["~/.pi/agent/skills/memory-bank", *user["skills"]],
        }
        assert not staged.exists()

    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert not (home / "installed-manifest.json").exists()
    assert not any(leaf.exists() for leaf in native)
    assert json.loads(settings.read_bytes()) == user
    assert not (staged / "witness").exists()
    expected = {foreign}
    if recovery == "replacement":
        assert replacement.read_bytes() == b"foreign same-name leaf"
        assert replacement.stat().st_ino == replacement_inode
        assert set(staged.iterdir()) == {replacement}
        expected.add(staged)
    assert set(rollback.iterdir()) == expected
    assert (foreign / "witness").read_bytes() == b"not ours"


def test_pending_detached_staging_cannot_authorize_full_settings_edit(
    interrupted_detach: InterruptedDetach,
) -> None:
    home, project, settings, _, rollback, native, staged, foreign = interrupted_detach
    # Even inode equality is not enough until the receipt itself is published.
    (staged / "candidate").replace(settings)
    for leaf in native:
        leaf.unlink()
    before = settings.read_bytes(), settings.stat().st_ino
    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert (settings.read_bytes(), settings.stat().st_ino) == before
    # This setup intentionally removes the native ledger independently; its
    # former witness is unrecorded and must not be swept either.
    remaining = set(rollback.iterdir()) - {foreign}
    assert len(remaining) == 1 and next(iter(remaining)).is_dir()
    assert not staged.exists()
