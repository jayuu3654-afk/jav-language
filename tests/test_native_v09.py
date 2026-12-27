"""Comprehensive tests for JAV v0.9.0 native ecosystem features:
- Native HTTP/HTTPS (local test server, POST JSON, headers, redirects, timeout, SSRF, CRLF)
- Cooperative async scheduler (`poll()` event loop, concurrent async HTTP, cancellation)
- Native `random` (deterministic PRNG + separate OS CSPRNG), `time` (UTC + monotonic), UTF-8 `text`
- Typed JSON literal field inference (zero annotations needed)
- ARM64 AAPCS64 assembly backend & register allocator (honest cross-toolchain check)
- Native `expect` assertions & `jav test --engine native`
- DWARF `.debug_line` verification via `readelf`
"""

from __future__ import annotations

import http.server
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from native import JavIRVerificationError, JavLinkError, TargetTriple, compile_to_native
from native.backend.register_allocation.arm64_regalloc import Arm64RegAllocResult, verify_arm64_regalloc
from native.backend.register_allocation.live_intervals import LiveInterval
from native.ir import IRFunction, IRType

ROOT = Path(__file__).resolve().parent.parent


class _LocalTestHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/hello":
            hdr_val = self.headers.get("X-Jav-Test", "none")
            body = f"hello:{hdr_val}".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/slow":
            time.sleep(0.12)
            body = b"slow-ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/loop":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/loop")
            self.end_headers()
        elif self.path == "/timeout":
            time.sleep(1.5)
            self.send_response(200)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def local_http_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _LocalTestHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# 1. Native HTTP, SSRF, CRLF, Timeout, Redirects & Concurrent Async HTTP
# ---------------------------------------------------------------------------


def test_native_http_ssrf_and_crlf_blocked_by_default(tmp_path: Path, local_http_server: str) -> None:
    source = f"""
    import http
    try
        show http.get("{local_http_server}/hello")
    catch err
        show "lo:", err contains "SSRF"
    end
    try
        show http.get("http://10.0.0.1/")
    catch err
        show "priv:", err contains "SSRF"
    end
    try
        show http.get("http://169.254.169.254/")
    catch err
        show "ll:", err contains "SSRF"
    end
    try
        show http.get("file:///etc/passwd")
    catch err
        show "scheme:", err contains "scheme"
    end
    try
        show http.get("http://example.com", {{"X-Bad": "a\\r\\nInjected: 1"}})
    catch err
        show "crlf:", err contains "CRLF"
    end
    """
    src = tmp_path / "ssrf.jav"
    exe = tmp_path / "ssrf_bin"
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, sanitize_address=True)
    env = {k: v for k, v in os.environ.items() if k != "JAV_HTTP_ALLOW_LOCALHOST"}
    env["JAV_RT_REPORT_LEAKS"] = "1"
    proc = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "live=0 " in proc.stderr
    assert proc.stdout == "lo: true\npriv: true\nll: true\nscheme: true\ncrlf: true\n"


def test_native_http_get_post_redirect_timeout_and_async_concurrency(tmp_path: Path, local_http_server: str) -> None:
    source = f"""
    import http
    import async

    # Sync GET with custom header
    set r1 to http.get("{local_http_server}/hello", {{"X-Jav-Test": "jav9"}})
    show r1.status, r1.ok, r1.body

    # Sync POST JSON
    set r2 to http.post_json("{local_http_server}/echo", {{msg: "hi", n: 7}})
    show r2.status, r2.body contains "hi"

    # Redirect loop limit
    try
        http.get("{local_http_server}/loop")
    catch err
        show "redir:", err contains "redirects"
    end

    # Timeout
    try
        http.get("{local_http_server}/timeout", {{}}, 0.2)
    catch err
        show "timeout:", err contains "timed out"
    end

    # Concurrent nonblocking async HTTP (2 x 120ms interleaved!)
    set t1 to http.get_async("{local_http_server}/slow")
    set t2 to http.get_async("{local_http_server}/slow")
    set a1 to await t1
    set a2 to await t2
    show a1.status, a1.body, a2.status, a2.body

    # Cancel an async task cleanly
    set tc to http.get_async("{local_http_server}/timeout")
    async.cancel(tc)
    show async.state(tc), async.is_done(tc)

    # Async sleep timer
    set ts to async.sleep(0.03)
    await ts
    show "timer_ok"
    """
    src = tmp_path / "http_all.jav"
    exe = tmp_path / "http_all_bin"
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, sanitize_address=True)
    env = dict(os.environ)
    env["JAV_HTTP_ALLOW_LOCALHOST"] = "1"
    env["JAV_RT_REPORT_LEAKS"] = "1"
    proc = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "live=0 " in proc.stderr
    assert "addresssanitizer" not in proc.stderr.lower()
    expected = (
        "200 true hello:jav9\n"
        "201 true\n"
        "redir: true\n"
        "timeout: true\n"
        "200 slow-ok 200 slow-ok\n"
        "4 true\n"
        "timer_ok\n"
    )
    assert proc.stdout == expected


# ---------------------------------------------------------------------------
# 2. Native `random`, `time`, UTF-8 `text` & Typed JSON Inference
# ---------------------------------------------------------------------------


def test_native_random_time_text_and_typed_json_asan(tmp_path: Path) -> None:
    source = """
    import random
    import time
    import text
    import json

    # Deterministic seeded PRNG
    random.seed(42)
    set r_a to random.randint(1, 1000)
    set r_b to random.randint(1, 1000)
    random.seed(42)
    show r_a is equal to random.randint(1, 1000), r_b is equal to random.randint(1, 1000)
    set u to random.uniform(1.0, 2.0)
    show u is at least 1.0, u is at most 2.0
    set opts to ["red", "green", "blue"]
    set picked to random.choice(opts)
    show opts contains picked
    set shuf to random.shuffle(opts)
    show length(shuf)
    set sec to random.secure_int(10, 20)
    show sec is at least 10, sec is at most 20

    # Time module (UTC + monotonic)
    set t0 to time.monotonic_ms()
    time.sleep(0.02)
    set elapsed to time.monotonic_ms() - t0
    show elapsed is at least 15.0
    show time.to_ms(2.5), time.to_sec(2500.0)
    show time.year() is at least 2026
    set ts_parsed to time.parse_utc("2026-01-01 00:00:00", "%Y-%m-%d %H:%M:%S")
    show ts_parsed is above 1700000000.0

    # UTF-8 aware text module (byte length != char length!)
    set cafe to "café"
    show text.is_valid_utf8(cafe), text.length(cafe), text.char_len(cafe)
    show text.substring(cafe, 0, 4), text.find(cafe, "é"), text.count("ababa", "ba")
    show text.starts_with("jav-lang", "jav"), text.ends_with("jav-lang", "lang")
    show text.replace("a-b-a", "a", "x")
    show text.join(text.split("1,2,3", ","), "|")

    # Typed JSON literal inference (NO manual annotations needed!)
    set obj to json.parse('{"name": "Javed", "age": 16, "active": true, "pi": 3.14, "nested": {"city": "Delhi"}}')
    show obj.name, obj.age, obj.active, obj.pi, obj.nested.city
    """
    src = tmp_path / "stdlib_v09.jav"
    exe = tmp_path / "stdlib_v09_bin"
    src.write_text(source, encoding="utf-8")
    compile_to_native(src, output_path=exe, sanitize_address=True)
    env = dict(os.environ)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    proc = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=15)
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "live=0 " in proc.stderr
    assert "addresssanitizer" not in proc.stderr.lower()
    expected = (
        "true true\n"
        "true true\n"
        "true\n"
        "3\n"
        "true true\n"
        "true\n"
        "2500.0 2.5\n"
        "true\n"
        "true\n"
        "true 5 4\n"
        "café 3 2\n"
        "true true\n"
        "x-b-x\n"
        "1|2|3\n"
        "Javed 16 true 3.14 Delhi\n"
    )
    assert proc.stdout == expected


# ---------------------------------------------------------------------------
# 3. ARM64 Backend (Partial, Honest Cross-Compile Check)
# ---------------------------------------------------------------------------


def test_arm64_asm_generation_regalloc_and_missing_toolchain(tmp_path: Path) -> None:
    fn = IRFunction(name="a64", return_type=IRType.I64)
    s0 = fn.new_slot("a", IRType.I64)
    s1 = fn.new_slot("b", IRType.I64)
    with pytest.raises(JavIRVerificationError, match="ARM64 allocator"):
        verify_arm64_regalloc(fn, Arm64RegAllocResult(slot_to_reg={s0.index: "x0"}))
    with pytest.raises(JavIRVerificationError, match="ARM64 register conflict"):
        verify_arm64_regalloc(
            fn,
            Arm64RegAllocResult(
                slot_to_reg={s0.index: "x19", s1.index: "x19"},
                intervals=[
                    LiveInterval(slot=s0.index, start=0, end=5, ir_type=IRType.I64),
                    LiveInterval(slot=s1.index, start=2, end=7, ir_type=IRType.I64),
                ],
            ),
        )

    src = tmp_path / "arm_demo.jav"
    asm_out = tmp_path / "arm_demo.s"
    src.write_text(
        """
        function add(a as number, b as number) -> number
            return a + b
        end
        show add(10, 32)
        """,
        encoding="utf-8",
    )
    arm_tgt = TargetTriple(arch="aarch64", os_name="linux", abi="aapcs64", object_format="elf64")
    res = compile_to_native(src, output_path=asm_out, target=arm_tgt, emit_asm_only=True, debug=True)
    asm_text = res.executable_path.read_text(encoding="utf-8")
    assert ".arch armv8-a" in asm_text
    assert "stp x29, x30, [sp, #-16]!" in asm_text
    assert "bl jav_rt_show_item" in asm_text
    assert ".loc 1 " in asm_text

    # Without --emit-asm on x86_64 host missing cross-assembler, fails honestly!
    with pytest.raises(JavLinkError, match="aarch64-linux-gnu-as"):
        compile_to_native(src, output_path=tmp_path / "arm_bin", target=arm_tgt)


# ---------------------------------------------------------------------------
# 4. DWARF Line Information (`readelf`), Native `jav test`, and Simple CLI
# ---------------------------------------------------------------------------


def test_dwarf_debug_line_info_verified_with_readelf(tmp_path: Path) -> None:
    src = tmp_path / "dbg_prog.jav"
    exe = tmp_path / "dbg_prog_bin"
    src.write_text(
        """
        function sq(x as number) -> number
            return x * x
        end
        show sq(9)
        """,
        encoding="utf-8",
    )
    compile_to_native(src, output_path=exe, opt_level=0, debug=True)
    out = subprocess.run(
        ["readelf", "--debug-dump=decodedline", str(exe)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "dbg_prog.jav" in out
    assert "line" in out.lower()


def test_native_expect_and_cli_v09(tmp_path: Path) -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=30,
        )

    assert "1.1.0" in cli("version").stdout
    assert "aarch64-linux-aapcs64" in cli("targets").stdout
    assert "http.get_async" in cli("help", "async").stdout

    # Native `jav test --engine native` passing + failing case
    tfile = tmp_path / "native_suite.jav"
    tfile.write_text(
        """
function double(n as number) -> number
    return n * 2
end

test "double passes"
    expect double(21) to_equal 42
    expect double(2) to_not_equal 5
    expect true to_be_true
    expect false to_be_false
    expect nothing to_be_nothing
end
""",
        encoding="utf-8",
    )
    ok = cli("test", str(tfile), "--engine", "native", "--verbose")
    assert ok.returncode == 0, ok.stderr + ok.stdout
    assert "1 passed, 0 failed" in ok.stdout

    fail_file = tmp_path / "native_fail.jav"
    fail_file.write_text(
        """
test "should fail"
    expect 2 + 2 to_equal 5
end
""",
        encoding="utf-8",
    )
    bad = cli("test", str(fail_file), "--engine", "native")
    assert bad.returncode == 1
    assert "Expected 4 to equal 5" in bad.stdout
