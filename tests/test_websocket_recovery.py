"""Exercise the status poll while the listener replaces a WebSocket."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from narwal_client.client import NarwalClient
from narwal_client.const import TOPIC_CMD_GET_BASE_STATUS
from narwal_client.protocol import PROTOBUF_FIELD5_TAG, build_frame

STATUS_TOPIC = f"/QoEsI5qYXO/dev/{TOPIC_CMD_GET_BASE_STATUS}"
# Frame type, envelope length, field 5, topic length, topic, success result.
_topic = STATUS_TOPIC.encode()
STATUS_REPLY = bytes((1, len(_topic) + 2, PROTOBUF_FIELD5_TAG, len(_topic))) + _topic + b"\x08\x01"
DOCKED = build_frame("/QoEsI5qYXO/dev/status/robot_base_status", b"\x1a\x02\x08\x02\x58\x03")


class RecoverySocket:
    """The iterator and direct recv share the same single-reader socket."""

    def __init__(self) -> None:
        self.frames: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.listener_read = asyncio.Event()
        self.command_sent = asyncio.Event()
        self.reading = False
        self.overlap = False

    async def send(self, frame: bytes) -> None:
        assert frame == build_frame(STATUS_TOPIC, b"")
        self.command_sent.set()

    async def recv(self) -> bytes:
        if self.reading:
            self.overlap = True
            raise RuntimeError("two tasks tried to read the same WebSocket")
        self.reading = True
        try:
            frame = await self.frames.get()
            if frame is None:
                raise StopAsyncIteration
            return frame
        finally:
            self.reading = False

    def __aiter__(self):
        return self

    async def __anext__(self) -> bytes:
        self.listener_read.set()
        return await self.recv()


async def test_status_poll_during_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    original, replacement = RecoverySocket(), RecoverySocket()
    monkeypatch.setattr("narwal_client.client.websockets.connect", AsyncMock(
        side_effect=[original, replacement],
    ))
    monkeypatch.setattr("narwal_client.client.RECONNECT_INITIAL_DELAY", 0)
    monkeypatch.setattr("narwal_client.client.random.uniform", lambda *_: 0)
    client = NarwalClient("localhost", device_id="dev")
    wake_started, finish_wake = asyncio.Event(), asyncio.Event()

    async def paused_wake() -> None:
        wake_started.set()
        await finish_wake.wait()

    monkeypatch.setattr(client, "_send_wake_burst", paused_wake)
    updated = asyncio.Event()
    client.on_state_update = lambda _: updated.set()

    poll_started = asyncio.Event()

    async def poll():
        poll_started.set()
        return await client.get_status()

    async with asyncio.timeout(5):
        await client.connect()
        # Startup still queries directly before starting the persistent listener.
        original.frames.put_nowait(STATUS_REPLY)
        assert (await client.get_status()).raw_payload == b"\x08\x01"
        original.frames.put_nowait(None)

        async with asyncio.TaskGroup() as group:
            listener = group.create_task(client.start_listening())
            await wake_started.wait()
            assert client.connected
            status = group.create_task(poll())
            await poll_started.wait()
            sent_during_wake = replacement.command_sent.is_set()
            finish_wake.set()
            await replacement.listener_read.wait()
            await replacement.command_sent.wait()
            assert not replacement.overlap, "two tasks tried to read the same WebSocket"
            assert not sent_during_wake
            replacement.frames.put_nowait(STATUS_REPLY)
            assert (await status).raw_payload == b"\x08\x01"

            replacement.frames.put_nowait(DOCKED)
            await updated.wait()
            assert client.state.is_docked
            assert not original.overlap
            listener.cancel()
