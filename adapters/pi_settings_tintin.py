"""Determine authority over the exact Tintin entry on the observed settings leaf."""

import os
from pathlib import Path

import pi_settings_publication as publication
from pi_settings_io import JSONDict
from pi_settings_ledger import TINTIN_LINKS


def entry(source: str) -> JSONDict:
    return {"source": source, "extensions": []}


def configured(packages: object, source: str) -> list[object]:
    if not isinstance(packages, list):
        raise ValueError("packages must be an array")
    name = source.rsplit("@", 1)[0]

    def matches(item: object) -> bool:
        src = item.get("source") if isinstance(item, dict) else item
        return isinstance(src, str) and (src == name or src.startswith(name + "@"))

    return [item for item in packages if matches(item)]


def claimed(ownership: JSONDict) -> bool:
    return ownership.get("tintin_entry") in ("added", "created")


def live_witness(root: Path, ownership: JSONDict, before: os.stat_result | None) -> JSONDict | None:
    for key in reversed(TINTIN_LINKS):
        witness = ownership.get(key)
        if witness and publication.was_published(root, witness, before):
            return witness
    return None


def authority(ownership: JSONDict, source: str, installed: list[object], live: JSONDict | None
              ) -> tuple[JSONDict | None, str | None, bool]:
    """Return the removable entry, original kind and whether authority was lost."""
    kind = ownership.get("tintin_entry")
    if ownership.get("tintin_disowned"):
        return None, kind, True
    pending = ownership.get("tintin_pending")
    current = entry(source)
    # Only the historical 0.19.0 format is allowed to be unbound.
    previous = entry(ownership.get("tintin_source", source.rsplit("@", 1)[0] + "@0.19.0"))
    if pending and live and installed == [current]:
        return current, pending["tintin_entry"], False
    if claimed(ownership) and installed == [previous] and (previous != current or live):
        return previous, kind, False
    lost = bool((pending and current in installed) or (claimed(ownership) and previous == current and not live))
    return None, kind, lost
