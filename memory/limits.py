"""Configurable limits for JAV's logical managed heap."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class MemoryLimits:
    """Allocation limits and automatic GC thresholds for `JavHeap`.

    These limits govern JAV's logical tracked heap — not the host Python
    process's physical RSS memory.
    """

    max_objects: int = 100_000
    max_bytes: int = 64 * 1024 * 1024       # 64 MiB logical heap cap
    gc_threshold_objects: int = 1_024
    gc_threshold_bytes: int = 4 * 1024 * 1024  # 4 MiB logical GC trigger
    auto_gc: bool = True

    def as_dict(self) -> dict[str, int | bool]:
        return {
            "max_objects": self.max_objects,
            "max_bytes": self.max_bytes,
            "gc_threshold_objects": self.gc_threshold_objects,
            "gc_threshold_bytes": self.gc_threshold_bytes,
            "auto_gc": self.auto_gc,
        }
