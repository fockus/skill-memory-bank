"""Discover sources, chunk, (optionally) embed, and persist the recall index.

I-132 discipline: every write goes through a non-blocking flock — concurrent
callers skip instead of stacking. The default BM25 branch is fully numpy-free
(meta.jsonl + manifest.json + df.json for the recall floor; a stale vectors.npy is
deleted), so the
per-prompt catch-up path imports nothing heavier than stdlib + the chunker.
The embeddings branch is opt-in, lazy-imports numpy/fastembed, and holds the
machine-wide model singleton lock, so at most one model-loading process can
exist per machine.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

from bm25 import postings_current, postings_doc_freqs, write_postings
from semantic_chunk import chunk_markdown, chunk_transcript

BM25_MODEL = "__bm25__"  # model.txt sentinel: chunk-only index, no vectors

_SKIPPED_LOCKED = {"indexed": 0, "sources": 0, "skipped": "locked"}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()[:16]


def _transcript_dir(mb_root: Path):
    # ~/.claude/projects/<slug>/  where slug = project path with / and . → -
    proj = mb_root.parent
    slug = str(proj).replace("/", "-").replace(".", "-")
    cand = Path.home() / ".claude" / "projects" / slug
    return cand if cand.is_dir() else None


# Folders of documents, searched at any depth. Too much text to encode, so the embeddings
# backend leaves them out and `/mb recall` reaches them there by its lexical pass.
DOCUMENTS = (
    ("reports", "report"),
    ("specs", "spec"),
    ("plans", "plan"),
    ("context", "spec"),
    ("experiments", "report"),
)
_SKIP_DIRS = {"archive", "superseded", "tmp"}


def _documents(mb_root: Path) -> list[tuple[str, str, str]]:
    """Reports, specs and plans of the bank and of every user in it. Prompts written for an
    agent (`*.prompt.md`) and archived files are not memory; a link out of the bank is not followed."""
    items = []
    for base in (mb_root, *sorted(mb_root.glob("users/*/"))):
        for sub, kind in DOCUMENTS:
            for f in sorted((base / sub).rglob("*.md")):
                rel = f.relative_to(mb_root)
                if _SKIP_DIRS & set(rel.parts) or f.name.endswith(".prompt.md") or f.is_symlink():
                    continue
                items.append((str(f), kind, rel.as_posix()))
    return items


INLINE_BYTES = 1_500_000  # about a second of chunking; a larger backlog goes to the background


def pending_bytes(mb_root, index_dir) -> int:
    """Size of the sources that the next pass has to chunk."""
    known = _load_manifest(Path(index_dir)) if postings_current(index_dir) else {}
    total = 0
    for path, _, sid in _discover(Path(mb_root)):
        with contextlib.suppress(OSError):
            st = os.stat(path)
            if known.get(sid, {}).get("mtime") != st.st_mtime:
                total += st.st_size
    return total


def _load_manifest(index_dir: Path) -> dict:
    try:
        return json.loads((index_dir / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}


def changed_since(mb_root: Path, stamp: float) -> bool:
    """A source newer than ``stamp``. Session logs change every turn and have their own marker."""
    for path, kind, _ in _discover(mb_root):
        with contextlib.suppress(OSError):
            if kind not in ("session", "transcript") and os.path.getmtime(path) > stamp:
                return True
    return False


def _discover(mb_root: Path, documents: bool = True) -> list[tuple[str, str, str]]:
    """Return (abs_path, kind, source_id) for every indexable source.

    Durable decision files (agreements, progress, lessons, backlog) are first-class
    recall sources, notes and progress of every user of a shared bank included: the
    path in the answer shows whose they are. Raw transcripts are opt-in (MB_SEMANTIC_INDEX_TRANSCRIPTS=1):
    session summaries already distill them, and unbounded transcript corpora
    are what made reindexers eat gigabytes (I-132).
    """
    items: list[tuple[str, str, str]] = []
    files = (
        ("agreements.md", "agreement"),
        ("agreements-pending.md", "agreement"),
        ("progress.md", "progress"),
        ("lessons.md", "lesson"),
        ("backlog.md", "backlog"),
    )
    for base in (mb_root, *sorted(mb_root.glob("users/*/"))):
        for fname, kind in files:
            f = base / fname
            if f.is_file():
                items.append((str(f), kind, f.relative_to(mb_root).as_posix()))
        for sub, kind in (("wiki", "wiki"), ("session", "session"), ("notes", "note")):
            for f in sorted((base / sub).glob("*.md")):
                items.append((str(f), kind, f.relative_to(mb_root).as_posix()))
    if documents:
        items += _documents(mb_root)
    if os.environ.get("MB_SEMANTIC_INDEX_TRANSCRIPTS", "0") == "1":
        td = _transcript_dir(mb_root)
        if td:
            for f in sorted(td.glob("*.jsonl")):
                items.append((str(f), "transcript", f"transcript/{f.name}"))
    return items


def index_sources(mb_root, index_dir, sources=None, full=False, backend=None) -> dict:
    from searcher import model_lock_path, resolve_backend, try_lock  # no cycle at load time

    index_dir = Path(index_dir)
    with try_lock(index_dir / ".write.lock") as got:
        if not got:
            return dict(_SKIPPED_LOCKED)
        if resolve_backend(backend) == "embeddings":
            with try_lock(model_lock_path()) as got_model:
                if not got_model:
                    return dict(_SKIPPED_LOCKED)
                return _index_embeddings(Path(mb_root), index_dir, sources, full)
        return _index_bm25(Path(mb_root), index_dir, sources, full)


def prune_index(mb_root, index_dir) -> dict:
    """Drop index entries whose sources are gone. Locked; backend-aware."""
    from searcher import try_lock

    index_dir = Path(index_dir)
    with try_lock(index_dir / ".write.lock") as got:
        if not got:
            return {"pruned": 0, "skipped": "locked"}
        keep = {sid for _, _, sid in _discover(Path(mb_root))}
        if _read_model(index_dir) != BM25_MODEL:
            return _prune_embeddings(index_dir, keep)
        blocks = _load_meta_state(index_dir)
        if not blocks:
            return {"pruned": 0}
        before = len(blocks)
        gone = {s for s in blocks if s not in keep}
        blocks = {s: b for s, b in blocks.items() if s in keep}
        _save_meta_state(index_dir, blocks, gone)
        return {"pruned": before - len(blocks)}


# ---- BM25 branch: numpy-free meta store ----


def _read_model(index_dir: Path) -> str:
    try:
        return (index_dir / "model.txt").read_text().strip()
    except OSError:
        return ""


def _load_meta_state(index_dir: Path) -> dict:
    """manifest + flat meta rows → {source: {mtime, sha, meta}}; {} when absent/corrupt."""
    try:
        manifest = json.loads((index_dir / "manifest.json").read_text())
        lines = (index_dir / "meta.jsonl").read_text().splitlines()
        meta = [json.loads(line) for line in lines if line.strip()]
        blocks = {}
        for src, info in manifest.items():
            blocks[src] = {
                "mtime": info["mtime"],
                "sha": info["sha"],
                "meta": [meta[i] for i in info.get("rows", [])],
            }
        # A pass killed between the two files leaves rows under the wrong source: start over.
        if sum(len(b["meta"]) for b in blocks.values()) != len(meta) or any(
            row.get("source") != src for src, b in blocks.items() for row in b["meta"]
        ):
            return {}
        return blocks
    except Exception:
        return {}


def _save_meta_state(index_dir: Path, blocks: dict, changed=None) -> None:
    """Persist the blocks. ``changed``: the sources that differ from the index on disk (None = all)."""
    index_dir.mkdir(parents=True, exist_ok=True)
    if changed is not None and not postings_current(index_dir):
        changed = None
    meta, manifest, cursor = [], {}, 0
    for src in sorted(blocks):
        blk = blocks[src]
        n = len(blk["meta"])
        manifest[src] = {
            "mtime": blk["mtime"],
            "sha": blk["sha"],
            "rows": list(range(cursor, cursor + n)),
        }
        meta.extend(blk["meta"])
        cursor += n
    meta_text = "\n".join(json.dumps(m, ensure_ascii=False) for m in meta)
    written = _atomic_text(index_dir / "meta.jsonl", meta_text)
    if changed is None or changed:
        with contextlib.suppress(OSError, sqlite3.Error):  # search falls back to meta.jsonl
            write_postings(index_dir, blocks, changed)
    if written or not (index_dir / "df.json").exists():
        # Document frequencies for the per-prompt recall floor (recall_floor.py).
        from recall_floor import TERMS, compute_doc_freqs

        try:
            n, freqs = postings_doc_freqs(index_dir)
            df = {"n": n, "df": freqs, "terms": TERMS}
        except (OSError, sqlite3.Error):
            df = compute_doc_freqs([str(m.get("text", "")) for m in meta])
        _atomic_text(index_dir / "df.json", json.dumps(df, ensure_ascii=False))
    _atomic_text(index_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False))
    _atomic_text(index_dir / "model.txt", BM25_MODEL)
    # Stale cosine data must not survive a backend switch — rows no longer align.
    (index_dir / "vectors.npy").unlink(missing_ok=True)


def _atomic_text(path: Path, text: str) -> bool:
    """Write ``text`` atomically; an unchanged file is left alone. True when written."""
    with contextlib.suppress(OSError):
        if path.read_text() == text:
            return False
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)
    return True


def _index_bm25(mb_root: Path, index_dir: Path, sources, full) -> dict:
    blocks = _load_meta_state(index_dir) if _read_model(index_dir) == BM25_MODEL else {}
    discovered = _discover(mb_root)
    if sources:  # restrict to explicit paths (incremental)
        want = set(sources)
        discovered = [d for d in discovered if d[0] in want or d[2] in want]

    indexed = 0
    changed: set[str] = set()
    for path, kind, sid in discovered:
        try:
            raw = Path(path).read_text(errors="ignore")
        except Exception:
            continue
        mtime = os.path.getmtime(path)
        sha = _sha(raw)
        blk = blocks.get(sid)
        if not full and blk and blk["sha"] == sha and blk["mtime"] == mtime:
            continue
        chunks = (
            chunk_transcript(raw, sid) if kind == "transcript" else chunk_markdown(raw, sid, kind)
        )
        changed.add(sid)
        if not chunks:
            blocks.pop(sid, None)
            continue
        blocks[sid] = {"mtime": mtime, "sha": sha, "meta": list(chunks)}
        indexed += 1

    # Prune only on a full-corpus pass; an incremental (sources=…) call must not drop others.
    if not sources:
        keep = {d[2] for d in discovered}
        changed |= {s for s in blocks if s not in keep}
        blocks = {s: b for s, b in blocks.items() if s in keep}
    _save_meta_state(index_dir, blocks, changed)
    return {"indexed": indexed, "sources": len(blocks)}


# ---- embeddings branch: opt-in, lazy heavy imports, model singleton held ----


def _index_embeddings(mb_root: Path, index_dir: Path, sources, full) -> dict:
    # I-134: fastembed loads lazily inside Embedder.embed(), so a python
    # without the deps dies mid-run, not at import — catch the WHOLE branch.
    try:
        return _index_embeddings_impl(mb_root, index_dir, sources, full)
    except ImportError as e:
        # A manual embeddings reindex used to be fully mute here (fail-safe
        # swallowed it). Hooks silence stderr, humans now see why:
        with contextlib.suppress(Exception):
            print(
                f"[mb-semantic] embeddings backend unavailable ({e}) — install deps via "
                "hooks/mb-semantic-bootstrap.sh or run through hooks/mb-reindex.sh "
                "(they pick the venv python)",
                file=sys.stderr,
            )
        raise


def _index_embeddings_impl(mb_root: Path, index_dir: Path, sources, full) -> dict:
    from semantic_embed import DEFAULT_MODEL, Embedder
    from semantic_store import Store

    model = os.environ.get("MB_SEMANTIC_MODEL", DEFAULT_MODEL)
    store = Store(index_dir)
    store.load()
    store.set_model(model)  # resets blocks if model (or backend) changed
    emb = Embedder(model)

    discovered = _discover(mb_root, documents=False)
    if sources:  # restrict to explicit paths (incremental)
        want = set(sources)
        discovered = [d for d in discovered if d[0] in want or d[2] in want]

    indexed = 0
    for path, kind, sid in discovered:
        try:
            raw = Path(path).read_text(errors="ignore")
        except Exception:
            continue
        mtime = os.path.getmtime(path)
        sha = _sha(raw)
        if not full and not store.needs_reindex(sid, mtime, sha):
            continue
        chunks = (
            chunk_transcript(raw, sid) if kind == "transcript" else chunk_markdown(raw, sid, kind)
        )
        if not chunks:
            store.remove(sid)
            continue
        store.upsert(sid, mtime, sha, chunks, emb.embed([c["text"] for c in chunks]))
        indexed += 1

    if not sources:
        store.prune(keep={d[2] for d in _discover(mb_root, documents=False)})
    store.save()
    return {"indexed": indexed, "sources": len(store.sources())}


def _prune_embeddings(index_dir: Path, keep: set) -> dict:
    from semantic_store import Store

    store = Store(index_dir)
    if not store.load():
        return {"pruned": 0}
    before = len(store.sources())
    store.prune(keep=keep)
    store.save()
    return {"pruned": before - len(store.sources())}
