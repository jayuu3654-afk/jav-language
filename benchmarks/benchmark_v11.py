"""Benchmarks for JAV v1.1.0 systems features (FFI, pointers, process spawn, shared globals)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from native import compile_to_native


def _bench_native(name: str, source: str, tmp: Path, reps: int = 5) -> None:
    src = tmp / f"{name}.jav"
    exe = tmp / f"{name}_bin"
    src.write_text(source, encoding="utf-8")
    build = compile_to_native(src, output_path=exe, opt_level=2)
    times: list[float] = []
    for _ in range(reps):
        t0 = time.perf_counter()
        proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, timeout=30)
        times.append((time.perf_counter() - t0) * 1000.0)
        assert proc.returncode == 0, proc.stderr
    print(f"{name:<24} {median(times):>8.2f}ms   compile={build.compile_time_ms:>6.1f}ms   size={build.size_bytes/1024:>5.1f}KB")


def main() -> None:
    print("JAV v1.1.0 Systems Benchmarks (Native -O2, median of 5 runs incl. OS startup)")
    print("-" * 82)
    with tempfile.TemporaryDirectory(prefix="jav_b11_") as td:
        tmp = Path(td)
        _bench_native(
            "ffi_sqrt_10k",
            """
            import ffi
            set lm to ffi.load("libm.so.6")
            set sq to ffi.function(lm, "sqrt", "f64", ["f64"])
            set i to 0
            set acc to 0.0
            while i < 10000
                let v as decimal = ffi.call(sq, [25.0])
                set acc to acc + v
                set i to i + 1
            end
            show acc
            """,
            tmp,
        )
        _bench_native(
            "ptr_rw_10k",
            """
            import ffi
            set buf to ffi.alloc(64)
            set i to 0
            set acc to 0
            while i < 10000
                ffi.write_i64(buf, 0, i)
                set acc to acc + ffi.read_i64(buf, 0)
                set i to i + 1
            end
            ffi.free(buf)
            show acc
            """,
            tmp,
        )
        _bench_native(
            "proc_echo_10",
            """
            import process
            set i to 0
            while i < 10
                set r to process.run("echo", ["ok"])
                set i to i + 1
            end
            show i
            """,
            tmp,
        )
        (tmp / "gmod.jav").write_text("set g to 0\nfunction get_g() -> number\n    return g\nend\n", encoding="utf-8")
        _bench_native(
            "shared_global_50k",
            """
            import "./gmod.jav" as gm
            set i to 0
            while i < 50000
                set gm.g to gm.g + 1
                set i to i + 1
            end
            show gm.get_g()
            """,
            tmp,
        )


if __name__ == "__main__":
    main()
