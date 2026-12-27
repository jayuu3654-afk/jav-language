"""JAV v1.3.0 native benchmarks: TCP, UDP, WebSocket, SQLite, IPC, atomic (medians of 5 runs)."""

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

from native.executable import compile_to_native


def _bench_jav(tmp: Path, name: str, source: str, runs: int = 5) -> float:
    src = tmp / f"{name}.jav"
    exe = tmp / name
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, opt_level=2)
    times: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        times.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(times)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="jav_v13_bench_") as td:
        tmp = Path(td)
        tcp_ms = _bench_jav(
            tmp,
            "bench_tcp",
            """
import net
set srv to net.tcp_server("127.0.0.1", 0)
set p to srv.local_port()
set c to net.tcp_connect("127.0.0.1", p, 5.0)
set a to srv.accept(5.0)
repeat 500 times
    c.send("ping1234")
    set r to a.receive(64)
end
a.close()
c.close()
srv.close()
""",
        )
        udp_ms = _bench_jav(
            tmp,
            "bench_udp",
            """
import net
set u1 to net.udp_socket("127.0.0.1", 0)
set u2 to net.udp_socket("127.0.0.1", 0)
set p2 to u2.local_port()
repeat 500 times
    u1.send_to("ping1234", "127.0.0.1", p2)
    set d to u2.receive_from(64)
end
u1.close()
u2.close()
""",
        )
        sqlite_ms = _bench_jav(
            tmp,
            "bench_sqlite",
            """
import sqlite
set db to sqlite.open(":memory:")
db.execute("CREATE TABLE items (id INTEGER, val TEXT)")
db.begin()
set st to db.prepare("INSERT INTO items VALUES (?, ?)")
set i to 0
while i is below 1000
    st.bind_i64(1, i)
    st.bind_text(2, "row")
    st.execute()
    st.reset()
    set i to i + 1
end
st.finalize()
db.commit()
set rows to db.query("SELECT id FROM items")
db.close()
""",
        )
        pipe_ms = _bench_jav(
            tmp,
            "bench_pipe",
            """
import ipc
set p to ipc.pipe()
repeat 2000 times
    p.write("abcdefgh")
    set r to p.read(8)
end
p.close()
""",
        )
        atomic_ms = _bench_jav(
            tmp,
            "bench_atomic",
            """
import atomic
import thread
function inc(c as atomic_i64) -> number
    repeat 50000 times
        c.add(1)
    end
    return 1
end
set ctr to atomic.i64(0)
set t1 to thread.spawn(inc, ctr)
set t2 to thread.spawn(inc, ctr)
thread.join(t1)
thread.join(t2)
""",
        )
        print("JAV v1.3.0 Native Benchmarks (median of 5 runs):")
        print(f"  TCP loopback (500 ping/recv):        {tcp_ms:.2f} ms")
        print(f"  UDP loopback (500 send_to/recv_from): {udp_ms:.2f} ms")
        print(f"  SQLite :memory: (1000 inserts+sel):  {sqlite_ms:.2f} ms")
        print(f"  POSIX pipe (2000 write/read):        {pipe_ms:.2f} ms")
        print(f"  atomic.i64 (2 threads x 50k adds):   {atomic_ms:.2f} ms")


if __name__ == "__main__":
    main()
