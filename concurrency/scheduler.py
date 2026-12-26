"""Cooperative single-threaded async task scheduler for the JAV VM.

NOTE: This scheduler provides cooperative concurrency (non-blocking I/O via
bounded futures, timers, channels, and task interleaving). It does NOT claim
multi-core parallel CPU execution inside the Python bootstrap host.
"""

from __future__ import annotations

import heapq
import time
from collections import deque
from typing import Any, Callable

from compiler.errors import JavRuntimeError
from concurrency.futures import JavFuture
from concurrency.tasks import JavTask, TaskState


class CooperativeScheduler:
    """Schedules JAV async tasks, timers, and pending futures cooperatively."""

    def __init__(self) -> None:
        self._next_task_id = 1
        self._ready: deque[JavTask] = deque()
        self._waiting: dict[int, JavTask] = {}
        self._timers: list[tuple[float, int, JavFuture]] = []  # (wake_at, seq, future)
        self._timer_seq = 0
        self._pending_external: int = 0
        self.all_tasks: dict[int, JavTask] = {}

    def spawn(self, name: str, closure: Any, args: list[Any], *, start_fn: Callable[[JavTask], None] | None = None) -> JavTask:
        task_id = self._next_task_id
        self._next_task_id += 1
        task = JavTask(task_id=task_id, name=name, closure=closure, args=args, state=TaskState.READY)
        if start_fn is not None:
            start_fn(task)
        self.all_tasks[task_id] = task
        self._ready.append(task)
        return task

    def schedule_sleep(self, seconds: float) -> JavFuture:
        fut = JavFuture()
        if seconds <= 0:
            fut.set_result(None)
            return fut
        self._timer_seq += 1
        heapq.heappush(self._timers, (time.monotonic() + seconds, self._timer_seq, fut))
        return fut

    def register_external_future(self, fut: JavFuture) -> JavFuture:
        """Track a future resolved by an external worker (e.g. non-blocking HTTP)."""
        if not fut.is_done:
            self._pending_external += 1

            def _done(_: JavFuture) -> None:
                self._pending_external = max(0, self._pending_external - 1)

            fut.add_done_callback(_done)
        return fut

    def suspend_task(self, task: JavTask, future: JavFuture) -> None:
        task.state = TaskState.SUSPENDED
        task.waiting_on = future
        self._waiting[task.task_id] = task

        def _wake(_: JavFuture) -> None:
            self._waiting.pop(task.task_id, None)
            if not task.is_done and task.state == TaskState.SUSPENDED:
                task.state = TaskState.READY
                self._ready.append(task)

        future.add_done_callback(_wake)

    def fire_due_timers(self) -> float | None:
        """Resolve expired timers and return seconds until next timer (or None)."""
        now = time.monotonic()
        while self._timers and self._timers[0][0] <= now:
            _, _, fut = heapq.heappop(self._timers)
            if not fut.is_done:
                fut.set_result(None)
        if not self._timers:
            return None
        return max(0.0, self._timers[0][0] - now)

    def pop_ready(self) -> JavTask | None:
        while self._ready:
            task = self._ready.popleft()
            if not task.is_done:
                return task
        return None

    def has_work(self) -> bool:
        return bool(self._ready or self._waiting or self._timers or self._pending_external > 0)

    def wait_for_events(self) -> None:
        """Sleep briefly until the next timer or external future wakes a task."""
        next_delay = self.fire_due_timers()
        if self._ready:
            return
        if self._pending_external > 0:
            time.sleep(min(next_delay, 0.005) if next_delay is not None else 0.005)
            return
        if next_delay is not None:
            time.sleep(min(next_delay, 0.05))
            self.fire_due_timers()
            return
        if self._waiting:
            # No timers, no ready tasks, no external I/O -> deadlock!
            waiting_tasks = list(self._waiting.values())
            waiting_names = ", ".join(f"{t.name}#{t.task_id}" for t in waiting_tasks)
            for t in waiting_tasks:
                t.fail(
                    JavRuntimeError(
                        f"Deadlock detected: task(s) [{waiting_names}] are waiting with no runnable progress.",
                        suggestion="Check for mismatched channel send/receive or un-released mutexes.",
                    )
                )
            self._waiting.clear()

    def live_objects(self) -> list[Any]:
        objs: list[Any] = []
        objs.extend(self._ready)
        objs.extend(self._waiting.values())
        return objs
