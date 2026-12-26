"""Statistics snapshots for JAV's logical heap and garbage collector."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MemoryStats:
    """Point-in-time snapshot of tracked logical JAV heap usage."""

    live_objects: int = 0
    live_bytes: int = 0
    peak_objects: int = 0
    peak_bytes: int = 0
    total_allocations: int = 0
    total_freed: int = 0
    gc_cycles: int = 0
    gc_collected: int = 0
    gc_total_time_ms: float = 0.0
    category_counts: dict[str, int] = field(default_factory=dict)

    def format_report(self, *, include_categories: bool = True) -> str:
        lines = [
            "JAV Logical Heap Statistics (excludes host Python runtime overhead):",
            f"  Live objects:       {self.live_objects}",
            f"  Live bytes:         {self.live_bytes}",
            f"  Peak objects:       {self.peak_objects}",
            f"  Peak bytes:         {self.peak_bytes}",
            f"  Total allocations:  {self.total_allocations}",
            f"  Total freed:        {self.total_freed}",
            f"  GC cycles:          {self.gc_cycles}",
            f"  GC collected:       {self.gc_collected}",
            f"  GC total time:      {self.gc_total_time_ms:.3f} ms",
        ]
        if include_categories and self.category_counts:
            lines.append("  By category:")
            for cat, count in sorted(self.category_counts.items()):
                lines.append(f"    {cat:<12} {count}")
        return "\n".join(lines)
