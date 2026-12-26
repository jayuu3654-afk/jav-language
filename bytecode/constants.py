"""Constant pool management for the JAV bytecode compiler."""

from __future__ import annotations

from typing import Any


class ConstantPool:
    """Stores deduplicated primitive constants and nested CodeObjects."""

    def __init__(self) -> None:
        self.items: list[Any] = []
        self._prim_index: dict[tuple[type, Any], int] = {}

    def add(self, value: Any) -> int:
        """Append `value` (deduplicating primitives while keeping bool != int)."""
        if value is None or isinstance(value, (bool, int, float, str)):
            key = (type(value), value)
            if key in self._prim_index:
                return self._prim_index[key]
            idx = len(self.items)
            self.items.append(value)
            self._prim_index[key] = idx
            return idx

        idx = len(self.items)
        self.items.append(value)
        return idx
