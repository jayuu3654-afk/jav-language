"""Operand stack abstraction for the JAV Virtual Machine."""

from __future__ import annotations

from typing import Any

from compiler.errors import JavRuntimeError


class OperandStack:
    """Explicit LIFO operand stack with clear underflow errors."""

    def __init__(self) -> None:
        self._items: list[Any] = []

    def push(self, value: Any) -> None:
        self._items.append(value)

    def pop(self) -> Any:
        if not self._items:
            raise JavRuntimeError("VM internal error: operand stack underflow.")
        return self._items.pop()

    def peek(self, offset: int = 0) -> Any:
        idx = -1 - offset
        if abs(idx) > len(self._items):
            raise JavRuntimeError("VM internal error: operand stack underflow on peek.")
        return self._items[idx]

    def pop_many(self, count: int) -> list[Any]:
        if count == 0:
            return []
        if len(self._items) < count:
            raise JavRuntimeError("VM internal error: operand stack underflow on pop_many.")
        values = self._items[-count:]
        del self._items[-count:]
        return values

    def depth(self) -> int:
        return len(self._items)

    def truncate(self, depth: int) -> None:
        if depth < len(self._items):
            del self._items[depth:]

    def clear(self) -> None:
        self._items.clear()
