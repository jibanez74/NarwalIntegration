"""Exercise the status poll while the listener replaces a WebSocket."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from narwal_client.client import NarwalClient, NarwalConnectionError, NarwalTransportError
from narwal_client.const import TOPIC_CMD_GET_BASE_STATUS, TOPIC_CMD_START_CLEAN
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
        self.closed = False
        self.sent: list[bytes] = []

    async def send(self, frame: bytes) -> None:
        assert not self.closed
        self.sent.append(frame)
        self.command_sent.set()

    async def close(self) -> None:
        self.closed = True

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


@pytest.fixture
def sockets(monkeypatch: pytest.MonkeyPatch) -> tuple[RecoverySocket, RecoverySocket]:
    original, replacement = RecoverySocket(), RecoverySocket()
    monkeypatch.setattr("narwal_client.client.websockets.connect", AsyncMock(
        side_effect=[original, replacement],
    ))
    monkeypatch.setattr("narwal_client.client.RECONNECT_INITIAL_DELAY", 0)
    monkeypatch.setattr("narwal_client.client.random.uniform", lambda *_: 0)
    return original, replacement


async def test_status_poll_during_reconnect(monkeypatch: pytest.MonkeyPatch, sockets) -> None:
    original, replacement = sockets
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
            assert replacement.sent == [build_frame(STATUS_TOPIC, b"")]
            replacement.frames.put_nowait(STATUS_REPLY)
            assert (await status).raw_payload == b"\x08\x01"

            replacement.frames.put_nowait(DOCKED)
            await updated.wait()
            assert client.state.is_docked
            assert not original.overlap
            await client.disconnect()
            assert listener.done()
            assert original.closed and replacement.closed


async def test_listener_waits_for_startup_read_and_stops_workers(sockets, monkeypatch) -> None:
    original, _ = sockets
    client = NarwalClient("localhost", device_id="dev")
    workers = []

    async def worker() -> None:
        workers.append(asyncio.current_task())
        await asyncio.Event().wait()

    monkeypatch.setattr(client, "_heartbeat_loop", worker)
    monkeypatch.setattr(client, "_keepalive_loop", worker)
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        await client.connect()
        status = group.create_task(client.get_status())
        await original.command_sent.wait()
        listener = group.create_task(client.start_listening())
        await asyncio.sleep(0)
        assert original.reading and not original.listener_read.is_set()
        original.frames.put_nowait(STATUS_REPLY)
        assert (await status).success
        await original.listener_read.wait()
        with pytest.raises(RuntimeError, match="already running"):
            await client.start_listening()
        await client.disconnect()
        assert listener.done() and original.closed and not original.overlap
        assert len(workers) == 2 and all(task.done() for task in workers)
        assert not client.connected


async def test_lost_clean_reply_is_never_retried_on_replacement(sockets, monkeypatch) -> None:
    original, replacement = sockets
    client = NarwalClient("localhost", device_id="dev")
    monkeypatch.setattr(client, "_send_wake_burst", AsyncMock())

    async def start_clean() -> None:
        with pytest.raises(NarwalTransportError) as err:
            await client.send_command(TOPIC_CMD_START_CLEAN)
        assert err.value.frame_sent

    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        await client.connect()
        group.create_task(client.start_listening())
        await original.listener_read.wait()
        command = group.create_task(start_clean())
        await original.command_sent.wait()
        original.frames.put_nowait(None)
        await replacement.listener_read.wait()
        await command
        assert len(original.sent) == 1 and not replacement.sent
        status = group.create_task(client.get_status())
        await replacement.command_sent.wait()
        replacement.frames.put_nowait(STATUS_REPLY)
        assert (await status).success
        await client.disconnect()


async def test_disconnect_during_wake_releases_waiting_command(sockets, monkeypatch) -> None:
    original, replacement = sockets
    client = NarwalClient("localhost", device_id="dev")
    waking = asyncio.Event()

    async def blocked_wake() -> None:
        waking.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(client, "_send_wake_burst", blocked_wake)

    async def poll() -> None:
        with pytest.raises(NarwalConnectionError):
            await client.get_status()

    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        await client.connect()
        original.frames.put_nowait(None)
        listener = group.create_task(client.start_listening())
        await waking.wait()
        status = group.create_task(poll())
        await asyncio.sleep(0)
        await client.disconnect()
        await status
        assert listener.done() and replacement.closed and not replacement.sent


@pytest.mark.parametrize("responds", [True, False])
async def test_last_wake_attempt_only_reconnects_if_still_silent(
    sockets, monkeypatch: pytest.MonkeyPatch, responds: bool,
) -> None:
    original, _ = sockets
    client = NarwalClient("localhost", device_id="dev")
    await client.connect()
    monkeypatch.setattr("narwal_client.client.KEEPALIVE_INTERVAL", 0)
    attempts = 0

    async def wake() -> None:
        nonlocal attempts
        attempts += 1
        if responds and attempts == client._WAKE_RECONNECT_THRESHOLD:
            await client._handle_message(DOCKED)

    async def heartbeat(frame: bytes) -> None:
        # End the test after the first normal keepalive on the same socket.
        client._connected.clear()

    monkeypatch.setattr(client, "_send_wake_burst", wake)
    monkeypatch.setattr(original, "send", heartbeat)
    async with asyncio.timeout(2):
        await client._keepalive_loop()
    assert attempts == client._WAKE_RECONNECT_THRESHOLD
    assert original.closed is not responds
    await client.disconnect()
