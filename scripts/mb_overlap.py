"""Lexical overlap of two memory entries — the one measure behind `/mb conflicts`
(mb-conflicts.sh) and the agreement overlap checks (mb_agree_life.py).

Token-set Jaccard over lowercased words (en + ru), glue words and the
replacement markers themselves left out, so overlap reflects the shared subject.
"""

from __future__ import annotations

import re

THRESHOLD = 0.3

# Marker/glue words (instead, moved, switched, replaced…) are excluded so a
# paraphrased "X moved to Y instead of Z" overlaps its predecessor on the shared
# subject (X/Z), not on the verb of change.
STOP = {
    "the",
    "a",
    "an",
    "to",
    "of",
    "for",
    "and",
    "or",
    "in",
    "on",
    "at",
    "is",
    "are",
    "was",
    "were",
    "be",
    "with",
    "by",
    "from",
    "as",
    "it",
    "this",
    "that",
    "we",
    "now",
    "use",
    "uses",
    "used",
    "service",
    "than",
    "rather",
    "instead",
    "moved",
    "switched",
    "replaced",
    "replaces",
    "supersedes",
    "superseded",
    "deprecated",
    "longer",
    "и",
    "в",
    "на",
    "с",
    "по",
    "для",
    "не",
    "что",
    "это",
    "к",
    "о",
    "из",
    "вместо",
    "перешли",
    "перешёл",
    "перешел",
    "заменили",
    "заменён",
    "заменен",
}

WORD_RE = re.compile(r"[0-9A-Za-zЀ-ӿ]+", re.UNICODE)


def tokenize(text: str) -> set:
    toks = set()
    for m in WORD_RE.finditer(text.lower()):
        w = m.group(0)
        if len(w) < 3 or w in STOP or w.isdigit():
            continue  # pure numbers (dates, counts) are never topical
        toks.add(w)
    return toks


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)
