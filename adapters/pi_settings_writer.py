"""Coordinate Pi settings edits invoked from the provisioner on standard input."""

import os
import sys
from pathlib import Path

import pi_legacy_filter as legacy
import pi_settings_publication as publication
import pi_settings_tintin as tintin
from opencode_files import checked
from pi_ownership import check_leaf, full_record_owned, read_full_record, validate
from pi_settings_detached import DetachedCleanup
from pi_settings_io import JSONDict, leaf_stat, read_json, require_unchanged, write_json
from pi_settings_ledger import FILTER, REPLACED, TINTIN_LINKS, TRANSITION, SettingsLedger

path = Path(os.environ["SETTINGS_FILE"])
rollback = Path(os.environ["ROLLBACK"])
ledger = Path(os.environ["LEDGER"])
action, source = os.environ["ACTION"], os.environ["SOURCE"]
SKILL = "~/.pi/agent/skills/memory-bank"


def merge_skill(data: JSONDict, *, add: bool = False) -> bool:
    raw = data.get("skills")
    skills = [] if raw is None else raw
    if not isinstance(skills, list):
        raise ValueError("skills must be an array")
    if add:
        merged = []
        for item in [SKILL, *skills]:
            if item not in merged:
                merged.append(item)
    else:
        merged = [item for item in skills if item != SKILL]
    if merged == skills:
        return False
    data["skills"] = merged
    return True


def disown() -> JSONDict:
    print("[pi-adapter] disowning Tintin settings without live publication proof", file=sys.stderr)
    return {"tintin_entry": "preexisting", "tintin_source": source, "tintin_disowned": True}


def observe_filter(book: SettingsLedger, data: JSONDict, before: os.stat_result | None) -> JSONDict:
    state = book.filter
    if "created_key" not in state:
        return state
    witness = state.get("witness")
    if not witness or not publication.was_published(rollback, witness, before):
        status = REPLACED
    elif legacy.EXCLUSION not in legacy.filters(data, path.parent)[0] or state.get("settled") is False:
        status = {"relinquished": True}
    else:
        return state
    # The tombstone prevents a stale re-add. Keep the cleanup pointer until
    # teardown (discarding a still-live link here would change its ctime).
    desired = {**status, **({"witness": witness} if witness else {})}
    book.save({**book.record, FILTER: desired})
    return desired


def replace_shared(book: SettingsLedger, data: JSONDict, before: os.stat_result | None,
                   carry_tintin: bool | str, carry_filter: bool | None, *, settle: bool = True) -> None:
    book.publish(path, before, data, {"before": publication.identity(before),
                                    "tintin": carry_tintin, "filter": carry_filter})
    if settle:
        book.settle(path, leaf_stat(path))


def retire(book: SettingsLedger, *, filter_too: bool = False, keep_tintin: JSONDict | None = None) -> None:
    receipts = [book.tintin[k] for k in TINTIN_LINKS if k in book.tintin]
    filter_link = book.filter.get("witness")
    if filter_too and filter_link:
        receipts.append(filter_link)
    keep = [r for r in (keep_tintin, filter_link if not filter_too else None) if r]
    book.retire(receipts, keep)


def edit_skill(book: SettingsLedger, data: JSONDict, before: os.stat_result | None) -> None:
    if "tintin_pending" in book.tintin:
        if merge_skill(data, add=action == "skill-add"):
            raise ValueError("Tintin publication is pending; retry native apply before merging the skill setting")
        return
    state = observe_filter(book, data, before)
    live = tintin.live_witness(rollback, book.tintin, before)
    if book.tintin.get("tintin_disowned") or (
            tintin.claimed(book.tintin) and book.tintin.get("tintin_source") == source and not live):
        disown()
        return
    if state.get("replacement"):
        return
    if live and tintin.configured(data.get("packages", []), source) != [tintin.entry(source)]:
        # A skipped apply must not rebind provenance after a user changes the pin.
        return
    if not merge_skill(data, add=action == "skill-add"):
        return
    if "created_key" in state:
        legacy.edit_filter(data.copy(), path.parent, "legacy-remove", state)
    if live or "created_key" in state:
        replace_shared(book, data, before, live is not None, state.get("created_key"))
    else:
        write_json(path, before, data)


def edit_legacy(book: SettingsLedger, data: JSONDict, before: os.stat_result | None) -> None:
    if action == "legacy-ready":
        if TRANSITION in book.record or "tintin_pending" in book.tintin:
            raise ValueError("Pi settings publication is pending")
        if legacy.filters(data, path.parent)[1]:
            raise ValueError(f"keeping bundled Pi prompts: user extension override for {legacy.TARGET}")
        return
    if "tintin_pending" in book.tintin:
        raise ValueError("Tintin publication is pending; complete native apply before editing its startup filter")
    installed = tintin.configured(data.get("packages", []), source)
    if installed != [tintin.entry(source)]:
        raise ValueError(f"keeping existing Tintin settings; {legacy.RECOVERY}")
    if action == "legacy-add":
        manifest, _ = read_json(path.parent / ".mb-global-extensions-manifest.json")
        companions = [f"extensions/{leaf.name}" for leaf in Path(os.environ["PYTHONPATH"]).glob("pi_native_*.mjs")]
        if not legacy.is_legacy(path.parent, manifest, book.record, companions, source):
            return
    state = observe_filter(book, data, before)
    created = "extensions" not in data
    if legacy.edit_filter(data, path.parent, action, state):
        live = tintin.live_witness(rollback, book.tintin, before)
        replace_shared(book, data, before, live is not None, created if action == "legacy-add" else None)
        if action == "legacy-add" and "created_key" not in book.filter:
            raise ValueError(f"Pi settings changed during startup filter publication; {legacy.RECOVERY}")


def add_tintin(book: SettingsLedger, data: JSONDict, before: os.stat_result | None) -> None:
    packages = data.get("packages", [])
    installed = tintin.configured(packages, source)
    entry = tintin.entry(source)
    live = tintin.live_witness(rollback, book.tintin, before)
    owned, kind, lost = tintin.authority(book.tintin, source, installed, live)
    committed: JSONDict = {"tintin_entry": "preexisting", "tintin_source": source}
    if lost:
        committed = disown()
    elif owned is not None:
        committed = {"tintin_entry": kind, "tintin_source": owned["source"]}
        if owned == entry:
            committed["tintin_witness"] = live
    retire(book, keep_tintin=committed.get("tintin_witness"))
    if "tintin_pending" in book.tintin or "tintin_rewrite" in book.tintin:
        book.save({**book.record, "settings": committed})
    if not lost and (not installed or (owned is not None and owned != entry)):
        state = observe_filter(book, data, before)
        if "created_key" in state:
            legacy.edit_filter(data.copy(), path.parent, "legacy-remove", state)
        kind = kind if owned is not None else ("created" if before is None else "added")
        if kind is None:
            raise ValueError("owned Tintin entry has no rollback kind")
        planned = {"tintin_entry": kind, "tintin_source": source}
        if owned is None:
            packages.append(entry)
            data["packages"] = packages
        else:
            packages[packages.index(owned)] = entry
        if "created_key" in state:
            # Native opt-in can provision a missing pin; only the unchanged
            # exclusion is carried over from the old publication.
            replace_shared(book, data, before, kind, state["created_key"])
            if not tintin.live_witness(rollback, book.tintin, leaf_stat(path)):
                raise ValueError("could not commit the shared Tintin settings publication")
            committed = book.tintin
        else:
            intent = {**(committed if owned is not None else {}), "tintin_pending": planned}
            witness = book.publish(path, before, data, intent, slot="tintin_witness")
            committed = {**planned, "tintin_witness": witness}
    elif installed != [entry]:
        print(f"[pi-adapter] keeping existing Tintin settings; ordinary Pi requires {entry!r}", file=sys.stderr)
    book.save({**book.record, "settings": committed})
    print(committed["tintin_entry"])


def remove_settings(book: SettingsLedger, data: JSONDict, before: os.stat_result | None,
                    detached: DetachedCleanup | None = None) -> None:
    if detached and detached.resume(before):
        retire(book, filter_too=True)
        return
    state = observe_filter(book, data, before)
    installed = tintin.configured(data.get("packages", []), source)
    live = tintin.live_witness(rollback, book.tintin, before)
    owned, kind, lost = tintin.authority(book.tintin, source, installed, live)
    if lost:
        disown()
    full = action == "remove-full"
    skill_changed = full and not lost and not state.get("replacement") and merge_skill(data)
    # Full teardown checks this after the settings checkpoint and file removal.
    filter_changed = not full and "created_key" in state and not check_leaf(path.parent / legacy.TARGET, allow_link=True)
    filter_changed = filter_changed and legacy.edit_filter(data, path.parent, action, state)
    if owned is not None:
        data["packages"].remove(owned)
    if owned is not None and data == {"packages": []} and kind == "created":
        require_unchanged(path, before)
        path.unlink()
        publication.sync_directory(path.parent)
    elif owned is not None or skill_changed or filter_changed:
        if detached and owned is not None and live and isinstance(data.get("skills"), list) and SKILL in data["skills"]:
            detached.publish(data, before)
        elif full and "created_key" in state:
            replace_shared(book, data, before, False, state["created_key"], settle=False)
        elif filter_changed:
            replace_shared(book, data, before, False, None)
        else:
            write_json(path, before, data)
    if not full:
        retire(book, filter_too=True)


def remove_full(book: SettingsLedger) -> None:
    full_path = checked(os.environ["MB_PI_FULL_MANIFEST"])
    full, full_stat = read_full_record(full_path)
    if not full_record_owned(full):
        raise ValueError("full install record does not authorize Pi native teardown in this HOME")
    handled = full.get("pi_full_settings_handled", False)
    if type(handled) is not bool:
        raise ValueError("invalid full Pi settings rollback checkpoint")
    detached = DetachedCleanup(rollback, path)
    if not handled:
        if book.observed is not None or (detached.present and detached.matches(leaf_stat(path))):
            data, before = read_json(path)
            book.settle(path, before)
            if book.observed is not None and (not detached.matches(before)
                                               or tintin.live_witness(rollback, book.tintin, before)):
                # Refuse ambiguous exclusions before editing settings or checkpointing.
                state = observe_filter(book, data, before)
                if "created_key" in state:
                    legacy.edit_filter(data.copy(), path.parent, "legacy-remove", state)
                remove_settings(book, data, before)
            elif detached.matches(before) and merge_skill(data):
                write_json(path, before, data)
        if book.observed is not None or detached.present:
            publication.sync_directory(path.parent)
        full["pi_full_settings_handled"] = True
        write_json(full_path, full_stat, full)
    else:
        publication.sync_directory(full_path.parent)
    # If a shared write is still journaled, keep both cleanup pointers until
    # the post-file-removal settings step resolves it.
    if TRANSITION not in book.record:
        retire(book)
    detached.retire()


def main() -> None:
    record, ledger_stat = read_json(ledger)
    if ledger_stat is not None:
        validate(record, str(path.parent), str(rollback), source, action)
    book = SettingsLedger(ledger, rollback, source, record, ledger_stat)
    if action == "remove-full":
        remove_full(book)
        return
    if action in ("legacy-uninstall", "legacy-teardown-check") and FILTER not in record and TRANSITION not in record:
        return
    data, before = read_json(path)
    if action in ("check", "available"):
        installed = tintin.configured(data.get("packages", []), source)
        if action == "available" and installed != [tintin.entry(source)]:
            raise ValueError("pinned Tintin settings are not active")
        return
    if action != "legacy-ready":
        book.settle(path, before)
    if action == "legacy-teardown-check":
        state = observe_filter(book, data, before)
        if "created_key" in state:
            legacy.edit_filter(data.copy(), path.parent, "legacy-remove", state)
            print("defer")
    elif action == "legacy-uninstall":
        state = observe_filter(book, data, before)
        if ("created_key" in state and not check_leaf(path.parent / legacy.TARGET, allow_link=True)
                and legacy.edit_filter(data, path.parent, action, state)):
            replace_shared(book, data, before, False, None)
        retire(book, filter_too=True)
    elif action.startswith("legacy-"):
        edit_legacy(book, data, before)
    elif action in ("skill-add", "skill-remove"):
        edit_skill(book, data, before)
        if action == "skill-remove":
            DetachedCleanup(rollback, path).retire()
    elif action == "remove":
        remove_settings(book, data, before, DetachedCleanup(rollback, path))
    elif action == "add":
        add_tintin(book, data, before)
    else:
        raise ValueError(f"unknown Pi settings action: {action}")


try:
    main()
except (OSError, ValueError) as exc:
    sys.exit(f"[pi-adapter] could not complete Pi settings.json {action}: {exc}")
