#!/usr/bin/env python3
"""Stub model for the layout-B dry run: a fake OpenAI-compatible endpoint with canned answers.

    stub_model.py --expect-token-sha256 HEX --ready-file F --log stub.jsonl

The model proxy forwards to it instead of the real provider, so the whole path runs without a
model call. A path ending in ``/chat/completions`` speaks Chat Completions (opencode-go), any
other path the Responses API (openai). It answers 401 unless the bearer token is the one the proxy should add (compared by
SHA-256; the stub never sees the token otherwise). The first turn asks for one ``bash`` call; once
the request carries a tool result, it answers with a final message. Each request is logged as
one JSON line: tool names, item types and whether a tool result came back (no headers).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Runs inside the agent container: proves a shell ran there and leaves a file for the patch.
SHELL_COMMAND = ("printf 'stub shell: uid=%s arch=%s\\n' \"$(id -u)\" \"$(uname -m)\" > STUB_SHELL_PROOF.txt"
                 " && cat STUB_SHELL_PROOF.txt && git status --short | head -5")  # fmt: skip
FINAL_TEXT = "Stub run complete: the shell command ran."


def answer_items(body: dict) -> list[dict]:
    """The canned output items for one request."""
    items = body.get("input") or []
    if any(isinstance(i, dict) and i.get("type") == "function_call_output" for i in items):
        return [{"type": "message", "id": "msg_stub", "role": "assistant", "status": "completed",
                 "phase": "final_answer",
                 "content": [{"type": "output_text", "text": FINAL_TEXT, "annotations": []}]}]  # fmt: skip
    return [{"type": "function_call", "id": "fc_stub", "call_id": "call_stub", "name": "bash",
             "arguments": json.dumps({"command": SHELL_COMMAND}), "status": "completed"}]  # fmt: skip


def tool_names(body: dict) -> list[str]:
    """Tools offered in `tools` or, with additional-tools support, in `additional_tools` items."""
    tools = list(body.get("tools") or [])
    for item in body.get("input") or []:
        if isinstance(item, dict) and item.get("type") == "additional_tools":
            tools += item.get("tools") or []
    tools = [t.get("function", t) for t in tools if isinstance(t, dict)]  # chat: {"function": {"name"}}
    return sorted({t.get("name", "?") for t in tools if isinstance(t, dict)})


def sse_events(items: list[dict]) -> bytes:
    """A minimal Responses stream: created, one added/done pair per item, completed with usage."""
    response = {"id": "resp_stub", "object": "response", "status": "in_progress", "output": []}
    events = [{"type": "response.created", "response": response}]
    for index, item in enumerate(items):
        events.append({"type": "response.output_item.added", "output_index": index, "item": item})
        events.append({"type": "response.output_item.done", "output_index": index, "item": item})
    usage = {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110,
             "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}  # fmt: skip
    events.append({"type": "response.completed",
                   "response": {**response, "status": "completed", "output": items, "usage": usage}})  # fmt: skip
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def chat_answer(body: dict) -> dict:
    """The canned Chat Completions delta: a bash call, or the final text after a tool result."""
    messages = body.get("messages") or []
    if any(isinstance(m, dict) and m.get("role") == "tool" for m in messages):
        return {"role": "assistant", "content": FINAL_TEXT}
    call = {"index": 0, "id": "call_stub", "type": "function",
            "function": {"name": "bash", "arguments": json.dumps({"command": SHELL_COMMAND})}}  # fmt: skip
    return {"role": "assistant", "content": None, "tool_calls": [call]}


def chat_events(delta: dict) -> bytes:
    """A minimal Chat Completions stream: one delta, the finish reason, usage, [DONE]."""
    finish = "tool_calls" if delta.get("tool_calls") else "stop"
    base = {"id": "chatcmpl-stub", "object": "chat.completion.chunk", "created": 0, "model": "stub"}
    chunks = [
        {**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
        {**base, "choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}},
    ]
    return b"".join(f"data: {json.dumps(c)}\n\n".encode() for c in chunks) + b"data: [DONE]\n\n"


def make_handler(expected_sha256: str, log_path: str | None):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send(self, code: int, content_type: str, payload: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):  # noqa: N802
            auth = self.headers.get("Authorization", "")
            token = auth.removeprefix("Bearer ")
            authorized = (
                auth.startswith("Bearer ")
                and hashlib.sha256(token.encode()).hexdigest() == expected_sha256
            )
            body = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}"
            )
            chat = self.path.endswith("/chat/completions")
            if chat:
                delta = chat_answer(body) if authorized else {}
                answer = (["function_call"] if delta.get("tool_calls") else ["message"]) if delta else []
                payload = chat_events(delta)
            else:
                items = answer_items(body) if authorized else []
                answer, payload = [i["type"] for i in items], sse_events(items)
            entries = body.get("messages" if chat else "input") or []
            record = {"path": self.path, "authorized": authorized, "model": body.get("model"),
                      "tools": tool_names(body),
                      "input_types": [i.get("role" if chat else "type", "message") for i in entries if isinstance(i, dict)],
                      "answer": answer}  # fmt: skip
            if log_path:
                with lock, open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record) + "\n")
            if not authorized:
                return self._send(
                    401, "application/json", b'{"error":{"message":"stub: wrong bearer token"}}'
                )
            self._send(200, "text/event-stream", payload)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stub_model.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--expect-token-sha256", required=True)
    parser.add_argument("--ready-file")
    parser.add_argument("--log")
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer(
        ("127.0.0.1", args.port), make_handler(args.expect_token_sha256, args.log)
    )
    if args.ready_file:
        Path(args.ready_file).write_text(f"{server.server_address[1]}\n")
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
