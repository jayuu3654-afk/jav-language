"""JAV logical object model separating primitives from heap-managed objects.

Designed so a future native runtime (C/Rust/Zig) can map each ObjectKind
directly to a concrete tagged struct on its own heap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class ObjectKind(str, Enum):
    """Categories of JAV heap-managed objects."""

    LIST = "list"
    DICT = "dict"
    FUNCTION = "function"
    MODULE = "module"
    INSTANCE = "instance"
    SCOPE = "scope"
    RESOURCE = "resource"
    TASK = "task"
    FUTURE = "future"
    CHANNEL = "channel"
    MUTEX = "mutex"
    SEMAPHORE = "semaphore"


# Logical byte estimates for tracking JAV's managed heap (NOT OS process RSS)
BASE_OBJECT_BYTES: dict[ObjectKind, int] = {
    ObjectKind.LIST: 64,
    ObjectKind.DICT: 96,
    ObjectKind.FUNCTION: 128,
    ObjectKind.MODULE: 128,
    ObjectKind.INSTANCE: 96,
    ObjectKind.SCOPE: 80,
    ObjectKind.RESOURCE: 64,
    ObjectKind.TASK: 160,
    ObjectKind.FUTURE: 64,
    ObjectKind.CHANNEL: 128,
    ObjectKind.MUTEX: 48,
    ObjectKind.SEMAPHORE: 48,
}


def is_primitive(value: Any) -> bool:
    """Return True if `value` is an unboxed JAV primitive (not heap-tracked)."""
    return value is None or isinstance(value, (bool, int, float, str))


@dataclass
class ManagedObjectHeader:
    """Metadata header attached to every object tracked by `JavHeap`."""

    object_id: int
    kind: ObjectKind
    payload: Any
    size_bytes: int
    marked: bool = False
    pinned: bool = False
    freed: bool = False
    finalizer: Callable[[], None] | None = None
    refs: list[Any] = field(default_factory=list)


@dataclass
class ManagedInstance:
    """Base representation for future user-defined JAV objects."""

    class_name: str
    fields: dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:
        return f"<{self.class_name} object>"


def estimate_size_bytes(kind: ObjectKind, payload: Any) -> int:
    """Return a deterministic logical byte-size estimate for a managed object."""
    base = BASE_OBJECT_BYTES.get(kind, 64)
    if isinstance(payload, list):
        return base + len(payload) * 8
    if isinstance(payload, dict):
        return base + len(payload) * 24
    if isinstance(payload, ManagedInstance):
        return base + len(payload.fields) * 24
    return base
