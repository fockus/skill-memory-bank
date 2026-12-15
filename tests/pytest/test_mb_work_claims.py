"""The work-state CLI must be able to claim the waves the planner emits."""

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def run(bank, *args, script="mb-work-state.sh"):
    return subprocess.run(
        ["bash", str(SCRIPTS / script), *args, "--mb", str(bank)],
        cwd=bank.parent,
        env={**os.environ, "MB_WORK_PARALLEL": "1"},
        text=True,
        capture_output=True,
        check=False,
    )


def plan(bank, name="a", body="src/a.py"):
    (bank / "plans").mkdir(exist_ok=True, parents=True)
    file = bank / "plans" / f"{name}.md"
    file.write_text(
        f"<!-- mb-stage:1 -->\n## Stage 1: A\n**Files:** {body}\n"
        "<!-- mb-stage:2 -->\n## Stage 2: B\n**Files:** src/b.py\n"
        "<!-- mb-stage:3 -->\n## Stage 3: C\n**Files:** docs/**\n**Blocked-by:** 1\n"
        "<!-- mb-stage:4 -->\n## Stage 4: Unknown\n",
        encoding="utf-8",
    )
    return file


def claim(bank, path, item, owner, *extras):
    source = "spec" if path.name == "tasks.md" else "plan"
    return run(
        bank,
        "init",
        source,
        str(item),
        "--run-id",
        owner,
        "--source-path",
        str(path),
        "--max-cycles",
        "3",
        *extras,
    )


@pytest.mark.parametrize("release", ["clear", "done"])
def test_disjoint_stages_release_independently(tmp_path, release):
    p = plan(tmp_path)
    assert claim(tmp_path, p, 1, "one").returncode == 0
    assert claim(tmp_path, p, 2, "two").returncode == 0
    assert claim(tmp_path, p, 3, "blocked").returncode == 4
    assert claim(tmp_path, p, 4, "unknown").returncode == 4
    assert run(tmp_path, release, "--run-id", "one").returncode == 0
    assert claim(tmp_path, p, 1, "three").returncode == 0
    assert claim(tmp_path, p, 2, "four").returncode == 4


def test_claim_detects_file_intersections_across_sources_and_snapshot_drift(tmp_path):
    p = plan(tmp_path, body="src/**")
    assert claim(tmp_path, p, 1, "one").returncode == 0
    plan(tmp_path, body="other.py")
    assert claim(tmp_path, plan(tmp_path, "b", "src/a.py"), 1, "two").returncode == 4
    assert claim(tmp_path, plan(tmp_path, "c", "ui/**"), 1, "three").returncode == 0
    assert claim(tmp_path, p, 2, "four").returncode == 4


def test_only_one_concurrent_claim_for_same_item_succeeds(tmp_path):
    p = plan(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: claim(tmp_path, p, 1, f"r{i}"), range(4)))
    assert sorted(r.returncode for r in results) == [0, 4, 4, 4]


def test_takeover_cannot_release_another_owners_claim(tmp_path):
    p = plan(tmp_path)
    assert claim(tmp_path, p, 1, "old").returncode == 0
    assert claim(tmp_path, p, 1, "new", "--takeover").returncode == 0
    assert run(tmp_path, "clear", "--run-id", "old").returncode == 0
    assert claim(tmp_path, p, 1, "third").returncode == 4
    assert claim(tmp_path, p, 1, "new").returncode == 0


def test_skip_claimed_recognizes_category_init(tmp_path):
    p = plan(tmp_path)
    assert claim(tmp_path, p, 1, "one").returncode == 0
    result = run(tmp_path, str(p), script="mb-work-resolve.sh")
    assert result.returncode == 0
    assert "claimed by run one" in result.stderr


def test_independent_spec_scopes_and_cross_plan_conflicts(tmp_path):
    p = tmp_path / "specs" / "sample" / "tasks.md"
    p.parent.mkdir(parents=True)
    p.write_text(
        "<!-- mb-task:1 -->\n## Task 1: A\n**Scope:** src/a.py\n"
        "<!-- mb-task:2 -->\n## Task 2: B\n**Scope:** src/b.py\n**Blocked-by:** none\n"
        "<!-- mb-task:3 -->\n## Task 3: C\n**Scope:** src/c.py\n",
        encoding="utf-8",
    )
    assert claim(tmp_path, p, 1, "one").returncode == 0
    assert claim(tmp_path, p, 2, "two").returncode == 0
    assert claim(tmp_path, p, 3, "three").returncode == 4
    assert claim(tmp_path, plan(tmp_path), 1, "plan-one").returncode == 4


def test_rearming_live_slot_preserves_cycle_and_claim(tmp_path):
    p = plan(tmp_path)
    assert claim(tmp_path, p, 1, "owner").returncode == 0
    assert run(tmp_path, "cycle", "--run-id", "owner").returncode == 0
    slot = tmp_path / ".work-state" / "owner.json"
    old = slot.read_bytes()
    assert claim(tmp_path, p, 1, "owner").returncode == 0
    assert slot.read_bytes() == old
    assert claim(tmp_path, p, 2, "owner").returncode != 0
    assert slot.read_bytes() == old
    assert claim(tmp_path, p, 1, "rival").returncode == 4


def test_pre_upgrade_category_claim_remains_exclusive_until_clear(tmp_path):
    import hashlib
    import json

    p = plan(tmp_path)
    assert claim(tmp_path, p, 1, "owner").returncode == 0
    slot = tmp_path / ".work-state" / "owner.json"
    data = json.loads(slot.read_text())
    del data["claim"]
    slot.write_text(json.dumps(data))
    index = slot.parent / "by-source"
    entry = next(index.glob("????????????????"))
    entry.rename(index / hashlib.sha256(b"plan").hexdigest()[:16])
    assert claim(tmp_path, p, 2, "other").returncode == 4
    assert claim(tmp_path, p, 1, "owner").returncode == 0
    assert claim(tmp_path, p, 2, "other").returncode == 4
    assert run(tmp_path, "clear", "--run-id", "owner").returncode == 0
    assert claim(tmp_path, p, 2, "other").returncode == 0


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("src", "src/**"),
        ("src/a?.py", "src/ab.py"),
        ("src", "src/../src/lib"),
        ("./src/b.py", "src//b.py"),
    ],
)
def test_overlapping_globs_and_normalized_paths_are_not_independent(tmp_path, a, b):
    first = plan(tmp_path, "a", a)
    second = plan(tmp_path, "b", b)
    assert claim(tmp_path, first, 1, "owner").returncode == 0
    assert claim(tmp_path, second, 1, "other", "--takeover").returncode == 4
