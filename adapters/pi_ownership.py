"""Read-only validation of Pi installer ownership records and paths."""

import os
import re
import stat
import sys
from functools import cache
from pathlib import Path

from opencode_files import manifest
from pi_settings_io import JSONDict, read_json, require_unchanged
from pi_settings_ledger import FILTER, TRANSITION, validate_filter
from pi_settings_publication import inspect


def full_record_owned(data: dict[str, object]) -> bool:
    """Authorize full native teardown only for the matching installation HOME."""
    extensions = data.get("extensions_installed")
    return data.get("home") == os.environ["HOME"] and (
        data.get("pi_global_extensions_owned") is True
        or (
            "pi_global_extensions_owned" not in data
            and isinstance(extensions, list)
            and all(isinstance(host, str) for host in extensions)
            and "pi" in extensions
        )
    )



def read_full_record(path: Path) -> tuple[JSONDict, os.stat_result | None]:
    directories(path.parent)
    data, observed = read_json(path)
    manifest(str(path))  # Keep the existing file-list/backups validation.
    require_unchanged(path, observed)
    return data, observed

allowed = re.compile(
    r"bin/mb-pi(?:\.mjs)?|agents/(?:mb-[a-z0-9-]+|codex-reviewer|plan-verifier)\.md|"
    r"extensions/(?:memory-bank-(?:session|graph-rag|subagent)\.ts|"
    r"pi_subagent_dispatch_core\.mjs|pi_native_[a-z0-9_]+\.mjs)"
)


def mode(path: Path) -> int | None:
    try:
        return path.lstat().st_mode
    except FileNotFoundError:
        return None


@cache
def directories(path: Path) -> None:
    if path == path.parent:
        return
    directories(path.parent)
    observed = mode(path)
    # macOS provides these two system aliases for temporary/user paths.
    if sys.platform == "darwin" and str(path) in ("/var", "/tmp"):
        if observed is not None and stat.S_ISLNK(observed) and os.path.realpath(path) == f"/private{path}":
            directories(Path(f"/private{path}"))
            return
    if observed is not None and not stat.S_ISDIR(observed):
        raise ValueError(f"unsafe directory ancestor: {path}")


def check_leaf(path: Path, *, allow_link: bool = False) -> bool:
    directories(path.parent)
    observed = mode(path)
    if observed is None:
        return False
    if not stat.S_ISREG(observed) and not (allow_link and stat.S_ISLNK(observed)):
        raise ValueError(f"unsafe file type: {path}")
    return True


def validate(data: object, root: str, preimages: str, tintin: str, operation: str) -> list[str]:
    if (not isinstance(data, dict) or not {"files", "settings"} <= data.keys()
            or data.keys() - {"files", "settings", FILTER, TRANSITION}):
        raise ValueError("expected a Pi ownership object with files and settings")
    files, settings = data["files"], data["settings"]
    if not isinstance(files, dict) or not isinstance(settings, dict):
        raise ValueError("Pi ownership files/settings must be objects")
    legacy = tintin.rsplit("@", 1)[0] + "@0.19.0"
    journal_keys = {"tintin_pending", "tintin_witness", "tintin_rewrite", "tintin_disowned"}
    committed = {key: value for key, value in settings.items() if key not in journal_keys}
    kind = committed.get("tintin_entry")
    source = committed.get("tintin_source", legacy)
    if committed and (committed.keys() - {"tintin_entry", "tintin_source"}
                      or kind not in ("added", "created", "preexisting") or source not in (tintin, legacy)):
        raise ValueError("invalid Tintin settings ownership")
    if "tintin_pending" in settings:
        pending = settings["tintin_pending"]
        if (not isinstance(pending, dict) or set(pending) != {"tintin_entry", "tintin_source"}
                or pending["tintin_source"] != tintin or pending["tintin_entry"] not in ("added", "created")
                or (committed and (kind != pending["tintin_entry"] or source != legacy))):
            raise ValueError("invalid pending Tintin settings ownership")
    if "tintin_disowned" in settings and (
            settings["tintin_disowned"] is not True or kind != "preexisting" or source != tintin
            or set(settings) & (journal_keys - {"tintin_disowned"})):
        raise ValueError("invalid relinquished Tintin settings ownership")
    if "tintin_witness" in settings:
        if "tintin_pending" not in settings and not (kind in ("added", "created") and source == tintin):
            raise ValueError("unexpected Tintin publication witness")
        inspect(Path(preimages), settings["tintin_witness"])
    if "tintin_rewrite" in settings:
        if ("tintin_witness" not in settings or "tintin_pending" in settings
                or settings["tintin_witness"] == settings["tintin_rewrite"]):
            raise ValueError("invalid Tintin settings rewrite")
        inspect(Path(preimages), settings["tintin_rewrite"])
    if operation == "available" and (not committed or source != tintin or "tintin_pending" in settings):
        raise ValueError("native settings ownership is not complete")
    validate_filter(Path(preimages), data, operation)
    entries = []
    prefix = root + "/"
    for path, record in files.items():
        rel = path.removeprefix(prefix)
        if rel == path or not allowed.fullmatch(rel):
            raise ValueError(f"unmanaged destination: {path!r}")
        if not isinstance(record, dict) or set(record) != {"sha256", "preimage"}:
            raise ValueError(f"invalid ownership entry: {path}")
        digest, image = record["sha256"], record["preimage"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"invalid ownership hash: {path}")
        check_leaf(Path(path), allow_link=True)
        action = "remove"
        if image is not None:
            if image != f"{preimages}/{rel}":
                raise ValueError(f"unsafe preimage for {path}")
            # A prior attempt may already have restored this file; don't
            # remove it even if the restored bytes match the installed hash.
            action = "restore" if check_leaf(Path(image), allow_link=True) else "keep"
        entries.append(f"{rel}\t{digest}\t{action}")
    return entries


def read_ledger(root: str, ledger: str, preimages: str, tintin: str, operation: str) -> str:
    base = Path(root)
    if not base.is_absolute() or ".." in base.parts:
        raise ValueError("invalid Pi agent directory")
    has_manifest = check_leaf(base / ".mb-global-extensions-manifest.json")
    has_ledger = check_leaf(Path(ledger))
    if not has_ledger and has_manifest:
        raise ValueError(f"missing ledger with existing native install manifest: {ledger}")
    if has_ledger or operation in ("apply", "settings", "available"):
        directories(Path(preimages))
        check_leaf(base / "settings.json")
    if operation == "available" and not (has_manifest and has_ledger):
        raise ValueError("no complete native installation")
    if operation == "apply":
        # Validate even previously unrecorded write locations. A regular bin
        # blocker is not followed; the launcher writer will fail at mkdir.
        for name in ("extensions", "agents", "bin"):
            directories(Path(preimages, name))
            if name != "bin" or (base / name).is_symlink():
                directories(base / name)
    if not has_ledger:
        return "absent"
    data, observed = read_json(Path(ledger))
    if observed is None:
        raise ValueError("ownership ledger disappeared during preflight")
    return "\n".join(validate(data, root, preimages, tintin, operation))


if __name__ == "__main__":
    if sys.argv[1] == "full-record-owned":
        try:
            print(int(full_record_owned(read_full_record(Path(sys.argv[2]))[0])))
        except (OSError, ValueError) as exc:
            sys.exit(f"[pi-adapter] could not read full install record: {exc}")
    else:
        try:
            sys.stdout.write(read_ledger(*sys.argv[1:]))
        except (OSError, ValueError) as exc:
            sys.exit(f"[pi-adapter] cannot safely read Pi ownership ledger: {exc}; restore it before retrying")
