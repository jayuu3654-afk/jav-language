"""OS-thread module (`import thread`) for Interpreter/VM parity."""

from __future__ import annotations

import queue
import threading
import time
from typing import Any

from compiler.errors import JavError, JavRuntimeError, JavTypeError
from compiler.runtime import JavModule, JavNativeFunction


class _PyThreadHandle:
    def __init__(self, target: Any, args: tuple[Any, ...]) -> None:
        self.error: Exception | None = None
        self.result: Any = None
        self.joined = False
        self.detached = False
        self._lock = threading.Lock()

        def _run() -> None:
            try:
                self.result = target(*args)
            except Exception as exc:
                self.error = exc

        self._t = threading.Thread(target=_run, daemon=False)
        self._t.start()

    @property
    def alive(self) -> bool:
        return self._t.is_alive()


class _PyTMutex:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: int | None = None

    def acquire(self) -> bool:
        tid = threading.get_ident()
        if self._owner == tid:
            raise JavRuntimeError("Recursive mutex lock by same thread detected.")
        self._lock.acquire()
        self._owner = tid
        return True

    def try_acquire(self) -> bool:
        tid = threading.get_ident()
        if self._owner == tid:
            return False
        if self._lock.acquire(blocking=False):
            self._owner = tid
            return True
        return False

    def release(self) -> bool:
        tid = threading.get_ident()
        if self._owner != tid:
            raise JavRuntimeError("Cannot unlock a thread mutex not owned by the current thread.")
        self._owner = None
        self._lock.release()
        return True


class _PyTSem:
    def __init__(self, initial: int = 1) -> None:
        if initial < 0:
            raise JavRuntimeError("thread.semaphore initial count cannot be negative.")
        self._sem = threading.Semaphore(initial)
        self._count = initial
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        self._sem.acquire()
        with self._lock:
            self._count -= 1
        return True

    def release(self) -> bool:
        with self._lock:
            self._count += 1
        self._sem.release()
        return True

    def available(self) -> int:
        with self._lock:
            return self._count


class _PyTChan:
    def __init__(self) -> None:
        self._q: queue.Queue[Any] = queue.Queue()
        self._closed = False
        self._lock = threading.Lock()

    def send(self, val: Any) -> bool:
        with self._lock:
            if self._closed:
                raise JavRuntimeError("Cannot send on a closed thread channel.")
        self._q.put(val)
        return True

    def receive(self) -> Any:
        while True:
            try:
                return self._q.get(timeout=0.05)
            except queue.Empty:
                with self._lock:
                    if self._closed:
                        return None

    def try_receive(self) -> dict[str, Any]:
        try:
            return {"ok": True, "value": self._q.get_nowait()}
        except queue.Empty:
            return {"ok": False, "value": None}

    def close(self) -> bool:
        with self._lock:
            self._closed = True
        return True

    def is_closed(self) -> bool:
        with self._lock:
            return self._closed


def build_thread_module() -> JavModule:
    def _join(h: Any) -> Any:
        if not isinstance(h, _PyThreadHandle):
            raise JavRuntimeError("Cannot join an invalid thread handle.")
        if h._t is threading.current_thread():
            raise JavRuntimeError("A thread cannot join itself (deadlock prevented).")
        with h._lock:
            if h.joined:
                raise JavRuntimeError("Thread handle has already been joined.")
            if h.detached:
                raise JavRuntimeError("Cannot join a detached thread.")
            h.joined = True
        h._t.join()
        if h.error is not None:
            if isinstance(h.error, JavError):
                raise h.error
            raise JavRuntimeError(str(h.error))
        return h.result

    def _detach(h: Any) -> bool:
        if not isinstance(h, _PyThreadHandle):
            raise JavRuntimeError("Cannot detach an invalid thread handle.")
        with h._lock:
            if h.joined or h.detached:
                raise JavRuntimeError("Thread handle cannot be detached.")
            h.detached = True
        return True

    return JavModule(
        name="thread",
        exports={
            "current_id": JavNativeFunction("thread.current_id", threading.get_ident, 0, 0),
            "sleep": JavNativeFunction("thread.sleep", lambda ms: time.sleep(max(0.0, float(ms) / 1000.0)), 1, 1),
            "join": JavNativeFunction("thread.join", _join, 1, 1),
            "detach": JavNativeFunction("thread.detach", _detach, 1, 1),
            "is_alive": JavNativeFunction("thread.is_alive", lambda h: isinstance(h, _PyThreadHandle) and h.alive, 1, 1),
            "mutex": JavNativeFunction("thread.mutex", _PyTMutex, 0, 0),
            "acquire": JavNativeFunction("thread.acquire", lambda m: m.acquire(), 1, 1),
            "try_acquire": JavNativeFunction("thread.try_acquire", lambda m: m.try_acquire(), 1, 1),
            "release": JavNativeFunction("thread.release", lambda m: m.release(), 1, 1),
            "semaphore": JavNativeFunction("thread.semaphore", lambda n=1: _PyTSem(int(n)), 0, 1),
            "sem_acquire": JavNativeFunction("thread.sem_acquire", lambda s: s.acquire(), 1, 1),
            "sem_release": JavNativeFunction("thread.sem_release", lambda s: s.release(), 1, 1),
            "sem_available": JavNativeFunction("thread.sem_available", lambda s: s.available(), 1, 1),
            "channel": JavNativeFunction("thread.channel", _PyTChan, 0, 0),
            "send": JavNativeFunction("thread.send", lambda c, v: c.send(v), 2, 2),
            "receive": JavNativeFunction("thread.receive", lambda c: c.receive(), 1, 1),
            "try_receive": JavNativeFunction("thread.try_receive", lambda c: c.try_receive(), 1, 1),
            "close": JavNativeFunction("thread.close", lambda c: c.close(), 1, 1),
            "is_closed": JavNativeFunction("thread.is_closed", lambda c: c.is_closed(), 1, 1),
        },
    )
