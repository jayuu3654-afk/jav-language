"""JAV cooperative task abstraction."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from compiler.errors import JavCancelledError, JavError
from concurrency.cancellation import CancellationToken
from concurrency.futures import JavFuture


class TaskState(str, Enum):
    CREATED = "created"
    READY = "ready"
    RUNNING = "running"
    SUSPENDED = "suspended"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class JavTask:
    """First-class JAV asynchronous task (never a raw Python coroutine)."""

    task_id: int
    name: str
    closure: Any
    args: list[Any]
    frames: list[Any] = field(default_factory=list)
    stack: list[Any] = field(default_factory=list)
    state: TaskState = TaskState.CREATED
    future: JavFuture = field(default_factory=JavFuture)
    cancellation: CancellationToken = field(default_factory=CancellationToken)
    waiting_on: JavFuture | None = None
    result: Any = None
    error: JavError | None = None

    @property
    def is_done(self) -> bool:
        return self.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED)

    def complete(self, value: Any) -> None:
        if self.is_done:
            return
        self.result = value
        self.state = TaskState.COMPLETED
        self.waiting_on = None
        self.future.set_result(value)

    def fail(self, err: JavError) -> None:
        if self.is_done:
            return
        self.error = err
        self.state = TaskState.CANCELLED if isinstance(err, JavCancelledError) else TaskState.FAILED
        self.waiting_on = None
        self.future.set_error(err)

    def cancel(self, reason: str = "Task was cancelled.") -> bool:
        if self.is_done:
            return False
        self.cancellation.cancel(reason)
        err = JavCancelledError(reason)
        self.error = err
        self.state = TaskState.CANCELLED
        self.waiting_on = None
        self.future.set_error(err)
        return True

    def __repr__(self) -> str:
        return f"<task #{self.task_id} {self.name} ({self.state.value})>"
