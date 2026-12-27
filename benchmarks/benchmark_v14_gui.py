"""Reproducible JAV v1.4.0 native GUI benchmarks (Qt 6.8.2 offscreen backend, median of 5)."""

from __future__ import annotations

import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from native.executable import compile_to_native
from native.linker import ensure_gui_backend


def _bench(tmp: Path, name: str, source: str, env: dict[str, str], runs: int = 5) -> float:
    src = tmp / f"{name}.jav"
    exe = tmp / name
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, opt_level=2)
    times: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30, env=env)
        assert proc.returncode == 0, proc.stderr
        times.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(times)


def main() -> None:
    so = ensure_gui_backend()
    assert so is not None
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["JAV_GUI_BACKEND_LIB"] = str(so.resolve())
    with tempfile.TemporaryDirectory(prefix="jav_v14_bench_") as td:
        tmp = Path(td)
        win_ms = _bench(
            tmp,
            "b_win",
            """
import gui
repeat 20 times
    set w to gui.create_window("Bench", 640, 480, 1)
    w.destroy()
end
""",
            env,
        )
        widgets_ms = _bench(
            tmp,
            "b_widgets",
            """
import gui
set lay to gui.vertical(4, 4)
repeat 500 times
    lay.add(gui.label("item"))
end
""",
            env,
        )
        events_ms = _bench(
            tmp,
            "b_events",
            """
import gui
function main
    set btn to gui.button("go")
    set n to 0
    function inc
        set n to n + 1
    end
    btn.on_click(inc)
    repeat 2000 times
        btn.emit_click()
    end
    return 0
end
main()
""",
            env,
        )
        dispatch_ms = _bench(
            tmp,
            "b_dispatch",
            """
import gui
function main
    set n to 0
    function tick
        set n to n + 1
    end
    repeat 200 times
        gui.dispatch(tick)
    end
    gui.poll(50)
    return 0
end
main()
""",
            env,
        )
        print(f"JAV v1.4.0 Native GUI Benchmarks (Qt 6.8.2 offscreen, {platform.machine()}, -O2, median of 5):")
        print(f"  Window create/destroy (x20):      {win_ms:.2f} ms")
        print(f"  Large widget tree (500 labels):   {widgets_ms:.2f} ms")
        print(f"  Event dispatch (2000 clicks):     {events_ms:.2f} ms")
        print(f"  Worker->UI dispatch (200 msgs):   {dispatch_ms:.2f} ms")


if __name__ == "__main__":
    main()
