#!/usr/bin/env python3
"""Honest performance benchmark comparing the JAV interpreter vs bytecode VM."""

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


def measure_ms(fn, *, runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        elapsed = (time.perf_counter() - start) * 1000.0
        best = min(best, elapsed)
    return best


def main() -> None:
    print(f"{'Benchmark':<20} {'Interp (ms)':>12} {'VM+Comp (ms)':>13} {'VM-only (ms)':>13} {'Ratio (I/V)':>12}")
    print("-" * 74)
    for name, source in BENCHMARKS.items():
        i_out: list[str] = []
        v_out: list[str] = []
        interp_ms = measure_ms(
            lambda: Interpreter(output_fn=i_out.append).run_source(source, filename=name)
        )
        vm_comp_ms = measure_ms(
            lambda: VirtualMachine(output_fn=v_out.append).run_source(source, filename=name)
        )
        compiled = compile_source(source, filename=name)
        vm_only_ms = measure_ms(
            lambda: VirtualMachine(output_fn=lambda _: None).execute(compiled, verify=False)
        )
        ratio = interp_ms / vm_only_ms if vm_only_ms > 0 else 0.0
        assert i_out[-1] == v_out[-1], f"Mismatch on {name}: {i_out[-1]} vs {v_out[-1]}"
        print(f"{name:<20} {interp_ms:12.2f} {vm_comp_ms:13.2f} {vm_only_ms:13.2f} {ratio:11.2f}x")


if __name__ == "__main__":
    main()
