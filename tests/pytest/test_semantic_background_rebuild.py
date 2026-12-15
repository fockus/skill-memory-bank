"""The prompt hook never re-encodes the whole corpus inline (AGR-114, AGR-148).

When the embeddings backend is installed but the bank's index was built by another backend, the
call answers with BM25 from the existing index and starts the embeddings rebuild detached; the
next prompts use embeddings once it is ready. A rebuild already requested is not started again.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "hooks" / "mb-semantic-recall.sh"
sys.path.insert(0, str(REPO_ROOT / "hooks" / "lib"))

from indexer import index_sources  # noqa: E402

NOTE = "# Release checklist\nTag the version, publish to PyPI and npm, update the changelog."
PROMPT = "what is on the release checklist for publishing to npm?"


def _setup(tmp_path: Path) -> tuple[Path, dict, Path]:
    project = tmp_path / "project"
    mb = project / ".memory-bank"
    (mb / "notes").mkdir(parents=True)
    (mb / "notes" / "release.md").write_text(NOTE)
    index_sources(mb, mb / ".index", backend="bm25")

    cache = tmp_path / "cache" / "paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
    cache.mkdir(parents=True)
    (cache / "model_optimized.onnx").write_bytes(b"onnx")
    site = tmp_path / "site" / "fastembed"
    site.mkdir(parents=True)
    (site / "__init__.py").write_text("raise ImportError('fake: never imported')\n")

    log = tmp_path / "rebuilds.log"
    stub = tmp_path / "rebuild_stub.py"
    stub.write_text(f"import sys\nopen({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n")
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    env.update(
        HOME=str(home),
        PYTHONPATH=str(tmp_path / "site"),
        FASTEMBED_CACHE_PATH=str(tmp_path / "cache"),
        MB_SEMANTIC_PY=sys.executable,
        MB_SEMANTIC_MODEL_LOCK=str(tmp_path / "model.lock"),
        MB_SEMANTIC_REBUILD_BIN=str(stub),
    )
    return project, env, log


def _prompt(project: Path, env: dict) -> tuple[str, float]:
    started = time.monotonic()
    out = subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps({"prompt": PROMPT, "cwd": str(project)}),
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    ).stdout
    return out, time.monotonic() - started


def _wait_lines(log: Path, n: int) -> list[str]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        lines = log.read_text().splitlines() if log.exists() else []
        if len(lines) >= n:
            return lines
        time.sleep(0.05)
    return log.read_text().splitlines() if log.exists() else []


def test_bm25_index_answers_now_and_embeddings_rebuild_starts_once_in_background(tmp_path):
    project, env, log = _setup(tmp_path)
    index = project / ".memory-bank" / ".index"

    first, elapsed = _prompt(project, env)
    lines = _wait_lines(log, 1)
    second, _ = _prompt(project, env)
    time.sleep(0.5)

    assert elapsed < 3, elapsed
    assert "notes/release.md" in first and "notes/release.md" in second
    assert (index / "model.txt").read_text().strip() == "__bm25__"
    assert lines == ["reindex --full"]
    assert log.read_text().splitlines() == ["reindex --full"]
