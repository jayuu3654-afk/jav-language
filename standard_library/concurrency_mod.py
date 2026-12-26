"""Cooperative concurrency, channels, sync, and non-blocking HTTP stdlib (`concurrency`)."""

from __future__ import annotations

import threading
from typing import Any

from compiler.errors import JavError, JavNetworkError, JavRuntimeError, JavTypeError
from compiler.runtime import JavModule, JavNativeFunction, is_number, jav_type_name
from concurrency.channels import JavChannel
from concurrency.futures import JavFuture
from concurrency.scheduler import CooperativeScheduler
from concurrency.synchronization import JavMutex, JavSemaphore
from concurrency.tasks import JavTask
from standard_library.http_mod import DEFAULT_TIMEOUT, _perform_request


def _require_channel(value: Any, fn_name: str) -> JavChannel:
    if not isinstance(value, JavChannel):
        raise JavTypeError(
            f"{fn_name} expects a channel, got {jav_type_name(value)}.",
            suggestion="Create a channel with concurrency.channel().",
        )
    return value


def _require_mutex(value: Any, fn_name: str) -> JavMutex:
    if not isinstance(value, JavMutex):
        raise JavTypeError(
            f"{fn_name} expects a mutex, got {jav_type_name(value)}.",
            suggestion="Create a mutex with concurrency.mutex().",
        )
    return value


def _require_semaphore(value: Any, fn_name: str) -> JavSemaphore:
    if not isinstance(value, JavSemaphore):
        raise JavTypeError(
            f"{fn_name} expects a semaphore, got {jav_type_name(value)}.",
            suggestion="Create a semaphore with concurrency.semaphore(count).",
        )
    return value


def _require_task(value: Any, fn_name: str) -> JavTask:
    if not isinstance(value, JavTask):
        raise JavTypeError(
            f"{fn_name} expects a task, got {jav_type_name(value)}.",
            suggestion="Call an `async function` to create a task.",
        )
    return value


def build_concurrency_module(scheduler: CooperativeScheduler | None = None) -> JavModule:
    """Create the `concurrency` stdlib module bound to the active VM scheduler."""

    def _sleep(seconds: Any) -> JavFuture:
        if not is_number(seconds) or seconds < 0:
            raise JavTypeError(
                "concurrency.sleep expects a non-negative number of seconds.",
                suggestion="Example: await concurrency.sleep(0.1)",
            )
        if scheduler is None:
            import time

            time.sleep(float(seconds))
            fut = JavFuture()
            fut.set_result(None)
            return fut
        return scheduler.schedule_sleep(float(seconds))

    def _channel(capacity: Any = 0) -> JavChannel:
        if not isinstance(capacity, int) or isinstance(capacity, bool):
            raise JavTypeError("concurrency.channel capacity must be a whole number.")
        return JavChannel(capacity)

    def _send(ch: Any, value: Any) -> JavFuture:
        return _require_channel(ch, "concurrency.send").send(value)

    def _try_send(ch: Any, value: Any) -> bool:
        return _require_channel(ch, "concurrency.try_send").try_send(value)

    def _receive(ch: Any) -> JavFuture:
        return _require_channel(ch, "concurrency.receive").receive()

    def _try_receive(ch: Any) -> Any:
        ok, val = _require_channel(ch, "concurrency.try_receive").try_receive()
        return {"ok": ok, "value": val}

    def _close(ch: Any) -> bool:
        _require_channel(ch, "concurrency.close").close()
        return True

    def _mutex() -> JavMutex:
        return JavMutex()

    def _lock(m: Any) -> JavFuture:
        return _require_mutex(m, "concurrency.lock").acquire()

    def _unlock(m: Any) -> bool:
        _require_mutex(m, "concurrency.unlock").release()
        return True

    def _semaphore(initial: Any = 1) -> JavSemaphore:
        if not isinstance(initial, int) or isinstance(initial, bool):
            raise JavTypeError("concurrency.semaphore expects a whole number.")
        return JavSemaphore(initial)

    def _acquire(s: Any) -> JavFuture:
        return _require_semaphore(s, "concurrency.acquire").acquire()

    def _release(s: Any) -> bool:
        _require_semaphore(s, "concurrency.release").release()
        return True

    def _cancel(task: Any, reason: Any = "Task was cancelled.") -> bool:
        return _require_task(task, "concurrency.cancel").cancel(str(reason))

    def _status(task: Any) -> str:
        return _require_task(task, "concurrency.status").state.value

    def _is_cancelled(task: Any) -> bool:
        return _require_task(task, "concurrency.is_cancelled").cancellation.is_cancelled

    def _result(task: Any) -> Any:
        return _require_task(task, "concurrency.result").future.result()

    def _gather(tasks: Any) -> JavFuture:
        if not isinstance(tasks, list):
            raise JavTypeError(
                "concurrency.gather expects a list of tasks or futures.",
                suggestion="Example: await concurrency.gather([t1, t2])",
            )
        out_fut = JavFuture()
        if not tasks:
            out_fut.set_result([])
            return out_fut

        results: list[Any] = [None] * len(tasks)
        remaining = [len(tasks)]

        def _make_done(idx: int):
            def _on_done(f: JavFuture) -> None:
                if out_fut.is_done:
                    return
                try:
                    results[idx] = f.result()
                except JavError as err:
                    out_fut.set_error(err)
                    return
                remaining[0] -= 1
                if remaining[0] == 0:
                    out_fut.set_result(results)

            return _on_done

        for i, item in enumerate(tasks):
            if isinstance(item, JavTask):
                item.future.add_done_callback(_make_done(i))
            elif isinstance(item, JavFuture):
                item.add_done_callback(_make_done(i))
            else:
                results[i] = item
                remaining[0] -= 1
                if remaining[0] == 0 and not out_fut.is_done:
                    out_fut.set_result(results)
        return out_fut

    def _async_http(method: str, url: Any, body: Any = None, headers: Any = None, timeout: Any = DEFAULT_TIMEOUT) -> JavFuture:
        fut = JavFuture()
        if scheduler is not None:
            scheduler.register_external_future(fut)

        def _worker() -> None:
            try:
                res = _perform_request(method, url, body=body, headers=headers, timeout=timeout)
                fut.set_result(res)
            except JavError as err:
                fut.set_error(err)
            except Exception as err:
                fut.set_error(JavNetworkError(f"Async HTTP error: {err}"))

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        return fut

    def _http_get(url: Any, headers: Any = None, timeout: Any = DEFAULT_TIMEOUT) -> JavFuture:
        return _async_http("GET", url, headers=headers, timeout=timeout)

    def _http_post(url: Any, body: Any = None, headers: Any = None, timeout: Any = DEFAULT_TIMEOUT) -> JavFuture:
        return _async_http("POST", url, body=body, headers=headers, timeout=timeout)

    return JavModule(
        name="concurrency",
        exports={
            "sleep": JavNativeFunction("concurrency.sleep", _sleep, 1, 1),
            "channel": JavNativeFunction("concurrency.channel", _channel, 0, 1),
            "send": JavNativeFunction("concurrency.send", _send, 2, 2),
            "try_send": JavNativeFunction("concurrency.try_send", _try_send, 2, 2),
            "receive": JavNativeFunction("concurrency.receive", _receive, 1, 1),
            "try_receive": JavNativeFunction("concurrency.try_receive", _try_receive, 1, 1),
            "close": JavNativeFunction("concurrency.close", _close, 1, 1),
            "mutex": JavNativeFunction("concurrency.mutex", _mutex, 0, 0),
            "lock": JavNativeFunction("concurrency.lock", _lock, 1, 1),
            "unlock": JavNativeFunction("concurrency.unlock", _unlock, 1, 1),
            "semaphore": JavNativeFunction("concurrency.semaphore", _semaphore, 0, 1),
            "acquire": JavNativeFunction("concurrency.acquire", _acquire, 1, 1),
            "release": JavNativeFunction("concurrency.release", _release, 1, 1),
            "cancel": JavNativeFunction("concurrency.cancel", _cancel, 1, 2),
            "status": JavNativeFunction("concurrency.status", _status, 1, 1),
            "is_cancelled": JavNativeFunction("concurrency.is_cancelled", _is_cancelled, 1, 1),
            "result": JavNativeFunction("concurrency.result", _result, 1, 1),
            "gather": JavNativeFunction("concurrency.gather", _gather, 1, 1),
            "http_get": JavNativeFunction("concurrency.http_get", _http_get, 1, 3),
            "http_post": JavNativeFunction("concurrency.http_post", _http_post, 1, 4),
        },
    )
