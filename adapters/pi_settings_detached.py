"""Hand off a proven standalone native settings removal to full teardown."""

import errno
import os
from pathlib import Path

import pi_settings_publication as publication
from pi_settings_io import JSONDict, publish, read_json, require_unchanged, sync_json


class DetachedCleanup:
    """One witness, journaled before publishing the standalone replacement."""

    def __init__(self, root: Path, settings: Path) -> None:
        self.root = root
        self.settings = settings
        self.path = root / "detached-settings.json"
        self.pending = self.path.with_suffix(".json.pending")
        self.receipt, self.observed = read_json(self.path)
        self.pending_receipt, self.pending_observed = read_json(self.pending)
        if self.present and self.pending_observed is not None:
            raise ValueError("conflicting detached Pi settings receipts")
        if self.present:
            publication.inspect(root, self.receipt)
        if self.pending_observed is not None:
            publication.inspect(root, self.pending_receipt)

    @property
    def present(self) -> bool:
        return self.observed is not None

    def matches(self, live: os.stat_result | None) -> bool:
        return self.present and publication.was_published(self.root, self.receipt, live)

    def resume(self, live: os.stat_result | None) -> bool:
        """Recognize a published removal, or abandon an obsolete intent."""
        if self.matches(live):
            publication.sync_directory(self.settings.parent)
            publication.sync_directory(self.root / self.receipt["dir"])
            return True
        self.retire()
        return False

    def publish(self, data: JSONDict, before: os.stat_result | None) -> None:
        pending_stat = None

        def record_pending(receipt: JSONDict) -> None:
            nonlocal pending_stat
            require_unchanged(self.path, None)
            fd = os.open(self.pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as out:
                sync_json(out, None, receipt)
                pending_stat = os.fstat(out.fileno())
            publication.sync_directory(self.root)

        # The pending leaf identifies owned staging but cannot prove publication.
        candidate, _ = publication.stage(self.root, lambda out: sync_json(out, before, data),
                                         before_write=record_pending)
        require_unchanged(self.pending, pending_stat)
        publish(self.pending, self.path, None)
        publish(candidate, self.settings, before)
        publication.sync_directory(candidate.parent)

    def retire(self) -> None:
        leaf, observed, receipt = ((self.path, self.observed, self.receipt) if self.present
                                   else (self.pending, self.pending_observed, self.pending_receipt))
        if observed is None:
            return
        require_unchanged(leaf, observed)
        publication.discard(self.root, receipt)
        require_unchanged(leaf, observed)
        leaf.unlink()
        publication.sync_directory(self.root)
        try:
            self.root.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                raise
        else:
            publication.sync_directory(self.root.parent)
