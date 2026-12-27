"""Tests for JAV v1.7.0 — Native Android UI, Closures, Lifecycle, Dispatch & Multi-Module."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from android import build_android_apk, detect_android_toolchain, init_android_project, inspect_apk
from native.linker import ensure_native_runtime

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_v17_android_generation_handles_callbacks_dispatch_and_thread_confinement_asan(tmp_path: Path) -> None:
    inc = ROOT / "native" / "runtime" / "include"
    src = ROOT / "native" / "runtime" / "src" / "jav_android_jni.c"
    rt_lib = ensure_native_runtime(sanitize_address=True)
    harness = tmp_path / "v17_harness.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include "jav_android.h"
#include "jav_rt.h"

static int g_releases = 0;
static int g_invokes = 0;
static int g_order[4];
static int g_ord_i = 0;

static void rel_fn(void *p) {
    (void)p;
    g_releases++;
}

static void inv_fn(void *p) {
    int *val = (int *)p;
    g_invokes++;
    if (g_ord_i < 4) g_order[g_ord_i++] = *val;
}

static int g_bg_panicked = 0;
static void *bg_worker(void *arg) {
    (void)arg;
    jav_rt_try_push();
    JavStr *s = jav_rt_str_from_cstr("illegal");
    int64_t h = jav_rt_and_ui_text(s, "bg.jav", 1);
    (void)h;
    jav_rt_str_release(s);
    if (jav_rt_exc_has()) {
        g_bg_panicked = 1;
        jav_rt_exc_clear();
    }
    jav_rt_try_pop();
    return NULL;
}

int main(void) {
    assert(jav_android_abi_version() == 5);
    jav_android_init();

    /* 1. Generation-tagged handle reuse rejects stale handles */
    int64_t h1 = jav_android_widget_alloc(JAV_AND_W_BUTTON);
    assert(h1 > 0 && jav_android_widget_is_alive(h1) == 1);
    assert(jav_android_widget_is_alive(0) == 0);
    assert(jav_android_widget_is_alive(-5) == 0);
    assert(jav_android_widget_is_alive(0x00010099LL) == 0);
    assert(jav_android_widget_destroy(h1) == 1);
    assert(jav_android_widget_is_alive(h1) == 0);
    int64_t h2 = jav_android_widget_alloc(JAV_AND_W_BUTTON);
    assert(h2 != h1); /* slot reused with incremented generation */
    assert(jav_android_widget_is_alive(h1) == 0);
    assert(jav_android_widget_is_alive(h2) == 1);

    /* 2. Callback registration, replacement, trigger, removal, auto-release on destroy */
    int tag1 = 10, tag2 = 20, tag3 = 30;
    assert(jav_android_set_widget_cb(h2, &tag1, rel_fn) == 1);
    assert(jav_android_trigger_widget_cb(h2, inv_fn) == 1);
    assert(g_invokes == 1 && g_order[0] == 10);
    /* Replacing releases old callback */
    assert(jav_android_set_widget_cb(h2, &tag2, rel_fn) == 1);
    assert(g_releases == 1);
    assert(jav_android_trigger_widget_cb(h2, inv_fn) == 1);
    assert(g_invokes == 2 && g_order[1] == 20);
    /* Removing releases current callback */
    assert(jav_android_clear_widget_cb(h2) == 1);
    assert(g_releases == 2);
    assert(jav_android_trigger_widget_cb(h2, inv_fn) == 0);
    /* Re-attach and destroy auto-releases */
    assert(jav_android_set_widget_cb(h2, &tag3, rel_fn) == 1);
    assert(jav_android_widget_destroy(h2) == 1);
    assert(g_releases == 3);
    /* Setting callback on destroyed handle fails safely */
    assert(jav_android_set_widget_cb(h2, &tag3, rel_fn) == 0);

    /* 3. UI-thread dispatch queue preserves FIFO order & cleans up on shutdown */
    int d1 = 1, d2 = 2, d3 = 3;
    assert(jav_android_enqueue_dispatch(&d1, rel_fn) == 1);
    assert(jav_android_enqueue_dispatch(&d2, rel_fn) == 1);
    assert(jav_android_enqueue_dispatch(&d3, rel_fn) == 1);
    assert(jav_android_pending_dispatch_count() == 3);
    assert(jav_android_run_next_dispatch(inv_fn) == 1);
    assert(jav_android_run_next_dispatch(inv_fn) == 1);
    assert(g_order[2] == 1 && g_order[3] == 2);
    assert(g_releases == 5); /* d1 + d2 released after invocation */
    assert(jav_android_pending_dispatch_count() == 1);

    /* 4. Background thread UI mutation is rejected with AndroidUIThreadError */
    pthread_t tid;
    assert(pthread_create(&tid, NULL, bg_worker, NULL) == 0);
    pthread_join(tid, NULL);
    assert(g_bg_panicked == 1);

    /* Shutdown releases remaining pending dispatch d3 */
    jav_android_shutdown();
    assert(g_releases == 6);
    assert(jav_android_pending_dispatch_count() == 0);

    printf("V17_ANDROID_UI_ASAN_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "v17_harness"
    comp = subprocess.run(
        [
            "gcc", "-std=c11", "-Wall", "-Wextra", "-O0", "-g",
            "-fsanitize=address", "-fno-omit-frame-pointer",
            f"-I{inc}", "-pthread", "-o", str(exe), str(harness), str(src),
            str(ROOT / "native" / "runtime" / "src" / "jav_android_hw.c"), str(rt_lib),
            "-lssl", "-lcrypto", "-lm", "-ldl",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert comp.returncode == 0, comp.stderr
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "V17_ANDROID_UI_ASAN_OK" in proc.stdout
    assert "addresssanitizer" not in proc.stderr.lower()


def test_v17_android_multimodule_ui_apk_and_cli_init(tmp_path: Path) -> None:
    proj = tmp_path / "MultiUiApp"
    init_p = _cli("android", "init", str(proj), "--name", "MultiUiApp", "--package", "com.javlang.multiui")
    assert init_p.returncode == 0, init_p.stderr
    assert (proj / "jav.toml").is_file()

    # Add real imported modules under src/
    (proj / "src" / "services").mkdir(parents=True, exist_ok=True)
    (proj / "src" / "models").mkdir(parents=True, exist_ok=True)
    (proj / "src" / "models" / "user.jav").write_text(
        'function greeting_for(name as text) -> text\n'
        '    return "Hello, " + name + "!"\n'
        'end\n',
        encoding="utf-8",
    )
    (proj / "src" / "services" / "counter.jav").write_text(
        'function next_count(c as number) -> number\n'
        '    return c + 1\n'
        'end\n',
        encoding="utf-8",
    )
    (proj / "src" / "main.jav").write_text(
        'import android\n'
        'import android_ui\n'
        'import "models/user.jav" as user\n'
        'import "services/counter.jav" as counter\n\n'
        'function main()\n'
        '    let root = android_ui.vertical(20)\n'
        '    let heading = android_ui.text(user.greeting_for("JAV v1.7"))\n'
        '    android_ui.set_style(heading, "", "#0F172A", 22)\n'
        '    let status = android_ui.text("Clicks: 0")\n'
        '    let input = android_ui.input("Your name")\n'
        '    let btn = android_ui.button("Increment")\n'
        '    let count = 0\n\n'
        '    function on_tap()\n'
        '        set count to counter.next_count(count)\n'
        '        android_ui.set_text(status, "Clicks: " + to_text(count))\n'
        '    end\n\n'
        '    function on_resumed()\n'
        '        show "Activity resumed (multi-module v1.7)"\n'
        '    end\n\n'
        '    android.on_resume(on_resumed)\n'
        '    android_ui.on_click(btn, on_tap)\n'
        '    android_ui.add(root, heading)\n'
        '    android_ui.add(root, input)\n'
        '    android_ui.add(root, status)\n'
        '    android_ui.add(root, btn)\n'
        '    android_ui.set_content(root)\n'
        '    show "Multi-module Android UI ready"\n'
        'end\n\n'
        'main()\n',
        encoding="utf-8",
    )

    tc = detect_android_toolchain()
    if not tc.can_build_apk:
        pytest.skip("Android SDK tools not installed")

    res = build_android_apk(proj)
    assert res.apk_path.is_file()
    assert res.signature_verified is True
    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert len(meta["modules"]) >= 3
    if tc.can_compile_native_arm64:
        assert res.native_so_bundled is True
        info = inspect_apk(res.apk_path)
        assert info["native_abis"] == ["arm64-v8a"]


def test_v17_android_circular_import_rejected(tmp_path: Path) -> None:
    proj = tmp_path / "CycleApp"
    init_android_project(proj, app_name="CycleApp", package_id="com.javlang.cycle")
    (proj / "src" / "a.jav").write_text('import "b.jav" as b\nfunction fa() -> number\n    return 1\nend\n', encoding="utf-8")
    (proj / "src" / "b.jav").write_text('import "a.jav" as a\nfunction fb() -> number\n    return 2\nend\n', encoding="utf-8")
    (proj / "src" / "main.jav").write_text('import "a.jav" as a\nshow a.fa()\n', encoding="utf-8")

    with pytest.raises(Exception, match="[Cc]ircular"):
        build_android_apk(proj)
