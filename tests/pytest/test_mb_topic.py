"""mb-topic.py: topic pages updated from what is new in the sources and accepted by a check, not by trust."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "mb-topic.py"
GOOD = "# Billing\n\n- Plans cost 10 and 20 (AGR-2).\n- Webhooks: [spec](../specs/billing/design.md)\n\n## History\n\n- AGR-1 had one plan.\n"


@pytest.fixture
def bank(tmp_path: Path) -> Path:
    mb = tmp_path / ".memory-bank"
    (mb / "specs" / "billing").mkdir(parents=True)
    (mb / "agreements.md").write_text(
        "- AGR-1 (2026-01-01): billing has one plan [superseded by AGR-2]\n- AGR-2 (2026-01-02): billing has two plans\n"
    )
    (mb / "specs" / "billing" / "design.md").write_text(
        "# Design\nbilling webhook is signed\n<private>\nbilling key 123\n</private>\nother text\n"
    )
    fake = tmp_path / "claude"
    # Answers $ANSWERS/1, then $ANSWERS/2; keeps every prompt.
    fake.write_text(
        '#!/bin/bash\nn=$(($(ls "$ANSWERS" | grep -c prompt) + 1))\ncat > "$ANSWERS/prompt$n"\n'
        'pwd > "$ANSWERS/where"; cat specs/billing/design.md > "$ANSWERS/read"\n'
        'echo "[MEMORY BANK: ACTIVE]"; echo "<page>"; cat "$ANSWERS/$n"; echo "</page>"\n'
    )
    fake.chmod(0o755)
    (tmp_path / "answers").mkdir()
    return mb


def _run(bank: Path, *args: str, answers: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    folder = bank.parent / "answers"
    for old in folder.iterdir():
        old.unlink()
    for n, text in enumerate(answers, 1):
        (folder / str(n)).write_text(text)
    env = {**os.environ, "CLAUDE": str(bank.parent / "claude"), "ANSWERS": str(folder)}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--bank", str(bank)], capture_output=True, text=True, env=env, timeout=60
    )


def _new(bank: Path) -> Path:
    done = _run(bank, "new", "billing", "--title", "Billing", "--match", "billing|webhook")
    assert done.returncode == 0, done.stderr
    return bank / "wiki" / "billing.md"


def test_refresh_writes_a_checked_page_and_then_has_nothing_new(bank: Path) -> None:
    page = _new(bank)
    done = _run(bank, "refresh", "billing", answers=(GOOD,))
    assert done.returncode == 0, done.stderr
    assert "Plans cost 10 and 20" in page.read_text() and "updated: never" not in page.read_text()
    assert _run(bank, "check").stdout.startswith("billing: fresh")
    assert "nothing new" in _run(bank, "refresh", "billing").stdout


def test_pack_holds_only_what_is_new_and_nothing_private(bank: Path) -> None:
    _new(bank)
    first = _run(bank, "pack", "billing").stdout
    assert "specs/billing/design.md:2: billing webhook is signed" in first and "123" not in first
    _run(bank, "refresh", "billing", answers=(GOOD,))
    with (bank / "agreements.md").open("a") as fh:
        fh.write("- AGR-3 (2026-01-03): billing is in dollars\n- AGR-4 (2026-01-03): a dark theme\n")
    assert _run(bank, "pack", "billing").stdout.splitlines() == [
        "agreements.md:3: - AGR-3 (2026-01-03): billing is in dollars"
    ]


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("- Plans are free.", "without a source"),
        ("- One plan (AGR-1).", "AGR-1 is superseded"),
        ("- Ten plans (AGR-77).", "no such decision: AGR-77"),
        ("- See [x](../specs/none.md)", "dead link"),
        ("x" * 8100, "at most 8000"),
    ],
)
def test_page_that_fails_the_check_is_retried_once_and_not_written(bank: Path, line: str, problem: str) -> None:
    page = _new(bank)
    before = page.read_text()
    bad = f"# Billing\n\n{line}\n"
    done = _run(bank, "refresh", "billing", answers=(bad, bad))
    assert done.returncode == 1 and problem in done.stderr
    assert page.read_text() == before
    assert problem in (bank.parent / "answers" / "prompt2").read_text()
    assert _run(bank, "refresh", "billing", answers=(bad, GOOD)).returncode == 0


def test_model_reads_a_cleaned_copy_not_the_bank(bank: Path) -> None:
    key = "sk-" + "A" * 30
    with (bank / "specs" / "billing" / "design.md").open("a") as fh:
        fh.write(f"billing token {key}\n")
    _new(bank)
    page = GOOD.replace("Webhooks:", f"Webhooks {key}:")
    assert _run(bank, "refresh", "billing", answers=(page,)).returncode == 0
    seen = {name: (bank.parent / "answers" / name).read_text() for name in ("where", "read", "prompt1")}
    assert str(bank) not in seen["where"] and "billing webhook is signed" in seen["read"]
    for text in (*seen.values(), (bank / "wiki" / "billing.md").read_text()):
        assert "123" not in text.replace(seen["where"].strip(), "") and key not in text


def test_due_waits_for_enough_new_lines_and_for_the_next_day(bank: Path) -> None:
    page = _new(bank)
    assert _run(bank, "refresh", "--due", answers=(GOOD,)).stdout == ""
    with (bank / "agreements.md").open("a") as fh:
        fh.writelines(f"- AGR-{n} (2026-01-03): billing rule {n}\n" for n in range(3, 14))
    (bank / ".mb-config").write_text("topic_wiki=off\n")
    assert _run(bank, "refresh", "--due", answers=(GOOD,)).stdout == ""
    (bank / ".mb-config").unlink()
    assert "updated from" in _run(bank, "refresh", "--due", answers=(GOOD,)).stdout
    with (bank / "agreements.md").open("a") as fh:
        fh.writelines(f"- AGR-{n} (2026-01-04): billing rule {n}\n" for n in range(14, 30))
    assert _run(bank, "refresh", "--due", answers=(GOOD,)).stdout == ""
    page.write_text(page.read_text().replace("updated: 2", "updated: 1", 1))
    assert "updated from" in _run(bank, "refresh", "--due", answers=(GOOD,)).stdout


def test_one_run_updates_every_page_that_is_due(bank: Path) -> None:
    _new(bank)
    assert _run(bank, "new", "webhooks", "--title", "Webhooks", "--match", "billing").returncode == 0
    with (bank / "agreements.md").open("a") as fh:
        fh.writelines(f"- AGR-{n} (2026-01-03): billing rule {n}\n" for n in range(3, 14))
    done = _run(bank, "refresh", "--due", answers=(GOOD, GOOD))
    assert done.stdout.count("updated from") == 2, done.stdout
    assert not list((bank / "wiki" / ".seen").glob(".*"))


def test_topic_page_comes_first_in_recall(bank: Path) -> None:
    _new(bank)
    _run(bank, "refresh", "billing", answers=(GOOD,))
    env = {**os.environ, "MB_SEMANTIC": "auto", "CLAUDE_PROJECT_DIR": str(bank.parent)}
    done = subprocess.run(
        ["bash", str(REPO_ROOT / "hooks" / "mb-recall.sh"), "billing plans cost"],
        capture_output=True, text=True, env=env, cwd=bank.parent, timeout=60,
    )  # fmt: skip
    assert "wiki/billing.md" in done.stdout.splitlines()[0], done.stdout
