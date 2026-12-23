#!/usr/bin/env python3
"""Relevance floor for per-prompt recall (hooks/mb-semantic-recall.sh).

relevance(hit) = the idf-weighted share of the prompt's distinct terms that occur in
the hit: sum(idf(t) for t in prompt & hit) / sum(idf(t) for t in prompt), with the
BM25 idf over the index's document frequencies (``<index>/df.json``, written by
indexer.py; rebuilt from meta.jsonl when absent or out of step). Unlike the raw
BM25 score it does not grow with prompt length, and a term the memory never saw
(say "http" in a bank that never mentions it) pulls relevance down. Function words
(English and Russian) are dropped from the prompt first: in a small bank idf cannot
tell them from rare terms. Terms are light stems (bm25.terms), so word forms match.
A hit from the embeddings backend carries its ``cosine``; relevance is the larger of
the two, so a question in another language than the memory still clears the floor.

CLI: stdin JSON ``{"query": str, "hits": [...]}``, argv[1] = index dir → stdout JSON
list of kept hits (search order, at most MAX_HITS). Any error prints ``[]``: the
hook then injects nothing. ``MB_RECALL_FLOOR`` overrides FLOOR (0 = off).
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

from bm25 import stem, terms

# FLOOR — measured 2026-12-13 on this repo's own bank (353 indexed chunks, BM25 backend).
# Method: 20 real user prompts taken from the bank's session logs (every 11th of 244
# distinct prompts ≥ 30 chars, harness and subagent briefs excluded; prompt text is
# private and not kept). Each ran through the hook's search (top 5); hits that quote
# the prompt itself (its own session log) were dropped, since a live prompt is not
# indexed yet. Reading the hits, 0 of 20 prompts had a top hit that answers them.
# Best relevance per prompt, sorted:
#   0.06 0.09 0.10 0.12 0.12 0.14 0.14 0.15 0.16 0.19
#   0.20 0.20 0.21 0.21 0.22 0.23 0.25 0.27 0.28 0.32   (median 0.195, max 0.32)
# Controls, unrelated: "add a retry to the http client and write a test" 0.38,
# "write a dockerfile for the node app" 0.44, "fix the css alignment of the login
# button on mobile" 0.20. On-topic: "how does the stop hook closure guard run the test
# suite" 1.00, "what did we decide about the closure guard retry cap" 0.74, "what did
# we decide about the ears validator task coverage lint" 0.58. The floor sits above
# the largest unrelated value (0.44) with a margin: 0.5. A stored decision asked in
# other words ("Which SQLite storage did we choose for local persistence?" against the
# record "Which storage did we choose? / We chose SQLite …", test_codex_lifecycle_capture)
# scores 1.00, so the floor stays 0.5. Below it per-prompt injection
# stays silent; `/mb recall` still answers on demand.
# Cosine (embeddings backend, multilingual MiniLM) — measured 2026-12-14 on the same bank
# with agreements indexed one entry per chunk: unrelated prompts, English and Russian
# ("add a retry to the http client…", "write a dockerfile…", "почини выравнивание кнопки
# логина…", "hello, how are you today?") top out at 0.30–0.45; the entry that answers
# 14 eval questions (tests/pytest/test_recall_eval.py) scores 0.36–0.80, 11 of 14 at
# 0.49 or more. The same 0.5 keeps every control out.
# Stems (2026-12-14, BM25, 491 chunks): eight controls in both languages score 0.00–0.36,
# except "write a dockerfile for the node app" at 0.56 (a progress entry about Dockerfile
# globs; 0.45 before stems merged "app"/"apps"). Answering entries: 0.54–1.00.
FLOOR = 0.5
MAX_HITS = 2
DOCUMENTS = ("report", "spec", "plan")  # long: at most one of the hits, so a decision or note stays
TERMS = "stem-1"  # df.json built from bm25.terms; a df.json without it is recomputed

# Function words dropped from the prompt before scoring (English, Russian).
_STOPWORD_TEXT = """a an the and or but if then of to in on at by for from with about into over
    is are was were be been being do does did have has had i you he she it we they me my
    our your their this that these those what which who whom whose why how when where
    there here not no can could should would will may might must just also so as than
    too very all any some each more most many much other such only up out please let
    и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только
    ее мне было вот от меня еще нет о из ему теперь когда даже ну ли если уже или ни быть
    был до вас там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем
    была сам чтоб без чего раз тоже себе под будет тогда кто этот того потому этого какой
    здесь этом чтобы сейчас были куда зачем всех можно при после над больше тот через эти
    нас про всего них много сколько эту эта это свою этой перед давай"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())
_STOP_STEMS = frozenset(stem(w) for w in STOPWORDS)  # "каком", "какие" → "как"


def _idf(term: str, df: dict, n: int) -> float:
    f = df.get(term, 0)
    return math.log(1.0 + (n - f + 0.5) / (f + 0.5))


def compute_doc_freqs(texts: list[str]) -> dict:
    """``{"n": rows, "df": {term: rows containing it}, "terms": TERMS}`` for the chunk texts."""
    df: dict[str, int] = {}
    for text in texts:
        for term in set(terms(text)):
            df[term] = df.get(term, 0) + 1
    return {"n": len(texts), "df": df, "terms": TERMS}


def _meta_texts(index_dir: Path) -> list[str]:
    texts = []
    for line in (index_dir / "meta.jsonl").read_text().splitlines():
        if line.strip():
            texts.append(str(json.loads(line).get("text", "")))
    return texts


def doc_freqs(index_dir) -> tuple[int, dict]:
    """(rows, df) for the index; df.json when it matches meta.jsonl, else recomputed."""
    idx = Path(index_dir)
    try:
        rows = sum(1 for line in (idx / "meta.jsonl").read_text().splitlines() if line.strip())
    except OSError:
        return 0, {}
    try:
        data = json.loads((idx / "df.json").read_text())
        if (
            data.get("n") == rows
            and data.get("terms") == TERMS
            and isinstance(data.get("df"), dict)
        ):
            return rows, data["df"]
    except (OSError, ValueError, AttributeError):
        pass
    data = compute_doc_freqs(_meta_texts(idx))
    return data["n"], data["df"]


def filter_hits(query: str, hits: list[dict], index_dir, floor: float = FLOOR) -> list[dict]:
    """Hits whose relevance reaches ``floor``, in search order, at most MAX_HITS.
    ``floor <= 0`` turns the floor off."""
    if floor <= 0:
        return list(hits[:MAX_HITS])
    query_terms = set(terms(query)) - _STOP_STEMS
    n, df = doc_freqs(index_dir)
    if not query_terms or not n:
        return []
    weights = {t: _idf(t, df, n) for t in query_terms}
    total = sum(weights.values()) or 1.0
    kept = []
    for hit in hits:
        shared = query_terms & set(terms(str(hit.get("text", ""))))
        relevance = max(sum(weights[t] for t in shared) / total, float(hit.get("cosine") or 0))
        document = hit.get("kind") in DOCUMENTS
        if document and any(k.get("kind") in DOCUMENTS for k in kept):
            continue
        if relevance >= floor:
            kept.append(dict(hit, relevance=round(relevance, 3)))
        if len(kept) == MAX_HITS:
            break
    return kept


def main(argv: list[str]) -> int:
    try:
        req = json.loads(sys.stdin.read() or "{}")
        floor = float(os.environ.get("MB_RECALL_FLOOR") or FLOOR)
        kept = filter_hits(str(req.get("query", "")), list(req.get("hits") or []), argv[0], floor)
    except Exception:
        kept = []
    print(json.dumps(kept, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
