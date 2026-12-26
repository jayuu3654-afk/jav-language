"""Cooperative mutex and counting semaphore primitives for JAV tasks."""

from __future__ import annotations

from collections import deque

from compiler.errors import JavRuntimeError
from concurrency.futures import JavFuture


class JavMutex:
    """Cooperative mutual-exclusion lock safe for single-threaded async task scheduling."""

    def __init__(self) -> None:
        self._locked = False
        self._waiters: deque[JavFuture] = deque()

    @property
    def locked(self) -> bool:
        return self._locked

    def acquire(self) -> JavFuture:
        fut = JavFuture()
        if not self._locked:
            self._locked = True
            fut.set_result(True)
        else:
            self._waiters.append(fut)
        return fut

    def release(self) -> None:
        if not self._locked:
            raise JavRuntimeError(
                "Cannot release an unlocked mutex.",
                suggestion="Only call release() after acquire() succeeds.",
            )
        if self._waiters:
            next_fut = self._waiters.popleft()
            next_fut.set_result(True)
        else:
            self._locked = False

    def __repr__(self) -> str:
        return f"<mutex locked={self._locked}>"


class JavSemaphore:
    """Cooperative counting semaphore limiting concurrent task access."""

    def __init__(self, initial: int = 1) -> None:
        if initial < 0:
            raise JavRuntimeError(
                "Semaphore initial count cannot be negative.",
                suggestion="Pass 0 or a positive whole number.",
            )
        self._count = initial
        self._waiters: deque[JavFuture] = deque()

    @property
    def count(self) -> int:
        return self._count

    def acquire(self) -> JavFuture:
        fut = JavFuture()
        if self._count > 0:
            self._count -= 1
            fut.set_result(True)
        else:
            self._waiters.append(fut)
        return fut

    def release(self) -> None:
        if self._waiters:
            next_fut = self._waiters.popleft()
            next_fut.set_result(True)
        else:
            self._count += 1

    def __repr__(self) -> str:
        return f"<semaphore count={self._count}>"
