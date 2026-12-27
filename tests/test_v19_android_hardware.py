"""Tests for JAV v1.9.0 — Android Hardware APIs (Permissions, Camera, Sensors, Location, Device, Notify)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from android import build_android_apk, detect_android_toolchain, init_android_project

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_v19_android_hw_handles_permissions_and_lifecycle_asan(tmp_path: Path) -> None:
    inc = ROOT / "native" / "runtime" / "include"
    hw_src = ROOT / "native" / "runtime" / "src" / "jav_android_hw.c"
    jni_src = ROOT / "native" / "runtime" / "src" / "jav_android_jni.c"
    rt_srcs = [
        ROOT / "native" / "runtime" / "src" / n
        for n in ("jav_rt.c", "jav_stdlib.c", "jav_async.c", "jav_thread.c", "jav_sys.c", "jav_gui.c")
    ]
    stubs = tmp_path / "hw_harness.c"
    stubs.write_text(
        r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "jav_android.h"
#include "jav_android_hw.h"
#include "jav_rt.h"

/* Minimal link stubs for net/db symbols referenced only by jav_rt.c */
JavSocket *jav_rt_socket_retain(JavSocket *s) { return s; }
void jav_rt_socket_release(JavSocket *s) { (void)s; }
JavWebSocket *jav_rt_ws_retain(JavWebSocket *w) { return w; }
void jav_rt_ws_release(JavWebSocket *w) { (void)w; }
JavDB *jav_rt_db_retain(JavDB *d) { return d; }
void jav_rt_db_release(JavDB *d) { (void)d; }
JavDBStmt *jav_rt_db_stmt_retain(JavDBStmt *st) { return st; }
void jav_rt_db_stmt_release(JavDBStmt *st) { (void)st; }
JavIpcPipe *jav_rt_pipe_retain(JavIpcPipe *p) { return p; }
void jav_rt_pipe_release(JavIpcPipe *p) { (void)p; }
JavShm *jav_rt_shm_retain(JavShm *s) { return s; }
void jav_rt_shm_release(JavShm *s) { (void)s; }

int main(void) {
    assert(jav_android_abi_version() == 5);
    jav_android_init();
    jav_android_hw_init();

    /* 1. Permissions: request-once guard + denied state */
    JavStr *cam_p = jav_rt_str_from_cstr("camera");
    assert(jav_rt_and_perm_is_granted(cam_p) == 0);
    assert(jav_rt_and_perm_request(cam_p, "t.jav", 1) == 1);
    assert(jav_rt_and_perm_request(cam_p, "t.jav", 2) == 0); /* no spam dialog */

    /* Camera open MUST fail with PermissionError when denied */
    jav_rt_try_push();
    JavStr *c0 = jav_rt_str_from_cstr("0");
    assert(jav_rt_and_cam_open(c0, "t.jav", 3) == 0);
    assert(jav_rt_exc_has() == 1);
    JavStr *et = jav_rt_exc_type();
    assert(et && strcmp(et->data, "PermissionError") == 0);
    jav_rt_str_release(et);
    jav_rt_exc_clear();
    jav_rt_try_pop();

    /* Grant camera -> generation-tagged open, preview, flash, close, stale rejection */
    assert(jav_android_perm_state_set("camera", JAV_PERM_GRANTED) == 1);
    int64_t ch1 = jav_rt_and_cam_open(c0, "t.jav", 4);
    assert(ch1 > 0 && jav_rt_and_cam_is_alive(ch1) == 1);
    assert(jav_rt_and_cam_start_preview(ch1, "t.jav", 5) == 1);
    assert(jav_rt_and_cam_set_flash(ch1, 1, "t.jav", 6) == 1);
    assert(jav_rt_and_cam_close(ch1) == 1);
    assert(jav_rt_and_cam_close(ch1) == 0); /* double close safe */
    int64_t ch2 = jav_rt_and_cam_open(c0, "t.jav", 7);
    assert(ch2 != ch1 && jav_rt_and_cam_is_alive(ch1) == 0 && jav_rt_and_cam_is_alive(ch2) == 1);

    /* 2. Sensors: open, start, pause deactivates, stop closes */
    JavStr *accel = jav_rt_str_from_cstr("accelerometer");
    assert(jav_rt_and_sensor_available(accel) == 1);
    int64_t sh = jav_rt_and_sensor_open(accel, "t.jav", 8);
    assert(sh > 0 && jav_rt_and_sensor_start(sh, 100, "t.jav", 9) == 1);
    assert(jav_android_sensor_active_count() == 1);
    jav_android_dispatch_lifecycle(JAV_AND_EV_PAUSE);
    assert(jav_android_sensor_active_count() == 0);
    assert(jav_rt_and_sensor_is_alive(sh) == 1);

    /* 3. Location: permission-gated */
    assert(jav_rt_and_loc_has_permission() == 0);
    jav_android_perm_state_set("coarse_location", JAV_PERM_GRANTED);
    assert(jav_rt_and_loc_has_permission() == 1);
    int64_t lh = jav_rt_and_loc_start(1000, "t.jav", 10);
    assert(lh > 0 && jav_android_loc_live_count() == 1);

    /* 4. Lifecycle STOP releases ALL sensors, cameras, and location subscriptions */
    jav_android_dispatch_lifecycle(JAV_AND_EV_STOP);
    assert(jav_android_sensor_live_count() == 0);
    assert(jav_android_cam_live_count() == 0);
    assert(jav_android_loc_live_count() == 0);

    /* 5. Notifications: denied permission raises PermissionError */
    jav_android_perm_state_set("notifications", JAV_PERM_DENIED);
    JavStr *chid = jav_rt_str_from_cstr("general");
    JavStr *ttl = jav_rt_str_from_cstr("Hello");
    JavStr *bdy = jav_rt_str_from_cstr("World");
    jav_rt_try_push();
    assert(jav_rt_and_notify_show(1, chid, ttl, bdy, "t.jav", 11) == 0);
    assert(jav_rt_exc_has() == 1);
    jav_rt_exc_clear();
    jav_rt_try_pop();

    jav_rt_str_release(bdy);
    jav_rt_str_release(ttl);
    jav_rt_str_release(chid);
    jav_rt_str_release(accel);
    jav_rt_str_release(c0);
    jav_rt_str_release(cam_p);
    jav_android_shutdown();
    printf("V19_ANDROID_HW_ASAN_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "hw_harness"
    comp = subprocess.run(
        [
            "gcc", "-std=c11", "-Wall", "-O1", "-g",
            "-fsanitize=address", "-fno-omit-frame-pointer",
            f"-I{inc}", "-pthread", "-o", str(exe), str(stubs),
            str(hw_src), str(jni_src), *(str(s) for s in rt_srcs),
            "-lm", "-ldl",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert comp.returncode == 0, comp.stderr
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "V19_ANDROID_HW_ASAN_OK" in proc.stdout
    assert "addresssanitizer" not in proc.stderr.lower()


def test_v19_android_cli_and_arm64_apk(tmp_path: Path) -> None:
    assert "android_camera" in _cli("android", "camera", "check").stdout
    assert "accelerometer" in _cli("android", "sensors", "list").stdout
    assert "android_location" in _cli("android", "location", "check").stdout
    assert _cli("android", "camera", "bogus").returncode == 1

    tc = detect_android_toolchain()
    if not tc.can_build_apk or not tc.can_compile_native_arm64:
        pytest.skip("Android SDK/NDK not installed")

    proj = tmp_path / "V19HwApp"
    init_android_project(proj, app_name="V19HwApp", package_id="com.javlang.v19hw")
    (proj / "src" / "main.jav").write_text(
        'import android\n'
        'import android_ui\n'
        'import android_permissions\n'
        'import android_device\n'
        'import android_sensors\n'
        'import android_location\n'
        'import android_camera\n'
        'import android_notify\n\n'
        'function main()\n'
        '    let root = android_ui.vertical(20)\n'
        '    let sdk = android_device.sdk()\n'
        '    let accel_ok = android_sensors.available("accelerometer")\n'
        '    let cam_ok = android_permissions.is_granted("camera")\n'
        '    let lbl = android_ui.text("v1.9 SDK=" + to_text(sdk) + " accel=" + to_text(accel_ok) + " cam=" + to_text(cam_ok))\n'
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
