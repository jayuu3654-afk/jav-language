"""Cooperative cancellation tokens for JAV asynchronous tasks."""

from __future__ import annotations

from typing import Callable

from compiler.errors import JavCancelledError


class CancellationToken:
    """Signals cooperative cancellation to an async JAV task."""

    def __init__(self, reason: str = "Task was cancelled.") -> None:
        self._cancelled = False
        self._reason = reason
        self._callbacks: list[Callable[[], None]] = []

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled

    @property
    def reason(self) -> str:
        return self._reason

    def cancel(self, reason: str | None = None) -> None:
        if self._cancelled:
            return
        self._cancelled = True
        if reason is not None:
            self._reason = reason
        callbacks = list(self._callbacks)
        self._callbacks.clear()
        for cb in callbacks:
            cb()

    def on_cancel(self, callback: Callable[[], None]) -> None:
        if self._cancelled:
            callback()
        else:
            self._callbacks.append(callback)

    def check(self) -> None:
        if self._cancelled:
            raise JavCancelledError(self._reason)
