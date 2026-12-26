"""JAV Future abstraction representing a single eventual asynchronous value."""

from __future__ import annotations

from enum import Enum
from typing import Any, Callable

from compiler.errors import JavCancelledError, JavError, JavRuntimeError


class FutureState(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JavFuture:
    """A host-neutral promise/future resolved by timers, channels, I/O, or tasks."""

    def __init__(self) -> None:
        self.state: FutureState = FutureState.PENDING
        self._value: Any = None
        self._error: JavError | None = None
        self._waiters: list[Callable[[JavFuture], None]] = []

    @property
    def is_done(self) -> bool:
        return self.state != FutureState.PENDING

    def add_done_callback(self, cb: Callable[[JavFuture], None]) -> None:
        if self.is_done:
            cb(self)
        else:
            self._waiters.append(cb)

    def set_result(self, value: Any) -> None:
        if self.is_done:
            return
        self._value = value
        self.state = FutureState.COMPLETED
        self._notify()

    def set_error(self, error: JavError) -> None:
        if self.is_done:
            return
        self._error = error
        self.state = FutureState.CANCELLED if isinstance(error, JavCancelledError) else FutureState.FAILED
        self._notify()

    def cancel(self, reason: str = "Future was cancelled.") -> bool:
        if self.is_done:
            return False
        self._error = JavCancelledError(reason)
        self.state = FutureState.CANCELLED
        self._notify()
        return True

    def result(self) -> Any:
        if self.state == FutureState.COMPLETED:
            return self._value
        if self.state in (FutureState.FAILED, FutureState.CANCELLED):
            assert self._error is not None
            raise self._error
        raise JavRuntimeError("Cannot read result of an unfinished future.")

    def _notify(self) -> None:
        waiters = list(self._waiters)
        self._waiters.clear()
        for cb in waiters:
            cb(self)

    def __repr__(self) -> str:
        return f"<future {self.state.value}>"
