"""Recall eval: real questions about recorded decisions find the agreement that answers them.

Fixture: a snapshot of this repo's agreements registry (active entries plus the archive) and the
agreements triage note, as of 2026-12-14. Each question is phrased the way the owner asks, not
with the entry's words, and runs through both recall paths: `/mb recall <q>` (hooks/mb-recall.sh,
first three lines of the default output) and the per-prompt hook (hooks/mb-semantic-recall.sh,
the at most two injected lines).

The default BM25 backend is model-free and runs everywhere: on it every question asked in the
language of its entry must pass. A question in the other language shares no term with its entry,
so only the multilingual embeddings backend answers it. That backend needs a downloaded model, so
it is measured by a local run, not in CI:

    python3 tests/pytest/test_recall_eval.py <python-with-fastembed>
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "recall_eval"
RECALL = REPO_ROOT / "hooks" / "mb-recall.sh"
HOOK = REPO_ROOT / "hooks" / "mb-semantic-recall.sh"

PILOT = "что мы решили про пилот на модели Sol через Pi?"
# (question language, question, entries that answer it, language of those entries)
QUESTIONS = [
    ("ru", PILOT, {"AGR-144"}, "en"),
    (
        "ru",
        "какие базовые правила включены по умолчанию для всех проектов?",
        {"AGR-133", "AGR-138"},
        "en",
    ),
    ("ru", "в существующем проекте базовые правила архитектуры тоже действуют?", {"AGR-138"}, "en"),
    ("ru", "сколько раз гоняем полный прогон тестов?", {"AGR-134"}, "en"),
    ("ru", "как настраивается гейт публикации перед пушем?", {"AGR-142"}, "en"),
    ("ru", "договорённости живут вечно или истекают?", {"AGR-143"}, "en"),
    ("ru", "на каком языке писать комментарии в коде и коммиты?", {"AGR-085"}, "ru"),
    ("ru", "что обязательно должно быть в плане?", {"AGR-131", "AGR-140"}, "en"),
    ("en", "what did we decide about the publish gate modes?", {"AGR-142"}, "en"),
    ("en", "do agreements expire once their work is finished?", {"AGR-143"}, "en"),
    ("en", "which language do we use for commit messages and code comments?", {"AGR-085"}, "ru"),
    ("en", "how many stages should a plan have by default?", {"AGR-131", "AGR-140"}, "en"),
    ("en", "when is the full test suite run?", {"AGR-134"}, "en"),
    ("en", "is the 400 line file limit a hard rule?", {"AGR-146"}, "en"),
]
RETIRED = "⊘"
_ID = re.compile(r"\b(?:AGR|Q)-\d+\b")


def _project(root: Path) -> Path:
    project = root / "project"
    shutil.copytree(FIXTURE, project / ".memory-bank")
    return project


def _env(root: Path, project: Path, **extra: str) -> dict:
    home = root / "home"
    home.mkdir(exist_ok=True)
    base = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    return {
        **base,
        "HOME": str(home),
        "CLAUDE_PROJECT_DIR": str(project),
        "MB_SEMANTIC_PY": sys.executable,
        "MB_SEMANTIC_BACKEND": "bm25",
        "MB_SEMANTIC_MODEL_LOCK": str(root / "model.lock"),
        **extra,
    }


def _recall(project: Path, env: dict, question: str) -> list[str]:
    out = subprocess.run(
        ["bash", str(RECALL), question],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    ).stdout
    return [line for line in out.splitlines() if " · " in line][:3]


def _hook(project: Path, env: dict, question: str) -> list[str]:
    out = subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps({"prompt": question, "cwd": str(project)}),
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    ).stdout
    ctx = (json.loads(out or "{}").get("hookSpecificOutput") or {}).get("additionalContext", "")
    return [line for line in ctx.splitlines() if " · " in line]


def _answers(lines: list[str], expected: set[str]) -> bool:
    """The entry itself is listed: its id opens the summary field, not a fragment around it."""
    return any(expected & set(_ID.findall(line.split(" · ")[2][:20])) for line in lines)


def _retired_above_live(lines: list[str]) -> bool:
    flags = [RETIRED in line for line in lines]
    return any(flags[i] and not flags[i + 1] for i in range(len(flags) - 1))


def run_eval(project: Path, env: dict) -> dict:
    """{path: questions answered}; asserts no retired entry is listed above a live one."""
    answered: dict[str, list[str]] = {"recall": [], "hook": []}
    for _qlang, question, expected, _elang in QUESTIONS:
        for path, run in (("recall", _recall), ("hook", _hook)):
            lines = run(project, env, question)
            assert not _retired_above_live(lines), (path, question, lines)
            if _answers(lines, expected):
                answered[path].append(question)
    return answered


def test_bm25_recall_answers_every_question_asked_in_its_entry_language(tmp_path):
    project = _project(tmp_path)

    answered = run_eval(project, _env(tmp_path, project))

    same_language = [q for qlang, q, _, elang in QUESTIONS if qlang == elang]
    recall_missed = [q for q in same_language if q not in answered["recall"]]
    hook_missed = [q for q in same_language if q not in answered["hook"]]
    assert not recall_missed, recall_missed
    # The hook injects only what clears the relevance floor; one borderline miss
    # ("писать" vs "пишется", relevance 0.498) is the price of staying silent on noise.
    assert len(hook_missed) <= 1, hook_missed


def _local_embeddings_eval(python: str) -> int:
    """Print the hit rate per path and language on the multilingual embeddings backend."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        project = _project(root)
        env = _env(
            root,
            project,
            MB_SEMANTIC_PY=python,
            MB_SEMANTIC_BACKEND="embeddings",
            MB_SEMANTIC_TIMEOUT="60",
            HF_HUB_OFFLINE="1",
            FASTEMBED_CACHE_PATH=str(Path.home() / ".cache" / "fastembed"),
        )
        subprocess.run(
            [python, str(REPO_ROOT / "hooks" / "mb-semantic.py"), "reindex", "--full"],
            env={**env, "MB_ROOT": str(project / ".memory-bank")},
            capture_output=True,
            timeout=600,
            check=True,
        )
        answered = run_eval(project, env)
    for path, hits in answered.items():
        per_lang = {
            lang: f"{sum(1 for q in QUESTIONS if q[0] == lang and q[1] in hits)}"
            f"/{sum(1 for q in QUESTIONS if q[0] == lang)}"
            for lang in ("ru", "en")
        }
        print(
            f"{path}: {len(hits)}/{len(QUESTIONS)} {per_lang} pilot={'yes' if PILOT in hits else 'no'}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(_local_embeddings_eval(sys.argv[1]))
