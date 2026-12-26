#!/usr/bin/env python3
"""Benchmark suite comparing Interpreter vs JAV VM vs Native (-O0 / -O1 / -O2)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bytecode import compile_source
from compiler.interpreter import Interpreter
from native import compile_to_native
from vm import VirtualMachine

BENCHMARKS: dict[str, str] = {
    "arithmetic_loop": """
set total to 0
set i to 0
while i is below 100000
    set total to total + (i * 3 - 2) % 7
    set i to i + 1
end
show total
""",
    "function_calls": """
function compute(a as number, b as number) -> number
    return a * 2 + b - 1
end
set acc to 0
set i to 0
while i is below 50000
    set acc to compute(i, acc % 100)
    set i to i + 1
end
show acc
""",
    "recursion_fib_30": """
function fib(n as number) -> number
    if n is at most 1
        return n
    end
    return fib(n - 1) + fib(n - 2)
end
show fib(30)
""",
    "string_ops": """
set s to "jav"
set i to 0
while i is below 1000
    set s to upper("hello " + i)
    set i to i + 1
end
show length(s)
""",
}

# Smaller input sizes for Python-hosted interpreter/VM so benchmark completes in seconds
INTERP_BENCHMARKS: dict[str, str] = {
    "arithmetic_loop": BENCHMARKS["arithmetic_loop"].replace("100000", "10000"),
    "function_calls": BENCHMARKS["function_calls"].replace("50000", "5000"),
    "recursion_fib_30": BENCHMARKS["recursion_fib_30"].replace("30", "22"),
    "string_ops": BENCHMARKS["string_ops"],
}


def best_ms(fn, *, runs: int = 3) -> float:
    best = float("inf")
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        best = min(best, (time.perf_counter() - t0) * 1000.0)
    return best


def main() -> None:
    print(f"{'Benchmark':<18} {'Interp*':>9} {'VM Opt*':>9} {'Nat O0':>9} {'Nat O1':>9} {'Nat O2':>9} {'Compile':>9} {'Size(KB)':>9}")
    print("-" * 92)
    with tempfile.TemporaryDirectory(prefix="jav_bench_") as tmp:
        tmp_dir = Path(tmp)
        for name, native_src in BENCHMARKS.items():
            py_src = INTERP_BENCHMARKS[name]
            i_ms = best_ms(lambda: Interpreter(output_fn=lambda _: None).run_source(py_src, filename=name), runs=2)
            v_code = compile_source(py_src, filename=name, optimize=True)
            v_ms = best_ms(lambda: VirtualMachine(output_fn=lambda _: None, track_heap=False).execute(v_code, verify=False), runs=2)

            src_file = tmp_dir / f"{name}.jav"
            src_file.write_text(native_src, encoding="utf-8")

            times: dict[int, float] = {}
            compile_ms = 0.0
            size_kb = 0.0
            for lvl in (0, 1, 2):
                exe = tmp_dir / f"{name}_O{lvl}"
                build = compile_to_native(src_file, output_path=exe, opt_level=lvl)
                if lvl == 2:
                    compile_ms = build.compile_time_ms
                    size_kb = build.size_bytes / 1024.0
                times[lvl] = best_ms(
                    lambda e=exe: subprocess.run([str(e)], capture_output=True, check=True),
                    runs=3,
                )

            print(
                f"{name:<18} {i_ms:8.2f}m {v_ms:8.2f}m "
                f"{times[0]:8.2f}m {times[1]:8.2f}m {times[2]:8.2f}m "
                f"{compile_ms:8.1f}m {size_kb:8.1f}"
            )

    print("\n* Note: For Interp & VM Opt, arithmetic_loop uses 10k iters (Native: 100k = 10x larger),")
    print("  function_calls uses 5k iters (Native: 50k = 10x larger),")
    print("  recursion_fib_30 uses fib(22) (Native: fib(30) = ~47x more calls!).")


if __name__ == "__main__":
    main()
