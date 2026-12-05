"""Validate and reconcile the settings portion of Pi's native ownership ledger."""

import os
from pathlib import Path

import pi_settings_publication as publication
from pi_settings_io import JSONDict, leaf_stat, publish, read_json, sync_json, write_json

FILTER = "legacy_startup_filter"
TRANSITION = "settings_transition"
TINTIN_LINKS = ("tintin_witness", "tintin_rewrite")
REPLACED = {"relinquished": True, "replacement": True}


def _inode(value: object) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int and n >= 0 for n in value)


def _filter_state(root: Path, state: JSONDict) -> None:
    if not isinstance(state, dict):
        raise ValueError("invalid legacy startup filter ownership")
    if "relinquished" in state:
        flags = {key: value for key, value in state.items() if key != "witness"}
        if flags.keys() not in ({"relinquished"}, REPLACED.keys()) or not all(value is True for value in flags.values()):
            raise ValueError("invalid relinquished legacy startup filter")
        if "witness" in state:
            publication.inspect(root, state["witness"])
        return
    if type(state.get("created_key")) is not bool:
        raise ValueError("invalid legacy startup filter ownership")
    # The standalone filter lane had unbound commits and intermediate intents.
    # Validate them for safe cleanup, but never upgrade them into live authority.
    if state.keys() - {"created_key", "witness", "settled", "removing"} or {"witness", "removing"} <= state.keys():
        raise ValueError("invalid legacy startup filter ownership")
    if "settled" in state and ("witness" not in state or type(state["settled"]) is not bool):
        raise ValueError("invalid legacy startup filter checkpoint")
    if "removing" in state:
        value = state["removing"]
        if not isinstance(value, list) or len(value) != 4 or any(type(n) is not int for n in value):
            raise ValueError("invalid legacy startup filter removal checkpoint")
    if "witness" in state:
        publication.inspect(root, state["witness"])


def validate_filter(root: Path, record: JSONDict, operation: str) -> None:
    if FILTER in record:
        _filter_state(root, record[FILTER])
    if TRANSITION not in record:
        return
    step = record[TRANSITION]
    if (not isinstance(step, dict) or step.keys() != {"witness", "before", "tintin", "filter"}
            or (type(step["tintin"]) is not bool and step["tintin"] not in ("added", "created"))
            or (step["before"] is not None and not _inode(step["before"]))
            or (step["filter"] is not None and type(step["filter"]) is not bool)
            or "tintin_pending" in record["settings"]
            or (step["tintin"] is True and "tintin_witness" not in record["settings"])
            or (isinstance(step["tintin"], str) and step["filter"] is None)):
        raise ValueError("invalid shared Pi settings transition")
    publication.inspect(root, step["witness"])
    if operation == "apply":
        raise ValueError("startup filter update is pending; run the skipped installer or retry teardown first")


class SettingsLedger:
    """One on-disk journal shared by the independent filter and Tintin claims."""

    def __init__(self, path: Path, root: Path, source: str, record: JSONDict, observed: os.stat_result | None) -> None:
        self.path, self.root, self.source = path, root, source
        self.record, self.observed = record, observed

    @property
    def tintin(self) -> JSONDict:
        return self.record.get("settings", {})

    @property
    def filter(self) -> JSONDict:
        return self.record.get(FILTER, {})

    def save(self, desired: JSONDict) -> None:
        if self.record != desired:
            if self.observed is None:
                raise ValueError("a native ledger is required to journal Pi settings ownership")
            write_json(self.path, self.observed, desired)
            self.record, self.observed = desired, leaf_stat(self.path)

    def publish(self, path: Path, before: os.stat_result | None, data: JSONDict, intent: JSONDict,
                *, slot: str | None = None) -> JSONDict:
        candidate, witness = publication.stage(self.root, lambda out: sync_json(out, before, data))
        if slot is None:
            slot = TRANSITION
            desired = {**self.record, slot: {**intent, "witness": witness}}
        else:
            desired = {**self.record, "settings": {**intent, slot: witness}}
        try:
            self.save(desired)
        except (OSError, ValueError):
            # Rename can succeed even when a later directory sync fails.
            current, _ = read_json(self.path)
            if (current.get(slot, {}).get("witness") if slot == TRANSITION else
                    current.get("settings", {}).get(slot)) != witness:
                publication.discard(self.root, witness)
            raise
        publish(candidate, path, before)
        publication.sync_directory(candidate.parent)
        return witness

    def retire(self, receipts: list[JSONDict], keep: list[JSONDict]) -> None:
        for index, receipt in enumerate(receipts):
            if receipt not in keep and receipt not in receipts[:index]:
                publication.discard(self.root, receipt)

    def settle(self, path: Path, before: os.stat_result | None) -> None:
        step = self.record.get(TRANSITION)
        if not step:
            return
        witness = step["witness"]
        new = self.record.copy()
        del new[TRANSITION]
        if publication.was_published(self.root, witness, before):
            publication.sync_directory(path.parent)
            publication.sync_directory(self.root / witness["dir"])
            if step["tintin"] is True:
                new["settings"] = {**self.tintin, "tintin_witness": witness}
                new["settings"].pop("tintin_rewrite", None)
            elif isinstance(step["tintin"], str):
                new["settings"] = {"tintin_entry": step["tintin"], "tintin_source": self.source,
                                   "tintin_witness": witness}
            if step["filter"] is not None:
                new[FILTER] = {"created_key": step["filter"], "witness": witness}
            elif "created_key" in self.filter:
                new.pop(FILTER)
        elif step["before"] != publication.identity(before) and step["filter"] is not None:
            # Neither the old nor the new observed publication. Copying the
            # right strings cannot acquire authority (even for filter-only).
            new[FILTER] = REPLACED
        old_tintin = [self.tintin[k] for k in TINTIN_LINKS if k in self.tintin]
        old_filter = self.filter.get("witness")
        keep = [new["settings"][k] for k in TINTIN_LINKS if k in new["settings"]]
        if live_filter := new.get(FILTER, {}).get("witness"):
            keep.append(live_filter)
        # Do not clear any cleanup pointer before its link is safely retired.
        self.retire([witness, *old_tintin, *([old_filter] if old_filter else [])], keep)
        self.save(new)
