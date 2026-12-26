"""Message-passing channels for cooperative JAV tasks."""

from __future__ import annotations

from collections import deque
from typing import Any

from compiler.errors import JavRuntimeError
from concurrency.futures import JavFuture


class JavChannel:
    """FIFO bounded or unbounded channel supporting async send/receive."""

    def __init__(self, capacity: int = 0) -> None:
        # capacity == 0 means unbounded for simple cooperative message passing
        if capacity < 0:
            raise JavRuntimeError(
                "Channel capacity cannot be negative.",
                suggestion="Use 0 for an unbounded channel or a positive number for bounded capacity.",
            )
        self.capacity = capacity
        self._buffer: deque[Any] = deque()
        self._send_waiters: deque[tuple[Any, JavFuture]] = deque()
        self._recv_waiters: deque[JavFuture] = deque()
        self.closed = False

    def __len__(self) -> int:
        return len(self._buffer)

    def send(self, value: Any) -> JavFuture:
        """Send a value into the channel, returning a future completed once buffered/delivered."""
        fut = JavFuture()
        if self.closed:
            fut.set_error(JavRuntimeError("Cannot send on a closed channel."))
            return fut

        # Direct handoff to a waiting receiver
        if self._recv_waiters:
            recv_fut = self._recv_waiters.popleft()
            recv_fut.set_result(value)
            fut.set_result(True)
            return fut

        if self.capacity == 0 or len(self._buffer) < self.capacity:
            self._buffer.append(value)
            fut.set_result(True)
            return fut

        self._send_waiters.append((value, fut))
        return fut

    def try_send(self, value: Any) -> bool:
        if self.closed:
            raise JavRuntimeError("Cannot send on a closed channel.")
        if self._recv_waiters:
            recv_fut = self._recv_waiters.popleft()
            recv_fut.set_result(value)
            return True
        if self.capacity == 0 or len(self._buffer) < self.capacity:
            self._buffer.append(value)
            return True
        return False

    def receive(self) -> JavFuture:
        """Receive the next value from the channel, returning a future."""
        fut = JavFuture()
        if self._buffer:
            value = self._buffer.popleft()
            fut.set_result(value)
            # Wake a blocked sender if space opened up
            if self._send_waiters and (self.capacity == 0 or len(self._buffer) < self.capacity):
                pending_val, send_fut = self._send_waiters.popleft()
                self._buffer.append(pending_val)
                send_fut.set_result(True)
            return fut

        if self._send_waiters:
            pending_val, send_fut = self._send_waiters.popleft()
            send_fut.set_result(True)
            fut.set_result(pending_val)
            return fut

        if self.closed:
            fut.set_result(None)
            return fut

        self._recv_waiters.append(fut)
        return fut

    def try_receive(self) -> tuple[bool, Any]:
        if self._buffer:
            value = self._buffer.popleft()
            if self._send_waiters and (self.capacity == 0 or len(self._buffer) < self.capacity):
                pending_val, send_fut = self._send_waiters.popleft()
                self._buffer.append(pending_val)
                send_fut.set_result(True)
            return True, value
        return False, None

    def close(self) -> None:
        self.closed = True
        while self._recv_waiters:
            self._recv_waiters.popleft().set_result(None)
        while self._send_waiters:
            _, send_fut = self._send_waiters.popleft()
            send_fut.set_error(JavRuntimeError("Channel was closed while sending."))

    def __repr__(self) -> str:
        return f"<channel len={len(self._buffer)} closed={self.closed}>"
