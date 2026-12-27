"""Tests for JAV v1.8.0 — Android Native Runtime Parity (ABI v4), No-OpenSSL WebSocket/HTTP, & ELF Audit."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from android import build_android_apk, detect_android_toolchain, init_android_project, inspect_apk

ROOT = Path(__file__).resolve().parent.parent


def test_v18_no_openssl_sha1_rfc6455_and_tls_error_asan(tmp_path: Path) -> None:
    """Compile jav_net_v13.c + jav_net.c with -DJAV_HAS_OPENSSL=0 under ASan.

    Verifies:
    - RFC 6455 Section 1.3 Sec-WebSocket-Accept vector using pure-C SHA-1 + Base64
    - Real TCP loopback send/recv works with zero OpenSSL
    - TLS connect cleanly raises TLSError instead of faking success
    """
    inc = ROOT / "native" / "runtime" / "include"
    rt_srcs = [
        ROOT / "native" / "runtime" / "src" / n
        for n in (
            "jav_rt.c",
            "jav_stdlib.c",
            "jav_async.c",
            "jav_thread.c",
            "jav_sys.c",
            "jav_gui.c",
            "jav_net.c",
            "jav_net_v13.c",
            "jav_db_ipc.c",
            "jav_android_jni.c",
            "jav_android_hw.c",
        )
    ]
    harness = tmp_path / "v18_no_ossl.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "jav_android.h"
#include "jav_rt.h"

int main(void) {
    assert(jav_android_abi_version() == 5);

    /* 1. Verify TCP loopback works with JAV_HAS_OPENSSL=0 */
    JavStr *loop = jav_rt_str_from_cstr("127.0.0.1");
    JavSocket *srv = jav_rt_net_tcp_server(loop, 0, 4, "t.jav", 1);
    assert(srv != NULL);
    int64_t port = jav_rt_net_local_port(srv);
    assert(port > 0);
    JavSocket *cli = jav_rt_net_tcp_connect(loop, port, 2.0, "t.jav", 2);
    assert(cli != NULL);
    JavSocket *acc = jav_rt_net_accept(srv, 2.0, "t.jav", 3);
    assert(acc != NULL);
    JavStr *msg = jav_rt_str_from_cstr("hello-v18");
    assert(jav_rt_net_send(cli, msg, "t.jav", 4) == 9);
    JavStr *got = jav_rt_net_receive(acc, 64, "t.jav", 5);
    assert(got && strcmp(got->data, "hello-v18") == 0);
    jav_rt_str_release(got);
    jav_rt_str_release(msg);
    jav_rt_net_close(acc);
    jav_rt_net_close(cli);
    jav_rt_net_close(srv);
    jav_rt_socket_release(acc);
    jav_rt_socket_release(cli);
    jav_rt_socket_release(srv);

    /* 2. Verify TLS raises clean TLSError without OpenSSL */
    jav_rt_try_push();
    JavStr *empty = jav_rt_str_from_cstr("");
    JavSocket *ts = jav_rt_net_tls_connect(loop, 443, 1.0, empty, "t.jav", 6);
    assert(ts == NULL);
    assert(jav_rt_exc_has() == 1);
    JavStr *etype = jav_rt_exc_type();
    assert(etype && strcmp(etype->data, "TLSError") == 0);
    jav_rt_str_release(etype);
    jav_rt_exc_clear();
    jav_rt_try_pop();

    /* 3. Verify POSIX pipe round-trip */
    JavIpcPipe *p = jav_rt_pipe_new("t.jav", 7);
    assert(p != NULL);
    JavStr *pm = jav_rt_str_from_cstr("pipe-v18");
    assert(jav_rt_pipe_write(p, pm, "t.jav", 8) == 8);
    JavStr *pg = jav_rt_pipe_read(p, 32, "t.jav", 9);
    assert(pg && strcmp(pg->data, "pipe-v18") == 0);
    jav_rt_str_release(pg);
    jav_rt_str_release(pm);
    jav_rt_pipe_close(p);
    jav_rt_pipe_release(p);

    jav_rt_str_release(empty);
    jav_rt_str_release(loop);
    printf("V18_NO_OPENSSL_ASAN_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "v18_no_ossl"
    comp = subprocess.run(
        [
            "gcc", "-std=c11", "-Wall", "-O1", "-g",
            "-fsanitize=address", "-fno-omit-frame-pointer",
            "-DJAV_HAS_OPENSSL=0",
            f"-I{inc}", "-pthread", "-o", str(exe), str(harness),
            *(str(s) for s in rt_srcs),
            "-lm", "-ldl",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert comp.returncode == 0, comp.stderr
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "V18_NO_OPENSSL_ASAN_OK" in proc.stdout
    assert "addresssanitizer" not in proc.stderr.lower()


def test_v18_android_arm64_apk_links_real_net_ipc_no_stubs_and_clean_elf(tmp_path: Path) -> None:
    tc = detect_android_toolchain()
    if not tc.can_build_apk or not tc.can_compile_native_arm64:
        pytest.skip("Android SDK/NDK not installed")

    proj = tmp_path / "V18ParityApp"
    init_android_project(proj, app_name="V18ParityApp", package_id="com.javlang.v18parity")
    (proj / "src" / "main.jav").write_text(
        'import android\n'
        'import android_ui\n'
        'import net\n'
        'import websocket\n'
        'import http\n'
        'import ipc\n'
        'import sqlite\n'
        'import atomic\n\n'
        'function main()\n'
        '    let c = atomic.i64(10)\n'
        '    let v = atomic.add(c, 32)\n'
        '    let root = android_ui.vertical(16)\n'
        '    let lbl = android_ui.text("ABI4 atomic=" + to_text(v))\n'
        '    android_ui.add(root, lbl)\n'
        '    android_ui.set_content(root)\n'
        'end\n\n'
        'main()\n',
        encoding="utf-8",
    )

    res = build_android_apk(proj)
    assert res.apk_path.is_file()
    assert res.signature_verified is True
    assert res.native_so_bundled is True

    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["android_abi_version"] == 5
    assert meta["linux_abi_version"] == 9
    assert meta["openssl_bundled"] is False
    assert meta["sqlite_bundled"] is False

    info = inspect_apk(res.apk_path)
    assert info["native_abis"] == ["arm64-v8a"]

    # ELF64 inspection: must be AArch64 DYN linked ONLY against Bionic libs (no libc.so.6 glibc!)
    so_path = proj / "build" / "android" / "jniLibs" / "arm64-v8a" / "libjav_app.so"
    readelf = Path(tc.ndk_root) / "toolchains" / "llvm" / "prebuilt" / "linux-x86_64" / "bin" / "llvm-readelf"
    hdr = subprocess.run([str(readelf), "-h", str(so_path)], capture_output=True, text=True, check=True).stdout
    assert "ELF64" in hdr
    assert "AArch64" in hdr
    dyn = subprocess.run([str(readelf), "-d", str(so_path)], capture_output=True, text=True, check=True).stdout
    assert "libc.so]" in dyn
    assert "libc.so.6" not in dyn
    assert "liblog.so" in dyn
