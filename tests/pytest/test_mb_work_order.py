"""The planner and parallel admission run an item only after its prerequisites."""

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/work_order/svp-roadmap-backlog-db-tasks.md"


def spec_bank(tmp_path, text=None):
    bank = tmp_path / ".memory-bank"
    tasks = bank / "specs" / "svp-roadmap-backlog-db" / "tasks.md"
    tasks.parent.mkdir(parents=True)
    if text is None:
        shutil.copy(FIXTURE, tasks)
    else:
        tasks.write_text(text, encoding="utf-8")
    return bank, tasks


def plan(bank):
    return subprocess.run(
        [
            "bash",
            str(ROOT / "scripts/mb-work-plan.sh"),
            "--target",
            "svp-roadmap-backlog-db",
            "--mb",
            str(bank),
        ],
        cwd=bank.parent,
        text=True,
        capture_output=True,
        check=False,
    )


def order(result):
    return [
        json.loads(line)["item_no"] for line in result.stdout.splitlines() if line.startswith("{")
    ]


def test_plan_order_prerequisite_listed_later_runs_first(tmp_path):
    bank, _ = spec_bank(tmp_path)

    result = plan(bank)

    assert result.returncode == 0, result.stderr
    got = order(result)
    assert got.index(9) < got.index(3)
    deps = {3: (2, 9), 6: (1,), 7: (2,), 9: (2,), 8: (2, 7, 9), 4: (1, 2, 6, 7), 5: (1, 2, 3, 4, 6, 7, 8, 9)}
    assert all(got.index(d) < got.index(n) for n, ds in deps.items() for d in ds)


def test_plan_order_dependency_cycle_exits_nonzero(tmp_path):
    block = "<!-- mb-task:{n} -->\n## Task {n}: T\n**Blocked-by:** {d}\n**DoD:**\n- [ ] x\n<!-- /mb-task:{n} -->\n"
    bank, _ = spec_bank(tmp_path, block.format(n=1, d="2") + block.format(n=2, d="1"))

    result = plan(bank)

    assert result.returncode != 0
    assert "cycle" in result.stderr


def test_plan_order_started_item_keeps_recorded_position(tmp_path):
    bank, tasks = spec_bank(tmp_path)
    text = tasks.read_text(encoding="utf-8")
    # Task 3 is half done: a started run is not reordered under it.
    tasks.write_text(
        text.replace("- [ ] item 3 works", "- [x] item 3 works\n- [ ] item 3 more"),
        encoding="utf-8",
    )

    got = order(plan(bank))

    assert got.index(3) < got.index(9)


def test_parallel_claim_refused_until_prerequisites_done(tmp_path):
    bank, tasks = spec_bank(tmp_path)

    def claim(item, owner):
        return subprocess.run(
            [
                "bash",
                str(ROOT / "scripts/mb-work-state.sh"),
                "init",
                "spec",
                str(item),
                "--run-id",
                owner,
                "--source-path",
                str(tasks),
                "--max-cycles",
                "3",
                "--mb",
                str(bank),
            ],
            cwd=tmp_path,
            env={**os.environ, "MB_WORK_PARALLEL": "1"},
            text=True,
            capture_output=True,
            check=False,
        )

    refused = claim(7, "seven")
    assert refused.returncode == 4
    assert "prerequisite" in refused.stderr

    tasks.write_text(
        tasks.read_text(encoding="utf-8").replace("- [ ] item 2 works", "- [x] item 2 works"),
        encoding="utf-8",
    )
    assert claim(7, "seven").returncode == 0
