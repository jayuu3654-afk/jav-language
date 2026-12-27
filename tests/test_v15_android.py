"""Comprehensive JAV v1.5.0 Android tests:
- Toolchain detection (`info`/`check`/`doctor`, accurate NDK status)
- Manifest validation & generation (zero auto-requested permissions)
- Project scaffolding (`jav init MyApp --platform android`) & clean
- Real APK build + `apksigner verify` + ZIP/DEX inspection using host Android SDK 36.1.0 + JDK 21
- Strict release signing rejection (never silently uses debug keystore)
- Host-compiled C unit test of `jav_android_jni.c` lifecycle & widget handles under ASan/LSan
- ARM64 backend code generation check (`--arch arm64`)
- Simple English CLI (`jav help android`, invalid subcommand, `jav android devices`)
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from android import (
    AndroidConfig,
    build_android_apk,
    clean_android_project,
    detect_android_toolchain,
    format_doctor_report,
    generate_manifest,
    init_android_project,
    inspect_apk,
    validate_package_id,
)
from native.executable import compile_to_native
from native.target import TargetTriple

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd or ROOT),
        timeout=120,
    )


def test_android_toolchain_detection_and_doctor() -> None:
    rep = detect_android_toolchain()
    assert rep.sdk_root is not None
    assert rep.javac is not None
    assert rep.aapt2 is not None
    assert rep.d8 is not None
    assert rep.zipalign is not None
    assert rep.apksigner is not None
    assert rep.latest_android_jar is not None
    assert rep.can_build_apk is True
    doc = format_doctor_report(rep)
    assert "JAV v1.5.0 Android Doctor" in doc
    assert "Can build APK shell:         YES" in doc
    if not rep.can_compile_native_arm64:
        assert "NDK" in doc
        assert "sdkmanager" in doc


def test_android_manifest_validation_and_explicit_permissions() -> None:
    assert validate_package_id("com.example.myjavapp") == "com.example.myjavapp"
    for bad in ("", "myapp", "123.bad", "com..app"):
        with pytest.raises(ValueError):
            validate_package_id(bad)

    cfg = AndroidConfig(app_name="JAV Demo", package_id="com.example.javdemo")
    xml = generate_manifest(cfg)
    assert 'package="com.example.javdemo"' in xml
    assert "uses-permission" not in xml  # zero auto-requested permissions!
    assert 'android:exported="true"' in xml

    cfg_p = AndroidConfig(
        app_name="JAV Cam",
        package_id="com.example.javcam",
        permissions=("internet", "camera", "notifications"),
        orientation="portrait",
        min_sdk=26,
        target_sdk=35,
    )
    xml_p = generate_manifest(cfg_p)
    assert "android.permission.INTERNET" in xml_p
    assert "android.permission.CAMERA" in xml_p
    assert "android.permission.POST_NOTIFICATIONS" in xml_p
    assert 'android:screenOrientation="portrait"' in xml_p

    with pytest.raises(ValueError):
        AndroidConfig(app_name="Bad", package_id="com.x.y", min_sdk=35, target_sdk=24).validate()
    with pytest.raises(ValueError):
        AndroidConfig(app_name="Bad", package_id="com.x.y", permissions=("steal_data",)).validate()


def test_android_init_real_apk_build_inspect_release_guard_and_clean(tmp_path: Path) -> None:
    proj = tmp_path / "MyAndroidApp"
    manifest = init_android_project(proj, app_name="MyAndroidApp", package_id="com.example.myjav")
    assert manifest.is_file()
    assert (proj / "src" / "main.jav").is_file()
    assert (proj / "android" / "AndroidManifest.xml").is_file()
    assert (proj / "android" / "java" / "com" / "example" / "myjav" / "JavBootstrapActivity.java").is_file()

    # Release build MUST refuse to silently use debug signing
    with pytest.raises(RuntimeError, match="Release signing requires"):
        build_android_apk(proj, release=True)

    # Real debug APK build via host aapt2 -> javac -> d8 -> zipalign -> apksigner
    res = build_android_apk(proj)
    assert res.apk_path.is_file()
    assert res.size_bytes > 1000
    assert res.signature_verified is True
    assert res.package_id == "com.example.myjav"
    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["signature_verified"] is True
    assert meta["aab_supported"] is False
    assert meta["play_store_ready"] is False

    info = inspect_apk(res.apk_path)
    assert info["has_manifest"] is True
    assert info["has_dex"] is True
    assert info["signature_verified"] is True
    if detect_android_toolchain().can_compile_native_arm64:
        assert res.native_so_bundled is True
        assert info["native_abis"] == ["arm64-v8a"]

    assert clean_android_project(proj) is True
    assert not (proj / "build" / "android").exists()


def test_android_jni_lifecycle_and_widget_handles_c_asan(tmp_path: Path) -> None:
    inc = ROOT / "native" / "runtime" / "include"
    src = ROOT / "native" / "runtime" / "src" / "jav_android_jni.c"
    harness = tmp_path / "and_harness.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <stdio.h>
#include "jav_android.h"

static int g_order[8];
static int g_idx = 0;

static void cb(int ev, void *ctx) {
    (void)ctx;
    if (g_idx < 8) g_order[g_idx++] = ev;
}

int main(void) {
    assert(jav_android_abi_version() == 5);
    assert(jav_android_init() == 1);
    assert(jav_android_init() == 0); /* duplicate init guarded */
    assert(jav_android_is_initialized() == 1);

    for (int e = JAV_AND_EV_CREATE; e <= JAV_AND_EV_DESTROY; e++) {
        assert(jav_android_set_lifecycle_cb(e, cb, NULL) == 1);
    }
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_CREATE) == 1);
    assert(jav_android_lifecycle_state() == JAV_AND_STATE_CREATED);
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_START) == 1);
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_RESUME) == 1);
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_PAUSE) == 1);
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_STOP) == 1);
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_RESTART) == 1);
    assert(jav_android_dispatch_lifecycle(JAV_AND_EV_DESTROY) == 1);
    assert(jav_android_lifecycle_state() == JAV_AND_STATE_DESTROYED);
    assert(g_idx == 7);
    assert(g_order[0] == JAV_AND_EV_CREATE && g_order[6] == JAV_AND_EV_DESTROY);

    int64_t w1 = jav_android_widget_alloc(JAV_AND_W_BUTTON);
    int64_t w2 = jav_android_widget_alloc(JAV_AND_W_TEXT);
    assert(jav_android_widget_alloc(999) == 0);
    assert(jav_android_live_widget_count() == 2);
    assert(jav_android_widget_is_alive(w1) == 1);
    assert(jav_android_widget_kind(w1) == JAV_AND_W_BUTTON);
    assert(jav_android_widget_destroy(w1) == 1);
    assert(jav_android_widget_destroy(w1) == 0); /* double destroy safe */
    assert(jav_android_widget_is_alive(w1) == 0);
    assert(jav_android_live_widget_count() == 1);
    assert(jav_android_widget_destroy(w2) == 1);
    assert(jav_android_live_widget_count() == 0);

    jav_android_shutdown();
    assert(jav_android_is_initialized() == 0);
    printf("ANDROID_JNI_HARNESS_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    from native.linker import ensure_native_runtime

    rt_lib = ensure_native_runtime(sanitize_address=True)
    exe = tmp_path / "and_harness"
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
    assert "ANDROID_JNI_HARNESS_OK" in proc.stdout
    assert "addresssanitizer" not in proc.stderr.lower()


def test_android_arm64_codegen_and_cli(tmp_path: Path) -> None:
    src = tmp_path / "arm_hello.jav"
    asm_out = tmp_path / "arm_hello.s"
    src.write_text('show "hello arm64 android"\n', encoding="utf-8")
    res = compile_to_native(
        src,
        output_path=asm_out,
        opt_level=0,
        emit_asm_only=True,
        target=TargetTriple(arch="aarch64", os_name="linux", abi="aapcs64", object_format="elf64"),
    )
    assert res.executable_path.is_file()
    assert "jav_rt_show_item" in asm_out.read_text(encoding="utf-8")

    h = _cli("help", "android")
    assert h.returncode == 0
    assert "jav android doctor" in h.stdout
    assert _cli("android", "bogus_cmd").returncode == 1

    doc = _cli("android", "doctor")
    assert doc.returncode == 0
    assert "Can build APK shell:" in doc.stdout

    chk = _cli("android", "check")
    assert chk.returncode == 0

    proj = tmp_path / "CliApp"
    init_p = _cli("init", str(proj), "--platform", "android", "--package", "com.example.cliapp")
    assert init_p.returncode == 0, init_p.stderr
    assert (proj / "jav.toml").is_file()

    bld = _cli("android", "build", str(proj))
    assert bld.returncode == 0, bld.stderr
    assert "signature_valid:   True" in bld.stdout

    apk_path = proj / "build" / "android" / "CliApp-debug.apk"
    ins = _cli("android", "inspect", str(apk_path))
    assert ins.returncode == 0
    assert "has_dex: True" in ins.stdout

    cln = _cli("android", "clean", str(proj))
    assert cln.returncode == 0

    devs = _cli("android", "devices")
    assert devs.returncode == 0
