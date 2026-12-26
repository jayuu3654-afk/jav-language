"""Non-moving mark-and-sweep garbage collector for JAV's logical heap.

Designed behind a clean `GarbageCollector` base interface so generational,
incremental, or concurrent collectors can be added later without changing
the VM or allocator API.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Any

from memory.heap import JavHeap
from memory.objects import ManagedInstance, is_primitive
from memory.roots import RootSet


class GarbageCollector(ABC):
    """Abstract interface for pluggable JAV garbage collection algorithms."""

    @abstractmethod
    def collect(self) -> int:
        """Run a collection cycle and return the number of freed objects."""


def _iter_children(obj: Any) -> list[Any]:
    """Extract outgoing object references from any JAV value or runtime container."""
    if is_primitive(obj):
        return []
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        children = list(obj.keys())
        children.extend(obj.values())
        return children
    if isinstance(obj, ManagedInstance):
        return list(obj.fields.values())

    cls_name = type(obj).__name__
    children_out: list[Any] = []
    if cls_name == "JavClosure":
        children_out.append(getattr(obj, "closure_scope", None))
        return children_out
    if cls_name == "Scope":
        parent = getattr(obj, "parent", None)
        if parent is not None:
            children_out.append(parent)
        values = getattr(obj, "values", None)
        if isinstance(values, dict):
            children_out.extend(values.values())
        return children_out
    if cls_name == "JavModule":
        exports = getattr(obj, "exports", None)
        if isinstance(exports, dict):
            children_out.extend(exports.values())
        return children_out
    if cls_name == "JavIterator":
        items = getattr(obj, "_items", None)
        if isinstance(items, list):
            children_out.extend(items)
        return children_out
    if cls_name == "JavTask":
        for attr in ("result", "closure", "frames", "stack", "scope"):
            val = getattr(obj, attr, None)
            if val is not None:
                children_out.append(val)
        return children_out
    if cls_name == "JavFuture":
        val = getattr(obj, "_value", None)
        if val is not None:
            children_out.append(val)
        return children_out
    if cls_name == "JavChannel":
        buf = getattr(obj, "_buffer", None)
        if buf is not None:
            children_out.extend(list(buf))
        return children_out
    if cls_name == "CallFrame":
        scope = getattr(obj, "scope", None)
        if scope is not None:
            children_out.append(scope)
        locals_list = getattr(obj, "locals", None)
        if isinstance(locals_list, list):
            children_out.extend(locals_list)
        return children_out
    return []


class MarkSweepGC(GarbageCollector):
    """Non-moving iterative mark-and-sweep collector handling cyclic graphs."""

    def __init__(self, heap: JavHeap, roots: RootSet) -> None:
        self.heap = heap
        self.roots = roots
        self.last_collected = 0
        self.last_duration_ms = 0.0

    def collect(self) -> int:
        start = time.perf_counter()

        # Reset marks on all currently live headers
        for header in self.heap.iter_headers():
            header.marked = header.pinned

        # Iterative BFS mark phase (safe against deep object graphs & cycles)
        visited_ids: set[int] = set()
        worklist: deque[Any] = deque(self.roots.collect())

        # Also keep pinned objects' children reachable
        for header in self.heap.iter_headers():
            if header.pinned:
                worklist.append(header.payload)

        while worklist:
            obj = worklist.popleft()
            if is_primitive(obj):
                continue
            py_id = id(obj)
            if py_id in visited_ids:
                continue
            visited_ids.add(py_id)

            header = self.heap.header_for(obj)
            if header is not None:
                header.marked = True
                if header.refs:
                    worklist.extend(header.refs)

            for child in _iter_children(obj):
                if not is_primitive(child) and id(child) not in visited_ids:
                    worklist.append(child)

        # Sweep phase: free unmarked objects safely
        to_free = [h.object_id for h in self.heap.iter_headers() if not h.marked]
        for obj_id in to_free:
            self.heap.free(obj_id)

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        self.last_collected = len(to_free)
        self.last_duration_ms = elapsed_ms
        self.heap.record_gc_cycle(collected=len(to_free), elapsed_ms=elapsed_ms)
        return len(to_free)
