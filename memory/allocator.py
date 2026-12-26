"""Central allocator facade hooking heap registration to optional auto-GC."""

from __future__ import annotations

from typing import Any, Callable

from compiler.errors import JavMemoryError
from memory.heap import JavHeap
from memory.objects import ManagedObjectHeader, ObjectKind


class JavAllocator:
    """Allocates managed JAV objects on a `JavHeap`, triggering GC when needed."""

    def __init__(self, heap: JavHeap, *, gc_callback: Callable[[], int] | None = None) -> None:
        self.heap = heap
        self._gc_callback = gc_callback

    def set_gc_callback(self, callback: Callable[[], int]) -> None:
        self._gc_callback = callback

    def alloc(
        self,
        kind: ObjectKind,
        payload: Any,
        *,
        pinned: bool = False,
        finalizer: Callable[[], None] | None = None,
    ) -> ManagedObjectHeader:
        if self._gc_callback is not None and self.heap.should_collect():
            self._gc_callback()
        try:
            return self.heap.register(kind, payload, pinned=pinned, finalizer=finalizer)
        except JavMemoryError:
            # Attempt one emergency GC pass before failing allocation
            if self._gc_callback is not None:
                collected = self._gc_callback()
                if collected > 0:
                    return self.heap.register(kind, payload, pinned=pinned, finalizer=finalizer)
            raise
