"""Per-prompt recall injects only hits that clear the relevance floor, at most two.

The floor is idf-weighted query-term coverage (hooks/lib/recall_floor.py); the BM25
score alone grows with prompt length and let unrelated notes through.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "hooks" / "lib"))

import recall_floor  # noqa: E402
from indexer import index_sources  # noqa: E402

NOTES = {
    "closure-guard.md": "# Stop hook closure guard has no retry cap\n"
    "The Stop-hook closure guard runs the test suite on every stop and blocks "
    "closure forever on a red flow.",
    "release.md": "# Release checklist\nTag the version, publish to PyPI and npm, "
    "update the changelog and the landing page.",
    "graph.md": "# Code graph freshness\nThe code graph is rebuilt by a bounded "
    "catch-up under a lock when it is stale.",
}


# Session-log filler: common words are common in a real bank, so their idf is low.
FILLER = (
    "How does the team run a review and write the notes to the bank? We add a test, "
    "then run it, and the result goes to the log."
)


def _bank(tmp_path: Path) -> tuple[Path, Path]:
    mb = tmp_path / ".memory-bank"
    (mb / "notes").mkdir(parents=True)
    (mb / "session").mkdir()
    for name, body in NOTES.items():
        (mb / "notes" / name).write_text(body, encoding="utf-8")
    for i in range(6):
        (mb / "session" / f"2026-01-0{i + 1}_s.md").write_text(f"{FILLER} Session {i}.\n")
    idx = mb / ".index"
    index_sources(mb, idx, backend="bm25")
    return mb, idx


def _hits(mb: Path) -> list[dict]:
    rows = [json.loads(x) for x in (mb / ".index" / "meta.jsonl").read_text().splitlines()]
    return [dict(r, score=5.0) for r in rows]


def test_unrelated_prompt_keeps_no_hit(tmp_path):
    mb, idx = _bank(tmp_path)

    kept = recall_floor.filter_hits(
        "add a retry to the http client and write a test", _hits(mb), idx
    )

    assert kept == []


def test_related_prompt_keeps_at_most_two_best_hits(tmp_path):
    mb, idx = _bank(tmp_path)

    kept = recall_floor.filter_hits(
        "how does the stop hook closure guard run the test suite", _hits(mb), idx
    )

    assert 1 <= len(kept) <= recall_floor.MAX_HITS == 2
    assert kept[0]["source"] == "notes/closure-guard.md"


def test_index_writes_document_frequencies_for_the_floor(tmp_path):
    _mb, idx = _bank(tmp_path)

    df = json.loads((idx / "df.json").read_text())

    assert df["n"] == 9
    assert df["df"]["closure"] == 1


def test_missing_df_file_falls_back_to_the_meta_rows(tmp_path):
    mb, idx = _bank(tmp_path)
    (idx / "df.json").unlink()

    kept = recall_floor.filter_hits(
        "how does the stop hook closure guard run the test suite", _hits(mb), idx
    )

    assert kept and kept[0]["source"] == "notes/closure-guard.md"


def test_inflected_forms_count_as_the_same_term(tmp_path):
    mb, idx = _bank(tmp_path)
    (mb / "notes" / "lang.md").write_text(
        "# Язык репозитория\nКомментарии в коде и сообщения коммитов пишем на английском."
    )
    (mb / "notes" / "expiry.md").write_text(
        "# Lifetime\nA scoped agreement expires when its plan is done."
    )
    index_sources(mb, idx, backend="bm25")

    ru = recall_floor.filter_hits("на каком языке писать комментарии и коммиты", _hits(mb), idx)
    en = recall_floor.filter_hits("when does an agreement expire", _hits(mb), idx)

    assert [h["source"] for h in ru] == ["notes/lang.md"]
    assert [h["source"] for h in en] == ["notes/expiry.md"]


def test_embedding_hit_clears_the_floor_on_its_cosine_without_shared_words(tmp_path):
    _mb, idx = _bank(tmp_path)
    answer = {
        "source": "notes/release.md",
        "text": "Release checklist: tag and publish",
        "cosine": 0.62,
    }
    weak = {"source": "notes/graph.md", "text": "Code graph freshness", "cosine": 0.41}

    kept = recall_floor.filter_hits("что мы решили про выпуск новой версии?", [weak, answer], idx)

    assert [h["source"] for h in kept] == ["notes/release.md"]
