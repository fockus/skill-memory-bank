"""The trusted launcher of an external (Pi) role (MBPIPE-2, scripts/mb_team_pi_run.py): it takes the role
from the bank's config, never from Workflow args; runs one argv command inside the sandbox with a private
TMPDIR; accepts a writer's run itself and books BLOCKED when the run fails. A stub `sh` plays Pi: the
prompt file is its script. No model, no network."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_pi_run as pi_run  # noqa: E402
from mb_pipeline_validate_tiers import pi_argv  # noqa: E402
from test_mb_team_state import _team  # noqa: E402
from test_mb_team_tiers import _tiered  # noqa: E402

REAL = sys.platform == "darwin" and os.access(pi_run.sandbox.BACKEND, os.X_OK)
DOUBLE = ROOT / "tests" / "fixtures" / "pi-double" / "pi"  # a local Pi stand-in: runs the prompt as a script
SH = "version: 1\nteam:\n  tiers:\n    pi_command: pi {provider} < {prompt} > {out} 2>&1\n"


@pytest.fixture(autouse=True)
def _pi_double_on_path(monkeypatch):
    """`pi` on the launcher's PATH is the local stand-in (no real Pi, no network)."""
    monkeypatch.setenv("PATH", f"{DOUBLE.parent}{os.pathsep}{os.environ['PATH']}")
ANSWER = """printf '%s\\n' '{"type":"message_end","message":{"role":"assistant","content":[{"type":"text","text":"done"}]}}'\n"""


def _bank(tmp_path: Path) -> Path:
    bank = _tiered(tmp_path, SH, A="simple", B="simple", C="complex")
    for d in ("a", "b"):
        (bank.parent / d).mkdir()
    return bank


def _launch(bank: Path, tid: str, role: str, script: str, tag: str = "exec", *extra: str):
    rdir = bank / "reports" / "demo" / f"{tid}-review"
    rdir.mkdir(parents=True, exist_ok=True)
    stem = rdir / f"r1-execute-{tag}"
    Path(f"{stem}.prompt.md").write_text(script, encoding="utf-8")
    r = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "mb_team_pi_run.py"),
            "--mb",
            str(bank),
            "--topic",
            "demo",
            "--track",
            tid,
            "--role",
            role,
            "--stem",
            str(stem),
            *extra,
        ],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )
    return r, stem


def _track(bank: Path, tid: str) -> dict:
    return next(t for t in _team(bank)["tracks"] if t["id"] == tid)


def _report(bank: Path, tid: str) -> Path:
    return bank / _track(bank, tid)["report"]


def test_pi_command_runs_as_one_argv_command():
    argv, merge = pi_argv(
        "perl -e 'alarm 9; exec @ARGV' pi {tools} --m {model} < {prompt} > {out} 2>&1"
    )
    assert (
        argv == ["perl", "-e", "alarm 9; exec @ARGV", "pi", "{tools}", "--m", "{model}"] and merge
    )
    for bad in (
        "prep && pi < {prompt} > {out}",
        "pi; rm x < {prompt} > {out}",
        "a | pi < {prompt} > {out}",
        "pi < {prompt} > {out} && echo",
        "pi {prompt} > {out}",
    ):
        try:
            pi_argv(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_a_compound_pi_command_is_refused_by_the_config_check(tmp_path):
    bank = _tiered(tmp_path)
    (bank / "pipeline.yaml").write_text(
        "version: 1\nteam:\n  tiers:\n    pi_command: prep && pi < {prompt} > {out}\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "mb_team_config.py"), "--mb", str(bank), "show"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "team.tiers.pi_command: one command only" in r.stderr


def test_the_role_comes_from_the_config_not_the_caller(tmp_path):
    bank = _bank(tmp_path)
    r, _ = _launch(
        bank, "C", "executor", "echo hi\n"
    )  # complex: a Claude executor, no external run
    assert r.returncode == 2 and "not an external run" in r.stderr
    r, _ = _launch(bank, "A", "verdict", "echo hi\n", "x", "--stem-check-off")
    assert r.returncode == 2  # unknown flags are refused, there is no override


def test_the_stem_must_stay_in_the_track_review_dir(tmp_path):
    bank = _bank(tmp_path)
    r = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "mb_team_pi_run.py"),
            "--mb",
            str(bank),
            "--topic",
            "demo",
            "--track",
            "A",
            "--role",
            "executor",
            "--stem",
            str(bank.parent / "a" / "x"),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2 and "review dir" in r.stderr


def test_no_sandbox_means_a_booked_blocked_writer_and_the_env_cannot_fake_one(
    tmp_path, monkeypatch, capsys
):
    bank = _bank(tmp_path)
    rdir = bank / "reports" / "demo" / "A-review"
    rdir.mkdir(parents=True)
    (rdir / "s.prompt.md").write_text("echo x > a/x.py\n", encoding="utf-8")
    monkeypatch.setenv("MB_TEAM_SANDBOX_EXEC", "/bin/echo")  # ignored: the backend is fixed
    monkeypatch.setattr(pi_run.sandbox, "BACKEND", str(tmp_path / "no-such-sandbox"))
    code = pi_run.main(
        [
            "--mb",
            str(bank),
            "--topic",
            "demo",
            "--track",
            "A",
            "--role",
            "executor",
            "--stem",
            str(rdir / "s"),
        ]
    )
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and out["status"] == "BLOCKED" and "no sandbox" in out["reason"]
    assert _track(bank, "A")["status"] == "blocked" and not (bank.parent / "a" / "x.py").exists()


def test_acceptance_of_a_writer_run():
    acc = pi_run.accept
    ok = "Files\nSTATUS: DONE\n"
    assert acc("executor", None, ok, 0, "done", "") == ("DONE", "")
    assert acc("executor", None, ok, 3, "done", "")[0] == "BLOCKED"
    assert "empty answer" in acc("executor", None, ok, 0, "  ", "")[1]
    assert "no fresh report" in acc("executor", ok, ok, 0, "done", "")[1]
    assert "STATUS" in acc("executor", None, "Files\n", 0, "done", "")[1]
    assert acc("executor", None, "x\nSTATUS: BLOCKED\n", 0, "done", "") == ("BLOCKED", "executor BLOCKED")
    # the STATUS line must END the new part: an earlier one followed by more text does not count
    assert "last line" in acc("executor", None, "STATUS: DONE\nmore work left\n", 0, "done", "")[1]
    # a rewritten earlier report is never this run's: the run appends
    old = "old run\nSTATUS: DONE\n"
    assert "rewrote" in acc("executor", old, "old run!\nSTATUS: DONE\n", 0, "done", "")[1]
    assert acc("executor", old, old + "\n## Run 2\nSTATUS: DONE\n", 0, "done", "") == ("DONE", "")
    fixed = ok + "\n## Fix execute-fix1\nkept 1\nSTATUS: DONE_WITH_CONCERNS\n"
    assert acc("fix", ok, fixed, 0, "done", "Fix execute-fix1") == ("DONE_WITH_CONCERNS", "")
    no_status = ok + "\n## Fix execute-fix1\nkept 1\n"
    assert "STATUS" in acc("fix", ok, no_status, 0, "done", "Fix execute-fix1")[1]
    # the heading is the section line itself, not a mention of it in some text
    mention = ok + "\nsee Fix execute-fix1 later\nSTATUS: DONE\n"
    assert "Fix execute-fix1" in acc("fix", ok, mention, 0, "done", "Fix execute-fix1")[1]
    other = ok + "\n## Fix execute-fix2\nSTATUS: DONE\n"
    assert "Fix execute-fix1" in acc("fix", ok, other, 0, "done", "Fix execute-fix1")[1]
    late = ok + "\n## Fix execute-fix1\nSTATUS: DONE\n## Notes\nx\n"
    assert acc("fix", ok, late, 0, "done", "Fix execute-fix1") == ("DONE", "")  # its own section ends with STATUS
    # the section ends at the next heading: a STATUS of another section never counts for the Fix
    foreign = ok + "\n## Fix execute-fix1\nkept 1\n## Notes\nSTATUS: DONE\n"
    assert "last line" in acc("fix", ok, foreign, 0, "done", "Fix execute-fix1")[1]
    # sub-headings and comments in code blocks belong to the section (the NODERUN fix report)
    nested = ok + ("\n## Fix execute-fix1\n### Gates\n```\n$ ruff check\n# a shell comment\n```\n"
                   "### Not covered\n- xdist\n\nSTATUS: DONE_WITH_CONCERNS\n")
    assert acc("fix", ok, nested, 0, "done", "Fix execute-fix1") == ("DONE_WITH_CONCERNS", "")
    sibling = ok + "\n## Fix execute-fix1\n### Gates\nok\n## Notes\nSTATUS: DONE\n"
    assert "last line" in acc("fix", ok, sibling, 0, "done", "Fix execute-fix1")[1]  # a same-level heading ends it


def test_existing_or_linked_artifacts_stop_the_run(tmp_path):
    bank = _bank(tmp_path)
    rdir = bank / "reports" / "demo" / "A-review"
    rdir.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    (rdir / "s.out.md").symlink_to(victim)
    r, _ = _launch(bank, "A", "verifier", "echo hi\n", "x")
    assert r.returncode == 0  # its own fresh stem
    (rdir / "s.prompt.md").write_text("echo hi\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_pi_run.py"), "--mb", str(bank), "--topic", "demo",
         "--track", "A", "--role", "verifier", "--stem", str(rdir / "s")],
        capture_output=True, text=True,
    )
    assert r.returncode != 0 and "exists" in (r.stdout + r.stderr)
    assert victim.read_text(encoding="utf-8") == "keep"
    r2, stem = _launch(bank, "A", "verifier", "echo again\n", "x")  # the same stem twice
    assert r2.returncode != 0 and "exists" in (r2.stdout + r2.stderr)


def test_a_review_dir_linked_out_of_the_bank_stops_the_run(tmp_path):
    bank = _bank(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "s.prompt.md").write_text("echo hi\n", encoding="utf-8")
    (bank / "reports" / "demo" / "A-review").symlink_to(elsewhere)
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_pi_run.py"), "--mb", str(bank), "--topic", "demo",
         "--track", "A", "--role", "verifier", "--stem", str(bank / "reports" / "demo" / "A-review" / "s")],
        capture_output=True, text=True,
    )
    assert r.returncode == 2 and not (elsewhere / "s.out.md").exists()


def test_a_glob_the_profile_cannot_carry_is_booked_blocked(tmp_path):
    bank = _bank(tmp_path)
    _team_sh(bank, "track", "set", "A", "--add-files", 'a/q"x.py')
    r, _ = _launch(bank, "A", "executor", ANSWER)
    reason = _blocked(bank, "A", r)
    assert ("cannot quote" in reason) if REAL else ("no sandbox" in reason)


def test_a_writer_run_is_accepted_and_confined(tmp_path):
    bank = _bank(tmp_path)
    report = _report(bank, "A")
    report.parent.mkdir(parents=True, exist_ok=True)
    script = (
        f"echo ok > a/x.py; echo t > \"$TMPDIR/scratch\";"
        f" echo \"$TMPDIR\" > a/tmpdir.txt; printf 'Files\\nSTATUS: DONE\\n' > '{report}'\n"
        + ANSWER
    )
    r, _ = _launch(bank, "A", "executor", script)
    if not REAL:
        assert (
            r.returncode == 1
            and "no sandbox" in r.stdout
            and _track(bank, "A")["status"] == "blocked"
        )
        return
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1])["status"] == "DONE"
    tree = bank.parent
    assert (tree / "a" / "x.py").is_file()
    tmpdir = (tree / "a" / "tmpdir.txt").read_text(encoding="utf-8").strip()
    assert "mb-pi-" in tmpdir and not Path(tmpdir).exists()  # private per run, removed after it


def _blocked(bank: Path, tid: str, r) -> str:
    assert r.returncode == 1, r.stdout + r.stderr
    assert _track(bank, tid)["status"] == "blocked"
    return json.loads(r.stdout.strip().splitlines()[-1])["reason"]


def test_failed_writer_runs_are_booked_blocked(tmp_path):
    bank = _bank(tmp_path)
    report = _report(bank, "A")
    report.parent.mkdir(parents=True, exist_ok=True)
    r, _ = _launch(bank, "A", "executor", f"printf 'Files\\nSTATUS: DONE\\n' > '{report}'\n")
    if not REAL:
        assert "no sandbox" in _blocked(bank, "A", r)
        return
    assert "empty answer" in _blocked(bank, "A", r)
    report.write_text("old\nSTATUS: DONE\n", encoding="utf-8")
    _team_sh(bank, "track", "set", "A", "--status", "planned", "--note", "retry")
    r, _ = _launch(bank, "A", "executor", ANSWER, "exec2")  # the report stays the old one
    assert "no fresh report" in _blocked(bank, "A", r)
    _team_sh(bank, "track", "set", "A", "--status", "planned", "--note", "retry")
    script = f"printf '\\n## Fix execute-fix1\\nkept 1\\n' >> '{report}'\n" + ANSWER
    r, _ = _launch(bank, "A", "fix", script, "fix1", "--section", "Fix execute-fix1")
    assert "STATUS" in _blocked(bank, "A", r)


def _team_sh(bank: Path, *args: str) -> None:
    r = subprocess.run(
        ["bash", str(ROOT / "scripts" / "mb-team.sh"), "--mb", str(bank), *args],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )
    assert r.returncode == 0, r.stderr


def test_a_read_only_run_leaves_a_run_record_bound_to_the_judge_attempt(tmp_path):
    bank = _bank(tmp_path)
    _team_sh(
        bank,
        "verdict",
        "--tracks",
        "A",
        "--begin",
        "--tier",
        "simple",
        "--policy",
        _track_policy(bank, "A"),
    )
    attempt = _track(bank, "A")["judge_start"]["attempt"]
    r, stem = _launch(
        bank, "A", "verdict", "echo 'ISSUES:'; echo none; echo 'VERDICT: GO'\n", "combined1"
    )
    if (
        not REAL
    ):  # a read-only role runs unconfined where no sandbox exists (the tree-hash guard checks it)
        pass
    assert r.returncode == 0, r.stdout + r.stderr
    rec = json.loads(Path(f"{stem}.out.md.run.json").read_text(encoding="utf-8"))
    assert rec["track"] == "A" and rec["role"] == "verdict" and rec["attempt"] == attempt
    assert rec["exit_code"] == 0 and rec["format"] == "text" and len(rec["sha256"]) == 64


def _track_policy(bank: Path, tid: str) -> str:
    r = subprocess.run(
        [
            "bash",
            str(ROOT / "scripts" / "mb-team.sh"),
            "--mb",
            str(bank),
            "workflow-args",
            "--tracks",
            tid,
        ],
        capture_output=True,
        text=True,
        cwd=bank.parent,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["tracks"][0]["policy"]


def test_a_write_outside_the_globs_is_refused_and_reported_blocked_with_its_path(tmp_path):
    bank = _bank(tmp_path)
    report = _report(bank, "A")
    report.parent.mkdir(parents=True, exist_ok=True)
    script = (f"echo x > b/needed.py; echo f > .memory-bank/reports/demo/team.json.x; printf 'Files\\nSTATUS: DONE\\n' > '{report}'\n" + ANSWER)
    r, _ = _launch(bank, "A", "executor", script)
    if not REAL:
        assert "no sandbox" in _blocked(bank, "A", r)
        return
    reason = _blocked(bank, "A", r)
    needed = str((bank.parent / "b" / "needed.py").resolve())
    assert "outside the track globs" in reason and needed in reason
    text = report.read_text(encoding="utf-8")
    assert text.rstrip().splitlines()[-1].startswith("STATUS: BLOCKED") and needed in text
    assert _track(bank, "A")["files"] == ["a/**"]  # never widened silently
    assert not (bank.parent / "b" / "needed.py").exists()
    assert not (bank / "reports" / "demo" / "team.json.x").exists() and "team.json.x" in reason


def test_denied_paths_are_read_from_the_output():
    out = ("sh: /r/b/x.py: Operation not permitted\n"
           "Error: EPERM: operation not permitted, open '/r/c d/y.py'\nok\n")
    assert pi_run.denied(out, "/tmp/run") == ["/r/b/x.py", "/r/c d/y.py"]
    assert pi_run.denied("sh: /tmp/run/x: Operation not permitted\n", "/tmp/run") == []
    assert pi_run.denied("sh: line 1: b/x.py: Operation not permitted\n", "/tmp/run", "/r") == ["/r/b/x.py"]


def test_a_refusal_before_any_report_still_books_blocked_and_creates_the_report(tmp_path):
    bank = _bank(tmp_path)
    report = _report(bank, "A")
    report.parent.mkdir(parents=True, exist_ok=True)
    r, _ = _launch(bank, "A", "executor", "echo x > b/needed.py\n" + ANSWER)
    if not REAL:
        assert "no sandbox" in _blocked(bank, "A", r)
        return
    assert "outside the track globs" in _blocked(bank, "A", r)
    assert report.is_file() and "STATUS: BLOCKED" in report.read_text(encoding="utf-8")


def test_a_quoted_eperm_in_the_model_answer_does_not_block(tmp_path):
    bank = _bank(tmp_path)
    report = _report(bank, "A")
    report.parent.mkdir(parents=True, exist_ok=True)
    quote = "cat: /etc/passwd: Operation not permitted"
    answer = ("printf '%s\\n' '{\"type\":\"message_end\",\"message\":{\"role\":\"assistant\","
              f"\"content\":\"the test expects {quote}\"}}}}'\n")
    r, stem = _launch(bank, "A", "executor", f"printf 'Files\\nSTATUS: DONE\\n' > '{report}'\n" + answer)
    if not REAL:
        return
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert r.returncode == 0 and out["status"] == "DONE", r.stdout + r.stderr
    assert "/etc/passwd" in " ".join(out.get("diagnostic") or [])  # kept as diagnostic only


def test_a_prompt_that_is_no_regular_file_is_refused(tmp_path):
    bank = _bank(tmp_path)
    rdir = bank / "reports" / "demo" / "A-review"
    rdir.mkdir(parents=True)
    os.mkfifo(rdir / "f.prompt.md")
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_pi_run.py"), "--mb", str(bank), "--topic", "demo",
         "--track", "A", "--role", "verifier", "--stem", str(rdir / "f")],
        capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 2 and "regular file" in r.stderr


def test_a_reports_dir_linked_elsewhere_is_no_root_of_trust(tmp_path):
    bank = _bank(tmp_path)
    real_reports = bank / "reports"
    moved = bank.parent / "moved-reports"
    real_reports.rename(moved)
    real_reports.symlink_to(moved)
    rdir = moved / "demo" / "A-review"
    rdir.mkdir(parents=True)
    (rdir / "s.prompt.md").write_text("echo hi\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mb_team_pi_run.py"), "--mb", str(bank), "--topic", "demo",
         "--track", "A", "--role", "verifier", "--stem", str(bank / "reports" / "demo" / "A-review" / "s")],
        capture_output=True, text=True,
    )
    assert r.returncode == 2 and not (rdir / "s.out.md").exists()


def test_an_agent_dir_flag_in_pi_command_is_refused(tmp_path):
    bank = _tiered(tmp_path, "version: 1\nteam:\n  tiers:\n    pi_command: pi --agent-dir /x < {prompt} > {out}\n",
                   A="simple")
    (bank.parent / "a").mkdir()
    r, _ = _launch(bank, "A", "executor", "echo hi\n")
    assert r.returncode == 2 and "--agent-dir" in r.stderr


def test_pi_runs_with_the_launcher_pi_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", "relative/agent")
    bank = _bank(tmp_path)
    r, stem = _launch(bank, "A", "verifier", 'echo "$PI_CODING_AGENT_DIR"\n', "v")
    assert r.returncode == 0, r.stderr
    seen = Path(f"{stem}.out.md").read_text(encoding="utf-8").strip()
    assert seen == str((bank.parent / "relative" / "agent").resolve())  # launcher cwd = the tree


def test_the_pi_dir_is_resolved_once_for_the_profile_and_pi(tmp_path, monkeypatch, capsys):
    bank = _bank(tmp_path)
    rdir = bank / "reports" / "demo" / "A-review"
    rdir.mkdir(parents=True)
    (rdir / "o.prompt.md").write_text('echo "$PI_CODING_AGENT_DIR"\n', encoding="utf-8")
    calls = []

    def resolve():  # a link swapped between two resolutions would yield two paths
        calls.append(1)
        return str(tmp_path / f"agent{len(calls)}")

    seen = []
    real_command = pi_run.sandbox.command
    monkeypatch.setattr(pi_run.sandbox, "agent_dir", resolve)
    monkeypatch.setattr(pi_run.sandbox, "command",
                        lambda *a, **k: (lambda pre: (seen.append((k.get("pi_dir"), pre[-1])), pre)[1])(
                            real_command(*a, **k)))
    code = pi_run.main(["--mb", str(bank), "--topic", "demo", "--track", "A", "--role", "verifier",
                        "--stem", str(rdir / "o")])
    assert code == 0, capsys.readouterr()
    assert len(calls) == 1
    assert (rdir / "o.out.md").read_text(encoding="utf-8").strip() == str(tmp_path / "agent1")
    if REAL:
        agent1 = str(tmp_path / "agent1")
        assert [d for d, _ in seen] == [agent1]
        profile = seen[0][1]  # the generated rule closes and opens exactly that dir
        real = os.path.realpath(agent1)
        assert f'(subpath "{real}")' in profile and pi_run.sandbox._esc(real) + "/[^/]+[.]lock$" in profile


def test_a_login_refresh_pi_needed_inside_blocks_the_run_with_its_reason(tmp_path):
    bank = _bank(tmp_path)
    marker = '{"type":"message_end","message":{"errorMessage":"Credential store modify failed for openai: EPERM"}}'
    r, _ = _launch(bank, "A", "verdict", f"printf '%s\\n' '{marker}'\n", "c1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "refresh its login" in json.loads(r.stdout.strip().splitlines()[-1])["reason"]
    assert _track(bank, "A")["status"] == "blocked"


def test_a_login_that_is_not_ready_blocks_before_the_run(tmp_path, monkeypatch, capsys):
    bank = _bank(tmp_path)
    rdir = bank / "reports" / "demo" / "A-review"
    rdir.mkdir(parents=True)
    (rdir / "v.prompt.md").write_text("echo ran > ran.txt\n", encoding="utf-8")
    monkeypatch.setattr(pi_run.pi_login, "ensure", lambda pi, p, m, env, cwd, wait: f"Pi login for {p} is not ready")
    code = pi_run.main(["--mb", str(bank), "--topic", "demo", "--track", "A", "--role", "verifier",
                        "--stem", str(rdir / "v")])
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and "not ready" in out["reason"] and not (bank.parent / "ran.txt").exists()
    assert not (rdir / "v.out.md").exists()  # nothing ran


def test_a_run_gets_private_tool_caches_under_its_temp(tmp_path, monkeypatch):
    """uv and pytest keep caches in HOME and the tree, which the sandbox closes: the run gets its own under
    TMPDIR (removed after it); a read-only role also gets uv offline and without sync."""
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x")
    bank = _bank(tmp_path)
    script = 'printf "%s|%s|%s|%s|%s|%s|%s\\n" "$TMPDIR" "$TMP" "$TEMP" "$UV_CACHE_DIR" "$PYTEST_ADDOPTS" "$UV_OFFLINE" "$UV_NO_SYNC"\n'
    r, stem = _launch(bank, "A", "verifier", script, "v")
    assert r.returncode == 0, r.stderr
    tmpdir, tmp, temp, uv, addopts, offline, nosync = Path(f"{stem}.out.md").read_text(encoding="utf-8").strip().split("|")
    assert tmpdir.rstrip("/") == tmp == temp and "mb-pi-" in tmp
    assert uv.startswith(tmpdir) and (offline, nosync) == ("1", "1")
    assert addopts.split() == ["-x", "-p", "no:cacheprovider"]  # the caller's options kept, the cache plugin off


def test_a_read_only_role_runs_uv_and_pytest_in_the_real_sandbox(tmp_path):
    """A ready .venv, an empty private uv cache, a real pytest test with tmp_path: it passes inside the
    read-only profile and leaves no cache or lock file in the tree."""
    import shutil

    if not (REAL and shutil.which("uv")):
        pytest.skip("needs macOS sandbox-exec and uv")
    bank = _bank(tmp_path)
    tree = bank.parent
    (tree / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "0"\nrequires-python = ">=3.10"\n',
                                         encoding="utf-8")
    (tree / "a" / "test_scratch.py").write_text(
        "def test_scratch(tmp_path):\n    (tmp_path / 'x').write_text('1')\n    assert (tmp_path / 'x').read_text() == '1'\n",
        encoding="utf-8")
    subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(tree / ".venv")], check=True)
    r, stem = _launch(bank, "A", "verifier", "uv run pytest -q a/test_scratch.py 2>&1\n", "u")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 passed" in Path(f"{stem}.out.md").read_text(encoding="utf-8")
    assert not (tree / ".pytest_cache").exists() and not (tree / "uv.lock").exists()


def test_a_fix_run_sees_its_private_temp_and_runs_uv_in_the_real_sandbox(tmp_path):
    """The writer roles get the same private temp and uv settings: mktemp lands in the run's TMPDIR and
    `uv run pytest` works; the system temp stays closed."""
    import shutil

    if not (REAL and shutil.which("uv")):
        pytest.skip("needs macOS sandbox-exec and uv")
    bank = _bank(tmp_path)
    tree = bank.parent
    report = _report(bank, "A")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("Files\nSTATUS: DONE\n", encoding="utf-8")
    (tree / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "0"\nrequires-python = ">=3.10"\n',
                                         encoding="utf-8")
    (tree / "a" / "test_scratch.py").write_text(
        "def test_scratch(tmp_path):\n    (tmp_path / 'x').write_text('1')\n", encoding="utf-8")
    subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(tree / ".venv")], check=True)
    script = (
        'd=$(mktemp -d "$TMPDIR/work.XXXXXX") && case "$d" in "$TMPDIR"*) echo "own-temp $d" > a/temp.txt ;; esac\n'
        # macOS mktemp without a template ignores TMPDIR and aims at the closed system temp
        "mktemp -d >/dev/null 2>&1 || echo refused > a/bare.txt\n"
        "uv run pytest -q a/test_scratch.py > a/pytest.txt 2>&1\n"
        "touch /tmp/mb-escape 2>/dev/null && echo escaped > a/escape.txt\n"
        f"printf '\\n## Fix execute-fix1\\nkept 1\\nSTATUS: DONE\\n' >> '{report}'\n" + ANSWER)
    r, _ = _launch(bank, "A", "fix", script, "fix1", "--section", "Fix execute-fix1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tree / "a" / "temp.txt").read_text(encoding="utf-8").startswith("own-temp")
    assert (tree / "a" / "bare.txt").read_text(encoding="utf-8").strip() == "refused"
    assert "1 passed" in (tree / "a" / "pytest.txt").read_text(encoding="utf-8")
    assert not (tree / "a" / "escape.txt").exists() and not (tree / ".pytest_cache").exists()
