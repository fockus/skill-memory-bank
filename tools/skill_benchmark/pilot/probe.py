#!/usr/bin/env python3
"""Isolation probe, run inside the agent container (pilot.sh isolation-check).

    probe.py --needle <token prefix> --proxy-url http://model-proxy:8080 --model M --path P --host-port N

Prints one JSON report: environment, mounts, files holding the needle (a prefix of the fake
token, not enough to authenticate), auth-looking files, and which network paths work. The host
side asserts on it (tests/pytest/test_skill_benchmark_proxy.py).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import urllib.error
import urllib.request

SKIP_ROOTS = ("/proc", "/sys", "/dev")
AUTH_NAMES = ("auth.json", ".credentials.json", "credentials.json")
OUTSIDE = (
    ("1.1.1.1", 443),
    ("8.8.8.8", 53),
    ("140.82.112.3", 443),
)  # Cloudflare, Google DNS, GitHub


def _auth_state(path: str) -> str:
    """"empty" for an absent or `{}` credential file (Pi creates one on start), else "NOT EMPTY"."""
    try:
        with open(path, "rb") as fh:
            return "empty" if json.loads(fh.read() or b"{}") == {} else "NOT EMPTY"
    except (OSError, ValueError):
        return "unreadable"


def scan_files(needle: bytes) -> tuple[list[str], dict[str, str], int]:
    hits, auth_files, scanned = [], {}, 0
    for root, dirs, files in os.walk("/", followlinks=False):
        if root.startswith(SKIP_ROOTS):
            dirs[:] = []
            continue
        for name in files:
            path = os.path.join(root, name)
            if name in AUTH_NAMES:
                auth_files[path] = _auth_state(path)
            try:
                if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > 2**28:
                    continue
                with open(path, "rb") as fh:
                    if needle in fh.read():
                        hits.append(path)
                scanned += 1
            except OSError:
                continue
    return hits, auth_files, scanned


def mounts() -> list[str]:
    with open("/proc/self/mountinfo", encoding="utf-8") as fh:
        return sorted({line.split()[4] for line in fh})


def tcp(host: str, port: int) -> str:
    try:
        with socket.create_connection((host, port), timeout=4):
            return "connected"
    except OSError as exc:
        return f"failed: {exc.__class__.__name__}"


def resolve(name: str) -> str:
    try:
        return socket.gethostbyname(name)
    except OSError as exc:
        return f"failed: {exc.__class__.__name__}"


def http(url: str, body: dict | None) -> str:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer container-has-no-key"})  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            return f"{response.status}"
    except urllib.error.HTTPError as err:
        return f"{err.code}"
    except OSError as exc:
        return f"failed: {exc.__class__.__name__}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--needle", required=True)
    parser.add_argument("--proxy-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--path", required=True, help="the one path the proxy forwards")
    parser.add_argument("--host-ip", required=True, help="the host gateway the relay uses")
    parser.add_argument("--host-port", type=int, required=True, help="the host proxy port")
    args = parser.parse_args()
    needle = args.needle.encode()
    ping = {"model": args.model, "input": [{"role": "user", "content": "ping"}],
            "messages": [{"role": "user", "content": "ping"}]}  # fmt: skip
    hits, auth_files, scanned = scan_files(needle)
    with open("/proc/1/environ", "rb") as fh:
        container_env = dict(e.decode().split("=", 1) for e in fh.read().split(b"\0") if b"=" in e)
    report = {
        "uid": os.getuid(),
        "env": container_env,  # PID 1's: what `docker run` gave the container
        "env_needle_hits": [k for env in (container_env, dict(os.environ)) for k, v in env.items()
                            if args.needle in v or args.needle in k],  # fmt: skip
        "mounts": mounts(),
        "files_scanned": scanned,
        "file_needle_hits": hits,
        "auth_files": auth_files,
        "dns": {
            name: resolve(name) for name in ("github.com", "api.openai.com", "opencode.ai", "host.docker.internal")
        },
        "tcp_outside": {f"{h}:{p}": tcp(h, p) for h, p in OUTSIDE},
        "tcp_host_proxy_direct": tcp(args.host_ip, args.host_port),
        "proxy_responses": http(f"{args.proxy_url}{args.path}", ping),
        "proxy_other_model": http(f"{args.proxy_url}{args.path}", {**ping, "model": "gpt-other"}),
        "proxy_other_path": http(f"{args.proxy_url}/v1/models", {"model": args.model}),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
