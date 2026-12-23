"""Meta-only Okapi BM25 over the semantic store's meta.jsonl — the model-free hot path.

I-132: the default recall backend. Reads chunk metadata straight from the index
directory (no numpy, no vectors, no embedding model) and scores with Okapi BM25,
so a per-prompt search process stays ~tens of MB and returns in milliseconds.
The tokenizer mirrors ``memory_bank_skill.semantic_search.tokenize`` (code-aware
snake_case/camelCase splits, unicode tokens kept) — keep the two in sync until
the planned engine unification lands (backlog I-132). Memory recall then reduces
tokens to light stems (``terms``); code search does not.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sqlite3
from pathlib import Path

_TOKEN_SPLIT = re.compile(r"[\W_]+")  # split on underscore + non-(unicode word char)
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_K1 = 1.5
_B = 0.75

# Default per-`kind` ranking multipliers: durable decisions out-rank raw session
# logs at comparable relevance. Shared by this backend and the embeddings path
# (semantic_store imports these — single source of truth for recall ranking).
DEFAULT_SOURCE_WEIGHTS = {
    "wiki": 1.5,  # a topic page (scripts/mb-topic.py) sums up the sources below
    "agreement": 1.05,
    "progress": 1.0,
    "note": 1.0,
    "backlog": 1.0,
    "report": 0.95,
    "spec": 0.95,
    "plan": 0.95,
    "session": 0.95,
    "transcript": 0.85,
}


def source_weights():
    """Resolve per-kind ranking weights. ``MB_RECALL_SOURCE_WEIGHTS=off`` → None
    (pure relevance order). Otherwise the defaults, overlaid with any
    ``kind=factor`` pairs from the env (comma-separated). Unset → defaults."""
    raw = os.environ.get("MB_RECALL_SOURCE_WEIGHTS")
    if raw is not None and raw.strip().lower() == "off":
        return None
    weights = dict(DEFAULT_SOURCE_WEIGHTS)
    if raw:
        for pair in raw.split(","):
            if "=" in pair:
                k, _, v = pair.partition("=")
                with contextlib.suppress(ValueError):
                    weights[k.strip()] = float(v.strip())
    return weights


def tokenize(text: str) -> list[str]:
    """Code-aware tokenizer (mirror of memory_bank_skill.semantic_search.tokenize)."""
    tokens: list[str] = []
    for raw in _TOKEN_SPLIT.split(text):
        if not raw:
            continue
        parts = _CAMEL.findall(raw)
        if parts and sum(len(p) for p in parts) == len(raw):
            tokens.extend(p.lower() for p in parts)
        else:
            tokens.append(raw.lower())
    return tokens


# Inflection endings, longest first. Russian inflects heavily ("коммиты" / "коммитов",
# "языке" / "язык"); English mostly by -s/-ed/-ing. One strip per word, stem kept >= 3.
_RU_ENDING_TEXT = """иями ями ами ией ием иях ого его ому ему ыми ими ая яя ое ее ые ие ый ий ой ей
    ам ям ах ях ом ем ов ев ть ти ет ит ут ют ат ят ла ло ли ся сь а я о е ы и у ю ь й"""
_RU_ENDINGS = tuple(sorted(_RU_ENDING_TEXT.split(), key=len, reverse=True))
_EN_ENDINGS = ("ing", "ed", "s")


def stem(token: str) -> str:
    """Strip one inflection ending so word forms of one term match (light, no dictionary)."""
    if len(token) < 4 or not token.isalpha():
        return token
    cyrillic = "а" <= token[0] <= "я" or token[0] == "ё"
    for ending in _RU_ENDINGS if cyrillic else _EN_ENDINGS:
        if token.endswith(ending) and len(token) - len(ending) >= 3:
            return token if token.endswith("ss") else token[: -len(ending)]
    return token


def terms(text: str) -> list[str]:
    """Search terms of ``text``: tokens reduced to their stems."""
    return [stem(t) for t in tokenize(text)]


def load_meta(index_dir) -> list[dict]:
    """All indexed chunk rows from meta.jsonl (the flat, current corpus)."""
    path = Path(index_dir) / "meta.jsonl"
    try:
        raw = path.read_text()
    except OSError:
        return []
    rows = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(row, dict) and row.get("text"):
            rows.append(row)
    return rows


# ---- postings: the terms of every chunk on disk, so a query reads only its own terms ----

_DB = "postings.sqlite"
_DB_TERMS = "stem-1"  # bump when terms() changes
_SCHEMA = """
CREATE TABLE chunk (id INTEGER PRIMARY KEY, source TEXT, len INTEGER, row TEXT);
CREATE TABLE word (id INTEGER PRIMARY KEY, term TEXT UNIQUE);
CREATE TABLE post (word INTEGER, chunk INTEGER, tf INTEGER, PRIMARY KEY (word, chunk)) WITHOUT ROWID;
CREATE INDEX chunk_source ON chunk (source);
CREATE INDEX post_chunk ON post (chunk);
CREATE TABLE state (stamp TEXT);
"""


def _stamp(index_dir: Path) -> str:
    """Identity of meta.jsonl; postings built from another version of it are ignored."""
    st = (index_dir / "meta.jsonl").stat()
    return f"{_DB_TERMS}:{st.st_size}:{st.st_mtime_ns}"


def postings_current(index_dir) -> bool:
    try:
        with contextlib.closing(_open(Path(index_dir))) as db:
            return db is not None
    except (OSError, sqlite3.Error):
        return False


def _open(index_dir: Path):
    path = index_dir / _DB
    if not path.is_file():
        raise OSError("no postings")
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
    if db.execute("SELECT stamp FROM state").fetchone() != (_stamp(index_dir),):
        db.close()
        raise OSError("postings are out of step with meta.jsonl")
    return db


def write_postings(index_dir, blocks: dict, changed=None) -> None:
    """Bring the postings to ``blocks`` ({source: {"meta": rows}}). ``changed`` names the sources
    to replace; None rebuilds the file. The caller holds the index write lock."""
    index_dir = Path(index_dir)
    path = index_dir / _DB
    if changed is None:
        path.unlink(missing_ok=True)
    with contextlib.closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute(
            "PRAGMA secure_delete = ON"
        )  # text later marked <private> must leave the file too
        if changed is None:
            db.executescript(_SCHEMA)
        for source in blocks if changed is None else changed:
            db.execute(
                "DELETE FROM post WHERE chunk IN (SELECT id FROM chunk WHERE source = ?)", (source,)
            )
            db.execute("DELETE FROM chunk WHERE source = ?", (source,))
            for row in blocks.get(source, {}).get("meta", []):
                doc = terms(str(row.get("text", "")))
                counts: dict[str, int] = {}
                for t in doc:
                    counts[t] = counts.get(t, 0) + 1
                chunk = db.execute(
                    "INSERT INTO chunk (source, len, row) VALUES (?, ?, ?)",
                    (source, len(doc), json.dumps(row, ensure_ascii=False)),
                ).lastrowid
                db.executemany(
                    "INSERT OR IGNORE INTO word (term) VALUES (?)", [(t,) for t in counts]
                )
                db.executemany(
                    "INSERT INTO post SELECT id, ?, ? FROM word WHERE term = ?",
                    [(chunk, f, t) for t, f in counts.items()],
                )
        db.execute("DELETE FROM word WHERE id NOT IN (SELECT word FROM post)")
        db.execute("DELETE FROM state")
        db.execute("INSERT INTO state VALUES (?)", (_stamp(index_dir),))


def postings_doc_freqs(index_dir) -> tuple[int, dict]:
    """(chunks, {term: chunks with it}) straight from the postings; raises when they are not usable."""
    with contextlib.closing(_open(Path(index_dir))) as db:
        n = db.execute("SELECT count(*) FROM chunk").fetchone()[0]
        return n, dict(
            db.execute(
                "SELECT term, count(*) FROM post JOIN word ON word.id = post.word GROUP BY word.id"
            )
        )


def _candidates(index_dir, q_terms: list[str]):
    """(chunks, average length, {term: df}, [(row, length, {term: tf})]) for the query terms."""
    try:
        with contextlib.closing(_open(Path(index_dir))) as db:
            n, total = db.execute("SELECT count(*), coalesce(sum(len), 0) FROM chunk").fetchone()
            df: dict[str, int] = {}
            tfs: dict[int, dict[str, int]] = {}
            for t in set(q_terms):
                hits = db.execute(
                    "SELECT chunk, tf FROM post WHERE word = (SELECT id FROM word WHERE term = ?)",
                    (t,),
                ).fetchall()
                df[t] = len(hits)
                for chunk, tf in hits:
                    tfs.setdefault(chunk, {})[t] = tf
            rows = []
            for chunk, counts in tfs.items():
                length, row = db.execute(
                    "SELECT len, row FROM chunk WHERE id = ?", (chunk,)
                ).fetchone()
                rows.append((row, length, counts))
            return n, (total / n if n else 0.0) or 1.0, df, rows
    except (OSError, sqlite3.Error):
        pass
    # No usable postings (an index of an older version, a read-only disk): read every chunk.
    metas = load_meta(index_dir)
    docs = [terms(r["text"]) for r in metas]
    df = {t: 0 for t in q_terms}
    rows = []
    for meta, doc in zip(metas, docs, strict=True):
        counts = {t: doc.count(t) for t in df if t in doc}
        for t in counts:
            df[t] += 1
        if counts:
            rows.append((meta, len(doc), counts))
    n = len(docs)
    return n, (sum(map(len, docs)) / n if n else 0.0) or 1.0, df, rows


# One long report or session log must not fill the answer; registries keep every entry.
_PER_SOURCE = 2
_REGISTRIES = ("agreement", "backlog", "progress")


def search(index_dir, query: str, top_k: int = 5, weights=None) -> list[dict]:
    """Top-k Okapi BM25 hits over the indexed chunks; [] when nothing matches.

    Scores are BM25 (not cosine): only hits with at least one matching term
    survive, so there is no min-score knob on this path.
    """
    q_terms = terms(query)
    if not q_terms:
        return []
    n, avgdl, df, rows = _candidates(index_dir, q_terms)
    w = weights if weights is not None else {}
    scored: list[tuple[float, float, dict]] = []
    for raw, length, counts in rows:
        score = 0.0
        for t in q_terms:
            f = counts.get(t)
            if not f:
                continue
            idf = math.log(1.0 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * f * (_K1 + 1) / (f + _K1 * (1 - _B + _B * length / avgdl))
        if score > 0.0:
            row = json.loads(raw) if isinstance(raw, str) else raw
            scored.append((score * w.get(str(row.get("kind", "")), 1.0), score, row))

    scored.sort(key=lambda sr: (-sr[0], str(sr[2].get("source", "")), str(sr[2].get("anchor", ""))))
    out: list[dict] = []
    per_source: dict[str, int] = {}
    spare = []  # over the cap: used only when nothing else matches
    for _rank, score, row in scored:
        source = str(row.get("source", ""))
        per_source[source] = per_source.get(source, 0) + 1
        capped = per_source[source] > _PER_SOURCE and row.get("kind") not in _REGISTRIES
        (spare if capped else out).append(dict(row, score=round(score, 4)))
        if len(out) == top_k:
            break
    return (out + spare)[:top_k]
