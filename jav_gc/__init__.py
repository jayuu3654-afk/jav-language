"""JAV garbage collection package (named `jav_gc` to avoid Python's built-in `gc`)."""

from jav_gc.mark_sweep import GarbageCollector, MarkSweepGC

__all__ = [
    "GarbageCollector",
    "MarkSweepGC",
]
