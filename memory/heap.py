"""Logical JAV heap registry tracking allocated objects and lifecycle."""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Iterator

from compiler.errors import JavMemoryError
from memory.limits import MemoryLimits
from memory.objects import ManagedObjectHeader, ObjectKind, estimate_size_bytes
from memory.statistics import MemoryStats


class JavHeap:
    """Centralized logical heap managing JAV object headers and limits.

    Tracks object identity (`payload` Python `id` mapped to `ManagedObjectHeader`),
    enforces allocation caps, prevents double-free errors, and provides
    statistics snapshots.
    """

    def __init__(self, limits: MemoryLimits | None = None) -> None:
        self.limits = limits or MemoryLimits()
        self._next_id = 1
        self._objects: dict[int, ManagedObjectHeader] = {}  # object_id -> header
        self._payload_index: dict[int, int] = {}            # id(payload) -> object_id
        self._live_bytes = 0
        self._peak_objects = 0
        self._peak_bytes = 0
        self._total_allocations = 0
        self._total_freed = 0
        self._gc_cycles = 0
        self._gc_collected = 0
        self._gc_total_time_ms = 0.0

    def register(
        self,
        kind: ObjectKind,
        payload: Any,
        *,
        pinned: bool = False,
        finalizer: Callable[[], None] | None = None,
    ) -> ManagedObjectHeader:
        """Register a new heap-managed object, enforcing configured heap limits."""
        payload_key = id(payload)
        existing_id = self._payload_index.get(payload_key)
        if existing_id is not None and existing_id in self._objects:
            return self._objects[existing_id]

        size = estimate_size_bytes(kind, payload)
        if len(self._objects) + 1 > self.limits.max_objects:
            raise JavMemoryError(
                f"JAV heap object limit exceeded ({self.limits.max_objects} objects).",
                suggestion="Release unused references or increase MemoryLimits.max_objects.",
            )
        if self._live_bytes + size > self.limits.max_bytes:
            raise JavMemoryError(
                f"JAV heap byte limit exceeded ({self.limits.max_bytes} bytes).",
                suggestion="Release unused references, trigger GC, or increase MemoryLimits.max_bytes.",
            )

        obj_id = self._next_id
        self._next_id += 1
        header = ManagedObjectHeader(
            object_id=obj_id,
            kind=kind,
            payload=payload,
            size_bytes=size,
            pinned=pinned,
            finalizer=finalizer,
        )
        self._objects[obj_id] = header
        self._payload_index[payload_key] = obj_id
        self._live_bytes += size
        self._total_allocations += 1
        if len(self._objects) > self._peak_objects:
            self._peak_objects = len(self._objects)
        if self._live_bytes > self._peak_bytes:
            self._peak_bytes = self._live_bytes
        return header

    def header_for(self, payload: Any) -> ManagedObjectHeader | None:
        obj_id = self._payload_index.get(id(payload))
        if obj_id is None:
            return None
        return self._objects.get(obj_id)

    def get(self, object_id: int) -> ManagedObjectHeader | None:
        return self._objects.get(object_id)

    def free(self, object_id: int) -> None:
        """Free a managed object safely (guards against double-free)."""
        header = self._objects.get(object_id)
        if header is None or header.freed:
            raise JavMemoryError(
                f"Double-free or invalid free detected for object #{object_id}.",
                suggestion="Do not free the same managed object more than once.",
            )
        header.freed = True
        if header.finalizer is not None:
            finalizer = header.finalizer
            header.finalizer = None
            finalizer()
        self._objects.pop(object_id, None)
        self._payload_index.pop(id(header.payload), None)
        self._live_bytes = max(0, self._live_bytes - header.size_bytes)
        self._total_freed += 1

    def iter_headers(self) -> Iterator[ManagedObjectHeader]:
        return iter(list(self._objects.values()))

    def live_object_count(self) -> int:
        return len(self._objects)

    def live_byte_count(self) -> int:
        return self._live_bytes

    def should_collect(self) -> bool:
        if not self.limits.auto_gc:
            return False
        return (
            len(self._objects) >= self.limits.gc_threshold_objects
            or self._live_bytes >= self.limits.gc_threshold_bytes
        )

    def record_gc_cycle(self, *, collected: int, elapsed_ms: float) -> None:
        self._gc_cycles += 1
        self._gc_collected += collected
        self._gc_total_time_ms += elapsed_ms

    def stats(self) -> MemoryStats:
        counts = Counter(h.kind.value for h in self._objects.values())
        return MemoryStats(
            live_objects=len(self._objects),
            live_bytes=self._live_bytes,
            peak_objects=self._peak_objects,
            peak_bytes=self._peak_bytes,
            total_allocations=self._total_allocations,
            total_freed=self._total_freed,
            gc_cycles=self._gc_cycles,
            gc_collected=self._gc_collected,
            gc_total_time_ms=self._gc_total_time_ms,
            category_counts=dict(counts),
        )
