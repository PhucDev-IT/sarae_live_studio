"""Helpers for the phone gateway tests: a running StudioLinkServer on 127.0.0.1 with TLS and mock phones that run on
their own event loop thread (the PhoneLink methods block, so the phone must answer from another thread)."""
from __future__ import annotations

import asyncio
import json
import socket
import ssl
import threading
import time
from typing import Any, Awaitable, Callable, TypeVar

from phone_gateway_mock_device import MockDevice

T = TypeVar("T")


class Clock:
    """Wall clock plus an offset tests can move forward."""

    def __init__(self) -> None:
        self.offset = 0.0

    def __call__(self) -> float:
        return time.time() + self.offset

    def advance(self, seconds: float) -> None:
        self.offset += seconds


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pinned_context() -> ssl.SSLContext:
    """Trust nothing by CA: the mock checks the certificate pin itself, like the app."""
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    return ctx


class PhoneLoop:
    """An asyncio loop on a thread for mock phones."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="mock-phone", daemon=True)
        self.thread.start()

    def run(self, coro: Awaitable[T], timeout: float = 20.0) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)  # type: ignore[arg-type]

    def call(self, fn: Callable[[], T]) -> T:
        async def wrap() -> T:
            return fn()

        return self.run(wrap())

    def close(self) -> None:
        async def cancel_all() -> None:
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        try:
            self.run(cancel_all(), 5)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(5)
            self.loop.close()


def wait_for(predicate: Callable[[], Any], timeout: float = 10.0, interval: float = 0.02) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        time.sleep(interval)


class Phones:
    """Mock phones paired with one running server."""

    def __init__(self, server, base_url: str, loop: PhoneLoop):
        self.server, self.base_url, self.loop = server, base_url, loop

    def device(self, pin: str | None, **kwargs) -> MockDevice:
        return self.loop.call(lambda: MockDevice(self.base_url, ssl=pinned_context(), pin_sha256=pin, **kwargs))

    def paired(self, connect: bool = True, **kwargs) -> MockDevice:
        invite = self.server.create_invite()
        qr = json.loads(invite["qr"])
        dev = self.device(qr["tls_pin_sha256"], **kwargs)
        dev.link_url, dev.pair_url = qr["link_url"], qr["pair_url"]
        r = self.loop.run(dev.pair(invite["code"]))
        assert r.status_code == 200, r.text
        if connect:
            self.loop.run(dev.connect())
            wait_for(lambda: dev.device_id in self.server.connected_devices())
        return dev


class Running:
    def __init__(self, server, config, clock: Clock, phones: Phones, port: int):
        self.server, self.config, self.clock, self.phones, self.port = server, config, clock, phones, port

    @property
    def loop(self) -> PhoneLoop:
        return self.phones.loop


def start_server(port: int | None = None, clock: Clock | None = None, enabled: bool = True):
    """A StudioLinkServer on 127.0.0.1 (SARAE_AGENT_HOME must already point at a temp folder)."""
    from sarae_agent.config import ConfigStore
    from sarae_agent.phone.gateway import StudioLinkServer

    config = ConfigStore()
    port = port or free_port()
    config.update({"phone": {"enabled": enabled, "host": "127.0.0.1", "port": port, "name": "Test studio"}})
    clock = clock or Clock()
    server = StudioLinkServer(config, clock=clock)
    server.start()
    return server, config, clock, port
