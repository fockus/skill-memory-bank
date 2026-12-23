"""Layout B of the skill-benchmark pilot: the host model proxy, the arm wiring and the sandbox.

The proxy adds the credential on the host; the agent container holds none. Tests use a fake
auth file in a temp dir and the stub model; none calls a real model. The docker test builds the
pilot image and probes a stub-mode agent container (skipped without docker or Pi on the host).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[2] / "tools" / "skill_benchmark"
PILOT = BENCH / "pilot"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def proxy():
    return _load("pilot_model_proxy", PILOT / "model_proxy.py")


@pytest.fixture(scope="module")
def bench():
    return _load("skill_benchmark_run_b", BENCH / "run.py")


def test_body_rewrite_strips_sign_in_rejected_fields_and_keeps_the_rest(proxy):
    raw = json.dumps({"model": "m", "input": [1], "max_output_tokens": 9, "prompt_cache_retention": "24h",
                      "prompt_cache_options": {}, "temperature": 0.2, "reasoning": {"effort": "high"}}).encode()  # fmt: skip

    body = json.loads(proxy.rewrite_body(raw, "m", proxy.CHATGPT_SIGN_IN_REJECTED))

    assert body == {"model": "m", "input": [1], "reasoning": {"effort": "high"}}


@pytest.mark.parametrize("raw", [b'{"model": "other"}', b"[1]", b"not json"])
def test_body_rewrite_refuses_another_model_or_a_non_object(proxy, raw):
    with pytest.raises(ValueError):
        proxy.rewrite_body(raw, "m")


def test_upstream_headers_drop_container_credentials_and_add_the_host_token(proxy):
    incoming = {"Authorization": "Bearer from-container", "Cookie": "c", "X-Api-Key": "k",
                "Content-Type": "application/json", "session-id": "s", "X-Stainless-Os": "Linux"}  # fmt: skip

    headers = proxy.upstream_headers(incoming, "host-token")

    assert headers == {"Content-Type": "application/json", "session-id": "s", "X-Stainless-Os": "Linux",
                       "Authorization": "Bearer host-token"}  # fmt: skip


# --- proxy + stub as real processes -------------------------------------------------------


def _start(args: list[str], ready: Path, **kw) -> tuple[subprocess.Popen, int]:
    proc = subprocess.Popen(
        [sys.executable, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw
    )
    for _ in range(600):  # up to 30 s: a loaded CI runner starts Python slowly
        if ready.is_file() and ready.read_text().strip():
            return proc, int(ready.read_text())
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    proc.kill()
    raise AssertionError(f"{args[0]} did not start: {proc.communicate()[1][-500:]!r}")


def _stack(tmp_path, path: str, *flags: str):
    """Fake auth file -> token command -> proxy -> stub that accepts only that token."""
    token = secrets.token_hex(32)
    login = tmp_path / "login"
    login.mkdir()
    (login / "auth.json").write_text(json.dumps({"openai": {"type": "api_key", "key": token}}))
    read_token = [sys.executable, "-c", "import json,sys; print(json.load(open(sys.argv[1]))['openai']['key'])",
                  str(login / "auth.json")]  # fmt: skip
    stub, stub_port = _start([str(PILOT / "stub_model.py"), "--expect-token-sha256",
                              hashlib.sha256(token.encode()).hexdigest(), "--ready-file", str(tmp_path / "stub.port"),
                              "--log", str(tmp_path / "stub.jsonl")], tmp_path / "stub.port")  # fmt: skip
    prox, port = _start([str(PILOT / "model_proxy.py"), "--path", path, "--upstream",
                         f"http://127.0.0.1:{stub_port}{path}", *flags, "--model", "m", "--max-requests", "3", "--ready-file", str(tmp_path / "proxy.port"),
                         "--log", str(tmp_path / "proxy.log"), "--", *read_token], tmp_path / "proxy.port")  # fmt: skip
    yield {"token": token, "url": f"http://127.0.0.1:{port}", "dir": tmp_path}
    for proc in (prox, stub):
        proc.kill()
        proc.communicate()


@pytest.fixture
def stack(tmp_path):
    """openai (Sol): the Responses path, with the ChatGPT sign-in fields stripped."""
    yield from _stack(tmp_path, "/v1/responses", "--chatgpt-sign-in")


@pytest.fixture
def chat_stack(tmp_path):
    """opencode-go (DeepSeek V4.1 Flash): the Chat Completions path, body passed through."""
    yield from _stack(tmp_path, "/v1/chat/completions")


def test_chat_proxy_adds_the_host_key_and_the_stub_asks_for_bash(chat_stack):
    body = {"model": "m", "messages": [{"role": "user", "content": "x"}], "max_tokens": 9,
            "tools": [{"type": "function", "function": {"name": "bash"}}]}  # fmt: skip

    code, payload = _post(chat_stack["url"] + "/v1/chat/completions", body)

    assert code == 200
    assert b'"tool_calls"' in payload and b'"finish_reason": "tool_calls"' in payload and payload.endswith(b"data: [DONE]\n\n")
    (record,) = [json.loads(x) for x in (chat_stack["dir"] / "stub.jsonl").read_text().splitlines()]
    assert record == {"path": "/v1/chat/completions", "authorized": True, "model": "m", "tools": ["bash"],
                      "input_types": ["user"], "answer": ["function_call"]}  # fmt: skip


def test_chat_stub_answers_a_tool_result_with_a_final_message(chat_stack):
    body = {"model": "m", "messages": [{"role": "user", "content": "x"},
                                       {"role": "tool", "tool_call_id": "call_stub", "content": "ok"}]}  # fmt: skip

    code, payload = _post(chat_stack["url"] + "/v1/chat/completions", body)

    assert code == 200 and b"Stub run complete" in payload and b'"finish_reason": "stop"' in payload


def test_chat_proxy_refuses_the_responses_path_and_other_models(chat_stack):
    assert _post(chat_stack["url"] + "/v1/responses", {"model": "m"})[0] == 403
    assert _post(chat_stack["url"] + "/v1/chat/completions", {"model": "deepseek-v4-pro"})[0] == 403


def _post(url: str, body, auth: str = "Bearer container-has-no-key") -> tuple[int, bytes]:
    data = json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": auth})  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def test_proxy_adds_the_host_token_the_container_never_had(stack):
    code, payload = _post(
        stack["url"] + "/v1/responses", {"model": "m", "input": [{"role": "user", "content": "x"}]}
    )

    assert code == 200
    assert b'"name": "bash"' in payload and b"response.completed" in payload
    (record,) = [json.loads(x) for x in (stack["dir"] / "stub.jsonl").read_text().splitlines()]
    assert record["authorized"] is True and record["answer"] == ["function_call"]


def test_stub_answers_a_tool_result_with_a_final_message(stack):
    body = {
        "model": "m",
        "input": [{"type": "function_call_output", "call_id": "call_stub", "output": "ok"}],
    }

    code, payload = _post(stack["url"] + "/v1/responses", body)

    assert code == 200 and b"final_answer" in payload


def test_proxy_refuses_other_paths_models_and_requests_past_the_cap(stack):
    assert _post(stack["url"] + "/v1/models", {"model": "m"})[0] == 403
    assert _post(stack["url"] + "/v1/responses", {"model": "gpt-other"})[0] == 403
    request = urllib.request.Request(stack["url"] + "/v1/responses", method="GET")
    with pytest.raises(urllib.error.HTTPError) as get:
        urllib.request.urlopen(request, timeout=10)
    assert get.value.code == 405

    codes = [
        _post(stack["url"] + "/v1/responses", {"model": "m", "input": []})[0] for _ in range(4)
    ]

    assert codes == [200, 200, 200, 429]


def test_proxy_log_never_holds_the_token(stack):
    _post(stack["url"] + "/v1/responses", {"model": "m", "input": []})
    _post(stack["url"] + "/v1/models", {"model": "m"})

    log = (stack["dir"] / "proxy.log").read_text()
    assert "status=200" in log and "refused 403" in log
    assert stack["token"] not in log and "container-has-no-key" not in log


def test_proxy_stops_before_listening_when_the_token_command_fails(tmp_path):
    proc = subprocess.run([sys.executable, str(PILOT / "model_proxy.py"), "--path", "/v1/x", "--upstream", "http://127.0.0.1:9",
                           "--model", "m", "--ready-file", str(tmp_path / "p"), "--",
                           sys.executable, "-c", "print('leaked-secret'); raise SystemExit(1)"],
                          capture_output=True, text=True, timeout=30)  # fmt: skip

    assert proc.returncode != 0 and not (tmp_path / "p").exists()
    assert "leaked-secret" not in proc.stdout + proc.stderr


# --- arm wiring -----------------------------------------------------------------------------


def test_arm_models_json_points_at_the_proxy_with_a_placeholder_key(bench, tmp_path):
    agents = _load("skill_benchmark_agents_b", BENCH / "agents.py")
    home = tmp_path / "home"
    existing = agents.pi_agent_dir(home) / "models.json"
    existing.parent.mkdir(parents=True)
    existing.write_text(json.dumps({"providers": {"other": {"baseUrl": "http://x"}}}))

    path = agents.write_proxy_models(home, "openai", "gpt-6.2-sol", "http://model-proxy:8080/v1")

    config = json.loads(path.read_text())
    assert config["providers"]["other"] == {"baseUrl": "http://x"}
    openai = config["providers"]["openai"]
    assert (
        openai["baseUrl"] == "http://model-proxy:8080/v1"
        and openai["apiKey"] == agents.PROXY_API_KEY
    )
    assert openai["modelOverrides"]["gpt-6.2-sol"]["compat"] == {"supportsMidConvoEffort": False,
                                                                 "supportsMaxOutputTokens": False}  # fmt: skip
    assert not (agents.pi_agent_dir(home) / "auth.json").exists()


def test_opencode_go_models_json_keeps_the_catalog_compat(tmp_path):
    agents = _load("skill_benchmark_agents_c", BENCH / "agents.py")

    path = agents.write_proxy_models(tmp_path, "opencode-go", "deepseek-v4.1-flash", "http://model-proxy:8080/v1")

    assert json.loads(path.read_text())["providers"]["opencode-go"] == {
        "baseUrl": "http://model-proxy:8080/v1", "apiKey": agents.PROXY_API_KEY}  # no override: catalog compat stays


def _origin(tmp_path: Path) -> tuple[Path, str]:
    origin = tmp_path / "origin"
    origin.mkdir()
    git = ["git", "-C", str(origin), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", str(origin)], check=True)
    (origin / "a.txt").write_text("a\n")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    return origin, subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def _phase_args(tmp_path: Path, *extra: str) -> list[str]:
    origin, base = _origin(tmp_path)
    (tmp_path / "s.md").write_text("task")
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps({"tasks": [{"id": "t", "repo": str(origin), "base_commit": base, "statement": "s.md",
                                            "checks": [{"name": "grader"}]}]}))  # fmt: skip
    return ["run", "--tasks", str(tasks), "--arm", "none", "--model", "m", "--out", str(tmp_path / "r.jsonl"),
            "--work-root", str(tmp_path / "w"), "--sandbox", "container", *extra]  # fmt: skip


def test_prepare_phase_seeds_checkouts_and_points_pi_at_the_proxy_without_a_model_call(
    bench, tmp_path, monkeypatch
):
    real_sh, pi_calls = bench._sh, []

    def fake_pi(cmd, **kw):  # Pi itself is not installed in CI; record how it is called
        if cmd[0] != "pi":
            return real_sh(cmd, **kw)
        pi_calls.append((cmd, kw["env"]))
        return subprocess.CompletedProcess(cmd, 0, "openai  m  272K\n", "")

    monkeypatch.setattr(bench, "_sh", fake_pi)
    code = bench.main(_phase_args(tmp_path, "--backend", "pi", "--phase", "prepare",
                                  "--model-proxy", "http://model-proxy:8080/v1"))  # fmt: skip

    assert code == 0
    seeds = json.loads((tmp_path / "w" / "none" / "prepared.json").read_text())
    assert list(seeds) == ["t-d1"] and (tmp_path / "w" / "none" / "t-d1" / "a.txt").is_file()
    models = json.loads(
        (tmp_path / "w" / "none" / "home" / ".pi" / "agent" / "models.json").read_text()
    )
    assert models["providers"]["openai"]["baseUrl"] == "http://model-proxy:8080/v1"
    assert not (tmp_path / "r.jsonl").exists()  # no agent ran
    ((cmd, env),) = pi_calls
    assert (
        cmd == ["pi", "--list-models", "m"] and "PI_OFFLINE" not in env
    )  # packages install online here


def _two_task_args(tmp_path: Path, *extra: str) -> list[str]:
    """One task with a live origin and one whose repository does not exist."""
    origin, base = _origin(tmp_path)
    (tmp_path / "s.md").write_text("task")
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps({"tasks": [
        {"id": "live", "repo": str(origin), "base_commit": base, "statement": "s.md",
         "checks": [{"name": "grader"}]},
        {"id": "gone", "repo": str(tmp_path / "no-such-repo"), "base_commit": base,
         "statement": "s.md", "checks": [{"name": "grader"}]},
    ]}))  # fmt: skip
    return ["run", "--tasks", str(tasks), "--arm", "none", "--model", "m",
            "--out", str(tmp_path / "r.jsonl"), "--work-root", str(tmp_path / "w"),
            "--sandbox", "container", *extra]  # fmt: skip


def test_prepare_leaves_out_a_task_whose_repository_is_gone(bench, tmp_path, capsys):
    """One dead link used to cost a full restart of every arm; now it costs that task."""
    code = bench.main(_two_task_args(tmp_path, "--phase", "prepare"))

    assert code == 0
    err = capsys.readouterr().err
    assert "UNSEEDABLE gone" in err and "UNSEEDABLE live" not in err
    seeds = json.loads((tmp_path / "w" / "none" / "prepared.json").read_text())
    assert list(seeds) == ["live-d1"]
    assert not (tmp_path / "w" / "none" / "gone-d1").exists()  # no half-made clone left behind


def test_prepare_stops_when_no_task_can_be_seeded(bench, tmp_path, capsys):
    origin, base = _origin(tmp_path)
    (tmp_path / "s.md").write_text("task")
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps({"tasks": [
        {"id": "gone", "repo": str(tmp_path / "nope"), "base_commit": base, "statement": "s.md",
         "checks": [{"name": "grader"}]},
    ]}))  # fmt: skip

    code = bench.main(["run", "--tasks", str(tasks), "--arm", "none", "--model", "m", "--out",
                       str(tmp_path / "r.jsonl"), "--work-root", str(tmp_path / "w"),
                       "--sandbox", "container", "--phase", "prepare"])  # fmt: skip

    assert code == 2 and "no task could be seeded" in capsys.readouterr().err


def test_the_agent_phase_skips_a_task_that_was_never_seeded(bench, tmp_path, capsys, monkeypatch):
    """Every arm skips the same task, so the comparison stays on the ones that ran."""
    args = _two_task_args(tmp_path)  # one origin, reused by both phases
    assert bench.main([*args, "--phase", "prepare"]) == 0
    capsys.readouterr()
    monkeypatch.setattr(bench, "run_task", lambda task, *a: {
        "task": task["id"], "arm": "none", "draw": 1, "solved": False, "cost_usd": 0.0,
        "wall_sec": 1, "patch": "p"})  # fmt: skip

    code = bench.main([*args, "--phase", "agent", "--yes"])

    assert code == 0
    assert "gone: SKIPPED, never seeded" in capsys.readouterr().err
    rows = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text().splitlines()]
    assert [r["task"] for r in rows] == ["live"]  # the dead task leaves no row at all


def test_agent_phase_needs_yes_and_a_prepared_arm(bench, tmp_path, capsys):
    args = _phase_args(tmp_path, "--backend", "pi", "--phase", "agent")

    assert bench.main(args) == 2 and "--yes" in capsys.readouterr().err
    assert bench.main([*args, "--yes"]) == 2 and "--phase prepare" in capsys.readouterr().err
    assert not (tmp_path / "r.jsonl").exists()


# --- the container (docker) -----------------------------------------------------------------


def _docker_ready() -> bool:
    if not shutil.which("docker") or not shutil.which("pi"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0


def test_stub_mode_agent_container_holds_no_credential_and_reaches_only_the_proxy():
    if not _docker_ready():
        pytest.skip("requires docker and Pi on the host (the pilot's own prerequisites)")
    baseline = re.search(r'BASELINE_REF="\$\{BASELINE_REF:-([0-9a-f]{40})\}"', (PILOT / "pilot.sh").read_text())
    if baseline is None or subprocess.run(["git", "-C", str(PILOT), "cat-file", "-e", baseline[1] + "^{commit}"],
                                          capture_output=True).returncode != 0:  # fmt: skip
        pytest.skip("requires the baseline commit in the clone (a shallow CI checkout has no history)")
    # The Docker VM mounts only $HOME, so the output dir lives in the repo, not the system temp dir.
    run = f"iso{secrets.token_hex(4)}"
    out = Path(BENCH / f".isolation-{run}")
    try:
        proc = subprocess.run(["bash", str(PILOT / "pilot.sh"), "isolation-check"],
                              env={"PATH": __import__("os").environ["PATH"], "HOME": str(Path.home()),
                                   "PILOT_OUT": str(out), "PILOT_RUN": run},
                              capture_output=True, text=True, timeout=1200)  # fmt: skip
        assert proc.returncode == 0, proc.stderr[-2000:]
        (cred,) = json.loads((out / "stub-login" / "auth.json").read_text()).values()  # default: opencode-go
        token = cred["key"]
        probe_text = (out / "isolation" / "probe.json").read_text()
        inspect_text = (out / "isolation" / "inspect.json").read_text()
        probe, (info,) = json.loads(probe_text), json.loads(inspect_text)

        # no credential: not in env, files, mounts or the container config
        assert token not in probe_text and token not in inspect_text
        assert probe["env_needle_hits"] == [] and probe["file_needle_hits"] == []
        assert probe["files_scanned"] > 10_000 and all(
            v == "empty" for v in probe["auth_files"].values()
        )
        assert sorted(probe["env"]) == [
            "HOME",
            "HOSTNAME",
            "NODE_PATH",
            "NODE_VERSION",
            "PATH",
            "YARN_VERSION",
        ]
        assert sorted(m["Destination"] for m in info["Mounts"]) == ["/out/rows", "/out/work/probe"]
        assert any("/out/work/probe" in m for m in probe["mounts"]) and not any(
            "pi-login" in m or ".pi" in m for m in probe["mounts"]
        )
        assert info["HostConfig"]["CapDrop"] == ["ALL"] and list(
            info["NetworkSettings"]["Networks"]
        ) == [f"mb-skill-bench-int-{run}"]  # run-scoped: two runs never share a network
        # no egress but the proxy, which forwards only the pilot model's chat-completions call
        assert all(v.startswith("failed") for v in probe["dns"].values())
        assert all(v.startswith("failed") for v in probe["tcp_outside"].values())
        assert probe["tcp_host_proxy_direct"].startswith("failed")
        assert probe["proxy_responses"] == "200"
        assert probe["proxy_other_model"] == "403" and probe["proxy_other_path"] == "403"
    finally:
        shutil.rmtree(out, ignore_errors=True)


def test_join_rows_keeps_only_each_arms_own_rows_and_refuses_a_planted_link(tmp_path):
    rows = tmp_path / "agent" / "rows"
    (rows / "none").mkdir(parents=True)
    (rows / "head").mkdir()
    own = {"arm": "none", "patch": "/out/work/none/t-d1.patch"}
    forged = {"arm": "head", "patch": "/out/work/head/t-d1.patch"}  # written by the none arm
    (rows / "none" / "results.jsonl").write_text(json.dumps(own) + "\n" + json.dumps(forged) + "\n")
    secret = tmp_path / "secret.txt"
    secret.write_text("host secret\n")
    (rows / "head" / "results.jsonl").symlink_to(secret)

    proc = subprocess.run(["bash", str(PILOT / "pilot.sh"), "join"],
                          env={"PATH": __import__("os").environ["PATH"], "HOME": str(tmp_path),
                               "PILOT_OUT": str(tmp_path), "PILOT_ARMS": "none head"},
                          capture_output=True, text=True, timeout=30)  # fmt: skip

    assert proc.returncode == 0, proc.stderr
    joined = (tmp_path / "agent" / "results.jsonl").read_text().splitlines()
    assert [json.loads(line) for line in joined] == [own]
    assert proc.stderr.count("refusing") == 2 and "host secret" not in proc.stderr


@pytest.mark.parametrize("run", ["-bad", "a/b", "a b", "x" * 41, "a;rm", ".hidden"])
def test_pilot_refuses_a_run_name_that_is_not_a_safe_docker_and_path_token(tmp_path, run):
    """PILOT_RUN names a network, a container and an output path: it is validated, not quoted."""
    proc = subprocess.run(["bash", str(PILOT / "pilot.sh"), "join"],
                          env={"PATH": __import__("os").environ["PATH"], "HOME": str(tmp_path),
                               "PILOT_RUN": run},
                          capture_output=True, text=True, timeout=30)  # fmt: skip

    assert proc.returncode == 2 and "PILOT_RUN" in proc.stderr


def test_a_named_run_scopes_the_output_dir_the_network_and_the_relay(tmp_path):
    run = "shard3"

    out, net, relay = _pilot_probe(tmp_path, 'echo "$OUT|$NET|$RELAY"', PILOT_RUN=run).split("|")
    assert out == f"{tmp_path}/skill-benchmark-pilot/{run}"
    assert net == f"mb-skill-bench-int-{run}" and relay == f"mb-skill-bench-relay-{run}"


def _pilot_probe(tmp_path: Path, line: str, **env) -> str:
    """Run pilot.sh up to its dispatch, printing `line`, from a copy outside the repo."""
    script = (PILOT / "pilot.sh").read_text().replace(
        'cmd="${1:-}"', f'{line}\nexit 0\ncmd="${{1:-}}"', 1
    )
    (tmp_path / "probe.sh").write_text(script)
    proc = subprocess.run(["bash", str(tmp_path / "probe.sh")],
                          env={"PATH": __import__("os").environ["PATH"], "HOME": str(tmp_path), **env},
                          capture_output=True, text=True, timeout=60)  # fmt: skip
    assert proc.returncode == 0, proc.stderr[-2000:]
    return proc.stdout.strip()


@pytest.mark.parametrize(("env", "cap"), [
    ({}, 900),                                        # the 3-task pilot subset, unchanged
    ({"PILOT_TASKS": "all"}, 9000),                   # the whole roster
    ({"PILOT_TASKS": "all", "PILOT_SHARD": "1/4"}, 2400),
    ({"PILOT_MAX_REQUESTS": "42"}, 42),               # an explicit cap still wins
])  # fmt: skip
def test_the_proxy_request_cap_grows_with_the_tasks_the_run_selects(tmp_path, env, cap):
    """A cap sized for 3 tasks would cut a 30-task arm short instead of failing it loudly."""
    # the copy runs outside the repo, so point it back at the real task file
    line = f'BENCH="{BENCH}"; HOST_TASKS="{BENCH}/tasks.json"; request_cap; echo "$MAX_REQUESTS"'
    out = _pilot_probe(tmp_path, line, **env)

    assert out == str(cap)
