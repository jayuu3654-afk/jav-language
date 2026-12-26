"""Tests for JAV v0.5.0 cooperative async/await, scheduler, channels, sync, and async HTTP."""

from __future__ import annotations

import json as py_json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator

import pytest

from compiler.errors import JavCancelledError, JavRuntimeError
from concurrency.threading_interface import (
    ThreadCapabilityError,
    UnavailableNativeThreadBackend,
)
from vm import VirtualMachine


def _run_vm(source: str) -> list[str]:
    out: list[str] = []
    vm = VirtualMachine(output_fn=out.append)
    vm.run_source(source, filename="async_test.jav")
    return out


def test_async_await_interleaving_and_gather() -> None:
    source = """
    import concurrency

    async function worker(label as text, delay as number, val as number) -> number
        show "start:" + label
        await concurrency.sleep(delay)
        show "end:" + label
        return val * 2
    end

    let t1 = worker("A", 0.05, 5)
    let t2 = worker("B", 0.01, 21)
    let results = await concurrency.gather([t1, t2])
    show "res:" + results
    """
    out = _run_vm(source)
    assert out[0] == "start:A"
    assert out[1] == "start:B"
    # Task B has a shorter delay so it finishes BEFORE Task A!
    assert out[2] == "end:B"
    assert out[3] == "end:A"
    assert out[4] == "res:[10, 42]"


def test_async_task_failure_and_cancellation() -> None:
    source = """
    import concurrency

    async function explode() -> number
        await concurrency.sleep(0.01)
        fail "task failed"
    end

    let bad = explode()
    try
        await bad
    catch err
        show "caught:" + err
    end
    show "bad_status:" + concurrency.status(bad)

    async function slow() -> number
        await concurrency.sleep(1.0)
        return 99
    end

    let t = slow()
    concurrency.cancel(t, "stop now")
    show "is_cancelled:" + concurrency.is_cancelled(t)
    show "slow_status:" + concurrency.status(t)
    try
        await t
    catch cerr
        show "cancel_err:" + cerr
    end
    """
    out = _run_vm(source)
    assert out == [
        "caught:task failed",
        "bad_status:failed",
        "is_cancelled:true",
        "slow_status:cancelled",
        "cancel_err:stop now",
    ]


def test_channels_producer_consumer_and_mutex_semaphore() -> None:
    source = """
    import concurrency

    let ch = concurrency.channel(2)
    let mu = concurrency.mutex()
    let sem = concurrency.semaphore(1)
    let collected = []

    async function producer() -> bool
        let i = 1
        while i is at most 4
            await concurrency.send(ch, i * 10)
            set i to i + 1
        end
        concurrency.close(ch)
        return true
    end

    async function consumer() -> bool
        while true
            let item = await concurrency.receive(ch)
            if item is nothing
                stop
            end
            await concurrency.lock(mu)
            await concurrency.acquire(sem)
            append with collected, item
            concurrency.release(sem)
            concurrency.unlock(mu)
        end
        return true
    end

    let p = producer()
    let c = consumer()
    await concurrency.gather([p, c])
    show collected
    """
    assert _run_vm(source) == ["[10, 20, 30, 40]"]


def test_deadlock_detection_on_empty_channel_receive() -> None:
    source = """
    import concurrency
    let ch = concurrency.channel()
    async function stuck() -> number
        return await concurrency.receive(ch)
    end
    let t = stuck()
    await t
    """
    with pytest.raises(JavRuntimeError) as exc:
        _run_vm(source)
    assert "Deadlock detected" in str(exc.value)


class _AsyncHttpHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        payload = py_json.dumps({"path": self.path}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture()
def async_http_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AsyncHttpHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_async_http_get_concurrently(async_http_server: str) -> None:
    source = f"""
    import concurrency
    import json

    async function fetch_path(p as text) -> text
        let res = await concurrency.http_get("{async_http_server}" + p, nothing, 5)
        let data = json.parse with res.body
        return data.path
    end

    let t1 = fetch_path("/one")
    let t2 = fetch_path("/two")
    show await concurrency.gather([t1, t2])
    """
    assert _run_vm(source) == ["['/one', '/two']"]


def test_native_threading_interface_honest_bootstrap() -> None:
    backend = UnavailableNativeThreadBackend()
    assert backend.is_parallel_supported() is False
    with pytest.raises(ThreadCapabilityError):
        backend.spawn_thread(lambda: None)
