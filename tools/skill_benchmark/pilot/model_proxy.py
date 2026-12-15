#!/usr/bin/env python3
"""Host-side model proxy for the layout-B pilot: the credential stays on the host.

    model_proxy.py --path /v1/chat/completions \\
        --upstream https://opencode.ai/inference/go/openai/v1/chat/completions \\
        --model deepseek-v4.1-flash --ready-file F \\
        -- pi --agent-dir ~/skill-benchmark-pilot-login auth print-api-key --provider opencode-go

The agent container reaches this proxy (through the relay on its internal network) and nothing
else. The proxy accepts only ``POST <--path>`` for the one pilot model, drops every
credential-bearing header the container sent, adds ``Authorization: Bearer <token>``, forwards to
the ``--upstream`` endpoint and streams the answer back. The token comes from the command after
``--`` (Pi's own ``auth print-api-key``, or ``auth print-bearer-token`` for an OAuth login, which
refreshes it), is kept in memory only, and is never logged. Each proxy serves one arm and refuses
requests past ``--max-requests``.

``--chatgpt-sign-in`` (Sol through ``openai``): with Sign in with ChatGPT, Pi omits fields the
subscription endpoint rejects; a proxy base URL hides the sign-in from Pi, so the proxy strips the
same fields (CHATGPT_SIGN_IN_REJECTED).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY = 32 * 1024 * 1024
CHATGPT_SIGN_IN_REJECTED = (
    "prompt_cache_retention",
    "prompt_cache_options",
    "max_output_tokens",
    "temperature",
)
FORWARD_HEADERS = ("content-type", "accept", "user-agent", "session-id", "x-client-request-id",
                   "x-session-affinity", "openai-beta", "x-opencode-session")  # fmt: skip
TOKEN_TTL_SEC = 120  # Pi refreshes OAuth 3 min before expiry, so a cached token is still valid


class TokenSource:
    """The bearer token from a host command, cached briefly; never written anywhere."""

    def __init__(self, command: list[str], env: dict, ttl: float = TOKEN_TTL_SEC):
        self._command, self._env, self._ttl = command, env, ttl
        self._lock = threading.Lock()
        self._token, self._at = "", 0.0

    def get(self, fresh: bool = False) -> str:
        with self._lock:
            if fresh or not self._token or time.monotonic() - self._at > self._ttl:
                proc = subprocess.run(self._command, env=self._env, capture_output=True, text=True,
                                      timeout=60, check=False)  # fmt: skip
                token = proc.stdout.strip()
                if proc.returncode != 0 or not token or any(c.isspace() for c in token):
                    raise RuntimeError(
                        f"token command failed (exit {proc.returncode})"
                    )  # no output: it may hold the token
                self._token, self._at = token, time.monotonic()
            return self._token


def rewrite_body(raw: bytes, model: str, strip: tuple[str, ...] = ()) -> bytes:
    """Validate the request body and drop the ``strip`` fields; ValueError when refused."""
    body = json.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("body is not a JSON object")
    if body.get("model") != model:
        raise ValueError(f"model {str(body.get('model'))[:80]!r} is not the pilot model")
    for field in strip:
        body.pop(field, None)
    return json.dumps(body).encode()


def upstream_headers(incoming, token: str) -> dict:
    """Only the allowlisted request headers, plus the host's credential."""
    headers = {name: incoming[name] for name in incoming if name.lower() in FORWARD_HEADERS}
    headers.update(
        {name: incoming[name] for name in incoming if name.lower().startswith("x-stainless-")}
    )
    headers["Authorization"] = f"Bearer {token}"
    return headers


class Budget:
    def __init__(self, limit: int):
        self.limit, self.used = limit, 0
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            if self.used >= self.limit:
                return False
            self.used += 1
            return True


def make_handler(path: str, upstream: str, model: str, tokens: TokenSource, budget: Budget, log,
                 strip: tuple[str, ...] = ()):  # fmt: skip
    class Handler(BaseHTTPRequestHandler):
        server_version = "pilot-model-proxy"

        def log_message(
            self, fmt, *args
        ):  # the default logs to stderr with request lines; we log our own
            return

        def _refuse(self, code: int, reason: str) -> None:
            payload = json.dumps(
                {"error": {"message": f"pilot proxy: {reason}", "type": "proxy_refused"}}
            ).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            log(f"refused {code} {self.command} {self.path[:120]}: {reason}")

        def do_GET(self):  # noqa: N802
            self._refuse(405, f"only POST {path} is forwarded")

        do_PUT = do_DELETE = do_PATCH = do_HEAD = do_GET  # noqa: N815

        def do_POST(self):  # noqa: N802
            if self.path != path:
                return self._refuse(403, "path not allowed")
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._refuse(411, "Content-Length required")
            if not 0 < length <= MAX_BODY:
                return self._refuse(413, "body size out of range")
            try:
                body = rewrite_body(self.rfile.read(length), model, strip)
            except ValueError as exc:
                return self._refuse(403, str(exc))
            if not budget.take():
                return self._refuse(429, f"request cap of {budget.limit} reached for this arm")
            started, status, sent = time.monotonic(), 502, 0
            try:
                response = self._open(body)
            except (urllib.error.URLError, OSError, RuntimeError) as exc:
                return self._refuse(502, f"upstream unreachable: {type(exc).__name__}")
            try:
                status, sent = response.status, self._stream(response)
            except OSError:  # the client or upstream dropped mid-stream; headers are already sent
                pass
            finally:
                log(f"request {budget.used}/{budget.limit} model={model} status={status} "
                    f"bytes={sent} sec={time.monotonic() - started:.1f}")  # fmt: skip

        def _open(self, body: bytes):
            for fresh in (False, True):
                headers = upstream_headers(self.headers, tokens.get(fresh=fresh))
                request = urllib.request.Request(upstream, data=body, method="POST", headers=headers)
                try:
                    return urllib.request.urlopen(request, timeout=600)  # noqa: S310 - fixed upstream
                except urllib.error.HTTPError as err:
                    if err.code != 401 or fresh:
                        return err  # an upstream error answer is passed through as is
                    err.close()  # the cached token may be stale: fetch it again once
            raise RuntimeError("unreachable")

        def _stream(self, response) -> int:
            with response:
                self.send_response(response.status)
                self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
                self.send_header("Connection", "close")
                self.end_headers()
                read = getattr(response, "read1", response.read)  # read1: forward SSE events as they come
                sent = 0
                while chunk := read(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    sent += len(chunk)
                return sent

    return Handler


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--" not in argv:
        print("usage: model_proxy.py [options] -- <token command>", file=sys.stderr)
        return 2
    split = argv.index("--")
    parser = argparse.ArgumentParser(prog="model_proxy.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=0, help="loopback port (0: pick one)")
    parser.add_argument("--path", required=True, help="the one path accepted, e.g. /v1/chat/completions")
    parser.add_argument("--upstream", required=True, help="the endpoint URL requests are sent to")
    parser.add_argument("--chatgpt-sign-in", action="store_true",
                        help="strip the fields the ChatGPT sign-in endpoint rejects (openai provider)")
    parser.add_argument("--model", required=True, help="the only model id the proxy forwards")
    parser.add_argument("--max-requests", type=int, default=900)
    parser.add_argument("--ready-file", help="written with the port once listening")
    parser.add_argument("--log", help="append one line per request (no headers, no bodies)")
    args = parser.parse_args(argv[:split])
    command = argv[split + 1 :]
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/"),
           "PI_OFFLINE": "1"}  # fmt: skip
    tokens = TokenSource(command, env)
    tokens.get()  # fail before the agent starts when the login is not ready

    log_lock = threading.Lock()

    def log(line: str) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        with log_lock:
            if args.log:
                with open(args.log, "a", encoding="utf-8") as fh:
                    fh.write(f"{stamp} {line}\n")
            else:
                print(f"{stamp} {line}", file=sys.stderr)

    strip = CHATGPT_SIGN_IN_REJECTED if args.chatgpt_sign_in else ()
    handler = make_handler(args.path, args.upstream, args.model, tokens, Budget(args.max_requests), log, strip)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)  # loopback only
    if args.ready_file:
        Path(args.ready_file).write_text(f"{server.server_address[1]}\n")
    log(f"listening on 127.0.0.1:{server.server_address[1]} {args.path} -> {args.upstream} model={args.model}")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
