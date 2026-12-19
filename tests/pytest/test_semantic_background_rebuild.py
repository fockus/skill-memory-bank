"""The prompt hook never re-encodes the whole corpus inline (AGR-114, AGR-148).

When the embeddings backend is installed but the bank's index was built by another backend, the
call answers with BM25 from the existing index and starts the embeddings rebuild detached; the
next prompts use embeddings once it is ready. A rebuild already requested is not started again.
New notes in an embeddings index are encoded the same way: detached, after the answer.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "hooks" / "mb-semantic-recall.sh"
sys.path.insert(0, str(REPO_ROOT / "hooks" / "lib"))

from indexer import index_sources  # noqa: E402
from searcher import DEFAULT_MODEL  # noqa: E402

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


def _embeddings_index(project: Path) -> Path:
    """The bank's index, dressed as a ready embeddings index that has new notes to encode."""
    index = project / ".memory-bank" / ".index"
    (index / "model.txt").write_text(DEFAULT_MODEL)
    (index / "vectors.npy").write_bytes(b"")
    (index / ".dirty").touch()
    return index


@pytest.mark.parametrize("backend", [None, "embeddings"])
def test_new_notes_are_encoded_in_background_not_inside_the_prompt(tmp_path, backend):
    project, env, log = _setup(tmp_path)
    index = _embeddings_index(project)
    if backend:
        env["MB_SEMANTIC_BACKEND"] = backend
    # Any inline indexing would block on this FIFO until the hook is killed.
    os.mkfifo(project / ".memory-bank" / "notes" / "slow.md")

    _, elapsed = _prompt(project, env)

    assert elapsed < 15, elapsed  # an inline encode would sit on the FIFO for 120 s
    assert _wait_lines(log, 1) == ["reindex --incremental"]
    assert (index / ".dirty").exists()  # consumed by the rebuild, not by the prompt


def _reindex(project: Path, env: dict, **extra: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(REPO_ROOT / "hooks" / "mb-semantic.py"), "reindex"],
        env={
            **env,
            "MB_ROOT": str(project / ".memory-bank"),
            "MB_SEMANTIC_BACKEND": "bm25",
            **extra,
        },
    )


def test_reindex_waits_for_a_busy_lock_and_consumes_the_marker(tmp_path):
    project, env, _ = _setup(tmp_path)
    index = project / ".memory-bank" / ".index"
    (index / ".dirty").touch()
    with open(index / ".write.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        proc = _reindex(project, env, MB_SEMANTIC_LOCK_WAIT="20")
        time.sleep(1)
        assert proc.poll() is None and (index / ".dirty").exists()
    assert proc.wait(timeout=20) == 0
    assert not (index / ".dirty").exists()


def test_a_change_made_during_reindex_keeps_the_marker(tmp_path):
    project, env, _ = _setup(tmp_path)
    index = project / ".memory-bank" / ".index"
    (index / ".dirty").touch()
    fifo = project / ".memory-bank" / "notes" / "slow.md"
    os.mkfifo(fifo)
    proc = _reindex(project, env)
    with open(fifo, "w") as pipe:  # opens once the indexer is reading: it is mid-run
        os.utime(index / ".dirty", (1, 1))
        pipe.write("# Slow\nnote body")
    assert proc.wait(timeout=20) == 0
    assert (index / ".dirty").exists()
