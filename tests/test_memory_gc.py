"""Tests for JAV v0.5.0 object model, logical heap, mark-and-sweep GC, and resources."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from compiler.errors import JavMemoryError, JavResourceError
from jav_gc import MarkSweepGC
from memory import (
    JavAllocator,
    JavHeap,
    ManagedInstance,
    MemoryLimits,
    ObjectKind,
    ResourceHandle,
    ResourceRegistry,
    RootSet,
    is_primitive,
)
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def test_primitive_vs_managed_object_separation() -> None:
    assert is_primitive(None)
    assert is_primitive(True)
    assert is_primitive(42)
    assert is_primitive(3.14)
    assert is_primitive("jav")
    assert not is_primitive([1, 2])
    assert not is_primitive({"a": 1})
    assert not is_primitive(ManagedInstance("Point", {"x": 1}))


def test_heap_allocation_limits_and_double_free() -> None:
    heap = JavHeap(MemoryLimits(max_objects=2, max_bytes=1024, auto_gc=False))
    h1 = heap.register(ObjectKind.LIST, [1, 2])
    heap.register(ObjectKind.DICT, {"a": 1})

    with pytest.raises(JavMemoryError):
        heap.register(ObjectKind.LIST, [3, 4])

    heap.free(h1.object_id)
    assert heap.live_object_count() == 1

    # Double-free must be caught cleanly
    with pytest.raises(JavMemoryError) as exc:
        heap.free(h1.object_id)
    assert "Double-free" in str(exc.value)


def test_mark_sweep_gc_collects_cycles_and_preserves_roots() -> None:
    heap = JavHeap(MemoryLimits(auto_gc=False))
    roots = RootSet()
    gc_engine = MarkSweepGC(heap, roots)

    live_root: list[object] = []
    roots.add_provider(lambda: [live_root])

    # Reachable object
    keep = {"status": "alive"}
    live_root.append(keep)
    heap.register(ObjectKind.DICT, keep)

    # Unreachable cyclic graph
    cycle_a: list[object] = []
    cycle_b: dict[str, object] = {"a": cycle_a}
    cycle_a.append(cycle_b)
    heap.register(ObjectKind.LIST, cycle_a)
    heap.register(ObjectKind.DICT, cycle_b)

    assert heap.live_object_count() == 3
    collected = gc_engine.collect()
    assert collected == 2
    assert heap.live_object_count() == 1
    assert heap.header_for(keep) is not None
    assert heap.stats().gc_cycles == 1


def test_vm_gc_preserves_active_closures_and_collects_dead_cycles() -> None:
    out: list[str] = []
    vm = VirtualMachine(output_fn=out.append)
    vm.run_source(
        """
        function make_keeper
            set secret to [10, 20, 30]
            function get_val
                return secret[1]
            end
            return get_val
        end
        set keeper to make_keeper()

        # Dead cyclic garbage
        set c1 to [1]
        set c2 to {ref: c1}
        append with c1, c2
        set c1 to nothing
        set c2 to nothing
        """,
        filename="gc_vm.jav",
    )
    collected = vm.collect_garbage()
    assert collected >= 2

    # Closure and its captured list survived GC intact
    vm.run_source("show keeper()", filename="gc_vm_check.jav")
    assert out == ["20"]


def test_vm_emergency_gc_recovers_before_failing_limit() -> None:
    # Tiny object limit forces emergency GC recovery during loop allocations
    vm = VirtualMachine(
        output_fn=lambda _: None,
        memory_limits=MemoryLimits(max_objects=40, gc_threshold_objects=15, auto_gc=True),
    )
    vm.run_source(
        """
        set i to 0
        while i is below 60
            set tmp to [i, i + 1]
            set tmp to nothing
            set i to i + 1
        end
        """,
        filename="gc_pressure.jav",
    )
    assert vm.memory_stats().gc_cycles >= 1


def test_resource_registry_cleanup_and_explicit_errors() -> None:
    events: list[str] = []
    reg = ResourceRegistry()
    reg.register(ResourceHandle("file1", "file", lambda: events.append("close1")))

    def _boom() -> None:
        events.append("close2-fail")
        raise OSError("disk error")

    reg.register(ResourceHandle("file2", "file", _boom))
    with pytest.raises(JavResourceError) as exc:
        reg.close_all()
    assert "disk error" in str(exc.value)
    # LIFO order and file1 still got cleaned up!
    assert events == ["close2-fail", "close1"]


def test_cli_memory_commands() -> None:
    for flag in ([], ["--stats"], ["--objects"], ["--gc"], ["--limits"]):
        res = subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), "memory", *flag],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        assert res.returncode == 0, f"Failed for {flag}: {res.stderr}"
    gc_res = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "memory", "--gc"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert "collected" in gc_res.stdout
