"""Benchmarks for JAV v1.2.0 native OS multithreading (parallel multi-core speedup!)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from native import compile_to_native


def _measure(name: str, source: str, tmp: Path, reps: int = 5) -> float:
    src = tmp / f"{name}.jav"
    exe = tmp / f"{name}_bin"
    src.write_text(source, encoding="utf-8")
    build = compile_to_native(src, output_path=exe, opt_level=2)
    times: list[float] = []
    for _ in range(reps):
        t0 = time.perf_counter()
        proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, timeout=60)
        times.append((time.perf_counter() - t0) * 1000.0)
        assert proc.returncode == 0, proc.stderr
    med = median(times)
    print(f"{name:<28} {med:>8.2f}ms   compile={build.compile_time_ms:>6.1f}ms   size={build.size_bytes/1024:>5.1f}KB")
    return med


def main() -> None:
    cores = os.cpu_count() or 1
    print(f"JAV v1.2.0 Threading Benchmarks (Native -O2, median of 5 runs incl. startup, host cores={cores})")
    print("-" * 92)
    with tempfile.TemporaryDirectory(prefix="jav_b12_") as td:
        tmp = Path(td)
        _measure(
            "thread_spawn_join_100",
            """
            import thread
            function noop() -> number
                return 1
            end
            set i to 0
            set total to 0
            while i < 100
                set t to thread.spawn(noop)
                let v as number = thread.join(t)
                set total to total + v
                set i to i + 1
            end
            show total
            """,
            tmp,
        )
        serial_ms = _measure(
            "fib34_x4_serial",
            """
            function fib(n as number) -> number
                if n <= 1
                    return n
                end
                return fib(n - 1) + fib(n - 2)
            end
            set a to fib(34)
            set b to fib(34)
            set c to fib(34)
            set d to fib(34)
            show a + b + c + d
            """,
            tmp,
        )
        par_ms = _measure(
            "fib34_x4_parallel_4thr",
            """
            import thread
            function fib(n as number) -> number
                if n <= 1
                    return n
                end
                return fib(n - 1) + fib(n - 2)
            end
            function work(n as number) -> number
                return fib(n)
            end
            set t1 to thread.spawn(work, 34)
            set t2 to thread.spawn(work, 34)
            set t3 to thread.spawn(work, 34)
            set t4 to thread.spawn(work, 34)
            let a as number = thread.join(t1)
            let b as number = thread.join(t2)
            let c as number = thread.join(t3)
            let d as number = thread.join(t4)
            show a + b + c + d
            """,
            tmp,
        )
        _measure(
            "channel_10k_msgs",
            """
            import thread
            function prod(ch as thread_channel) -> number
                set i to 0
                while i < 10000
                    ch.send(i)
                    set i to i + 1
                end
                return 10000
            end
            set ch to thread.channel()
            set p to thread.spawn(prod, ch)
            set got to 0
            while got < 10000
                let v as number = ch.receive()
                set got to got + 1
            end
            let pr as number = thread.join(p)
            show got, pr
            """,
            tmp,
        )
        print(f"\nMulti-core parallel speedup (4x fib(34)): {serial_ms / par_ms:.2f}x ({serial_ms:.2f}ms serial vs {par_ms:.2f}ms parallel)")


if __name__ == "__main__":
    main()
