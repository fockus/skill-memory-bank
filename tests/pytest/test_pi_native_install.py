"""Stage 5: owned opt-in Pi installation and the managed mb-pi entrypoint.

Every install runs against a temporary HOME (with spaces); the real ~/.pi is never
touched. Runtime tests use the installed public Pi SDK and a sandbox Tintin 0.26.3.
"""

import hashlib
import json
import os
import pty
import select
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PI_SH = ROOT / "adapters/pi.sh"
HELPERS = sorted(p.name for p in (ROOT / "adapters").glob("pi_native_*.mjs"))
TINTIN_VERSION = "0.26.3"
TINTIN = f"npm:@tintinweb/pi-subagents@{TINTIN_VERSION}"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(base):
    base = Path(base)
    out = {}
    for path in sorted(base.rglob("*")):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            if path.name == ".mb-global-extensions-manifest.json":
                manifest = json.loads(data)
                manifest.pop("installed_at", None)
                data = json.dumps(manifest, sort_keys=True).encode()
            out[str(path.relative_to(base))] = hashlib.sha256(data).hexdigest()
    return out


@pytest.fixture
def box(tmp_path):
    home = tmp_path / "home with space"
    project = tmp_path / "project dir"
    project.mkdir(parents=True)
    (home / ".pi" / "agent").mkdir(parents=True)
    return home, project


def agent_dir(home):
    return home / ".pi" / "agent"


def env_for(home, extra=None):
    env = {**os.environ, "HOME": str(home), "PI_OFFLINE": "1", "MB_UPDATE_CHECK": "off"}
    for name in [
        "CODEX_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "PI_CODING_AGENT_DIR",
        "PI_SUBAGENT_CHILD",
        "PI_SUBAGENTS_HERDR_BRIDGE",
        "MB_PATH",
        "MB_PI_NICO_ROOT",
        "MB_PI_TINTIN_ROOT",
    ]:
        env.pop(name, None)
    env.update(extra or {})
    return env


def pi_sh(home, project, action="install-global-extensions", extra=None):
    return subprocess.run(
        ["bash", str(PI_SH), action, str(project)],
        env=env_for(home, extra),
        text=True,
        capture_output=True,
        timeout=180,
    )


def install(home, project, extra=None):
    proc = pi_sh(home, project, extra=extra)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return json.loads((agent_dir(home) / ".mb-global-extensions-manifest.json").read_text())


def ledger(home):
    return json.loads((agent_dir(home) / ".mb-pi-native-owned.json").read_text())


# ── installer: ownership, idempotency, removal, rollback ──────────────────────


def test_install_twice_produces_identical_owned_output(box):
    home, project = box
    install(home, project)
    first = snapshot(home)
    install(home, project)
    assert snapshot(home) == first


def test_install_records_owned_hashes_provenance_and_default_backend(box):
    home, project = box
    manifest = install(home, project)
    owned = ledger(home)["files"]
    assert owned, "ownership ledger lists nothing"
    for path, record in owned.items():
        assert Path(path).is_file(), path
        assert record["sha256"] == sha(path), path
    native = manifest["native"]
    assert native["default_backend"] == "tintin"
    assert native["tintin_package"] == TINTIN
    assert native["skill_dir"] == str(ROOT)
    assert native["entrypoint"] == str(agent_dir(home) / "bin" / "mb-pi")
    assert manifest["managed_entrypoint"] is True
    assert manifest["install_state"] == "complete"


def test_all_native_helpers_are_installed_and_their_imports_resolve(box):
    home, project = box
    install(home, project)
    ext = agent_dir(home) / "extensions"
    for name in HELPERS:
        assert (ext / name).read_bytes() == (ROOT / "adapters" / name).read_bytes(), name
    script = "for (const f of process.argv.slice(1)) await import(new URL('file://' + f).href);"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, *[str(ext / n) for n in HELPERS]],
        env=env_for(home),
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr


def test_generated_templates_have_empty_project_root_and_resolvable_skill_imports(box):
    home, project = box
    install(home, project)
    ext = agent_dir(home) / "extensions"
    for name in ["memory-bank-session.ts", "memory-bank-graph-rag.ts", "memory-bank-subagent.ts"]:
        text = (ext / name).read_text()
        assert "_JSON__" not in text, name
        assert f"const SKILL_DIR = {json.dumps(str(ROOT))};" in text, name
    for name in ["memory-bank-session.ts", "memory-bank-graph-rag.ts"]:
        assert 'const PROJECT_ROOT = "";' in (ext / name).read_text(), name
    assert str(project) not in (ext / "memory-bank-session.ts").read_text()
    for rel in [
        "adapters/pi_native_graph.mjs",
        "adapters/pi_native_hooks.mjs",
        "adapters/pi_native_session.mjs",
        "adapters/pi_native_argv.py",
    ]:
        assert (ROOT / rel).is_file()
    sub = (ext / "memory-bank-subagent.ts").read_text()
    for imported in ["pi_native_commands.mjs", "pi_native_backend.mjs"]:
        assert f'from "./{imported}"' in sub and (ext / imported).is_file()


def test_managed_entrypoint_is_owned_executable_and_only_new_bin_file(box):
    home, project = box
    before = {p for p in home.rglob("*")}
    install(home, project)
    entry = agent_dir(home) / "bin" / "mb-pi"
    assert entry.is_file() and os.access(entry, os.X_OK)
    assert ledger(home)["files"][str(entry)]["sha256"] == sha(entry)
    created_bins = {p for p in home.rglob("*") if p not in before and p.parent.name == "bin"}
    assert created_bins == {entry, entry.with_name("mb-pi.mjs")}
    assert not list(home.rglob("pi")), "ordinary pi executable must not be created or replaced"


def test_install_leaves_shell_rc_path_and_ordinary_pi_untouched(box):
    home, project = box
    rc = {
        name: f"export PATH=/opt/x:$PATH # {name}\n" for name in [".zshrc", ".bashrc", ".profile"]
    }
    for name, text in rc.items():
        (home / name).write_text(text)
    install(home, project)
    for name, text in rc.items():
        assert (home / name).read_text() == text
    outside = {k for k in snapshot(home) if not k.startswith(".pi/agent/")}
    assert outside == set(rc)


def test_foreign_mb_pi_refuses_before_any_write(box):
    home, project = box
    foreign = agent_dir(home) / "bin" / "mb-pi"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("#!/bin/sh\necho mine\n")
    before = snapshot(home)
    proc = pi_sh(home, project)
    assert proc.returncode != 0
    assert "mb-pi" in proc.stderr and "refus" in proc.stderr.lower()
    assert snapshot(home) == before


def test_uninstall_removes_unchanged_owned_files_preserves_edits_restores_preimages(box):
    home, project = box
    ad = agent_dir(home)
    (ad / "extensions").mkdir(parents=True)
    (ad / "extensions" / "memory-bank-graph-rag.ts").write_text("// user's own graph extension\n")
    session = ad / "extensions" / "memory-bank-session.ts"
    session.write_text("// user's original session extension\n")
    (ad / "agents").mkdir()
    (ad / "agents" / "my-agent.md").write_text("---\nname: my-agent\n---\nmine\n")
    (ad / "settings.json").write_text(
        json.dumps({"theme": "dark", "packages": ["npm:pi-subagents"]})
    )
    original_settings = (ad / "settings.json").read_text()
    install(home, project)
    edited = ad / "agents" / "mb-reviewer.md"
    edited.write_text(edited.read_text() + "\nuser note\n")
    edited_text = edited.read_text()
    owned = ledger(home)["files"]
    session_backup = Path(owned[str(session)]["preimage"])
    missing = home / "missing target"
    session.unlink()
    session.symlink_to(missing)
    launcher = ad / "bin/mb-pi"
    identical = home / "my launcher"
    launcher.rename(identical)
    launcher.symlink_to(identical)
    proc = pi_sh(home, project, action="uninstall-global-extensions")
    assert proc.returncode == 0, proc.stderr
    assert (
        ad / "extensions" / "memory-bank-graph-rag.ts"
    ).read_text() == "// user's own graph extension\n"
    assert (ad / "agents" / "my-agent.md").read_text() == "---\nname: my-agent\n---\nmine\n"
    assert edited.read_text() == edited_text
    assert json.loads((ad / "settings.json").read_text()) == json.loads(original_settings)
    for path in owned:
        if path not in {str(p) for p in (edited, session, launcher, ad / "extensions/memory-bank-graph-rag.ts")}:
            assert not os.path.lexists(path), path
    assert session.is_symlink() and session.readlink() == missing
    assert session_backup.read_text() == "// user's original session extension\n"
    assert launcher.is_symlink() and launcher.readlink() == identical
    assert sha(identical) == owned[str(launcher)]["sha256"]
    assert not (ad / ".mb-global-extensions-manifest.json").exists()


def test_upgrade_refuses_unsafe_recorded_ancestor_and_stays_removable(box):
    home, project = box
    install(home, project)
    ad = agent_dir(home)
    shutil.rmtree(ad / "bin")
    (ad / "bin").write_text("not a directory")
    before = snapshot(ad)
    proc = pi_sh(home, project)
    assert proc.returncode != 0
    assert snapshot(ad) == before
    (ad / "bin").unlink()
    assert pi_sh(home, project, action="uninstall-global-extensions").returncode == 0
    assert not (ad / "extensions" / "pi_native_work.mjs").exists()


def test_upgrade_preserves_replacement_links_and_does_not_advertise_them(box):
    home, project = box
    extensions = agent_dir(home) / "extensions"
    extensions.mkdir()
    graph = extensions / "memory-bank-graph-rag.ts"
    graph.write_bytes(b"// original user extension\n")
    install(home, project)
    record = ledger(home)["files"]
    preimage = Path(record[str(graph)]["preimage"])
    graph.unlink()
    missing = home / "missing graph extension"
    graph.symlink_to(missing)
    session = extensions / "memory-bank-session.ts"
    identical = home / "my session extension.ts"
    session.rename(identical)
    session.symlink_to(identical)

    manifest = install(home, project)
    assert graph.is_symlink() and graph.readlink() == missing
    assert session.is_symlink() and session.readlink() == identical
    assert sha(identical) == record[str(session)]["sha256"]
    assert preimage.read_bytes() == b"// original user extension\n"
    assert ledger(home)["files"][str(graph)] == record[str(graph)]
    assert not manifest["graph_rag"] and not manifest["session_memory"]
    assert str(graph) not in manifest["files"] and str(session) not in manifest["files"]


def test_uninstall_restores_legacy_link_preimage_as_link(box):
    home, project = box
    graph = agent_dir(home) / "extensions/memory-bank-graph-rag.ts"
    graph.parent.mkdir()
    graph.write_bytes(b"// original user extension\n")
    install(home, project)
    # The legacy writer moved the foreign leaf itself, using this same ledger
    # entry for a regular file or a link. Emulate its saved link without modifying the ledger.
    preimage = Path(ledger(home)["files"][str(graph)]["preimage"])
    preimage.unlink()
    relative_target = Path("../../../my graph extension.ts")
    preimage.symlink_to(relative_target)
    target = home / "my graph extension.ts"
    target.write_bytes(b"// outside the agent directory\n")
    assert not preimage.exists()

    proc = pi_sh(home, project, action="uninstall-global-extensions")
    assert proc.returncode == 0, proc.stderr
    assert graph.is_symlink() and graph.readlink() == relative_target
    assert graph.resolve() == target and target.read_bytes() == b"// outside the agent directory\n"
    assert not preimage.is_symlink()


def test_upgrade_refuses_invalid_ledger_without_recreating_missing_asset(box):
    home, project = box
    install(home, project)
    ad = agent_dir(home)
    graph = ad / "extensions/memory-bank-graph-rag.ts"
    graph.unlink()
    record = ledger(home)
    record["files"][str(graph)]["sha256"] = "not a hash"
    (ad / ".mb-pi-native-owned.json").write_text(json.dumps(record))
    native_manifest = ad / ".mb-global-extensions-manifest.json"
    before = snapshot(ad), native_manifest.read_bytes()

    proc = pi_sh(home, project)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert (snapshot(ad), native_manifest.read_bytes()) == before
    assert not os.path.lexists(graph)


# ── settings: additive, non-clobbering, both packages ─────────────────────────


def test_settings_update_is_additive_and_preserves_custom_agent_and_mention_config(box):
    home, project = box
    ad = agent_dir(home)
    settings = {
        "theme": "dark",
        "defaultProvider": "example",
        "packages": ["npm:pi-subagents", {"source": "npm:foo", "extensions": []}],
        "skills": ["~/my-skill"],
    }
    (ad / "settings.json").write_text(json.dumps(settings))
    (project / ".pi").mkdir()
    (project / ".pi" / "subagents.json").write_text('{"agentMentions": true}')
    (ad / "agents").mkdir()
    (ad / "agents" / "custom.md").write_text("custom\n")
    install(home, project)
    install(home, project)
    after = json.loads((ad / "settings.json").read_text())
    assert after["packages"] == [*settings["packages"], {"source": TINTIN, "extensions": []}]
    assert {k: v for k, v in after.items() if k != "packages"} == {
        k: v for k, v in settings.items() if k != "packages"
    }
    assert (project / ".pi" / "subagents.json").read_text() == '{"agentMentions": true}'
    assert (ad / "agents" / "custom.md").read_text() == "custom\n"


def test_user_owned_tintin_entry_is_left_alone_and_survives_uninstall(box):
    home, project = box
    ad = agent_dir(home)
    (ad / "settings.json").write_text(json.dumps({"packages": ["npm:@tintinweb/pi-subagents"]}))
    manifest = install(home, project)
    assert json.loads((ad / "settings.json").read_text())["packages"] == [
        "npm:@tintinweb/pi-subagents"
    ]
    assert manifest["native"]["tintin_entry"] == "preexisting"
    assert pi_sh(home, project, action="uninstall-global-extensions").returncode == 0
    assert json.loads((ad / "settings.json").read_text())["packages"] == [
        "npm:@tintinweb/pi-subagents"
    ]


@pytest.mark.parametrize("edited", [False, True])
def test_upgrade_migrates_only_unchanged_owned_legacy_tintin_entry(box, edited):
    home, project = box
    ad = agent_dir(home)
    old = {
        "source": "npm:@tintinweb/pi-subagents@0.19.0",
        "extensions": [] if not edited else ["src/index.ts"],
    }
    foreign = {"source": "npm:foo", "extensions": []}
    settings = ad / "settings.json"
    settings.write_text(json.dumps({"theme": "dark", "packages": [old, foreign]}))
    settings.chmod(0o600)
    (ad / ".mb-pi-native-owned.json").write_text(
        json.dumps({"files": {}, "settings": {"tintin_entry": "added"}})
    )

    manifest = install(home, project)
    expected_entry = old if edited else {"source": TINTIN, "extensions": []}
    assert json.loads(settings.read_text()) == {"theme": "dark", "packages": [expected_entry, foreign]}
    assert settings.stat().st_mode & 0o777 == 0o600
    assert manifest["native"]["tintin_entry"] == ("preexisting" if edited else "added")
    first = snapshot(home)
    install(home, project)
    assert snapshot(home) == first

    assert pi_sh(home, project, action="uninstall-global-extensions").returncode == 0
    assert json.loads(settings.read_text()) == {
        "theme": "dark", "packages": [old, foreign] if edited else [foreign]
    }


def test_loader_refuses_wrong_tintin_version_before_import(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "name": "@tintinweb/pi-subagents", "version": f"{TINTIN_VERSION}-rc.1",
        "pi": {"extensions": ["entry.mjs"]},
    }))
    script = """
const { loadBackendFactory } = await import(process.argv[1]);
try { await loadBackendFactory(process.argv[2], process.argv[2]); }
catch (error) { console.log(error.message); }
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script,
         (ROOT / "adapters/pi_native_bootstrap.mjs").as_uri(), str(tmp_path)],
        text=True, capture_output=True, timeout=10, check=True,
    )
    assert f"requires Tintin {TINTIN_VERSION} exactly (found {TINTIN_VERSION}-rc.1)" in proc.stdout


@pytest.mark.parametrize("raw", ["{ not json", '{"theme": NaN}'], ids=["malformed", "non-JSON-number"])
def test_invalid_settings_refuse_without_overwrite(box: tuple[Path, Path], raw: str) -> None:
    home, project = box
    ad = agent_dir(home)
    (ad / "settings.json").write_text(raw)
    proc = pi_sh(home, project)
    assert proc.returncode != 0
    assert (ad / "settings.json").read_text() == raw


# ── full installer: legacy prompt handoff ──────────────────────────────────

PI_NATIVE_ALIASES = ("mb.md", "start.md", "work.md")


def full_pi_env(home):
    env = env_for(
        home,
        {
            "MB_MANIFEST_PATH": str(home / "installed-manifest.json"),
            "MB_SKIP_DEPS_CHECK": "1",
            "MB_AUTO_UPDATE": "off",
            "PYTHONPATH": str(ROOT),
        },
    )
    env.pop("MB_WITH_EXTENSIONS", None)
    env.pop("MB_PI_MODE", None)
    return env


def run_full_pi_install(
    home: Path, project: Path, *, native: bool | None = None, extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    flags = [] if native is None else [f"--with-extensions={'pi' if native else 'opencode'}"]
    return subprocess.run(
        [
            "bash", str(ROOT / "install.sh"), "--clients", "pi", "--language", "en",
            "--non-interactive", "--project-root", str(project), *flags,
        ],
        cwd=project,
        env={**full_pi_env(home), **(extra or {})},
        text=True,
        capture_output=True,
        timeout=180,
    )


def full_pi_install(
    home: Path, project: Path, *, native: bool | None = None, extra: dict[str, str] | None = None,
):
    proc = run_full_pi_install(home, project, native=native, extra=extra)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return json.loads((home / "installed-manifest.json").read_text())


def full_pi_uninstall(
    home: Path, project: Path, *, extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "uninstall.sh"), "--non-interactive"],
        cwd=project,
        env={**full_pi_env(home), **(extra or {})},
        text=True,
        capture_output=True,
        timeout=180,
    )


def assert_fallback_prompts(home, manifest):
    for name in PI_NATIVE_ALIASES:
        prompt = agent_dir(home) / "prompts" / name
        assert prompt.read_bytes() == (ROOT / "commands" / name).read_bytes()
        assert str(prompt) in manifest["files"]
        assert manifest["file_sha256"][str(prompt)] == sha(prompt)


@pytest.fixture
def stop_tintin_writer(tmp_path: Path) -> Callable[[str], dict[str, str]]:
    """Stop the real writer at os.replace, without a Python finally or shell rollback."""
    shim = tmp_path / "python with settings boundary"
    python = shlex.quote(sys.executable)
    shim.write_text(f"""#!/bin/bash
if [[ ${{ACTION:-}} != "${{TEST_SETTINGS_ACTION:-add}}" || $# != 0 ]]; then exec {python} "$@"; fi
exec {python} -c '
import os, sys
replace, fsync = os.replace, os.fsync
boundary = os.environ["TEST_SETTINGS_BOUNDARY"]
published = False

def replace_live() -> None:
    from pathlib import Path
    path = Path(os.environ["SETTINGS_FILE"])
    replacement = path.with_suffix(".user")
    replacement.write_bytes(path.read_bytes())
    replace(replacement, path)
    print("installed independent settings inode", file=sys.stderr, flush=True)

def stop(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
    global published
    if boundary.startswith("detached-receipt-"):
        if os.path.basename(dst) == "detached-settings.json":
            if boundary == "detached-receipt-after":
                replace(src, dst)
            print("stopped settings writer " + boundary, file=sys.stderr, flush=True)
            os._exit(79)
        return replace(src, dst)
    if boundary == "intent-error" and os.fspath(dst) == os.environ["LEDGER"]:
        print("injected intent persistence failure", file=sys.stderr, flush=True)
        raise OSError("ledger replacement refused")
    if boundary == "full-checkpoint":
        if os.fspath(dst) == os.environ["MB_PI_FULL_MANIFEST"]:
            print("stopped settings writer before full checkpoint", file=sys.stderr, flush=True)
            os._exit(79)
        return replace(src, dst)
    if boundary == "intent-error" or os.fspath(dst) != os.environ["SETTINGS_FILE"]:
        return replace(src, dst)
    if boundary == "write-error":
        raise OSError("injected settings replacement failure")
    if boundary in ("after", "replace-live", "checkpoint"):
        replace(src, dst)
    if boundary == "replace-live":
        replace_live()
        return
    if boundary == "checkpoint":
        published = True
        return
    print("stopped settings writer " + boundary, file=sys.stderr, flush=True)
    os._exit(79)

def checkpoint(fd: int) -> None:
    global published
    fsync(fd)
    if published:
        from pathlib import Path
        ledger = Path(os.environ["LEDGER"])
        if any(os.path.samestat(os.fstat(fd), tmp.stat()) for tmp in ledger.parent.glob("." + ledger.name + ".mbtmp-*")):
            published = False
            replace_live()

os.replace, os.fsync = stop, checkpoint
exec(compile(sys.stdin.read(), "<settings-writer>", "exec"))
'
""")
    shim.chmod(0o700)
    return lambda boundary: {"MB_PYTHON": str(shim), "TEST_SETTINGS_BOUNDARY": boundary}


def test_full_uninstall_after_abrupt_tintin_publication(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]],
):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    user_content = {"theme": "dark", "packages": ["npm:my-pi-tools"]}
    settings.write_text(json.dumps(user_content))
    settings.chmod(0o640)

    proc = run_full_pi_install(home, project, native=True, extra=stop_tintin_writer("after"))
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "stopped settings writer after" in proc.stderr
    record = json.loads((home / "installed-manifest.json").read_text())
    assert record["pi_global_extensions_owned"] and record["extensions_installed"] == []
    assert "Pi settings.json (memory-bank skill merged)" not in proc.stdout
    assert "Tintin publication is pending" in proc.stderr
    assert settings.stat().st_mode & 0o777 == 0o640
    live = json.loads(settings.read_text())
    assert live["packages"] == [*user_content["packages"], {"source": TINTIN, "extensions": []}]
    live["theme"] = user_content["theme"] = "edited after interruption"
    settings.write_text(json.dumps(live))

    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert json.loads(settings.read_text()) == user_content
    assert settings.stat().st_mode & 0o777 == 0o640
    assert not (agent / ".mb-pi-native-owned.json").exists()
    assert not list((agent / ".mb-pi-preimages").glob("settings-*"))
    install(home, project)
    assert pi_sh(home, project, "uninstall-global-extensions").returncode == 0
    assert json.loads(settings.read_text()) == user_content


@pytest.mark.parametrize("retry", [False, True], ids=["remove", "retry"])
def test_unpublished_tintin_intent_does_not_own_user_entry(box, stop_tintin_writer, retry):
    home, project = box
    settings = agent_dir(home) / "settings.json"
    before = b'{"theme": "keep this formatting", "packages": ["npm:foreign"]}\n'
    settings.write_bytes(before)
    settings.chmod(0o640)
    proc = pi_sh(home, project, extra=stop_tintin_writer("before"))
    assert proc.returncode != 0 and "stopped settings writer before" in proc.stderr
    assert settings.read_bytes() == before
    user_bytes = (f'{{"theme": "keep this formatting", "packages": '
                  f'["npm:foreign", {{"source": "{TINTIN}", "extensions": []}}]}}\n').encode()
    settings.write_bytes(user_bytes)
    if retry:
        install(home, project)
    proc = pi_sh(home, project, "uninstall-global-extensions")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert settings.read_bytes() == user_bytes
    assert not list((agent_dir(home) / ".mb-pi-preimages").glob("settings-*"))
    assert settings.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("proof", ["replacement-settings", "missing-witness", "linked-witness", "replacement-dir"])
def test_pending_tintin_requires_live_retained_publication_proof(box, stop_tintin_writer, proof):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    settings.write_bytes(b'{"theme": "unchanged"}\n')
    proc = pi_sh(home, project, extra=stop_tintin_writer("after"))
    assert proc.returncode != 0 and "stopped settings writer after" in proc.stderr
    live_bytes = settings.read_bytes()
    witness, = (agent / ".mb-pi-preimages").glob("settings-*/witness")
    if proof == "replacement-settings":
        replacement = settings.with_suffix(".replacement")
        replacement.write_bytes(live_bytes)
        replacement.replace(settings)
    elif proof == "replacement-dir":
        replacement = witness.parent.with_name("my-replacement")
        replacement.mkdir(mode=0o700)
        witness.unlink()
        witness.parent.rmdir()
        replacement.rename(witness.parent)
    else:
        witness.unlink()
        if proof == "linked-witness":
            witness.symlink_to(settings)

    proc = pi_sh(home, project, "uninstall-global-extensions")
    if proof == "linked-witness":
        assert proc.returncode != 0 and "unsafe Tintin publication leaf" in proc.stderr
        assert witness.is_symlink() and witness.readlink() == settings
    else:
        assert proc.returncode == 0, proc.stderr + proc.stdout
        assert not witness.exists()
        if proof == "replacement-dir":
            assert witness.parent.is_dir()
    assert settings.read_bytes() == live_bytes


@pytest.mark.parametrize("boundary, retry", [
    pytest.param("published", False, id="post-publish-remove"),
    pytest.param("checkpoint", False, id="pre-commit-remove"),
    pytest.param("checkpoint", True, id="pre-commit-retry"),
])
def test_live_replacement_before_tintin_ownership_commit_survives_removal(box, tmp_path, boundary, retry):
    home, project = box
    settings = agent_dir(home) / "settings.json"
    settings.write_bytes(b'{"theme": "original", "packages": ["npm:foreign"]}\n')
    settings.chmod(0o600)
    shim = tmp_path / "python with intervening settings writer"
    shim.write_text("#!/bin/bash\n" + f"""
if [[ ${{ACTION:-}} != add || $# != 0 ]]; then exec {shlex.quote(sys.executable)} "$@"; fi
exec {shlex.quote(sys.executable)} -c '
import json, os, sys
from pathlib import Path
replace, fsync = os.replace, os.fsync
live = Path(os.environ["SETTINGS_FILE"])
ledger = Path(os.environ["LEDGER"])
boundary = os.environ["TEST_SETTINGS_BOUNDARY"]
published = False

def interleave():
    record = json.loads(ledger.read_bytes())["settings"]
    witness = Path(os.environ["ROLLBACK"]) / record["tintin_witness"]["dir"] / "witness"
    assert witness.samefile(live) and not witness.with_name("candidate").exists()
    assert "tintin_pending" in record
    data = json.loads(live.read_bytes())
    data["theme"] = "independently replaced"
    replacement = live.with_suffix(".user-edit")
    replacement.write_text(json.dumps(data, separators=(",", ":")) + "\\n")
    replacement.chmod(0o640)
    replace(replacement, live)
    assert not witness.samefile(live)
    print("installed independent settings inode", file=sys.stderr, flush=True)

def on_replace(src, dst):
    global published
    replace(src, dst)
    if Path(dst) == live:
        published = True
        if boundary == "published":
            interleave()

def on_fsync(fd):
    global published
    fsync(fd)
    if boundary == "checkpoint" and published and any(
        os.path.samestat(os.fstat(fd), tmp.stat())
        for tmp in ledger.parent.glob("." + ledger.name + ".mbtmp-*")
    ):
        interleave()
        published = False

os.replace, os.fsync = on_replace, on_fsync
exec(compile(sys.stdin.read(), "<settings-writer>", "exec"))
'
""")
    shim.chmod(0o700)
    proc = pi_sh(home, project, extra={"MB_PYTHON": str(shim), "TEST_SETTINGS_BOUNDARY": boundary})
    assert "installed independent settings inode" in proc.stderr, proc.stderr + proc.stdout
    user_bytes = (f'{{"theme":"independently replaced","packages":["npm:foreign",'
                  f'{{"source":"{TINTIN}","extensions":[]}}]}}\n').encode()
    inode = settings.stat().st_ino
    assert settings.read_bytes() == user_bytes
    if retry:
        install(home, project)
    removed = pi_sh(home, project, "uninstall-global-extensions")
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert settings.read_bytes() == user_bytes, (proc.returncode, proc.stderr)
    assert settings.stat().st_ino == inode and settings.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("recovery, boundary, retry", [
    pytest.param(False, "rename", False, id="apply-final-rename-remove"),
    pytest.param(True, "rename", True, id="recovery-final-rename-retry"),
    pytest.param(False, "sync", True, id="apply-post-rename-pre-sync-retry"),
])
def test_late_ledger_commit_never_owns_independent_settings(
    box: tuple[Path, Path], tmp_path: Path, stop_tintin_writer: Callable[[str], dict[str, str]],
    recovery: bool, boundary: str, retry: bool,
):
    home, project = box
    settings = agent_dir(home) / "settings.json"
    settings.write_text('{"theme":"original","packages":["npm:user-package"]}\n')
    if recovery:
        interrupted = pi_sh(home, project, extra=stop_tintin_writer("after"))
        assert interrupted.returncode != 0 and "stopped settings writer after" in interrupted.stderr
    shim = tmp_path / "python with final ownership boundary"
    python = shlex.quote(sys.executable)
    shim.write_text(f'''#!/bin/bash
if [[ ${{ACTION:-}} != add || $# != 0 ]]; then exec {python} "$@"; fi
exec {python} -c "$(cat <<'INJECT'
import json, os, stat, subprocess, sys
from pathlib import Path
replace, fsync = os.replace, os.fsync
live = Path(os.environ["SETTINGS_FILE"])
ledger = Path(os.environ["LEDGER"])
boundary = os.environ["TEST_SETTINGS_BOUNDARY"]
armed = injected = False

def interleave() -> None:
    global injected
    subprocess.run([sys.executable, "-c", """
import json, sys
from pathlib import Path
live = Path(sys.argv[1])
replacement = live.with_suffix('.user-edit')
data = json.loads(live.read_bytes())
data['theme'] = 'independently replaced'
replacement.write_text(json.dumps(data, separators=(',', ':')) + chr(10))
replacement.chmod(0o640)
assert not replacement.samefile(live)
replacement.replace(live)
""", str(live)], check=True)
    injected = True
    print("independent replacement at " + boundary, file=sys.stderr, flush=True)

def on_replace(src: str, dst: str) -> None:
    global armed
    if Path(dst) == ledger and not injected:
        final = json.loads(Path(src).read_bytes())["settings"]
        if final.get("tintin_entry") == "added" and "tintin_pending" not in final:
            if boundary == "rename":
                interleave()
            else:
                armed = True
    replace(src, dst)

def on_fsync(fd: int) -> None:
    if armed and not injected and stat.S_ISDIR(os.fstat(fd).st_mode):
        assert os.path.samestat(os.fstat(fd), ledger.parent.stat())
        assert "tintin_pending" not in json.loads(ledger.read_bytes())["settings"]
        interleave()
    fsync(fd)

os.replace, os.fsync = on_replace, on_fsync
exec(compile(sys.stdin.read(), "<settings-writer>", "exec"))
INJECT
)"
''')
    shim.chmod(0o700)
    proc = pi_sh(home, project, extra={"MB_PYTHON": str(shim), "TEST_SETTINGS_BOUNDARY": boundary})
    assert f"independent replacement at {boundary}" in proc.stderr, proc.stderr + proc.stdout
    user_bytes = (f'{{"theme":"independently replaced","packages":["npm:user-package",'
                  f'{{"source":"{TINTIN}","extensions":[]}}]}}\n').encode()
    inode = settings.stat().st_ino

    def assert_user_leaf() -> None:
        assert settings.read_bytes() == user_bytes
        assert settings.stat().st_ino == inode and settings.stat().st_mode & 0o777 == 0o640
        assert {"source": TINTIN, "extensions": []} in json.loads(settings.read_bytes())["packages"]

    assert_user_leaf()
    diagnostics = proc.stderr
    if retry:
        repeated = pi_sh(home, project)
        assert repeated.returncode == 0, repeated.stderr + repeated.stdout
        diagnostics += repeated.stderr
        assert_user_leaf()
    removed = pi_sh(home, project, "uninstall-global-extensions")
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert_user_leaf()
    assert "disowning" in diagnostics + removed.stderr
    assert not list((agent_dir(home) / ".mb-pi-preimages").glob("settings-*"))


@pytest.mark.parametrize("edit", ["atomic-replacement", "missing-proof", "in-place"])
def test_committed_tintin_cleanup_depends_on_live_proof(box: tuple[Path, Path], edit: str):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    settings.write_text('{"theme":"original","packages":["npm:foreign"]}\n')
    install(home, project)
    data = json.loads(settings.read_text())
    data["theme"] = "user edit"
    content = json.dumps(data, separators=(",", ":")).encode()
    if edit == "atomic-replacement":
        replacement = settings.with_suffix(".user-edit")
        replacement.write_bytes(content)
        replacement.chmod(0o640)
        replacement.replace(settings)
    else:
        settings.write_bytes(content)
        settings.chmod(0o640)
    if edit == "missing-proof":
        for witness in (agent / ".mb-pi-preimages").glob("settings-*/witness"):
            witness.unlink()
    inode = settings.stat().st_ino
    removed = pi_sh(home, project, "uninstall-global-extensions")
    assert removed.returncode == 0, removed.stderr + removed.stdout
    if edit == "in-place":
        assert json.loads(settings.read_bytes()) == {"theme": "user edit", "packages": ["npm:foreign"]}
    else:
        assert settings.read_bytes() == content
        assert settings.stat().st_ino == inode and "disowning" in removed.stderr
    assert settings.stat().st_mode & 0o777 == 0o640
    assert not list((agent / ".mb-pi-preimages").glob("settings-*"))


@pytest.mark.parametrize("fail_write", [False, True], ids=["clean", "write-error-retry"])
def test_full_uninstall_after_standalone_native_uninstall(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]], fail_write: bool,
):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    full_record = home / "installed-manifest.json"
    skill = "~/.pi/agent/skills/memory-bank"
    user = {"theme": "dark", "packages": ["npm:foreign"], "skills": ["~/foreign"]}
    settings.write_text(json.dumps(user))
    full_pi_install(home, project, native=True)
    record_bytes = full_record.read_bytes()
    installed = json.loads(settings.read_text())
    assert installed["skills"] == [skill, *user["skills"]]
    assert installed["packages"] == [*user["packages"], {"source": TINTIN, "extensions": []}]
    assert (agent / "bin/mb-pi").is_file()

    standalone = pi_sh(home, project, "uninstall-global-extensions")
    assert standalone.returncode == 0, standalone.stderr + standalone.stdout
    assert json.loads(settings.read_text()) == {**user, "skills": [skill, *user["skills"]]}
    assert not (agent / ".mb-pi-native-owned.json").exists()
    assert not (agent / ".mb-global-extensions-manifest.json").exists()
    assert not (agent / "bin/mb-pi").exists()
    assert full_record.read_bytes() == record_bytes
    assert (agent / "skills/memory-bank/SKILL.md").is_file()

    if fail_write:
        settings_bytes = settings.read_bytes()
        failed = full_pi_uninstall(home, project, extra={
            **stop_tintin_writer("write-error"), "TEST_SETTINGS_ACTION": "remove-full",
        })
        assert failed.returncode != 0 and "injected settings replacement failure" in failed.stderr
        assert settings.read_bytes() == settings_bytes
        assert full_record.exists() and (agent / "skills/memory-bank/SKILL.md").is_file()

    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert json.loads(settings.read_text()) == user
    assert not full_record.exists()
    assert not (agent / "skills/memory-bank/SKILL.md").exists()
    assert not (agent / ".mb-pi-preimages").exists()


@pytest.mark.parametrize("boundary", ["before-standalone", "before-full-checkpoint"])
def test_detached_full_uninstall_preserves_independent_settings(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]], boundary: str,
):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    full_record = home / "installed-manifest.json"
    native_records = (agent / ".mb-pi-native-owned.json", agent / ".mb-global-extensions-manifest.json")
    skill = "~/.pi/agent/skills/memory-bank"
    user = {"theme": "original", "packages": ["npm:foreign"], "skills": ["~/foreign"]}
    settings.write_text(json.dumps(user))
    full_pi_install(home, project, native=True)
    full_bytes = full_record.read_bytes()
    installed = json.loads(settings.read_bytes())
    assert installed["skills"] == [skill, *user["skills"]]
    assert installed["packages"] == [*user["packages"], {"source": TINTIN, "extensions": []}]
    assert all(record.is_file() for record in native_records)

    replacement = settings.with_suffix(".user-edit")
    content = json.dumps({**installed, "theme": "user replacement"}, separators=(",", ":")).encode()
    replacement.write_bytes(content)
    replacement.chmod(0o640)
    inode = replacement.stat().st_ino

    def assert_replacement() -> None:
        assert settings.read_bytes() == content
        assert settings.stat().st_ino == inode and settings.stat().st_mode & 0o777 == 0o640

    if boundary == "before-standalone":
        replacement.replace(settings)
    standalone = pi_sh(home, project, "uninstall-global-extensions")
    assert standalone.returncode == 0, standalone.stderr + standalone.stdout
    assert not any(record.exists() for record in native_records)
    assert not (agent / "bin/mb-pi").exists()
    assert full_record.read_bytes() == full_bytes
    if boundary == "before-standalone":
        assert "disowning" in standalone.stderr
        assert_replacement()
    else:
        assert json.loads(settings.read_bytes()) == {**user, "skills": [skill, *user["skills"]]}
        detached_inode = settings.stat().st_ino
        failed = full_pi_uninstall(home, project, extra={
            **stop_tintin_writer("full-checkpoint"), "TEST_SETTINGS_ACTION": "remove-full",
        })
        assert failed.returncode != 0 and "stopped settings writer before full checkpoint" in failed.stderr
        assert full_record.read_bytes() == full_bytes
        assert json.loads(settings.read_bytes()) == user and settings.stat().st_ino != detached_inode
        replacement.replace(settings)

    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert not full_record.exists() and not any(record.exists() for record in native_records)
    assert not (agent / "skills/memory-bank/SKILL.md").exists()
    assert_replacement()
    assert not (agent / ".mb-pi-preimages").exists()


@pytest.mark.parametrize("replacement", [False, True], ids=["handled", "protected"])
def test_full_uninstall_retry_does_not_reopen_settings_after_native_cleanup(
    box: tuple[Path, Path], tmp_path: Path, replacement: bool,
):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    full_record = home / "installed-manifest.json"
    full_pi_install(home, project, native=True)
    user_leaf = settings.with_suffix(".user-edit")
    user = {**json.loads(settings.read_bytes()), "theme": "user"}
    user_bytes = json.dumps(user, separators=(",", ":")).encode()
    user_leaf.write_bytes(user_bytes)
    user_leaf.chmod(0o640)
    inode = user_leaf.stat().st_ino
    if replacement:
        user_leaf.replace(settings)

    shim = tmp_path / "python with full teardown boundary"
    shim.write_text(f'''#!/bin/bash
if [[ ${{1:-}} == */codex-native-hooks.py && ${{2:-}} == uninstall ]]; then
    echo 'injected failure after native cleanup' >&2
    exit 79
fi
exec {shlex.quote(sys.executable)} "$@"
''')
    shim.chmod(0o700)
    failed = full_pi_uninstall(home, project, extra={"MB_PYTHON": str(shim)})
    assert failed.returncode != 0 and "injected failure after native cleanup" in failed.stderr
    assert full_record.exists()
    assert not (agent / ".mb-pi-native-owned.json").exists()
    assert not (agent / ".mb-global-extensions-manifest.json").exists()
    if replacement:
        assert settings.read_bytes() == user_bytes and settings.stat().st_ino == inode
    else:
        assert "~/.pi/agent/skills/memory-bank" not in json.loads(settings.read_bytes()).get("skills", [])
        user_leaf.replace(settings)

    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert settings.read_bytes() == user_bytes
    assert settings.stat().st_ino == inode and settings.stat().st_mode & 0o777 == 0o640
    assert not full_record.exists()


@pytest.mark.parametrize("interrupted", [False, True], ids=["committed", "skill-rewrite-interrupted"])
def test_full_uninstall_keeps_replaced_tintin_settings_byte_identical(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]], interrupted: bool,
):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    full_pi_install(home, project, native=True)
    data = json.loads(settings.read_text())
    if interrupted:
        del data["skills"]
        settings.write_text(json.dumps(data))
        env = {**stop_tintin_writer("after"), "TEST_SETTINGS_ACTION": "skill-add"}
        attempt = run_full_pi_install(home, project, native=False, extra=env)
        assert attempt.returncode == 0 and "stopped settings writer after" in attempt.stderr
        data = json.loads(settings.read_text())
    assert "~/.pi/agent/skills/memory-bank" in data["skills"]
    data["theme"] = "external replacement"
    replacement = settings.with_suffix(".user-edit")
    content = json.dumps(data, separators=(",", ":")).encode()
    replacement.write_bytes(content)
    replacement.chmod(0o640)
    inode = replacement.stat().st_ino
    replacement.replace(settings)
    if interrupted:
        # A skip retry cannot resolve either witness to this independent leaf.
        attempt = run_full_pi_install(home, project, native=False)
        assert attempt.returncode == 0 and "disowning" in attempt.stderr
        assert settings.read_bytes() == content and settings.stat().st_ino == inode
    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0 and "disowning" in removed.stderr, removed.stderr + removed.stdout
    assert settings.read_bytes() == content
    assert settings.stat().st_ino == inode and settings.stat().st_mode & 0o777 == 0o640
    assert not list((agent / ".mb-pi-preimages").glob("settings-*"))


@pytest.mark.parametrize("upgrade", ["none", "skip", "before", "after"])
def test_full_skill_merge_preserves_tintin_proof(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]], upgrade: str,
):
    home, project = box
    agent = agent_dir(home)
    settings = agent / "settings.json"
    user = {"theme": "dark", "packages": ["npm:unrelated"], "skills": ["~/foreign"]}
    settings.write_text(json.dumps(user))
    settings.chmod(0o640)
    record = full_pi_install(home, project, native=True)
    assert record["extensions_installed"] == ["pi"]
    published = json.loads(settings.read_text())
    assert published["skills"] == ["~/.pi/agent/skills/memory-bank", *user["skills"]]
    assert published["packages"] == [*user["packages"], {"source": TINTIN, "extensions": []}]
    assert settings.stat().st_mode & 0o777 == 0o640

    if upgrade != "none":
        # Stock SDK-style in-place write makes the skip upgrade do real skill merge work.
        published["skills"] = user["skills"] = ["~/edited", "~/foreign"]
        settings.write_text(json.dumps(published))
        native_manifest = agent / ".mb-global-extensions-manifest.json"
        native_before = native_manifest.read_bytes()
        inode = settings.stat().st_ino
        if upgrade != "skip":
            env = {**stop_tintin_writer(upgrade), "TEST_SETTINGS_ACTION": "skill-add"}
            attempt = run_full_pi_install(home, project, native=False, extra=env)
            assert attempt.returncode == 0 and f"stopped settings writer {upgrade}" in attempt.stderr
            assert (settings.stat().st_ino == inode) == (upgrade == "before")
        record = full_pi_install(home, project, native=False)
        assert record["extensions_installed"] == [] and record["pi_global_extensions_owned"]
        assert native_manifest.read_bytes() == native_before
        assert settings.stat().st_ino != inode
        assert json.loads(settings.read_text()) == {
            **published, "skills": ["~/.pi/agent/skills/memory-bank", *user["skills"]],
        }

    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr + removed.stdout
    assert json.loads(settings.read_text()) == user
    assert settings.stat().st_mode & 0o777 == 0o640
    assert not list((agent / ".mb-pi-preimages").glob("settings-*"))


def test_tintin_is_not_published_if_intent_cannot_be_persisted(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]],
):
    home, project = box
    settings = agent_dir(home) / "settings.json"
    content = b'{"theme": "preserve this formatting"}\n'
    settings.write_bytes(content)
    proc = pi_sh(home, project, extra=stop_tintin_writer("intent-error"))
    assert settings.read_bytes() == content
    assert proc.returncode != 0 and "injected intent persistence failure" in proc.stderr


@pytest.mark.parametrize("boundary", ["before", "after"])
@pytest.mark.parametrize("retry", [False, True], ids=["remove", "retry"])
def test_legacy_tintin_interrupted_migration(
    box: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]], boundary: str, retry: bool,
):
    home, project = box
    agent = agent_dir(home)
    old = {"source": "npm:@tintinweb/pi-subagents@0.19.0", "extensions": []}
    new = {"source": TINTIN, "extensions": []}
    settings = agent / "settings.json"
    foreign = "npm:unrelated"
    settings.write_text(json.dumps({"theme": "dark", "packages": [old, foreign]}))
    settings.chmod(0o640)
    (agent / ".mb-pi-native-owned.json").write_text(
        json.dumps({"files": {}, "settings": {"tintin_entry": "added"}})
    )
    proc = pi_sh(home, project, extra=stop_tintin_writer(boundary))
    assert proc.returncode != 0 and f"stopped settings writer {boundary}" in proc.stderr
    live = json.loads(settings.read_text())
    assert live["packages"] == [old if boundary == "before" else new, foreign]
    live["theme"] = "edited after interruption"
    settings.write_text(json.dumps(live))
    if retry:
        install(home, project)
        assert json.loads(settings.read_text()) == {"theme": live["theme"], "packages": [new, foreign]}
    proc = pi_sh(home, project, "uninstall-global-extensions")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert json.loads(settings.read_text()) == {"theme": live["theme"], "packages": [foreign]}
    assert settings.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("native", [True, False], ids=["apply", "skip"])
@pytest.mark.parametrize("unsafe", ["missing-ledger", "invalid-intent", "link", "dangling-link"])
def test_full_upgrade_preserves_unsafe_pi_settings(box: tuple[Path, Path], native: bool, unsafe: str):
    home, project = box
    full_pi_install(home, project, native=True)
    agent = agent_dir(home)
    settings = agent / "settings.json"
    owned = agent / ".mb-pi-native-owned.json"
    # The outer writer has work to do if it ignores the native refusal.
    content = b'{"theme": "keep this formatting", "skills": ["~/foreign"]}\n'
    settings.write_bytes(content)
    target = home / "outside-agent.json"
    if unsafe == "missing-ledger":
        owned.unlink()
    elif unsafe == "invalid-intent":
        record = ledger(home)
        record["settings"]["tintin_pending"] = {"tintin_entry": "added", "tintin_source": "npm:foreign"}
        owned.write_text(json.dumps(record))
    else:
        settings.unlink()
        settings.symlink_to(target)
        if unsafe == "link":
            target.write_bytes(content)
    proc = run_full_pi_install(home, project, native=native)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    if unsafe.endswith("link"):
        assert settings.is_symlink() and settings.readlink() == target
        if unsafe == "link":
            assert target.read_bytes() == content
        else:
            assert not target.exists()
    else:
        assert settings.read_bytes() == content
    assert "Pi settings.json (memory-bank skill merged)" not in proc.stdout
    assert "cannot safely read Pi ownership ledger" in proc.stderr
    record = json.loads((home / "installed-manifest.json").read_text())
    assert str(settings) not in record["files"]
    assert_fallback_prompts(home, record)


@pytest.mark.parametrize("standalone", [False, True], ids=["full-upgrade", "standalone-native"])
def test_full_upgrade_without_native_reapply_preserves_user_pi_aliases(
    box: tuple[Path, Path], standalone: bool, tintin_store: Path,
):
    home, project = box
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    if standalone:
        install(home, project)
    else:
        full_pi_install(home, project, native=True)
    agent = agent_dir(home)
    prompts = agent / "prompts"
    prompts.mkdir(exist_ok=True)
    custom = prompts / "work.md"
    custom.write_bytes(b"my work prompt\n")
    dangling = prompts / "start.md"
    dangling.symlink_to("my-missing-template.md")

    record = full_pi_install(home, project, native=False)
    assert custom.read_bytes() == b"my work prompt\n"
    assert dangling.is_symlink() and dangling.readlink() == Path("my-missing-template.md")
    assert not os.path.lexists(prompts / "mb.md")
    assert not any(str(prompts / name) in record["files"] for name in PI_NATIVE_ALIASES)
    assert record["extensions_installed"] == []
    assert record["pi_global_extensions_owned"] is not standalone


def test_skipped_upgrade_restores_only_absent_fallback_after_module_edit(box, tintin_store):
    home, project = box
    full_pi_install(home, project)
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    install(home, project)  # Standalone native assets must not become full-installer owned.
    agent = agent_dir(home)
    module = agent / "extensions/pi_native_commands.mjs"
    original = module.read_bytes()
    module.write_bytes(original + b"\n// My local edit\n")
    prompts = agent / "prompts"
    custom, dangling, missing = (prompts / name for name in ("work.md", "start.md", "mb.md"))
    custom.write_bytes(b"my work prompt\r\n")
    os.utime(custom, (1, 1))
    dangling.unlink()
    dangling.symlink_to("my-missing-template.md")
    missing.unlink()
    record = full_pi_install(home, project, native=False)
    assert custom.read_bytes() == b"my work prompt\r\n"
    assert dangling.is_symlink() and dangling.readlink() == Path("my-missing-template.md")
    assert missing.read_bytes() == (ROOT / "commands/mb.md").read_bytes()
    assert record["file_sha256"][str(missing)] == sha(missing)
    assert record["extensions_installed"] == [] and not record["pi_global_extensions_owned"]
    for path in (custom, dangling):
        assert str(path) not in record["files"] and str(path) not in record["file_sha256"]
        assert not list(prompts.glob(f"{path.name}.pre-mb-backup.*"))
        assert not any(item.startswith(f"{path}|") for item in record["backups"])

    module.write_bytes(original)
    record = full_pi_install(home, project, native=False)
    assert not record["pi_global_extensions_owned"] and record["extensions_installed"] == []
    assert not os.path.lexists(missing)
    assert custom.read_bytes() == b"my work prompt\r\n"
    assert dangling.is_symlink() and dangling.readlink() == Path("my-missing-template.md")
    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert module.read_bytes() == original and str(module) in ledger(home)["files"]
    assert custom.read_bytes() == b"my work prompt\r\n" and dangling.is_symlink()


@pytest.mark.parametrize("missing", ["module", "committed-ownership", "tintin-setting"])
def test_full_skip_keeps_fallback_if_native_install_is_incomplete(box: tuple[Path, Path], missing: str):
    home, project = box
    install(home, project)
    agent = agent_dir(home)
    metadata = agent / ".mb-pi-native-owned.json"
    native_manifest = agent / ".mb-global-extensions-manifest.json"
    module = agent / "extensions/pi_native_commands.mjs"
    if missing == "module":
        module.unlink()
    elif missing == "committed-ownership":
        record = ledger(home)
        record["settings"] = {}
        metadata.write_text(json.dumps(record))
    else:
        (agent / "settings.json").write_text(json.dumps({"packages": ["npm:foreign"]}))
    before = (metadata.read_bytes(), native_manifest.read_bytes())
    manifest = full_pi_install(home, project, native=False)
    assert (metadata.read_bytes(), native_manifest.read_bytes()) == before
    assert_fallback_prompts(home, manifest)


def test_full_install_native_prompt_migration_keeps_one_restorable_backup_per_alias(box, tintin_store):
    home, project = box
    manifest = full_pi_install(home, project)
    assert manifest["extensions_installed"] == []
    assert_fallback_prompts(home, manifest)
    prompts = agent_dir(home) / "prompts"
    originals = {name: (prompts / name).read_bytes() for name in PI_NATIVE_ALIASES}
    backup_root = agent_dir(home) / ".memory-bank-backups"

    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    manifest = full_pi_install(home, project, native=True)
    backups = {p: p.read_bytes() for p in backup_root.rglob("*") if p.is_file()}
    assert len(backups) == len(originals)
    assert {p.name: data for p, data in backups.items()} == originals

    manifest_again = full_pi_install(home, project, native=True)
    assert {p: p.read_bytes() for p in backup_root.rglob("*") if p.is_file()} == backups
    for name in originals:
        prompt = prompts / name
        assert not os.path.lexists(prompt)
        for native_manifest in (manifest, manifest_again):
            assert str(prompt) not in native_manifest["files"]
            assert str(prompt) not in native_manifest["file_sha256"]


def test_full_install_native_preserves_disowns_and_does_not_reclaim_user_aliases(box, tintin_store):
    home, project = box
    full_pi_install(home, project)
    manifest_file = home / "installed-manifest.json"
    legacy_manifest = json.loads(manifest_file.read_text())
    prompts = agent_dir(home) / "prompts"
    edited, foreign, symlink = (prompts / name for name in ("start.md", "work.md", "mb.md"))
    edited.write_bytes(b"My edited /start prompt\n")
    os.utime(edited, (1, 1))  # Not protected by the orphan sweep's run-start cutoff.
    # The bundled bytes and even a matching stale hash alone do not prove ownership.
    legacy_manifest["files"].remove(str(foreign))
    manifest_file.write_text(json.dumps(legacy_manifest))
    target = home / "my prompt.md"
    symlink.rename(target)
    symlink.symlink_to(target)
    originals = {p: p.read_bytes() for p in (edited, foreign, symlink)}
    link_package(home, "@tintinweb/pi-subagents", tintin_store)

    for _ in range(2):
        manifest = full_pi_install(home, project, native=True)
        for prompt, original in originals.items():
            assert prompt.read_bytes() == original
            assert str(prompt) not in manifest["files"]
            assert str(prompt) not in manifest["file_sha256"]
        assert symlink.is_symlink() and symlink.readlink() == target
        assert not (agent_dir(home) / ".memory-bank-backups").exists()

    proc = subprocess.run(
        ["bash", str(ROOT / "uninstall.sh"), "--non-interactive"],
        cwd=project,
        env=full_pi_env(home),
        text=True,
        capture_output=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    for prompt, original in originals.items():
        assert prompt.read_bytes() == original
    assert symlink.is_symlink() and symlink.readlink() == target


def test_full_uninstall_after_native_upgrade_restores_only_missing_pi_aliases(box, tintin_store):
    home, project = box
    agent = agent_dir(home)
    settings_file = agent / "settings.json"
    user_settings = {
        "theme": "dark",
        "packages": ["npm:my-pi-tools"],
        "skills": ["~/my-skill"],
    }
    settings_file.write_text(json.dumps(user_settings))
    prompts = agent / "prompts"
    prompts.mkdir()
    edited, recreated, absent, unrelated = (
        prompts / f"{name}.md" for name in ("start", "mb", "work", "plan")
    )
    preimages = {
        prompt: f"My original /{prompt.stem} prompt\n".encode()
        for prompt in (edited, recreated, absent, unrelated)
    }
    unrelated.write_bytes(preimages[unrelated])
    legacy = full_pi_install(home, project)
    assert_fallback_prompts(home, legacy)
    # Model legacy versions that backed up and replaced pre-existing user aliases.
    for prompt in (edited, recreated, absent):
        backup = prompt.with_name(f"{prompt.name}.pre-mb-backup.1")
        backup.write_bytes(preimages[prompt])
        legacy["backups"].append(f"{prompt}|{backup}")
    (home / "installed-manifest.json").write_text(json.dumps(legacy))
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    mappings = (entry.split("|", 1) for entry in legacy["backups"])
    backups = {Path(orig): Path(backup) for orig, backup in mappings}
    for prompt, original in preimages.items():
        assert backups[prompt].read_bytes() == original

    graph = agent / "extensions/memory-bank-graph-rag.ts"
    graph.parent.mkdir(exist_ok=True)
    original_graph = b"// My original graph extension\n"
    graph.write_bytes(original_graph)
    live_edit = b"My edit to the installed /start prompt\n"
    edited.write_bytes(live_edit)
    os.utime(edited, (1, 1))
    native = full_pi_install(home, project, native=True)
    assert native["extensions_installed"] == ["pi"]
    assert edited.read_bytes() == live_edit
    assert not os.path.lexists(recreated)
    assert not os.path.lexists(absent)
    for prompt in (edited, recreated, absent):
        assert str(prompt) not in native["files"]
        assert f"{prompt}|{backups[prompt]}" in native["backups"]

    launcher = agent / "bin/mb-pi"
    extension = agent / "extensions/memory-bank-session.ts"
    helper = agent / "extensions/pi_subagent_dispatch_core.mjs"
    owned_files = [Path(path) for path in ledger(home)["files"] if Path(path) not in {helper, graph}]
    global_manifest = agent / ".mb-global-extensions-manifest.json"
    assert launcher in owned_files and os.access(launcher, os.X_OK)
    assert extension in owned_files and extension.is_file()
    assert global_manifest.is_file()
    installed_settings = settings_file.read_bytes()
    assert {"source": TINTIN, "extensions": []} in json.loads(installed_settings)["packages"]
    edited_helper = helper.read_bytes() + b"\n// My local edit\n"
    helper.write_bytes(edited_helper)
    user_asset = agent / "extensions/my-extension.ts"
    user_asset.write_bytes(b"// My own extension\n")

    missing_target = prompts / "missing-target.md"
    recreated.symlink_to(missing_target)
    installed_prompt = prompts / "adr.md"
    assert installed_prompt.is_file()
    manifest_file = home / "installed-manifest.json"
    native_record = manifest_file.read_bytes()

    settings_file.write_text(json.dumps({**json.loads(installed_settings), "packages": {}}))
    proc = full_pi_uninstall(home, project)
    assert proc.returncode != 0
    assert "packages must be an array" in proc.stderr
    assert manifest_file.read_bytes() == native_record
    assert launcher.is_file() and extension.is_file()
    settings_file.write_bytes(installed_settings)

    native_ledger = agent / ".mb-pi-native-owned.json"
    valid_ledger = native_ledger.read_bytes()
    native_ledger.unlink()
    before = snapshot(agent), global_manifest.read_bytes()
    proc = full_pi_uninstall(home, project)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert (snapshot(agent), global_manifest.read_bytes()) == before
    assert manifest_file.read_bytes() == native_record
    native_ledger.write_bytes(valid_ledger)

    record = json.loads(valid_ledger)
    outside = home / "my private file"
    outside.write_bytes(b"not a Pi asset\n")
    for bad_files in (
        "not a file map",
        {**record["files"], str(outside): {"sha256": sha(outside), "preimage": None}},
        {**record["files"], str(launcher): {"sha256": "not a hash", "preimage": None}},
    ):
        native_ledger.write_text(json.dumps({**record, "files": bad_files}))
        before = snapshot(agent)
        proc = full_pi_uninstall(home, project)
        assert proc.returncode != 0, proc.stdout + proc.stderr
        assert snapshot(agent) == before
        assert outside.read_bytes() == b"not a Pi asset\n"
        assert manifest_file.read_bytes() == native_record
    native_ledger.write_bytes(valid_ledger)

    # Retry also handles an owned file removed before its preimage was restored.
    graph.unlink()
    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert not manifest_file.exists()
    assert edited.read_bytes() == live_edit
    assert recreated.is_symlink() and recreated.readlink() == missing_target
    assert not missing_target.exists()
    for prompt in (edited, recreated):
        assert backups[prompt].read_bytes() == preimages[prompt]
    for prompt in (absent, unrelated):
        assert prompt.read_bytes() == preimages[prompt]
    assert not os.path.lexists(installed_prompt)
    assert not os.path.lexists(launcher), f"full uninstall left owned launcher: {launcher}"
    for path in owned_files:
        assert not os.path.lexists(path), path
    assert not global_manifest.exists()
    assert not (agent / ".mb-pi-native-owned.json").exists()
    assert json.loads(settings_file.read_text()) == user_settings
    assert helper.read_bytes() == edited_helper
    assert graph.read_bytes() == original_graph
    assert user_asset.read_bytes() == b"// My own extension\n"


def test_full_uninstall_owns_pi_after_a_refused_ordinary_reinstall(box):
    home, project = box
    first = full_pi_install(home, project, native=True)
    assert first["extensions_installed"] == ["pi"]
    manifest_file = home / "installed-manifest.json"
    first.pop("pi_global_extensions_owned", None)  # Simulate the older full record.
    manifest_file.write_text(json.dumps(first))
    agent = agent_dir(home)
    settings_file = agent / "settings.json"
    settings = settings_file.read_bytes()
    settings_file.write_text(json.dumps({**json.loads(settings), "packages": {}}))
    refused = full_pi_install(home, project)
    assert refused["extensions_installed"] == []
    assert_fallback_prompts(home, refused)
    assert (agent / "bin/mb-pi").is_file()
    settings_file.write_bytes(settings)

    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert not os.path.lexists(agent / "bin/mb-pi")
    assert not (agent / ".mb-pi-native-owned.json").exists()
    assert TINTIN not in settings_file.read_text()
    assert not manifest_file.exists()


def test_full_uninstall_rolls_back_first_failed_native_apply(box):
    home, project = box
    agent = agent_dir(home)
    blocker = agent / "bin"
    blocker.write_bytes(b"my bin file\n")
    settings_file = agent / "settings.json"
    user_settings = {"packages": ["npm:my-pi-tools"], "skills": ["~/my-skill"]}
    settings_file.write_text(json.dumps(user_settings))

    record = full_pi_install(home, project, native=True)
    assert record["extensions_installed"] == []
    assert_fallback_prompts(home, record)
    native_manifest = agent / ".mb-global-extensions-manifest.json"
    owned = [Path(path) for path in ledger(home)["files"]]
    assert owned and all(path.is_file() for path in owned)
    progress = json.loads(native_manifest.read_text())
    assert progress["install_state"] == "in_progress"
    assert not progress.get("managed_entrypoint")
    assert not progress.get("subagent_dispatch") and not progress.get("native")
    assert {"source": TINTIN, "extensions": []} in json.loads(settings_file.read_text())["packages"]
    assert record["pi_global_extensions_owned"] is True

    # The rollback ticket does not silently opt a later plain install into native apply.
    before = native_manifest.read_bytes()
    retry = full_pi_install(home, project)
    assert retry["extensions_installed"] == []
    assert retry["pi_global_extensions_owned"] is True
    assert native_manifest.read_bytes() == before
    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert not (home / "installed-manifest.json").exists()
    assert not native_manifest.exists()
    assert not (agent / ".mb-pi-native-owned.json").exists()
    assert all(not os.path.lexists(path) for path in owned)
    assert blocker.read_bytes() == b"my bin file\n"
    assert json.loads(settings_file.read_text()) == user_settings


def test_full_install_native_keeps_fallback_if_native_install_refuses(box):
    home, project = box
    entry = agent_dir(home) / "bin/mb-pi"
    entry.parent.mkdir()
    entry.write_text("my launcher\n")
    manifest = full_pi_install(home, project, native=True)
    assert manifest["extensions_installed"] == []
    assert manifest["pi_global_extensions_owned"] is False
    assert_fallback_prompts(home, manifest)

    entry.unlink()
    install(home, project)  # A direct adapter install does not grant full-uninstall authority.
    accepted = full_pi_install(home, project, native=True)
    assert accepted["extensions_installed"] == ["pi"]
    assert accepted["pi_global_extensions_owned"] is False
    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert entry.is_file() and str(entry) in ledger(home)["files"]
    assert TINTIN in (agent_dir(home) / "settings.json").read_text()


@pytest.mark.parametrize("filename", ["memory-bank-subagent.ts", "pi_native_commands.mjs"])
def test_full_install_native_keeps_fallback_if_native_command_file_was_edited(box, filename):
    home, project = box
    install(home, project)
    extension = agent_dir(home) / "extensions" / filename
    edited = b"// User replacement; does not register /mb.\n"
    extension.write_bytes(edited)
    manifest = full_pi_install(home, project, native=True)
    assert manifest["extensions_installed"] == ["pi"]
    assert extension.read_bytes() == edited
    assert_fallback_prompts(home, manifest)


# ── real public SDK, pinned sandbox Tintin, no model calls ───────────────────


def sdk_root():
    configured = os.environ.get("MB_PI_SDK_ROOT")
    if configured:
        return Path(configured)
    try:
        npm_root = subprocess.run(
            ["npm", "root", "-g"], text=True, capture_output=True, timeout=30
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return Path(npm_root) / "@earendil-works/pi-coding-agent"


SDK = sdk_root()
needs_sdk = pytest.mark.skipif(
    not SDK or not (SDK / "package.json").is_file(), reason="public Pi SDK not installed"
)


@pytest.fixture(scope="session")
def tintin_store(tmp_path_factory):
    configured = os.environ.get("MB_PI_TEST_TINTIN_ROOT")
    if configured:
        return Path(configured)
    store = tmp_path_factory.mktemp("tintin") / "npm"
    proc = subprocess.run(
        [
            "npm",
            "install",
            "--prefix",
            str(store),
            TINTIN.removeprefix("npm:"),
            "typebox@1.3.27",  # its peer, which --legacy-peer-deps leaves out; the version of the Pi SDK
            "--legacy-peer-deps",
            "--prefer-offline",
            "--no-audit",
            "--no-fund",
        ],
        text=True,
        capture_output=True,
        timeout=300,
    )
    if proc.returncode != 0:
        pytest.skip(f"sandbox Tintin {TINTIN_VERSION} unavailable: {proc.stderr[-300:]}")
    return store / "node_modules/@tintinweb/pi-subagents"


def nico_root():
    configured = os.environ.get("MB_PI_TEST_NICO_ROOT")
    root = (
        Path(configured) if configured else Path.home() / ".pi/agent/npm/node_modules/pi-subagents"
    )
    return root if (root / "package.json").is_file() else None


def link_package(home, name, root):
    target = agent_dir(home) / "npm" / "node_modules" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(root, target_is_directory=True)


@pytest.fixture
def managed(box, tintin_store):
    home, project = box
    install(home, project, extra={"MB_PI_SDK_ROOT": str(SDK)})
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    return home, project


def mb_pi(home, project, *args, extra=None, timeout=120):
    entry = agent_dir(home) / "bin" / "mb-pi"
    return subprocess.run(
        [str(entry), *args],
        cwd=project,
        env=env_for(home, extra),
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def check(home, project, *args, extra=None):
    proc = mb_pi(home, project, "--check", *args, extra=extra)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return json.loads(proc.stdout.strip().splitlines()[-1])


@needs_sdk
def test_mb_pi_composes_one_mb_surface_with_tintin_default_and_keeps_argv(managed):
    home, project = managed
    settings_before = snapshot(agent_dir(home))
    result = check(home, project, "--", 'say "hi" now', "two  words")
    assert result["ready"] is True
    assert set(result["binding"]["components"]) == {"tintin", "mb"}
    assert result["binding"]["components"]["tintin"]["version"] == TINTIN_VERSION
    assert result["binding"]["components"]["tintin"]["agentMentions"] == "off"
    assert result["messages"] == ['say "hi" now', "two  words"]
    assert result["cwd"] == str(project)
    assert result["agentDir"] == str(agent_dir(home))
    assert result["tools"].count("mb_dispatch_subagent") == 1
    assert "subagent" not in result["tools"]
    graph = [p for p in result["extensions"] if p.endswith("memory-bank-graph-rag.ts")]
    assert len(graph) == 1
    assert not [p for p in result["extensions"] if p.endswith("memory-bank-subagent.ts")]
    after = snapshot(agent_dir(home))
    assert {k: after.get(k) for k in settings_before} == settings_before, (
        "managed startup rewrote installed/foreign files"
    )


@needs_sdk
def test_both_packages_installed_default_run_hides_raw_nico_and_explicit_nico_loads_once(managed):
    nico = nico_root()
    if not nico:
        pytest.skip("Nico pi-subagents package not available for read-only linking")
    home, project = managed
    ad = agent_dir(home)
    settings = json.loads((ad / "settings.json").read_text())
    settings["packages"].insert(0, "npm:pi-subagents")
    (ad / "settings.json").write_text(json.dumps(settings))
    link_package(home, "pi-subagents", nico)
    default = check(home, project)
    assert set(default["binding"]["components"]) == {"tintin", "mb"}
    assert "subagent" not in default["tools"], "raw Nico delegation leaked into the managed runtime"
    assert not [p for p in default["extensions"] if "pi-subagents" in p]
    explicit = check(home, project, "--with-nico")
    assert set(explicit["binding"]["components"]) == {"tintin", "nico", "mb"}
    inventory = explicit["binding"]["inventory"]
    assert (
        inventory.count("<inline:mb-managed-nico>")
        == inventory.count("<inline:mb-managed-tintin>")
        == 1
    )
    assert not [
        p for p in explicit["extensions"] if "pi-subagents" in p and not p.startswith("<inline:")
    ]
    assert json.loads((ad / "settings.json").read_text()) == settings


@needs_sdk
def test_regular_pi_discovers_native_mb_and_skill_with_one_tintin(managed):
    assert SDK is not None
    home, project = managed
    ad = agent_dir(home)
    skill = ad / "skills" / "memory-bank"
    skill.parent.mkdir(parents=True)
    skill.symlink_to(ROOT, target_is_directory=True)
    commands = ordinary_pi_commands(home, project)
    assert_native_mb_and_skill(commands)
    assert json.loads((ad / "settings.json").read_text())["packages"] == [
        {"source": TINTIN, "extensions": []}
    ]


def ordinary_pi_commands(home, project):
    assert SDK is not None
    executable = SDK / "dist/bundle/cli.js"
    proc = subprocess.run(
        ["node", str(executable), "--offline", "--mode", "rpc", "--no-session"],
        cwd=project,
        env=env_for(home),
        input='{"type":"get_commands"}\n',
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    replies = list(map(json.loads, proc.stdout.splitlines()))
    return next(item["data"]["commands"] for item in replies if item.get("success"))


def assert_native_mb_and_skill(commands):
    assert [item["source"] for item in commands if item["name"] == "mb"] == ["extension"]
    assert [item["source"] for item in commands if item["name"] == "agents"] == ["extension"]
    assert [item["source"] for item in commands if item["name"] == "skill:memory-bank"] == ["skill"]


@pytest.mark.parametrize("problem", ["missing", "wrong-version", "missing-factory"])
def test_full_native_apply_keeps_fallback_without_usable_local_tintin(box, problem):
    home, project = box
    extra = {}
    if problem != "missing":
        package = project / "local dependency override"
        package.mkdir()
        version = "0.19.0" if problem == "wrong-version" else TINTIN_VERSION
        manifest = {"name": "@tintinweb/pi-subagents", "version": version,
                    "pi": {"extensions": ["./index.ts"]}}
        (package / "package.json").write_text(json.dumps(manifest))
        if problem == "wrong-version":
            (package / "index.ts").write_text("export default function activate() {}\n")
        extra["MB_PI_TINTIN_ROOT"] = str(package)
    proc = run_full_pi_install(home, project, native=True, extra=extra)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "local Tintin" in proc.stderr and "keeping bundled Pi prompts" in proc.stderr
    record = json.loads((home / "installed-manifest.json").read_text())
    assert record["extensions_installed"] == ["pi"]  # Apply is not readiness.
    assert_fallback_prompts(home, record)
    assert not (agent_dir(home) / "npm/node_modules/@tintinweb/pi-subagents").exists()


@needs_sdk
def test_full_install_native_registers_unique_aliases_and_retains_skill_and_other_prompts(
    box, tintin_store
):
    home, project = box
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    manifest = full_pi_install(home, project, native=True)
    assert manifest["extensions_installed"] == ["pi"]
    commands = ordinary_pi_commands(home, project)
    assert_native_mb_and_skill(commands)
    sources = {
        alias: [item["source"] for item in commands if item["name"] == alias]
        for alias in ("start", "work")
    }
    assert sources == {"start": ["extension"], "work": ["extension"]}
    assert [item["source"] for item in commands if item["name"] == "plan"] == ["prompt"]
    for name in PI_NATIVE_ALIASES:
        assert not os.path.lexists(agent_dir(home) / "prompts" / name)


@needs_sdk
def test_full_upgrade_without_native_reapply_keeps_unique_ordinary_pi_commands(
    box: tuple[Path, Path], tintin_store: Path,
):
    home, project = box
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    full_pi_install(home, project, native=True)
    agent = agent_dir(home)
    package = agent / "npm/node_modules/@tintinweb/pi-subagents"
    paths = [*map(Path, ledger(home)["files"]), agent / ".mb-global-extensions-manifest.json",
             agent / ".mb-pi-native-owned.json", agent / "settings.json"]
    before = {path: path.read_bytes() for path in paths}
    assert_native_mb_and_skill(ordinary_pi_commands(home, project))

    package.unlink()
    proc = run_full_pi_install(home, project, native=False)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    record = json.loads((home / "installed-manifest.json").read_text())
    assert record["pi_global_extensions_owned"] and record["extensions_installed"] == []
    assert {path: path.read_bytes() for path in paths} == before
    assert_fallback_prompts(home, record)
    assert "local Tintin" in proc.stderr and "keeping bundled Pi prompts" in proc.stderr
    commands = ordinary_pi_commands(home, project)
    for alias in ("mb", "start", "work"):
        assert [item["source"] for item in commands if item["name"] == alias] == ["prompt"]
    assert [item["source"] for item in commands if item["name"] == "skill:memory-bank"] == ["skill"]
    assert not any(item["name"] == "agents" for item in commands)

    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    record = full_pi_install(home, project, native=False)
    assert record["pi_global_extensions_owned"] and record["extensions_installed"] == []
    assert {path: path.read_bytes() for path in paths} == before
    commands = ordinary_pi_commands(home, project)
    assert_native_mb_and_skill(commands)
    for alias in ("start", "work"):
        assert [item["source"] for item in commands if item["name"] == alias] == ["extension"]
    for name in PI_NATIVE_ALIASES:
        assert not os.path.lexists(agent / "prompts" / name)


LEGACY_FILTER = "-extensions/memory-bank-subagent.ts"
LEGACY_ORDINARY_SHA = "3e5676c576e0fdf340d3963fc496a413c1d7eead461ef3b56feb326c840c55ef"


@pytest.fixture
def owned_legacy(box: tuple[Path, Path], request: pytest.FixtureRequest) -> tuple[Path, Path]:
    source = os.environ.get("MB_PI_TEST_LEGACY_SOURCE")
    if not source:
        pytest.skip("set MB_PI_TEST_LEGACY_SOURCE to the local dependency-throwing release checkout")
    legacy = Path(source).resolve() / "adapters/pi_native_ordinary.mjs"
    assert sha(legacy) == LEGACY_ORDINARY_SHA
    home, project = box
    agent = agent_dir(home)
    if getattr(request, "param", None) == "preexisting":
        (agent / "settings.json").write_text(json.dumps({"packages": [{"source": TINTIN, "extensions": []}]}))
    assert full_pi_install(home, project, native=True)["pi_global_extensions_owned"]
    # Model the genuine legacy runtime on a HOME with an actual native writer
    # receipt. Only the loader differs; never synthesize settings ownership.
    loader = agent / "extensions/pi_native_ordinary.mjs"
    shutil.copyfile(legacy, loader)
    native = ledger(home)
    native["files"][str(loader)]["sha256"] = LEGACY_ORDINARY_SHA
    (agent / ".mb-pi-native-owned.json").write_text(json.dumps(native))
    assert not (agent / "npm/node_modules/@tintinweb/pi-subagents").exists()
    return box


def assert_ordinary_fallbacks(home: Path, project: Path) -> None:
    commands = ordinary_pi_commands(home, project)
    for alias in ("mb", "start", "work"):
        assert [item["source"] for item in commands if item["name"] == alias] == ["prompt"]
    assert [item["source"] for item in commands if item["name"] == "skill:memory-bank"] == ["skill"]
    assert not any(item["name"] == "agents" for item in commands)


@needs_sdk
@pytest.mark.parametrize("boundary,cleanup", [
    ("before", "standalone"), ("after", "full"), ("checkpoint", "full"),
])
def test_shared_settings_proof_survives_filter_and_skill_recovery(
    owned_legacy: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]],
    tintin_store: Path, boundary: str, cleanup: str,
) -> None:
    home, project = owned_legacy
    settings = agent_dir(home) / "settings.json"
    initial = json.loads(settings.read_text())
    attempt = run_full_pi_install(home, project, native=False, extra={
        **stop_tintin_writer(boundary), "TEST_SETTINGS_ACTION": "legacy-add",
    })
    marker = "installed independent" if boundary == "checkpoint" else "stopped settings writer " + boundary
    assert attempt.returncode == 0 and marker in attempt.stderr, attempt.stderr
    interrupted = settings.read_bytes(), settings.stat().st_ino
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    live = json.loads(settings.read_text())
    assert live["extensions"] == [LEGACY_FILTER]
    if boundary != "checkpoint":
        live["skills"] = ["~/my-skill"]
        settings.write_text(json.dumps(live))  # Pi's in-place edit, not a replacement.
        full_pi_install(home, project, native=False)
        assert_ordinary_fallbacks(home, project)
        if cleanup == "standalone":
            removed = pi_sh(home, project, "uninstall-global-extensions")
            assert removed.returncode == 0, removed.stderr
            assert not (agent_dir(home) / "extensions/memory-bank-subagent.ts").exists()
        else:
            link_package(home, "@tintinweb/pi-subagents", tintin_store)
            full_pi_install(home, project, native=False)
            assert_native_mb_and_skill(ordinary_pi_commands(home, project))
        assert "extensions" not in json.loads(settings.read_text())
        removed = full_pi_uninstall(home, project)
        assert removed.returncode == 0, removed.stderr
        assert json.loads(settings.read_text()) == {**initial, "packages": [], "skills": ["~/my-skill"]}
    else:
        assert (settings.read_bytes(), settings.stat().st_ino) == interrupted
        removed = full_pi_uninstall(home, project)
        assert removed.returncode == 0, removed.stderr
        assert (settings.read_bytes(), settings.stat().st_ino) == interrupted


@needs_sdk
@pytest.mark.parametrize("owned_legacy", ["preexisting"], indirect=True)
@pytest.mark.parametrize("replacement", [False, True], ids=["filter-only", "independent-leaf"])
def test_shared_settings_filter_does_not_authorize_tintin_removal(
    owned_legacy: tuple[Path, Path], replacement: bool,
) -> None:
    home, project = owned_legacy
    settings = agent_dir(home) / "settings.json"
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    if replacement:
        user = settings.with_suffix(".user")
        user.write_bytes(settings.read_bytes())
        user.replace(settings)
    before = settings.read_bytes(), settings.stat().st_ino
    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr
    current = json.loads(settings.read_text())
    assert current["packages"] == [{"source": TINTIN, "extensions": []}]
    if replacement:
        assert (settings.read_bytes(), settings.stat().st_ino) == before
    else:
        assert "extensions" not in current


@needs_sdk
def test_shared_settings_uninstall_keeps_exclusion_for_leftover_loader(
    owned_legacy: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]],
) -> None:
    home, project = owned_legacy
    agent = agent_dir(home)
    full_pi_install(home, project, native=False)
    settings = agent / "settings.json"
    interrupted = full_pi_uninstall(home, project, extra={
        **stop_tintin_writer("full-checkpoint"), "TEST_SETTINGS_ACTION": "remove-full",
    })
    assert interrupted.returncode != 0 and "stopped settings writer before full checkpoint" in interrupted.stderr
    assert json.loads(settings.read_text())["extensions"] == [LEGACY_FILTER]
    assert_ordinary_fallbacks(home, project)
    target = agent / "extensions/memory-bank-subagent.ts"
    target.write_bytes(target.read_bytes() + b"\n// user edit\n")
    removed = full_pi_uninstall(home, project)
    assert removed.returncode == 0, removed.stderr
    assert target.is_file()
    assert json.loads(settings.read_text())["extensions"] == [LEGACY_FILTER]


@needs_sdk
def test_owned_legacy_preserves_user_brace_exclusion_across_recovery(owned_legacy, tintin_store):
    home, project = owned_legacy
    settings = agent_dir(home) / "settings.json"
    before = {**json.loads(settings.read_text()), "extensions": [
        "-extensions/other.ts", "!extensions/{memory-bank-subagent,other}.ts", "+extensions/local.ts",
    ]}
    settings.write_text(json.dumps(before))
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    skipped = json.loads(settings.read_text()), ledger(home)

    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    assert skipped[0] == json.loads(settings.read_text()) == before
    assert "legacy_startup_filter" not in skipped[1]
    assert "legacy_startup_filter" not in ledger(home)


@needs_sdk
@pytest.mark.parametrize("pin_restored", [False, True], ids=["pin-missing", "pin-restored"])
def test_owned_legacy_preserves_user_absolute_exclusion(
    owned_legacy: tuple[Path, Path], tintin_store: Path, pin_restored: bool,
) -> None:
    home, project = owned_legacy
    agent = agent_dir(home)
    settings = agent / "settings.json"
    legacy = agent / "extensions/memory-bank-subagent.ts"
    before = json.loads(settings.read_text())
    before["extensions"] = [f"!/{legacy}"]
    user_settings = (json.dumps(before, indent=4) + "\n").encode()
    settings.write_bytes(user_settings)
    legacy_bytes = legacy.read_bytes()
    if pin_restored:
        link_package(home, "@tintinweb/pi-subagents", tintin_store)

    record = full_pi_install(home, project, native=False)

    assert record["pi_global_extensions_owned"] and record["extensions_installed"] == []
    assert_ordinary_fallbacks(home, project)
    assert "legacy_startup_filter" not in ledger(home)
    assert settings.read_bytes() == user_settings
    assert legacy.read_bytes() == legacy_bytes


@needs_sdk
@pytest.mark.parametrize("package_content", ["empty-entry", "non-factory", "missing-local-module"])
def test_owned_legacy_refuses_unusable_pin_until_approved_release_returns(
    owned_legacy, tintin_store, package_content,
):
    home, project = owned_legacy
    agent = agent_dir(home)
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    settings = agent / "settings.json"
    protected = settings.read_bytes(), ledger(home)
    assert LEGACY_FILTER in json.loads(protected[0])["extensions"]

    package = agent / "npm/node_modules/@tintinweb/pi-subagents"
    package.mkdir(parents=True)
    if package_content == "missing-local-module":
        # Genuine manifest and entry are insufficient if a shipped import is missing.
        shutil.copyfile(tintin_store / "package.json", package / "package.json")
        (package / "src").mkdir()
        shutil.copyfile(tintin_store / "src/index.ts", package / "src/index.ts")
    else:
        (package / "package.json").write_text(json.dumps({
            "name": "@tintinweb/pi-subagents", "version": TINTIN_VERSION,
            "pi": {"extensions": ["./index.ts"]},
        }))
        (package / "index.ts").write_text("export const placeholder = 1;\n" if package_content == "non-factory" else "")
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    assert (settings.read_bytes(), ledger(home)) == protected

    shutil.rmtree(package)
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    full_pi_install(home, project, native=False)
    assert LEGACY_FILTER not in json.loads(settings.read_text()).get("extensions", [])
    assert_native_mb_and_skill(ordinary_pi_commands(home, project))


@needs_sdk
@pytest.mark.parametrize("cleanup", ["recovery", "uninstall"])
def test_owned_legacy_cannot_delete_filter_readded_after_observed_removal(
    owned_legacy, tintin_store, cleanup,
):
    home, project = owned_legacy
    settings = agent_dir(home) / "settings.json"
    full_pi_install(home, project, native=False)
    assert_ordinary_fallbacks(home, project)
    current = json.loads(settings.read_text())
    assert current.pop("extensions") == [LEGACY_FILTER]
    settings.write_text(json.dumps(current))
    full_pi_install(home, project, native=False)
    assert json.loads(settings.read_text()) == current

    user = {**current, "theme": "dark", "extensions": ["-extensions/other.ts", LEGACY_FILTER],
            "skills": [*current["skills"], "~/local-skill"]}
    replacement = settings.with_name("user-settings.json")
    replacement.write_text(json.dumps(user, indent=4) + "\n")
    replacement.replace(settings)
    assert_ordinary_fallbacks(home, project)
    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    if cleanup == "recovery":
        # The recovery path must restore prompts, not just leave ones from the previous run.
        for name in PI_NATIVE_ALIASES:
            (agent_dir(home) / "prompts" / name).unlink()
        full_pi_install(home, project, native=False)
        assert_ordinary_fallbacks(home, project)
        assert json.loads(settings.read_text()) == user
    else:
        proc = full_pi_uninstall(home, project)
        assert proc.returncode == 0, proc.stderr + proc.stdout
        assert json.loads(settings.read_text()) == user
        assert not (agent_dir(home) / ".mb-pi-native-owned.json").exists()


@needs_sdk
def test_owned_legacy_full_skip_recovers_ordinary_pi_and_rolls_back(
    owned_legacy: tuple[Path, Path], tintin_store: Path,
) -> None:
    home, project = owned_legacy
    agent = agent_dir(home)
    settings = agent / "settings.json"
    settings.chmod(0o640)
    before = json.loads(settings.read_text())
    before["extensions"] = ["-extensions/other.ts", "+extensions/local.ts"]
    settings.write_text(json.dumps(before))
    native = {path: sha(path) for path in ledger(home)["files"]}
    native_manifest = (agent / ".mb-global-extensions-manifest.json").read_bytes()
    tintin = ledger(home)["settings"].copy()

    record = full_pi_install(home, project, native=False)
    assert_fallback_prompts(home, record)
    commands = ordinary_pi_commands(home, project)  # Real old factory throws here in RED.
    for alias in ("mb", "start", "work"):
        assert [item["source"] for item in commands if item["name"] == alias] == ["prompt"]
    assert [item["source"] for item in commands if item["name"] == "skill:memory-bank"] == ["skill"]
    assert not any(item["name"] == "agents" for item in commands)
    assert json.loads(settings.read_text()) == {**before, "extensions": [*before["extensions"], LEGACY_FILTER]}
    assert settings.stat().st_mode & 0o777 == 0o640
    assert {path: sha(path) for path in native} == native
    assert (agent / ".mb-global-extensions-manifest.json").read_bytes() == native_manifest
    applied = settings.read_bytes(), ledger(home)
    full_pi_install(home, project)
    assert (settings.read_bytes(), ledger(home)) == applied
    # Recovery merges over live user edits instead of restoring old settings.
    edited = {**json.loads(settings.read_text()), "theme": "user-edited-after-filter"}
    settings.write_text(json.dumps(edited))
    before["theme"] = edited["theme"]

    link_package(home, "@tintinweb/pi-subagents", tintin_store)
    full_pi_install(home, project)
    assert json.loads(settings.read_text()) == before
    proof = ledger(home)["settings"]
    assert proof["tintin_entry"] == tintin["tintin_entry"]
    witness = agent / ".mb-pi-preimages" / proof["tintin_witness"]["dir"] / "witness"
    assert witness.samefile(settings)
    assert {path: sha(path) for path in native} == native
    assert (agent / ".mb-global-extensions-manifest.json").read_bytes() == native_manifest
    commands = ordinary_pi_commands(home, project)
    assert_native_mb_and_skill(commands)
    for alias in ("mb", "start", "work"):
        assert [item["source"] for item in commands if item["name"] == alias] == ["extension"]
        assert not (agent / "prompts" / f"{alias}.md").exists()
    recovered = settings.read_bytes(), ledger(home)
    full_pi_install(home, project)
    assert (settings.read_bytes(), ledger(home)) == recovered

    (agent / "npm/node_modules/@tintinweb/pi-subagents").unlink()
    full_pi_install(home, project)
    filtered = json.loads(settings.read_text())
    assert LEGACY_FILTER in filtered["extensions"]
    duplicate = json.dumps({**filtered, "extensions": [*filtered["extensions"], LEGACY_FILTER]})
    settings.write_text(duplicate)
    authority = (home / "installed-manifest.json").read_bytes(), ledger(home)
    proc = full_pi_uninstall(home, project)
    assert proc.returncode != 0 and "duplicate entries" in proc.stderr
    assert settings.read_text() == duplicate
    assert ((home / "installed-manifest.json").read_bytes(), ledger(home)) == authority
    settings.write_text(json.dumps(filtered))
    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    uninstalled = json.loads(settings.read_text())
    assert uninstalled["extensions"] == before["extensions"]
    assert uninstalled["theme"] == before["theme"]
    assert not uninstalled.get("packages")
    assert not (agent / ".mb-pi-native-owned.json").exists()


@pytest.mark.parametrize("state", ["user-filter", "user-enable", "edited", "unowned", "current", "partial", "failed-apply"])
def test_legacy_filter_only_applies_to_confirmed_unchanged_skipped_install(
    owned_legacy: tuple[Path, Path], state: str, tintin_store: Path,
) -> None:
    home, project = owned_legacy
    agent = agent_dir(home)
    settings = agent / "settings.json"
    config = json.loads(settings.read_text())
    config["extensions"] = {"user-filter": [LEGACY_FILTER], "user-enable": ["+./extensions/memory-bank-subagent.ts"]}.get(state, [])
    settings.write_text(json.dumps(config))
    manifest = home / "installed-manifest.json"
    extra = None
    if state == "unowned":
        record = json.loads(manifest.read_text())
        record.update(extensions_installed=[], pi_global_extensions_owned=False)
        manifest.write_text(json.dumps(record))
    elif state == "partial":
        (agent / "extensions/pi_native_commands.mjs").unlink()
    elif state in ("current", "edited"):
        loader = agent / "extensions/pi_native_ordinary.mjs"
        shutil.copyfile(ROOT / "adapters" / loader.name, loader)
        if state == "current":
            record = ledger(home)
            record["files"][str(loader)]["sha256"] = sha(loader)
            (agent / ".mb-pi-native-owned.json").write_text(json.dumps(record))
    elif state == "failed-apply":
        # Fail the explicit apply before it changes the otherwise qualifying
        # legacy assets; a missing/edited asset would also block the exception.
        shim = project / "refuse native apply settings preflight"
        shim.write_text("#!/bin/bash\n"
                        'if [[ ${ACTION:-} == check && $# == 0 ]]; then exit 74; fi\n'
                        f'exec {shlex.quote(sys.executable)} "$@"\n')
        shim.chmod(0o700)
        extra = {"MB_PYTHON": str(shim)}
    before = settings.read_bytes()
    if state == "user-filter":
        link_package(home, "@tintinweb/pi-subagents", tintin_store)
    proc = run_full_pi_install(home, project, native=state == "failed-apply", extra=extra)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    if state == "failed-apply":
        assert "pi parity extensions: install failed" in proc.stderr
    assert settings.read_bytes() == before
    assert_fallback_prompts(home, json.loads(manifest.read_text()))


@pytest.mark.parametrize("boundary", ["before", "after", "replace-live", "checkpoint", "intent-error"])
def test_legacy_filter_interrupted_publication_never_adopts_user_entry(
    owned_legacy: tuple[Path, Path], stop_tintin_writer: Callable[[str], dict[str, str]], boundary: str,
) -> None:
    home, project = owned_legacy
    settings = agent_dir(home) / "settings.json"
    extra = {**stop_tintin_writer(boundary), "TEST_SETTINGS_ACTION": "legacy-add"}
    proc = run_full_pi_install(home, project, native=False, extra=extra)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    if boundary == "before":
        installed = snapshot(agent_dir(home))
        refused = pi_sh(home, project)
        assert refused.returncode != 0 and "startup filter update is pending" in refused.stderr
        assert snapshot(agent_dir(home)) == installed
    if boundary in ("before", "intent-error"):
        current = json.loads(settings.read_text())
        assert LEGACY_FILTER not in current.get("extensions", [])
        settings.write_text(json.dumps({**current, "extensions": [LEGACY_FILTER]}))
    else:
        assert LEGACY_FILTER in json.loads(settings.read_text())["extensions"]
    proc = full_pi_uninstall(home, project)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert (LEGACY_FILTER in json.loads(settings.read_text()).get("extensions", [])) == (boundary != "after")


@needs_sdk
def test_ordinary_sdk_discovery_does_not_load_requested_tintin(managed):
    assert SDK is not None
    home, project = managed
    script = """
const sdk = await import(process.argv[1]);
const services = await sdk.createAgentSessionServices({ cwd: process.argv[2], agentDir: process.argv[3] });
console.log(JSON.stringify(services.resourceLoader.getExtensions().extensions.map(e => e.path)));
"""
    manifest = json.loads((SDK / "package.json").read_text())
    entry = SDK / manifest["exports"]["."]["import"]
    proc = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            entry.as_uri(),
            str(project),
            str(agent_dir(home)),
        ],
        env=env_for(home),
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    paths = json.loads(proc.stdout.strip().splitlines()[-1])
    assert not [p for p in paths if "tintinweb" in p]
    assert [p for p in paths if p.endswith("memory-bank-subagent.ts")]


@needs_sdk
def test_mb_pi_refuses_without_installed_tintin(box):
    home, project = box
    install(home, project, extra={"MB_PI_SDK_ROOT": str(SDK)})
    proc = mb_pi(home, project, "--check")
    assert proc.returncode != 0
    assert "@tintinweb/pi-subagents" in proc.stderr


@needs_sdk
def test_mb_pi_starts_real_interactive_mode_under_pty_without_model(managed):
    home, project = managed
    entry = agent_dir(home) / "bin" / "mb-pi"
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(project)
        os.execve(str(entry), [str(entry)], {**env_for(home), "TERM": "xterm-256color"})
    output, quit_sent, deadline = b"", False, time.time() + 60
    while time.time() < deadline:
        if select.select([fd], [], [], 0.3)[0]:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        if not quit_sent and b"mb-managed-tintin" in output:
            time.sleep(1)
            os.write(fd, b"\x04")  # Ctrl+D on an empty editor: InteractiveMode's own quit
            quit_sent = True
    else:
        os.kill(pid, 9)
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    text = output.decode("utf8", "replace")
    assert quit_sent, f"InteractiveMode never listed the managed extensions: {text[-800:]}"
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, text[-800:]
    assert "<inline:mb-managed-mb>" in text and "memory-bank-subagent.ts" not in text


@needs_sdk
def test_managed_settings_view_writes_user_changes_but_never_the_view(managed):
    assert SDK is not None
    home, project = managed
    ad = agent_dir(home)
    settings = json.loads((ad / "settings.json").read_text())
    settings["packages"].insert(0, "npm:pi-subagents")
    (ad / "settings.json").write_text(json.dumps(settings))
    script = """
const [sdkEntry, bootstrap, cwd, agentDir, owned] = process.argv.slice(1);
const sdk = await import(sdkEntry);
const { managedSettingsStorage } = await import(bootstrap);
const manager = sdk.SettingsManager.fromStorage(managedSettingsStorage(cwd, agentDir, { excludeExtensions: [owned] }));
const seen = manager.getGlobalSettings();
manager.setTheme("light");
await manager.flush();
manager.setPackages([]);
await manager.flush();
console.log(JSON.stringify({ seen, errors: manager.drainErrors().map(e => e.error.message) }));
"""
    manifest = json.loads((SDK / "package.json").read_text())
    proc = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            (SDK / manifest["exports"]["."]["import"]).as_uri(),
            (ad / "extensions" / "pi_native_bootstrap.mjs").as_uri(),
            str(project),
            str(ad),
            str(ad / "extensions" / "memory-bank-subagent.ts"),
        ],
        env=env_for(home),
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert {"source": "npm:pi-subagents", "extensions": []} in result["seen"]["packages"]
    assert "-" + str(ad / "extensions" / "memory-bank-subagent.ts") in result["seen"]["extensions"]
    assert any("refuses to persist packages" in message for message in result["errors"])
    persisted = json.loads((ad / "settings.json").read_text())
    assert persisted == {**settings, "theme": "light"}


# ── real-host regressions (Stage 5 live, 2026-10-08) ──────────────────────────


def test_mb_pi_runs_under_commonjs_agent_dir_package_json_and_through_a_symlink(box):
    home, project = box
    ad = agent_dir(home)
    (ad / "package.json").write_text('{"type":"commonjs"}\n')
    install(home, project)
    link = home / "my bin" / "mbpi"
    link.parent.mkdir()
    link.symlink_to(ad / "bin" / "mb-pi")
    for launcher in [ad / "bin" / "mb-pi", link]:
        proc = subprocess.run(
            [str(launcher), "--help"],
            cwd=project,
            env=env_for(home),
            text=True,
            capture_output=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        assert "Usage: mb-pi" in proc.stdout


def test_foreign_mb_pi_module_refuses_and_uninstall_removes_both_launcher_files(box):
    home, project = box
    ad = agent_dir(home)
    install(home, project)
    pi_sh(home, project, action="uninstall-global-extensions")
    assert not (ad / "bin").exists()
    module = ad / "bin" / "mb-pi.mjs"
    module.parent.mkdir()
    module.write_text("console.log('mine')\n")
    before = snapshot(home)
    proc = pi_sh(home, project)
    assert proc.returncode != 0 and "refus" in proc.stderr.lower()
    assert snapshot(home) == before


def sdk_extension_load(home, project):
    assert SDK is not None
    script = """
const sdk = await import(process.argv[1]);
new sdk.ProjectTrustStore(process.argv[3]).set(process.argv[2], true);
const services = await sdk.createAgentSessionServices({ cwd: process.argv[2], agentDir: process.argv[3] });
const loaded = services.resourceLoader.getExtensions();
console.log(JSON.stringify({
  errors: loaded.errors.map(e => e.error),
  tools: loaded.extensions.map(e => [e.path, [...e.tools.keys()]]),
}));
"""
    manifest = json.loads((SDK / "package.json").read_text())
    proc = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            (SDK / manifest["exports"]["."]["import"]).as_uri(),
            str(project),
            str(agent_dir(home)),
        ],
        env=env_for(home),
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@needs_sdk
def test_project_graph_rag_copy_yields_to_the_global_install_without_tool_conflict(box):
    home, project = box
    proc = pi_sh(home, project, action="install")
    assert proc.returncode == 0, proc.stderr
    assert (project / ".pi/extensions/memory-bank-graph-rag.ts").is_file()
    install(home, project)
    result = sdk_extension_load(home, project)
    assert not [e for e in result["errors"] if "conflicts" in e], result["errors"]
    owners = [path for path, tools in result["tools"] if "code_context" in tools]
    assert owners == [str(agent_dir(home) / "extensions/memory-bank-graph-rag.ts")]


def managed_layout(home, version="1.1.0-test"):
    assert SDK is not None
    install_root = agent_dir(home) / "install"
    release = install_root / "releases" / version
    release.mkdir(parents=True)
    # The SDK's node_modules holds its siblings (jiti, typebox), as in a real release.
    (release / "node_modules").symlink_to(SDK.parents[1], target_is_directory=True)
    (install_root / "current-version").write_text(version + "\n")


def env_without_pi(home, extra=None):
    env = env_for(home)
    env.pop("MB_PI_SDK_ROOT", None)
    node = shutil.which("node")
    assert node is not None
    env["PATH"] = f"{Path(node).parent}:/usr/bin:/bin"
    return {**env, **(extra or {})}


@needs_sdk
def test_mb_pi_finds_the_sdk_of_a_managed_pi_install_without_pi_on_path(managed):
    assert SDK is not None
    home, project = managed
    managed_layout(home)
    proc = subprocess.run(
        [str(agent_dir(home) / "bin" / "mb-pi"), "--check"],
        cwd=project,
        env=env_without_pi(home),
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["ready"] is True
    assert report["sdkVersion"] == json.loads((SDK / "package.json").read_text())["version"]


@needs_sdk
def test_explicit_sdk_root_wins_over_the_managed_install(managed, tmp_path):
    home, project = managed
    managed_layout(home)
    bogus = tmp_path / "no sdk here"
    proc = subprocess.run(
        [str(agent_dir(home) / "bin" / "mb-pi"), "--check"],
        cwd=project,
        env=env_without_pi(home, {"MB_PI_SDK_ROOT": str(bogus)}),
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode != 0
    assert str(bogus) in proc.stderr


def test_mb_pi_invalid_sdk_manifest_reports_the_exact_path(box, tmp_path):
    home, project = box
    install(home, project)
    bogus = tmp_path / "broken sdk"
    bogus.mkdir()
    manifest = bogus / "package.json"
    manifest.write_text("{broken")
    proc = subprocess.run(
        [str(agent_dir(home) / "bin" / "mb-pi"), "--check"],
        env=env_for(home, {"MB_PI_SDK_ROOT": str(bogus)}),
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert proc.returncode != 0
    assert "Invalid Pi package manifest" in proc.stderr
    assert str(manifest) in proc.stderr


def test_mb_pi_runs_under_the_node_that_pi_installed(box, tmp_path):
    home, project = box
    install(home, project)
    data = tmp_path / "xdg data"
    pi_node = data / "pi-node" / "current" / "bin"
    pi_node.mkdir(parents=True)
    marker = tmp_path / "pi-node-used"
    (pi_node / "node").write_text(
        f'#!/bin/sh\ntouch "{marker}"\nexec "{shutil.which("node")}" "$@"\n'
    )
    (pi_node / "node").chmod(0o755)
    proc = subprocess.run(
        [str(agent_dir(home) / "bin" / "mb-pi"), "--help"],
        cwd=project,
        env=env_for(home, {"XDG_DATA_HOME": str(data)}),
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert marker.exists()
