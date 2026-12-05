"""AGR-119 policy for one reversible exclusion; never writes settings or a ledger."""

import hashlib
import os
import stat
from pathlib import Path
from urllib.parse import unquote, urlsplit

TARGET = "extensions/memory-bank-subagent.ts"
EXCLUSION = "-" + TARGET
LEGACY_LOADER = "3e5676c576e0fdf340d3963fc496a413c1d7eead461ef3b56feb326c840c55ef"
RECOVERY = "restore the exact local Tintin package or explicitly opt in to native repair"


def filters(data: dict, agent: Path) -> tuple[list[str], list[str]]:
    entries = data.get("extensions", [])
    if not isinstance(entries, list) or any(not isinstance(item, str) for item in entries):
        raise ValueError("extensions must be an array of strings")
    matching = []
    absolute = str(agent / TARGET)
    for item in entries:
        modifier = item[:1]
        target = item[1:] if modifier in ("+", "-", "!") else item
        if target.startswith("~/"):
            target = str(Path.home() / target[2:])
        elif target.startswith("file://"):
            url = urlsplit(target)
            if url.netloc not in ("", "localhost"):
                continue
            target = unquote(url.path)
        literal = os.path.normpath(target.replace("\\", "/"))
        # POSIX normpath preserves two leading slashes; Pi's ! pattern matches
        # the ordinary absolute path. Normalize only for the override check.
        if modifier == "!" and literal.startswith("//"):
            literal = literal[1:]
        # Pi uses exact paths for +/- and minimatch for !. Do not decide a
        # glob, brace, extglob or escaped pattern is unrelated using fnmatch.
        ambiguous = modifier not in ("+", "-") and (
            target.startswith("!") or any(token in target for token in ("*", "?", "[", "]", "{", "}", "\\", "@(", "+(", "!("))
        )
        if literal in (TARGET, absolute) or (modifier == "!" and literal == Path(TARGET).name) or ambiguous:
            matching.append(item)
    return entries, matching


def is_legacy(agent: Path, manifest: dict, record: dict, companions: list[str], source: str) -> bool:
    """The caller ran the shared no-follow ledger/ancestor preflight first."""
    owned = record["files"]
    loader = str(agent / "extensions/pi_native_ordinary.mjs")
    if owned.get(loader, {}).get("sha256") != LEGACY_LOADER:
        return False
    native = manifest.get("native")
    files = manifest.get("files")
    required = {str(agent / rel) for rel in (TARGET, "extensions/pi_subagent_dispatch_core.mjs",
                "extensions/memory-bank-session.ts", "extensions/memory-bank-graph-rag.ts",
                "bin/mb-pi", "bin/mb-pi.mjs", *companions)}
    schema = manifest.get("schema_version")
    if (type(schema) is not int or schema != 1 or manifest.get("adapter") != "pi"
            or manifest.get("install_state") != "complete"
            or any(manifest.get(flag) is not True for flag in (
                "session_memory", "graph_rag", "subagent_dispatch", "managed_entrypoint"))
            or not isinstance(native, dict) or native.get("tintin_package") != source
            or native.get("default_backend") != "tintin"
            or native.get("entrypoint") != str(agent / "bin/mb-pi")
            or native.get("tintin_entry") != record["settings"].get("tintin_entry")
            or not isinstance(files, list) or any(not isinstance(path, str) for path in files)
            or len(files) != len(owned) or set(files) != owned.keys() or not required <= owned.keys()):
        raise ValueError(f"legacy Pi native manifest does not match the installation; {RECOVERY}")
    for path in owned:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise ValueError(f"legacy Pi native asset is not a regular file: {path}; {RECOVERY}")
            if (path in required or Path(path).parent == agent / "extensions") and (
                    hashlib.file_digest(file, "sha256").hexdigest() != owned[path]["sha256"]):
                raise ValueError(f"legacy Pi native asset is not unchanged: {path}; {RECOVERY}")
    return True


def edit_filter(data: dict, agent: Path, action: str, state: dict) -> bool:
    """Change only the exact installer entry; the caller provides live authority."""
    entries, matches = filters(data, agent)
    owns_filter = "created_key" in state
    if action == "legacy-add":
        if matches:
            if not owns_filter or matches != [EXCLUSION]:
                raise ValueError(f"keeping existing Pi extension override(s) for {TARGET}; {RECOVERY}")
            return False
        if state.get("relinquished"):
            raise ValueError(f"the installer exclusion was relinquished; {RECOVERY}")
        data["extensions"] = [*entries, EXCLUSION]
        return True
    if not owns_filter or EXCLUSION not in entries:
        return False
    if entries.count(EXCLUSION) > 1:
        raise ValueError(f"ambiguous Pi extension overrides; resolve duplicate entries for {TARGET} and retry")
    data["extensions"] = [item for item in entries if item != EXCLUSION]
    if not data["extensions"] and state["created_key"]:
        del data["extensions"]
    return True
