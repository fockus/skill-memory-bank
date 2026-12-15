"""Recall picks the multilingual embeddings backend when it is already installed (AGR-148).

Installed = the fastembed package is importable and the model files sit in the fastembed cache;
the check only looks at the filesystem — nothing is loaded or downloaded. Otherwise BM25. An
explicit MB_SEMANTIC_BACKEND always wins.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "hooks" / "lib"))

import searcher  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("MB_SEMANTIC_BACKEND", raising=False)
    monkeypatch.delenv("MB_SEMANTIC_MODEL", raising=False)
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(tmp_path / "cache"))
    (tmp_path / "cache").mkdir()
    site = tmp_path / "site"
    (site / "fastembed").mkdir(parents=True)
    (site / "fastembed" / "__init__.py").write_text("raise ImportError('never imported')\n")
    monkeypatch.syspath_prepend(str(site))
    return tmp_path


def _cache_model(root: Path) -> None:
    model = root / "cache" / "paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
    model.mkdir()
    (model / "model_optimized.onnx").write_bytes(b"onnx")


def test_cached_model_selects_embeddings(env):
    _cache_model(env)

    assert searcher.resolve_backend() == "embeddings"


def test_missing_model_selects_bm25(env):
    (env / "cache" / "paraphrase-multilingual-MiniLM-L12-v2-onnx-Q").mkdir()  # no model file

    assert searcher.resolve_backend() == "bm25"


def test_model_without_fastembed_selects_bm25(env, monkeypatch):
    _cache_model(env)
    monkeypatch.setattr(sys, "path", [p for p in sys.path if not p.startswith(str(env))])
    sys.modules.pop("fastembed", None)

    assert searcher.resolve_backend() == "bm25"


def test_explicit_backend_wins_over_the_cache(env, monkeypatch):
    _cache_model(env)
    monkeypatch.setenv("MB_SEMANTIC_BACKEND", "bm25")

    assert searcher.resolve_backend() == "bm25"


def test_explicit_embeddings_wins_without_a_model(env, monkeypatch):
    monkeypatch.setenv("MB_SEMANTIC_BACKEND", "embeddings")

    assert searcher.resolve_backend() == "embeddings"
