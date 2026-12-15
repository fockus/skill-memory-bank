#!/usr/bin/env python3
"""TCP relay between the agent's internal network and the host model proxy.

    relay.py LISTEN_PORT TARGET_HOST TARGET_PORT

Runs in its own container, attached to the agent's internal network (no route out) and to the
default bridge. It holds no credential and forwards every connection to the one target: the
host model proxy. The agent container therefore reaches the proxy and nothing else.
"""

from __future__ import annotations

import asyncio
import sys


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def main(listen_port: int, host: str, port: int) -> None:
    async def handle(client_reader, client_writer):
        try:
            up_reader, up_writer = await asyncio.open_connection(host, port)
        except OSError:
            client_writer.close()
            return
        await asyncio.gather(_pipe(client_reader, up_writer), _pipe(up_reader, client_writer))

    server = await asyncio.start_server(handle, "0.0.0.0", listen_port)  # noqa: S104 - internal network only
    print(f"relay :{listen_port} -> {host}:{port}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), sys.argv[2], int(sys.argv[3])))
