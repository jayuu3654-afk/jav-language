#!/usr/bin/env python3
"""Performance & memory benchmark suite for JAV v0.5.0.

Measures honestly:
- Reference tree-walking interpreter
- Unoptimized bytecode VM
- Optimized bytecode VM (constant folding + peephole + fast local slots)
- Logical JAV heap allocations, peak usage, and GC collection time
- Cooperative async task scheduling overhead
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bytecode import compile_source
from compiler.interpreter import Interpreter
from vm import VirtualMachine

BENCHMARKS: dict[str, str] = {
    "arithmetic_loop": """
set total to 0
set i to 0
while i is below 10000
    set total to total + (i * 3 - 2) % 7
    set i to i + 1
end
show total
""",
    "function_calls": """
function compute(a, b)
    return a * 2 + b - 1
end
set acc to 0
set i to 0
while i is below 5000
    set acc to compute(i, acc % 100)
    set i to i + 1
end
show acc
""",
    "recursion_fib_20": """
function fib(n)
    if n is at most 1
        return n
    end
    return fib(n - 1) + fib(n - 2)
end
show fib(20)
""",
    "collections": """
set nums to []
set i to 0
while i is below 2000
    append with nums, i
    set i to i + 1
end
set sum to 0
for each x in nums
    set sum to sum + x
end
show sum
""",
}

MEMORY_BENCH = """
set i to 0
while i is below 1500
    set a to [i, i + 1]
    set b to {ref: a}
    append with a, b
    set a to nothing
    set b to nothing
    set i to i + 1
end
"""

TASK_BENCH = """
import concurrency

async function noop(n)
    await concurrency.sleep(0)
    return n + 1
end

set tasks to []
set i to 0
while i is below 200
    append with tasks, noop(i)
    set i to i + 1
end
set results to await concurrency.gather(tasks)
show length(results)
"""


def measure_ms(fn, *, runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        best = min(best, (time.perf_counter() - start) * 1000.0)
    return best


def main() -> None:
    print(f"{'Benchmark':<20} {'Interp (ms)':>12} {'VM (ms)':>10} {'Opt VM (ms)':>12} {'Opt/I Ratio':>12}")
    print("-" * 72)
    for name, source in BENCHMARKS.items():
        i_out: list[str] = []
        v_out: list[str] = []
        interp_ms = measure_ms(
            lambda: Interpreter(output_fn=i_out.append).run_source(source, filename=name)
        )
        raw_code = compile_source(source, filename=name, optimize=False)
        opt_code = compile_source(source, filename=name, optimize=True)
        vm_ms = measure_ms(
            lambda: VirtualMachine(output_fn=v_out.append, track_heap=False).execute(raw_code, verify=False)
        )
        opt_vm_ms = measure_ms(
            lambda: VirtualMachine(output_fn=lambda _: None, track_heap=False).execute(opt_code, verify=False)
        )
        ratio = interp_ms / opt_vm_ms if opt_vm_ms > 0 else 0.0
        assert i_out[-1] == v_out[-1], f"Mismatch on {name}: {i_out[-1]} vs {v_out[-1]}"
        print(f"{name:<20} {interp_ms:12.2f} {vm_ms:10.2f} {opt_vm_ms:12.2f} {ratio:11.2f}x")

    print("\n--- Memory & GC Benchmark (1500 cyclic list/dict pairs) ---")
    mem_vm = VirtualMachine(output_fn=lambda _: None)
    start = time.perf_counter()
    mem_vm.run_source(MEMORY_BENCH, filename="mem_bench.jav", optimize=True)
    mem_vm.collect_garbage()
    elapsed = (time.perf_counter() - start) * 1000.0
    stats = mem_vm.memory_stats()
    print(
        f"Time: {elapsed:.2f} ms | Allocs: {stats.total_allocations} | "
        f"Collected: {stats.gc_collected} | GC cycles: {stats.gc_cycles} | "
        f"GC time: {stats.gc_total_time_ms:.2f} ms | Peak objs: {stats.peak_objects} | "
        f"Peak bytes: {stats.peak_bytes}"
    )

    print("\n--- Task Scheduling Benchmark (200 cooperative async tasks) ---")
    t_out: list[str] = []
    t_vm = VirtualMachine(output_fn=t_out.append)
    t_start = time.perf_counter()
    t_vm.run_source(TASK_BENCH, filename="task_bench.jav", optimize=True)
    t_elapsed = (time.perf_counter() - t_start) * 1000.0
    print(f"200 tasks completed (count={t_out[-1]}): {t_elapsed:.2f} ms ({t_elapsed / 200:.3f} ms/task)")


if __name__ == "__main__":
    main()
