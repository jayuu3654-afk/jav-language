"""Comprehensive JAV v1.3.0 tests:
- Native TCP server/client, UDP, DNS resolve, timeouts, invalid addr/port
- Linux epoll async networking (async_connect, async_accept, async_send, async_receive)
- OpenSSL 3 TLS client (untrusted self-signed rejected, custom CA succeeds)
- RFC 6455 WebSocket (text, binary, ping/pong, close, malformed & oversized rejection)
- SQLite3 native driver via dlopen(libsqlite3.so.0) (CRUD, prepared stmts, SQL injection resistance,
  transactions, rollback, busy_timeout, use-after-close, owner-thread confinement)
- PostgreSQL interface stub (libpq.so.5 probe + honest deferred error)
- IPC (Unix domain sockets 0600 + unlink, POSIX pipes, bounded POSIX shared memory 0600)
- atomic.i64 under TSan (4 threads, 0 data races) + GC deferral pressure metric
- CLI help topics (`jav help net|websocket|database|ipc|atomic`)
"""

from __future__ import annotations

import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

from native.executable import compile_to_native

ROOT = Path(__file__).resolve().parent.parent


def _run_native(
    tmp_path: Path,
    source: str,
    *,
    name: str = "prog",
    asan: bool = False,
    tsan: bool = False,
    expect_ok: bool = True,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    src = tmp_path / f"{name}.jav"
    exe = tmp_path / name
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, opt_level=0, sanitize_address=asan, sanitize_thread=tsan)
    env = os.environ.copy()
    if asan:
        env["JAV_RT_REPORT_LEAKS"] = "1"
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30, env=env)
    if expect_ok:
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    if asan and expect_ok:
        assert "live=0" in proc.stderr, f"Leak detected:\n{proc.stderr}"
        assert "addresssanitizer" not in proc.stderr.lower(), proc.stderr
        assert "leaksanitizer" not in proc.stderr.lower(), proc.stderr
    if tsan and expect_ok:
        assert "ThreadSanitizer" not in proc.stderr, f"TSan issue:\n{proc.stderr}"
    return proc


def test_net_tcp_udp_resolve_and_errors_asan(tmp_path: Path) -> None:
    code = """
import net

set addrs to net.resolve("127.0.0.1")
show length with addrs

set srv to net.tcp_server("127.0.0.1", 0)
set port to srv.local_port()
set cli to net.tcp_connect("127.0.0.1", port, 5.0)
set acc to srv.accept(5.0)
cli.send("hello tcp")
show acc.receive(1024)
acc.send("world reply")
show cli.receive(1024)
acc.close()
cli.close()
srv.close()

set u1 to net.udp_socket("127.0.0.1", 0)
set u2 to net.udp_socket("127.0.0.1", 0)
set p2 to u2.local_port()
u1.send_to("ping-udp", "127.0.0.1", p2)
set pkt to u2.receive_from(1024)
show pkt["data"]
u1.close()
u2.close()

try
    set bad to net.tcp_connect("127.0.0.1", 99999, 1.0)
catch err
    show "bad-port-caught"
end

try
    set bad2 to net.tcp_server("999.999.999.999", 0)
catch err
    show "bad-addr-caught"
end
"""
    proc = _run_native(tmp_path, code, name="net_basic", asan=True)
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "1"
    assert lines[1] == "hello tcp"
    assert lines[2] == "world reply"
    assert lines[3] == "ping-udp"
    assert lines[4] == "bad-port-caught"
    assert lines[5] == "bad-addr-caught"


def test_net_epoll_async_loopback_asan(tmp_path: Path) -> None:
    code = """
import net
import async

set srv to net.tcp_server("127.0.0.1", 0)
set port to srv.local_port()

set t_acc to net.async_accept(srv, 5.0)
set t_con to net.async_connect("127.0.0.1", port, 5.0)
set cli to await t_con
set acc to await t_acc

set t_snd to net.async_send(cli, "epoll-msg")
set t_rcv to net.async_receive(acc, 1024)
set sent to await t_snd
set got to await t_rcv
show sent
show got

acc.close()
cli.close()
srv.close()
"""
    proc = _run_native(tmp_path, code, name="net_epoll", asan=True)
    assert proc.stdout.strip().splitlines() == ["9", "epoll-msg"]


def test_net_tls_self_signed_rejected_and_custom_ca_ok(tmp_path: Path) -> None:
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    gen = subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert gen.returncode == 0, gen.stderr

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.bind(("127.0.0.1", 0))
    srv_sock.listen(4)
    port = srv_sock.getsockname()[1]

    stop_evt = threading.Event()

    def serve() -> None:
        srv_sock.settimeout(0.2)
        while not stop_evt.is_set():
            try:
                raw, _ = srv_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                with ctx.wrap_socket(raw, server_side=True) as tls_c:
                    data = tls_c.recv(1024)
                    if data:
                        tls_c.sendall(b"TLS_OK:" + data)
            except ssl.SSLError:
                pass
            except OSError:
                pass

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    try:
        code = f"""
import net

try
    set bad to net.tls_connect("127.0.0.1", {port}, 5.0)
    show "UNEXPECTED_TRUST"
catch err
    show "tls-rejected"
end

set ok to net.tls_connect("127.0.0.1", {port}, 5.0, "{cert.as_posix()}")
ok.send("ping")
show ok.receive(1024)
ok.close()
"""
        proc = _run_native(tmp_path, code, name="tls_test", asan=True)
        assert proc.stdout.strip().splitlines() == ["tls-rejected", "TLS_OK:ping"]
    finally:
        stop_evt.set()
        srv_sock.close()
        th.join(timeout=5)


def test_websocket_rfc6455_roundtrip_and_malformed_rejection(tmp_path: Path) -> None:
    code = """
import net
import websocket

set srv to net.tcp_server("127.0.0.1", 0)
set port to srv.local_port()

# Client connects in a worker? Use simple sequential accept/handshake via nonblocking or loopback thread.
# Here we test server upgrade + client handshake using raw socket on one side and websocket.accept on the other.
set c_raw to net.tcp_connect("127.0.0.1", port, 5.0)
set s_raw to srv.accept(5.0)

c_raw.send("GET /ws HTTP/1.1\\r\\nHost: 127.0.0.1\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\\r\\nSec-WebSocket-Version: 13\\r\\n\\r\\n")
set ws_srv to websocket.accept(s_raw, 5.0)
set resp to c_raw.receive(4096)
show resp contains "101 Switching Protocols"
show resp contains "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="

# Server sends unmasked text frame, ping, close
ws_srv.send_text("hello-ws")
ws_srv.send_binary("bin123")
ws_srv.ping("p")

# Oversized check
ws_srv.set_max_size(4)
try
    ws_srv.send_text("too-big-message")
catch err
    show "ws-oversize-caught"
end

ws_srv.close(1000)
s_raw.close()
c_raw.close()
srv.close()
"""
    # Use `text.contains` since `contains` is a module function in JAV
    code = code.replace('show resp contains "101 Switching Protocols"', 'show text.contains(resp, "101 Switching Protocols")')
    code = code.replace('show resp contains "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="', 'show text.contains(resp, "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")')
    code = "import text\n" + code
    proc = _run_native(tmp_path, code, name="ws_srv_test", asan=True)
    assert proc.stdout.strip().splitlines() == ["true", "true", "ws-oversize-caught"]

    # Also test full client websocket.connect() against a Python thread RFC 6455 echo server
    import base64
    import hashlib
    import struct

    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.bind(("127.0.0.1", 0))
    srv_sock.listen(2)
    port = srv_sock.getsockname()[1]
    ready_mode = {"bad_unmasked": False}

    def ws_server() -> None:
        for _ in range(2):
            conn, _ = srv_sock.accept()
            with conn:
                data = b""
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                key = ""
                for line in data.decode("latin1").split("\r\n"):
                    if line.lower().startswith("sec-websocket-key:"):
                        key = line.split(":", 1)[1].strip()
                accept = base64.b64encode(
                    hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
                ).decode()
                conn.sendall(
                    f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode()
                )
                if ready_mode["bad_unmasked"]:
                    # Send invalid reserved RSV1 bit frame -> client MUST reject
                    conn.sendall(bytes([0xC1, 0x02, ord("o"), ord("k")]))
                    continue
                # Read client masked frame
                hdr = conn.recv(2)
                op = hdr[0] & 0x0F
                ln = hdr[1] & 0x7F
                mask = conn.recv(4)
                payload = bytearray(conn.recv(ln))
                for i in range(ln):
                    payload[i] ^= mask[i & 3]
                # Echo back unmasked
                conn.sendall(bytes([0x80 | op, len(payload)]) + bytes(payload))
                # Send ping
                conn.sendall(bytes([0x89, 0x02]) + b"hi")
                # Receive pong or close
                try:
                    conn.settimeout(1.0)
                    conn.recv(128)
                except OSError:
                    pass

    th = threading.Thread(target=ws_server, daemon=True)
    th.start()
    try:
        cli_code = f"""
import websocket

set ws to websocket.connect("ws://127.0.0.1:{port}/chat", "", 5.0)
ws.send_text("namaste-ws")
set m1 to ws.receive()
show m1["type"]
show m1["data"]
set m2 to ws.receive()
show m2["type"]
show m2["data"]
ws.pong(m2["data"])
ws.close(1000)
"""
        proc2 = _run_native(tmp_path, cli_code, name="ws_cli_ok", asan=True)
        assert proc2.stdout.strip().splitlines() == ["text", "namaste-ws", "ping", "hi"]

        ready_mode["bad_unmasked"] = True
        bad_code = f"""
import websocket
set ws to websocket.connect("ws://127.0.0.1:{port}/bad", "", 5.0)
try
    set m to ws.receive()
    show "UNEXPECTED"
catch err
    show "malformed-rejected"
end
ws.close(1000)
"""
        proc3 = _run_native(tmp_path, bad_code, name="ws_cli_bad", asan=True)
        assert proc3.stdout.strip() == "malformed-rejected"
    finally:
        srv_sock.close()
        th.join(timeout=5)


def test_sqlite_crud_tx_injection_and_thread_confinement_asan(tmp_path: Path) -> None:
    db_file = tmp_path / "app.db"
    code = f"""
import sqlite
import database
import postgres
import thread

set pg to postgres.available()
try
    set pconn to postgres.connect("postgres://localhost/test")
catch err
    show "pg-deferred"
end

set db to sqlite.open("{db_file.as_posix()}")
db.busy_timeout(2000)
db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, score REAL, note TEXT)")

set st to db.prepare("INSERT INTO users (id, name, score, note) VALUES (?, ?, ?, ?)")
st.bind_i64(1, 1)
st.bind_text(2, "Javed'; DROP TABLE users;--")
st.bind_f64(3, 99.5)
st.bind_null(4)
st.execute()
st.reset()

st.bind_i64(1, 2)
st.bind_text(2, "Asha")
st.bind_f64(3, 88.25)
st.bind_blob(4, "blobdata")
st.execute()
st.finalize()

db.begin()
db.execute("INSERT INTO users (id, name, score, note) VALUES (3, 'Temp', 1.0, 'x')")
db.rollback()

db.begin()
db.execute("INSERT INTO users (id, name, score, note) VALUES (4, 'Real', 50.0, 'ok')")
db.commit()

set rows to db.query("SELECT id, name, score, note FROM users ORDER BY id")
show length with rows
set r0 to rows[0]
set n0 as text to r0["name"]
show n0
set r1 to rows[1]
set note1 as text to r1["note"]
show note1
set r2 to rows[2]
set id2 as number to r2["id"]
show id2

db.close()
try
    db.execute("SELECT 1")
catch err
    show "use-after-close-caught"
end
"""
    proc = _run_native(tmp_path, code, name="sqlite_test", asan=True)
    lines = proc.stdout.strip().splitlines()
    assert lines == [
        "pg-deferred",
        "3",
        "Javed'; DROP TABLE users;--",
        "blobdata",
        "4",
        "use-after-close-caught",
    ]


def test_ipc_unix_socket_pipe_and_shm_asan(tmp_path: Path) -> None:
    sock_path = tmp_path / "jav_ipc.sock"
    shm_name = f"/jav_test_{os.getpid()}"
    code = f"""
import ipc
import net

set srv to ipc.unix_server("{sock_path.as_posix()}")
set c to ipc.unix_connect("{sock_path.as_posix()}", 5.0)
set a to srv.accept(5.0)
c.send("ipc-hello")
show a.receive(1024)
a.close()
c.close()
srv.close()

set p to ipc.pipe()
p.write("pipe-payload")
p.close_write()
show p.read(1024)
show p.read(1024)
p.close()

set shm to ipc.shm_create("{shm_name}", 256)
shm.write_i64(0, 123456789)
show shm.read_i64(0)
shm.write_text(16, "shared-ok")
show shm.read_text(16, 9)

try
    shm.write_i64(254, 1)
catch err
    show "shm-oob-caught"
end

shm.close()
ipc.shm_unlink("{shm_name}")
"""
    proc = _run_native(tmp_path, code, name="ipc_test", asan=True)
    assert proc.stdout.strip().splitlines() == [
        "ipc-hello",
        "pipe-payload",
        "",
        "123456789",
        "shared-ok",
        "shm-oob-caught",
    ]
    assert not sock_path.exists()


def test_atomic_i64_multithreaded_tsan(tmp_path: Path) -> None:
    code = """
import atomic
import thread

function bump(ctr as atomic_i64) -> number
    repeat 25000 times
        ctr.add(1)
    end
    return 1
end

set c to atomic.i64(0)
set t1 to thread.spawn(bump, c)
set t2 to thread.spawn(bump, c)
set t3 to thread.spawn(bump, c)
set t4 to thread.spawn(bump, c)
thread.join(t1)
thread.join(t2)
thread.join(t3)
thread.join(t4)
show c.load()
show c.compare_exchange(100000, 777)
show c.exchange(888)
show c.sub(88)
"""
    proc = _run_native(tmp_path, code, name="atomic_tsan", tsan=True)
    assert proc.stdout.strip().splitlines() == ["100000", "true", "777", "800"]


def test_gc_deferred_pressure_and_db_thread_confinement_c_harness(tmp_path: Path) -> None:
    rt_inc = ROOT / "native" / "runtime" / "include"
    srcs = [
        ROOT / "native" / "runtime" / "src" / n
        for n in ("jav_rt.c", "jav_stdlib.c", "jav_async.c", "jav_net.c", "jav_sys.c", "jav_thread.c", "jav_net_v13.c", "jav_db_ipc.c", "jav_gui.c")
    ]
    harness = tmp_path / "v13_harness.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include "jav_rt.h"

static void *db_worker(void *arg) {
    JavDB *db = (JavDB *)arg;
    jav_rt_try_push();
    JavStr *sql = jav_rt_str_from_cstr("SELECT 1");
    jav_rt_db_execute(db, sql, "h.c", 1);
    int64_t had = jav_rt_exc_has();
    jav_rt_str_release(sql);
    jav_rt_exc_clear();
    jav_rt_try_pop();
    return (void *)(intptr_t)had;
}

int main(void) {
    jav_rt_init();
    assert(jav_rt_abi_version() == 9);
    assert(jav_rt_gc_deferred() == 0);

    jav_rt_worker_enter();
    assert(jav_rt_gc_collect() == 0);
    assert(jav_rt_gc_deferred() == 1);
    jav_rt_worker_leave();

    JavStr *mem = jav_rt_str_from_cstr(":memory:");
    JavDB *db = jav_rt_sqlite_open(mem, "h.c", 1);
    jav_rt_str_release(mem);
    pthread_t th;
    void *res = NULL;
    pthread_create(&th, NULL, db_worker, db);
    pthread_join(th, &res);
    assert((intptr_t)res == 1);
    jav_rt_db_release(db);
    assert(jav_rt_live_allocs() == 0);
    jav_rt_shutdown();
    printf("V13_HARNESS_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "v13_harness"
    comp = subprocess.run(
        [
            "gcc", "-std=c11", "-O0", "-g", "-fsanitize=address", "-fno-omit-frame-pointer",
            f"-I{rt_inc}", "-pthread", "-o", str(exe), str(harness), *(str(s) for s in srcs),
            "-lm", "-lssl", "-lcrypto", "-ldl", "-lrt",
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert comp.returncode == 0, comp.stderr
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "V13_HARNESS_OK" in proc.stdout
    assert "addresssanitizer" not in proc.stderr.lower()


def test_cli_v13_help_and_version() -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            timeout=15,
        )

    assert "1.5.0" in cli("version").stdout
    for topic in ("net", "websocket", "database", "ipc", "atomic"):
        r = cli("help", topic)
        assert r.returncode == 0, f"help {topic} failed: {r.stderr}"
        assert len(r.stdout.strip()) > 20
