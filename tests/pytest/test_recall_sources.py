"""Recall reaches every place where agents keep knowledge, not only decisions and session logs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "hooks" / "lib"))

import bm25  # noqa: E402
from indexer import _discover, index_sources  # noqa: E402

PLACES = {
    "lessons.md": "# Уроки\n\n## gVisor как default-runtime ломает сборку образов\n\nСлои теряют файлы.\n",
    "backlog.md": "# Backlog\n\n### I-247 — ложное сообщение «документ изменён» [LOW, NEW]\n\nТолько на Mac.\n",
    "reports/debts/D1.md": "# D1\n\n## Причина\n\nПричина падения песочницы: права каталога.\n",
    "specs/billing/design.md": "# Биллинг\n\n## Округление\n\nКредиты округляем вверх до сотых.\n",
    "users/anna/notes/2026-01-01_redis.md": "Очередь Redis зависает после перезапуска кластера.\n",
    "users/anna/progress.md": "## 2026-01-02\n\nПереехали на новый почтовый шлюз Postfix.\n",
    "users/anna/plans/done/export.md": "# План\n\n### Stage 1: Экспорт в Parquet\n\nКолонки и типы.\n",
}
QUESTIONS = {
    "почему gVisor нельзя делать рантаймом по умолчанию": "lessons.md",
    "что с I-247": "backlog.md",
    "какая причина падения песочницы": "reports/debts/D1.md",
    "как округляем кредиты": "specs/billing/design.md",
    "зависает очередь Redis": "users/anna/notes/2026-01-01_redis.md",
    "какой почтовый шлюз Postfix": "users/anna/progress.md",
    "экспорт в Parquet": "users/anna/plans/done/export.md",
}


@pytest.fixture
def bank(tmp_path: Path) -> Path:
    mb = tmp_path / "project" / ".memory-bank"
    for name, text in PLACES.items():
        (mb / name).parent.mkdir(parents=True, exist_ok=True)
        (mb / name).write_text(text, encoding="utf-8")
    (mb / "session").mkdir()
    return mb


def _env(bank: Path) -> dict:
    home = bank.parent.parent / "home"
    home.mkdir(exist_ok=True)
    base = {k: v for k, v in os.environ.items() if not k.startswith("MB_")}
    return {
        **base,
        "HOME": str(home),
        "CLAUDE_PROJECT_DIR": str(bank.parent),
        "MB_SEMANTIC_PY": sys.executable,
        "MB_SEMANTIC_BACKEND": "bm25",
    }


def _recall(bank: Path, question: str) -> list[str]:
    out = subprocess.run(
        ["bash", str(REPO_ROOT / "hooks" / "mb-recall.sh"), question],
        env=_env(bank), cwd=bank.parent, capture_output=True, text=True, timeout=60,
    ).stdout  # fmt: skip
    return [line.split(" · ")[-1] for line in out.splitlines() if " · " in line]


def test_recall_finds_each_place_first(bank: Path) -> None:
    for question, source in QUESTIONS.items():
        assert _recall(bank, question)[:1] == [source], question


def test_archive_and_agent_prompts_are_not_memory(bank: Path) -> None:
    for name in ("reports/archive/old.md", "reports/D1.prompt.md", "notes/archive/n.md"):
        (bank / name).parent.mkdir(parents=True, exist_ok=True)
        (bank / name).write_text("# Уникум\n\nкварцевый генератор\n", encoding="utf-8")
    assert _recall(bank, "кварцевый генератор") == []


def test_report_written_from_the_shell_is_found_without_a_marker(bank: Path) -> None:
    _recall(bank, "очередь Redis")
    late = bank / "reports" / "late.md"
    late.write_text("# Поздний отчёт\n\nПротокол QUIC отключён.\n", encoding="utf-8")
    os.utime(late, (late.stat().st_mtime + 5, late.stat().st_mtime + 5))
    assert _recall(bank, "протокол QUIC")[:1] == ["reports/late.md"]


def test_documents_take_at_most_one_of_the_two_prompt_hints(bank: Path) -> None:
    for n in range(3):
        (bank / f"reports/r{n}.md").write_text(
            f"# Отчёт {n}\n\nочередь Redis зависает после перезапуска кластера\n", encoding="utf-8"
        )
    payload = {
        "prompt": "очередь Redis зависает после перезапуска кластера",
        "cwd": str(bank.parent),
    }
    out = subprocess.run(
        ["bash", str(REPO_ROOT / "hooks" / "mb-semantic-recall.sh")],
        input=json.dumps(payload), env=_env(bank), cwd=bank.parent,
        capture_output=True, text=True, timeout=60,
    ).stdout  # fmt: skip
    context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    hints = [line.split(" · ")[-1] for line in context.splitlines() if " · " in line]
    assert "users/anna/notes/2026-01-01_redis.md" in hints
    assert len(hints) == 2


def test_postings_answer_like_a_full_scan_and_follow_changes(bank: Path) -> None:
    index = bank / ".index"

    def both(question: str) -> tuple[list, list]:
        fast = bm25.search(index, question, top_k=5)
        db = index / "postings.sqlite"
        aside = db.rename(index / "aside")
        slow = bm25.search(index, question, top_k=5)
        aside.rename(db)
        return fast, slow

    index_sources(bank, index, backend="bm25")
    for question in QUESTIONS:
        fast, slow = both(question)
        assert fast == slow and fast, question

    (bank / "lessons.md").write_text(
        "# Уроки\n\n## Kafka\n\nПартиции не уменьшать.\n", encoding="utf-8"
    )
    (bank / "reports/debts/D1.md").unlink()
    index_sources(bank, index, backend="bm25")
    assert bm25.postings_current(index)
    fast, slow = both("партиции Kafka")
    assert fast == slow and fast[0]["source"] == "lessons.md"
    assert bm25.search(index, "gVisor") == []
    assert all(hit["source"] != "reports/debts/D1.md" for hit in both("причина песочницы")[0])


def test_large_backlog_is_indexed_in_the_background_not_in_the_prompt(bank: Path) -> None:
    (bank / "reports" / "huge.md").write_text("# Большой\n\n" + "слово пробел\n\n" * 90000, "utf-8")
    log = bank.parent / "started"
    stub = bank.parent / "stub.py"
    stub.write_text(
        f"import os, sys\nopen({str(log)!r}, 'w').write(os.environ['MB_SEMANTIC_BACKEND'] + ' ' + ' '.join(sys.argv[1:]))\n"
    )
    env = {**_env(bank), "MB_ROOT": str(bank), "MB_SEMANTIC_REBUILD_BIN": str(stub)}
    subprocess.run(
        [sys.executable, str(REPO_ROOT / "hooks" / "mb-semantic.py"), "search", "Redis", "--json"],
        env=env, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    for _ in range(100):
        if log.exists() and log.read_text():
            break
        time.sleep(0.05)
    assert log.read_text() == "bm25 reindex --incremental"
    assert not (bank / ".index" / "meta.jsonl").exists()


def test_text_marked_private_later_leaves_the_index_file(bank: Path) -> None:
    index = bank / ".index"
    report = bank / "reports" / "client.md"
    report.write_text("# Клиент\n\nzanzibarword secret sentence\n", encoding="utf-8")
    index_sources(bank, index, backend="bm25")
    assert b"zanzibarword" in (index / "postings.sqlite").read_bytes()
    report.write_text("# Клиент\n\n<private>zanzibarword secret sentence</private>\n", "utf-8")
    index_sources(bank, index, backend="bm25")
    assert b"zanzibarword" not in (index / "postings.sqlite").read_bytes()


def test_pass_killed_between_its_files_is_repaired(bank: Path) -> None:
    index = bank / ".index"
    index_sources(bank, index, backend="bm25")
    manifest = (index / "manifest.json").read_text()
    (bank / "agreements.md").write_text("- AGR-001: Kafka для событий\n", encoding="utf-8")
    index_sources(bank, index, backend="bm25")
    (index / "manifest.json").write_text(manifest)  # as if the process died before writing it
    index_sources(bank, index, backend="bm25")
    sources = [
        json.loads(line)["source"] for line in (index / "meta.jsonl").read_text().splitlines()
    ]
    assert sources.count("agreements.md") == 1
    assert set(PLACES) <= set(sources)


def test_decision_waiting_for_its_number_is_found(tmp_path: Path) -> None:
    from semantic_chunk import chunk_markdown

    text = "# Pending\n- 2026-12-23, owner: markup is 55%\n- 2026-12-23, owner: free plan has 600 credits\n"
    chunks = chunk_markdown(text, "users/a/agreements-pending.md", "agreement")
    assert [(c["anchor"], c["text"].split(": ")[1]) for c in chunks] == [
        ("2026-12-23.0", "markup is 55%"),
        ("2026-12-23.1", "free plan has 600 credits"),
    ]
    pending = tmp_path / "users" / "a" / "agreements-pending.md"
    pending.parent.mkdir(parents=True)
    pending.write_text(text)
    assert (str(pending), "agreement", "users/a/agreements-pending.md") in _discover(tmp_path)
