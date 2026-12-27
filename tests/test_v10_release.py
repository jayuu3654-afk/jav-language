"""Comprehensive JAV v1.0.0 release verification tests:
- 3-way closure scoping parity (mutable nested capture + global shadowing)
- Parameterized native `async function` (concurrent HTTP overlap, nested async, try/catch, cancel)
- Native cooperative `concurrency` module (Channel, Mutex, Semaphore) under ASan/LSan
- HTTP/1.1 chunked transfer encoding, relative redirects, redirect SSRF block, TLS verify rejection
- Async scheduler stress test (2,000 tasks under ASan/LSan, live=0)
- Optimizer differential tests (-O0, -O1, -O2) and --no-regalloc
- DWARF debug info (.debug_line + CFI unwind frames)
- ARM64 Stage A emitted instructions + honest missing-toolchain error
- Package manager hardening (corrupted jav.lock.json, symlink escape rejection)
- Short English CLI commands (`packages`, `remove`, `help packages`, `version`)
"""

from __future__ import annotations

import http.server
import os
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from compiler.errors import JavPackageError
from compiler.interpreter import Interpreter
from native import JavLinkError, TargetTriple, compile_to_native
from packages import PackageManager
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_native_asan(
    source: str,
    tmp_path: Path,
    name: str,
    *,
    extra_env: dict[str, str] | None = None,
    opt_level: int = 1,
    use_regalloc: bool = True,
) -> subprocess.CompletedProcess[str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / f"{name}.jav"
    exe = tmp_path / f"{name}_bin"
    src.write_text(source, encoding="utf-8")
    build = compile_to_native(
        src,
        output_path=exe,
        opt_level=opt_level,
        use_regalloc=use_regalloc,
        sanitize_address=True,
    )
    env = dict(os.environ)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    env["ASAN_OPTIONS"] = "detect_leaks=1"
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, f"{name} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "ERROR: AddressSanitizer" not in proc.stderr, proc.stderr
    assert "ERROR: LeakSanitizer" not in proc.stderr, proc.stderr
    assert "live=0 " in proc.stderr, f"Expected live=0 leak check in stderr, got:\n{proc.stderr}"
    return proc


# ---------------------------------------------------------------------------
# 1. Three-Way Core Language Compatibility & Closure Scoping Parity
# ---------------------------------------------------------------------------


def test_v10_three_way_closure_scoping_parity(tmp_path: Path) -> None:
    """Mutable nested closures share state identically in Interpreter, VM, and Native,
    while module-level globals remain protected from accidental shadowing writes."""
    source = """
    set global_x to 100
    function shadow_global() -> number
        set global_x to 7
        return global_x
    end
    show shadow_global(), global_x

    function make_counter(start as number)
        set count to start
        function inc() -> number
            set count to count + 1
            return count
        end
        return inc
    end
    set c to make_counter(10)
    show c(), c(), c()

    function run_shared() -> number
        set total to 0
        function add_val(v as number) -> number
            set total to total + v
            return total
        end
        function peek() -> number
            return total
        end
        show add_val(4), add_val(6), peek()
        return total
    end
    show run_shared()
    """
    i_lines: list[str] = []
    v_lines: list[str] = []
    Interpreter(output_fn=i_lines.append).run_source(source, filename="closure_parity.jav")
    VirtualMachine(output_fn=v_lines.append).run_source(source, filename="closure_parity.jav", optimize=True)
    proc = _run_native_asan(source, tmp_path, "closure_parity")

    i_out = "\n".join(i_lines) + "\n"
    v_out = "\n".join(v_lines) + "\n"
    assert i_out == "7 100\n11 12 13\n4 10 10\n10\n"
    assert v_out == i_out, f"VM diverged:\nI={i_out!r}\nV={v_out!r}"
    assert proc.stdout == i_out, f"Native diverged:\nI={i_out!r}\nN={proc.stdout!r}"


# ---------------------------------------------------------------------------
# 2. HTTP/1.1 Chunked Transfer Encoding, Relative Redirects & TLS Verify
# ---------------------------------------------------------------------------


class _V10HttpHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/chunked":
            chunks = [b"Hello ", b"Chunked ", b"JAV v1.0.0!"]
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            for idx, ch in enumerate(chunks):
                ext = b";ext=1" if idx == 0 else b""
                self.wfile.write(f"{len(ch):x}".encode("ascii") + ext + b"\r\n" + ch + b"\r\n")
            self.wfile.write(b"0\r\nX-Trailer: done\r\n\r\n")
        elif self.path == "/bad-chunk":
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"ZZZZ\r\nbad\r\n")
        elif self.path == "/redir-rel":
            self.send_response(302)
            self.send_header("Location", "/final")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
        elif self.path == "/redir-ssrf":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
        elif self.path == "/final":
            body = b"redirected-ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/slow":
            time.sleep(0.15)
            body = b"slow-done"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()


@pytest.fixture
def v10_http_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _V10HttpHandler)
    port = server.server_port
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_v10_http_chunked_redirects_and_ssrf_hop_asan(tmp_path: Path, v10_http_server: str) -> None:
    source = f"""
    import http
    set r1 to http.get("{v10_http_server}/chunked")
    show r1.status, r1.body

    set r2 to http.get("{v10_http_server}/redir-rel")
    show r2.status, r2.body

    try
        show http.get("{v10_http_server}/bad-chunk")
    catch e1
        show "bad:", e1 contains "chunked"
    end

    try
        show http.get("{v10_http_server}/redir-ssrf")
    catch e2
        show "ssrf:", e2 contains "SSRF"
    end
    """
    proc = _run_native_asan(
        source,
        tmp_path,
        "http_v10",
        extra_env={"JAV_HTTP_ALLOW_LOCALHOST": "1"},
    )
    assert proc.stdout == "200 Hello Chunked JAV v1.0.0!\n200 redirected-ok\nbad: true\nssrf: true\n"


def test_v10_tls_rejects_untrusted_self_signed_cert(tmp_path: Path) -> None:
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    gen = subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048",
            "-keyout", str(key), "-out", str(cert),
            "-days", "1", "-nodes", "-subj", "/CN=localhost",
        ],
        capture_output=True,
        text=True,
    )
    if gen.returncode != 0:
        pytest.skip("openssl cert generation unavailable")

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(cert), str(key))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _V10HttpHandler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_port
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        source = f"""
        import http
        try
            show http.get("https://127.0.0.1:{port}/final")
        catch err
            show "tls_rejected:", err contains "TLS"
        end
        """
        proc = _run_native_asan(
            source,
            tmp_path,
            "tls_reject",
            extra_env={"JAV_HTTP_ALLOW_LOCALHOST": "1"},
        )
        assert proc.stdout == "tls_rejected: true\n"
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# 3. Parameterized Native `async function` (Real Cooperative Overlap!)
# ---------------------------------------------------------------------------


def test_v10_parameterized_async_functions_and_overlap_asan(tmp_path: Path, v10_http_server: str) -> None:
    source = f"""
    import http
    import time
    import async

    async function fetch_data(url as text) -> text
        set resp to await http.get(url)
        return resp.body
    end

    async function add_async(a as number, b as number) -> number
        await async.sleep(0.01)
        return a + b
    end

    async function fail_async(msg as text) -> text
        await async.sleep(0.01)
        fail msg
        return "unreachable"
    end

    # Concurrent overlap: 3 x 150ms requests should finish well under 350ms
    set t0 to time.monotonic_ms()
    set p1 to fetch_data("{v10_http_server}/slow")
    set p2 to fetch_data("{v10_http_server}/slow")
    set p3 to fetch_data("{v10_http_server}/slow")
    let b1 as text = await p1
    let b2 as text = await p2
    let b3 as text = await p3
    set elapsed to time.monotonic_ms() - t0
    show b1, b2, b3, elapsed is below 350

    set sum_t to add_async(19, 23)
    let sum_v as number = await sum_t
    show sum_v

    try
        set bad to await fail_async("boom-async")
        show bad
    catch e
        show "caught:", e
    end

    # Cancellation
    set ct to fetch_data("{v10_http_server}/slow")
    show async.cancel(ct), async.is_cancelled(ct), async.state_name(ct)
    """
    proc = _run_native_asan(
        source,
        tmp_path,
        "param_async",
        extra_env={"JAV_HTTP_ALLOW_LOCALHOST": "1"},
    )
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "slow-done slow-done slow-done true", f"Concurrent overlap failed: {proc.stdout}"
    assert lines[1] == "42"
    assert lines[2] == "caught: boom-async"
    assert lines[3] == "true true cancelled"


# ---------------------------------------------------------------------------
# 4. Native Cooperative Concurrency (`Channel`, `Mutex`, `Semaphore`) + Stress
# ---------------------------------------------------------------------------


def test_v10_native_cooperative_concurrency_asan(tmp_path: Path) -> None:
    source = """
    import concurrency

    set ch to concurrency.channel(2)
    show concurrency.try_send(ch, 10)
    show concurrency.try_send(ch, 20)
    show concurrency.try_send(ch, 30)
    let v1 as number = await concurrency.receive(ch)
    let v2 as number = await concurrency.receive(ch)
    show v1, v2, concurrency.size(ch)
    show concurrency.close(ch), concurrency.is_closed(ch)

    set m to concurrency.mutex()
    show concurrency.is_locked(m)
    let lk as bool = await concurrency.lock(m)
    show lk, concurrency.is_locked(m)
    show concurrency.unlock(m), concurrency.is_locked(m)

    set s to concurrency.semaphore(2)
    show concurrency.available(s)
    let a1 as bool = await concurrency.acquire(s)
    let a2 as bool = await concurrency.acquire(s)
    show a1, a2, concurrency.available(s)
    show concurrency.release(s), concurrency.available(s)
    """
    proc = _run_native_asan(source, tmp_path, "concurrency_v10")
    assert proc.stdout == (
        "true\ntrue\nfalse\n"
        "10 20 0\n"
        "true true\n"
        "false\ntrue true\ntrue false\n"
        "2\ntrue true 0\ntrue 1\n"
    )


def test_v10_async_scheduler_stress_2000_tasks_asan(tmp_path: Path) -> None:
    source = """
    import async
    set i to 0
    set cancelled_count to 0
    while i < 2000
        set t to async.sleep(0.05)
        if async.cancel(t)
            set cancelled_count to cancelled_count + 1
        end
        set i to i + 1
    end
    show cancelled_count
    """
    proc = _run_native_asan(source, tmp_path, "async_stress")
    assert proc.stdout == "2000\n"


# ---------------------------------------------------------------------------
# 5. Optimizer (-O0/-O1/-O2), --no-regalloc, DWARF CFI & ARM64 Stage A
# ---------------------------------------------------------------------------


def test_v10_optimizer_levels_and_no_regalloc(tmp_path: Path) -> None:
    source = """
    function sum_to(n as number) -> number
        set s to 0
        set i to 1
        while i <= n
            set s to s + i
            set i to i + 1
        end
        return s
    end
    show sum_to(100), (2 + 3) * 4
    """
    expected = "5050 20\n"
    for lvl in (0, 1, 2):
        p = _run_native_asan(source, tmp_path / f"o{lvl}", f"opt{lvl}", opt_level=lvl, use_regalloc=True)
        assert p.stdout == expected
    p_nr = _run_native_asan(source, tmp_path / "noreg", "noreg", opt_level=1, use_regalloc=False)
    assert p_nr.stdout == expected


def test_v10_dwarf_and_cfi_frames(tmp_path: Path) -> None:
    src = tmp_path / "dbg_app.jav"
    exe = tmp_path / "dbg_app"
    src.write_text('function greet(n as text) -> text\n    return "hi " + n\nend\nshow greet("jav")\n', encoding="utf-8")
    compile_to_native(src, output_path=exe, debug=True, opt_level=0)

    line_out = subprocess.run(["readelf", "--debug-dump=decodedline", str(exe)], capture_output=True, text=True, check=True).stdout
    assert "dbg_app.jav" in line_out
    frame_out = subprocess.run(["readelf", "--debug-dump=frames", str(exe)], capture_output=True, text=True, check=True).stdout
    assert "FDE" in frame_out


def test_v10_arm64_stage_a_and_honest_error(tmp_path: Path) -> None:
    src = tmp_path / "arm_app.jav"
    asm = tmp_path / "arm_app.s"
    src.write_text(
        "function calc(a as decimal, b as decimal) -> decimal\n"
        "    if a > b\n"
        "        return -a\n"
        "    end\n"
        "    return a + b\n"
        "end\n"
        "show calc(2.5, 1.5), 7 / 2, abs_val(-9)\n",
        encoding="utf-8",
    )
    arm_tgt = TargetTriple(arch="aarch64", os_name="linux", abi="aapcs64", object_format="elf64")
    compile_to_native(src, output_path=asm, target=arm_tgt, emit_asm_only=True, debug=True)
    text = asm.read_text(encoding="utf-8")
    assert ".arch armv8-a" in text
    assert "fneg d0, d0" in text
    assert "fcmp d0, d1" in text
    assert "cneg x9, x9, lt" in text
    assert ".cfi_startproc" in text

    with pytest.raises(JavLinkError):
        compile_to_native(src, output_path=tmp_path / "arm_bin", target=arm_tgt, emit_asm_only=False)


# ---------------------------------------------------------------------------
# 6. Package Hardening & Short English CLI Commands
# ---------------------------------------------------------------------------


def test_v10_package_lockfile_corruption_and_symlink_escape(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    pm = PackageManager(proj)
    pm.init_project(name="demo")

    # Corrupted lockfile types
    pm.lockfile_path.write_text('{"lock_version": 1, "packages": {"bad": {"name": 123}}}', encoding="utf-8")
    with pytest.raises(JavPackageError):
        pm.load_lockfile()

    pm.lockfile_path.write_text("[]", encoding="utf-8")
    with pytest.raises(JavPackageError):
        pm.load_lockfile()

    # Symlink escaping package dir must be rejected
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    pkg = tmp_path / "evil_pkg"
    pkg.mkdir()
    (pkg / "jav_package.toml").write_text(
        '[package]\nname = "evil"\nversion = "1.0.0"\nentry = "main.jav"\n',
        encoding="utf-8",
    )
    (pkg / "main.jav").write_text('show "hi"\n', encoding="utf-8")
    (pkg / "escape.txt").symlink_to(outside)

    pm.lockfile_path.unlink()
    with pytest.raises(JavPackageError) as exc:
        pm.install(str(pkg))
    assert "symlink" in str(exc.value).lower()


def test_v10_short_cli_commands() -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )

    assert "2.1.0" in cli("version").stdout
    assert "jav packages" in cli("help", "packages").stdout
    assert "jav install" in cli("help", "install").stdout
    assert "jav remove" in cli("help", "remove").stdout
    assert cli("packages").returncode == 0
    assert cli("remove").returncode == 1
