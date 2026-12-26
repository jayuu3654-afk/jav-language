#!/usr/bin/env python3
"""Identical-workload benchmark suite for JAV v0.7.0.

Compares Interpreter vs VM (optimized) vs Native (-O0 / -O1 / -O2) vs
Native (-O2, --no-regalloc) using the exact same source code and iteration
counts, reporting median timings separated from compile time.
"""

from __future__ import annotations

import statistics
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

# Exact identical workloads executed on EVERY engine (no scaling tricks!)
BENCHMARKS: dict[str, str] = {
    "arithmetic_10k": """
set total to 0
set i to 0
while i is below 10000
    set total to total + (i * 3 - 2) % 7
    set i to i + 1
end
show total
""",
    "fn_calls_5k": """
function compute(a as number, b as number) -> number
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
    "fib_22": """
function fib(n as number) -> number
    if n is at most 1
        return n
    end
    return fib(n - 1) + fib(n - 2)
end
show fib(22)
""",
    "strings_1k": """
set s to "jav"
set i to 0
while i is below 1000
    set s to upper("hello " + to_text(i))
    set i to i + 1
end
show length(s)
""",
    "lists_2k": """
set xs to []
set i to 0
while i is below 2000
    append with xs, i
    set i to i + 1
end
show length(xs), xs[1999]
""",
    "dicts_1k": """
set d to {}
set i to 0
while i is below 1000
    set d[i] to i * 2
    set i to i + 1
end
show length(d), d[500]
""",
    "alloc_cleanup_1k": """
set i to 0
while i is below 1000
    set tmp_s to "item-" + to_text(i)
    set tmp_l to [i, i + 1, i + 2]
    set tmp_d to {k: tmp_s, v: i}
    set i to i + 1
end
show i
""",
    "cycle_gc_500": """
set i to 0
while i is below 500
    set a to []
    append with a, a
    set d to {}
    set d["self"] to d
    set i to i + 1
end
show i
""",
    "exceptions_1k": """
set caught to 0
set i to 0
while i is below 1000
    try
        if i % 2 is equal to 0
            fail "e"
        end
    catch err
        set caught to caught + 1
    end
    set i to i + 1
end
show caught
""",
    "closures_5k": """
function make_adder(x as number)
    function add(y as number) -> number
        return x + y
    end
    return add
end
set add7 to make_adder(7)
set acc to 0
set i to 0
while i is below 5000
    set acc to add7(acc % 100)
    set i to i + 1
end
show acc
""",
    "float_loop_10k": """
set s to 0.0
set i to 0
while i is below 10000
    set x to 1.25 * 2.5
    set y to x + 0.5
    set s to s + y
    set i to i + 1
end
show s
""",
    "math_5k": """
import math
set s to 0.0
set i to 1
while i is below 5000
    set s to s + math.sqrt(i) + math.sin(i)
    set i to i + 1
end
show math.floor(s)
""",
    "random_5k": """
import random
set acc to 0
set i to 0
while i is below 5000
    set acc to acc + random.number(1, 100)
    set i to i + 1
end
show acc
""",
    "text_2k": """
import text
set total to 0
set i to 0
while i is below 2000
    set s to text.upper("jav-" + to_text(i))
    set total to total + text.length(s)
    set i to i + 1
end
show total
""",
}

MODULE_HELPER = """
function mix(a as number, b as number) -> number
    return (a * 7 + b * 3) % 1000
end
"""

MODULE_MAIN = """
import "./helper.jav" as h
set acc to 0
set i to 0
while i is below 5000
    set acc to h.mix(i, acc)
    set i to i + 1
end
show acc
"""


def median_ms(fn, *, runs: int = 5) -> float:
    samples: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(samples)


def run_benchmark(
    name: str,
    source: str,
    tmp_dir: Path,
    *,
    helper_source: str | None = None,
) -> None:
    sub_dir = tmp_dir / name
    sub_dir.mkdir(parents=True, exist_ok=True)
    if helper_source is not None:
        (sub_dir / "helper.jav").write_text(helper_source, encoding="utf-8")
    src_file = sub_dir / "main.jav"
    src_file.write_text(source, encoding="utf-8")

    # Interpreter (in-process median of 3)
    i_ms = median_ms(
        lambda: Interpreter(output_fn=lambda _: None, search_paths=[sub_dir]).run_source(source, filename=str(src_file)),
        runs=3,
    )

    # VM optimized (in-process median of 3, excluding compile time)
    v_code = compile_source(source, filename=str(src_file), optimize=True)
    v_ms = median_ms(
        lambda: VirtualMachine(output_fn=lambda _: None, search_paths=[sub_dir], track_heap=False).execute(v_code, verify=False),
        runs=3,
    )

    # Native builds (subprocess startup included! median of 5)
    configs = [
        ("O0", 0, True),
        ("O1", 1, True),
        ("O2", 2, True),
        ("O2_noRA", 2, False),
    ]
    n_times: dict[str, float] = {}
    compile_ms = 0.0
    size_kb = 0.0
    for label, lvl, use_ra in configs:
        exe = sub_dir / f"bench_{label}"
        build = compile_to_native(src_file, output_path=exe, opt_level=lvl, use_regalloc=use_ra)
        if label == "O2":
            compile_ms = build.compile_time_ms
            size_kb = build.size_bytes / 1024.0
        n_times[label] = median_ms(
            lambda e=exe: subprocess.run([str(e)], capture_output=True, check=True),
            runs=5,
        )

    print(
        f"{name:<18} {i_ms:8.2f}ms {v_ms:8.2f}ms "
        f"{n_times['O0']:7.2f}ms {n_times['O1']:7.2f}ms {n_times['O2']:7.2f}ms {n_times['O2_noRA']:7.2f}ms "
        f"{compile_ms:7.1f}ms {size_kb:6.1f}KB"
    )


def main() -> None:
    print(
        f"{'Benchmark':<18} {'Interp':>10} {'VM Opt':>10} "
        f"{'Nat O0':>9} {'Nat O1':>9} {'Nat O2':>9} {'O2-noRA':>9} "
        f"{'Compile':>9} {'Size':>8}"
    )
    print("-" * 100)
    with tempfile.TemporaryDirectory(prefix="jav_bench_v07_") as tmp:
        tmp_dir = Path(tmp)
        for name, src in BENCHMARKS.items():
            run_benchmark(name, src, tmp_dir)
        run_benchmark("module_calls_5k", MODULE_MAIN, tmp_dir, helper_source=MODULE_HELPER)

    print("\nNotes:")
    print("- ALL engines run IDENTICAL source code and IDENTICAL iteration counts.")
    print("- Interp & VM timings are in-process medians of 3 runs (excludes Python startup).")
    print("- Native timings are full OS subprocess medians of 5 runs (includes process startup + ARC).")
    print("- Compile time and executable size reported separately for Native -O2.")


if __name__ == "__main__":
    main()
