"""Direct native Android APK builder (`aapt2` -> `javac` -> `d8` -> `zipalign` -> `apksigner`).

- Zero Gradle network downloads required!
- Compiles genuine Android `classes.dex`, resources, `AndroidManifest.xml`, and signs APK.
- When Android NDK is installed, cross-compiles `arm64-v8a` `libjav_app.so` and bundles it.
- When Android NDK is absent, honestly marks `native_so_bundled=False` in build output/metadata.
- Release builds (`release=True`) strictly require user-supplied signing credentials;
  never silently uses debug signing for release builds.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from android.manifest import AndroidConfig, generate_manifest, load_android_config
from android.toolchain import AndroidToolchainReport, detect_android_toolchain


@dataclass(frozen=True)
class AndroidBuildResult:
    apk_path: Path
    metadata_path: Path
    package_id: str
    app_name: str
    version_name: str
    build_mode: str
    native_so_bundled: bool
    abis: tuple[str, ...]
    size_bytes: int
    signature_verified: bool
    warnings: tuple[str, ...]
    modules: tuple[str, ...] = ()


def _run(cmd: list[str], step: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"Android build step '{step}' failed:\n{(proc.stderr or proc.stdout).strip()}")
    return proc


def _ensure_debug_keystore(ks_path: Path, keytool: str) -> None:
    if ks_path.is_file():
        return
    ks_path.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            keytool,
            "-genkeypair",
            "-v",
            "-keystore", str(ks_path),
            "-storepass", "android",
            "-alias", "androiddebugkey",
            "-keypass", "android",
            "-keyalg", "RSA",
            "-keysize", "2048",
            "-validity", "10000",
            "-dname", "CN=JAV Debug,O=JAV Language,C=US",
        ],
        "keytool (debug keystore)",
    )


def build_android_apk(
    project_dir: Path,
    *,
    release: bool = False,
    output_apk: Path | None = None,
    keystore_path: Path | None = None,
    keystore_pass_env: str = "JAV_ANDROID_KEYSTORE_PASS",
    key_alias: str | None = None,
    toolchain: AndroidToolchainReport | None = None,
) -> AndroidBuildResult:
    """Build and sign a real installable Android `.apk` using host SDK tools."""
    tc = toolchain or detect_android_toolchain()
    if not tc.can_build_apk:
        miss = ", ".join(tc.missing_items())
        raise RuntimeError(f"Cannot build Android APK — missing required tools: {miss}")

    if release:
        ks_pass = os.environ.get(keystore_pass_env, "")
        if not keystore_path or not keystore_path.is_file() or not key_alias or not ks_pass:
            raise RuntimeError(
                "Release signing requires --keystore, --key-alias, and env var "
                f"{keystore_pass_env}. Never falling back to debug signing for release builds."
            )

    cfg: AndroidConfig = load_android_config(project_dir)
    build_dir = project_dir / "build" / "android"
    build_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    manifest_path = build_dir / "AndroidManifest.xml"
    manifest_path.write_text(generate_manifest(cfg), encoding="utf-8")

    # 1. Compile resources with aapt2
    res_dir = project_dir / "android" / "res"
    res_zip = build_dir / "res.zip"
    if res_dir.is_dir():
        _run([tc.aapt2, "compile", "--dir", str(res_dir), "-o", str(res_zip)], "aapt2 compile")  # type: ignore[list-item]

    # 2. Link resources + manifest -> unsigned APK skeleton
    unsigned_apk = build_dir / "unsigned.apk"
    if unsigned_apk.exists():
        unsigned_apk.unlink()
    link_cmd = [
        tc.aapt2, "link",
        "-I", tc.latest_android_jar,  # type: ignore[list-item]
        "--manifest", str(manifest_path),
        "-o", str(unsigned_apk),
    ]
    if res_zip.is_file():
        link_cmd.append(str(res_zip))
    _run(link_cmd, "aapt2 link")

    # 3. Compile Java bootstrap sources with javac -> classes/
    java_src_root = project_dir / "android" / "java"
    java_files = sorted(str(p) for p in java_src_root.rglob("*.java"))
    if not java_files:
        raise RuntimeError(f"No Java bootstrap sources found under '{java_src_root}'.")
    classes_dir = build_dir / "classes"
    if classes_dir.exists():
        shutil.rmtree(classes_dir)
    classes_dir.mkdir(parents=True, exist_ok=True)
    _run(
        [
            tc.javac,  # type: ignore[list-item]
            "--release", "11",
            "-cp", tc.latest_android_jar,  # type: ignore[list-item]
            "-d", str(classes_dir),
            *java_files,
        ],
        "javac bootstrap",
    )

    # 4. Dex classes with d8 -> classes.dex
    dex_dir = build_dir / "dex"
    if dex_dir.exists():
        shutil.rmtree(dex_dir)
    dex_dir.mkdir(parents=True, exist_ok=True)
    class_files = sorted(str(p) for p in classes_dir.rglob("*.class"))
    _run(
        [tc.d8, "--lib", tc.latest_android_jar, "--output", str(dex_dir), *class_files],  # type: ignore[list-item]
        "d8 dex",
    )

    # 5. Compile REAL user JAV source (`src/main.jav`) -> ARM64 AAPCS64 -> Android `libjav_app.so`
    native_so_bundled = False
    bundled_abis: list[str] = []
    if tc.can_compile_native_arm64:
        repo_root = Path(__file__).resolve().parent.parent
        rt_inc = repo_root / "native" / "runtime" / "include"
        rt_files = [
            repo_root / "native" / "runtime" / "src" / n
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
        extra_cflags: list[str] = []
        extra_ldflags: list[str] = []
        extra_bundled_sos: list[Path] = []
        openssl_bundled = False
        sqlite_bundled = False

        # Optional cross-built OpenSSL 3 for Android arm64-v8a
        ossl_dir_env = os.environ.get("JAV_ANDROID_OPENSSL_DIR", "").strip()
        if ossl_dir_env:
            od = Path(ossl_dir_env)
            libssl = od / "lib" / "libssl.so"
            libcrypto = od / "lib" / "libcrypto.so"
            if (od / "include" / "openssl" / "ssl.h").is_file() and libssl.is_file() and libcrypto.is_file():
                extra_cflags += ["-DJAV_HAS_OPENSSL=1", f"-I{od / 'include'}"]
                extra_ldflags += [f"-L{od / 'lib'}", "-lssl", "-lcrypto"]
                extra_bundled_sos += [libssl, libcrypto]
                openssl_bundled = True
            else:
                warnings.append(f"JAV_ANDROID_OPENSSL_DIR '{ossl_dir_env}' incomplete; TLS/HTTPS disabled.")
        else:
            extra_cflags.append("-DJAV_HAS_OPENSSL=0")
            warnings.append("OpenSSL 3 not bundled (set JAV_ANDROID_OPENSSL_DIR to enable native HTTPS/TLS/WSS).")

        # Optional cross-built SQLite3 for Android arm64-v8a
        sq_dir_env = os.environ.get("JAV_ANDROID_SQLITE_DIR", "").strip()
        if sq_dir_env:
            sd = Path(sq_dir_env)
            libsq = sd / "lib" / "libsqlite3.so"
            if not libsq.is_file():
                libsq = sd / "libsqlite3.so"
            if libsq.is_file():
                extra_bundled_sos.append(libsq)
                sqlite_bundled = True
            else:
                warnings.append(f"JAV_ANDROID_SQLITE_DIR '{sq_dir_env}' missing libsqlite3.so; SQLite disabled.")
        else:
            warnings.append("SQLite3 not bundled (set JAV_ANDROID_SQLITE_DIR to bundle libsqlite3.so for Android).")
        # Prefer NDK clang matching declared min_sdk
        ndk_clang = tc.ndk_clang_arm64
        if tc.ndk_root:
            bin_dir = Path(tc.ndk_root) / "toolchains" / "llvm" / "prebuilt" / "linux-x86_64" / "bin"
            exact = bin_dir / f"aarch64-linux-android{cfg.min_sdk}-clang"
            if exact.is_file():
                ndk_clang = str(exact)

        entry_jav = project_dir / cfg.entry
        jav_inputs: list[str] = []
        compiled_modules: list[str] = []
        if entry_jav.is_file():
            from native.backend.arm64_aapcs64 import Arm64AAPCS64Backend
            from native.ir import optimize_ir_module, verify_ir_module
            from native.lowering import lower_module_graph
            from native.modules import load_module_graph
            from native.ownership import insert_arc_in_module, verify_ownership

            opt_lvl = 2 if release else 1
            entry_unit, ordered_units = load_module_graph(
                entry_jav.resolve(),
                search_paths=[project_dir / "src", project_dir],
            )
            compiled_modules = [str(u.logical_name) for u in ordered_units]
            ir_mod = lower_module_graph(entry_unit, ordered_units)
            verify_ir_module(ir_mod)
            if opt_lvl > 0:
                optimize_ir_module(ir_mod, level=opt_lvl)
                verify_ir_module(ir_mod)
            insert_arc_in_module(ir_mod)
            verify_ir_module(ir_mod)
            verify_ownership(ir_mod)
            asm_text = Arm64AAPCS64Backend().emit_assembly(ir_mod, is_library=True)
            asm_path = build_dir / "jav_app_arm64.s"
            asm_path.write_text(asm_text, encoding="utf-8")
            jav_inputs.append(str(asm_path))
        else:
            warnings.append(f"Entry file '{cfg.entry}' not found; linking JNI runtime only.")

        act_cls_jni = f"{cfg.package_id.replace('.', '/')}/JavBootstrapActivity"
        so_dir = build_dir / "jniLibs" / "arm64-v8a"
        so_dir.mkdir(parents=True, exist_ok=True)
        so_out = so_dir / "libjav_app.so"
        opt_flag = "-O2" if release else "-O1"
        _run(
            [
                ndk_clang,  # type: ignore[list-item]
                "-shared",
                "-fPIC",
                "-std=c11",
                opt_flag,
                "-Wl,--no-undefined",
                f'-DJAV_ANDROID_ACTIVITY_CLASS="{act_cls_jni}"',
                f"-I{rt_inc}",
                *extra_cflags,
                *jav_inputs,
                *(str(p) for p in rt_files),
                "-o",
                str(so_out),
                *extra_ldflags,
                "-lm",
                "-llog",
                "-ldl",
            ],
            "NDK clang arm64-v8a libjav_app.so",
        )
        native_so_bundled = so_out.is_file()
        if native_so_bundled:
            bundled_abis.append("arm64-v8a")
            for dep_so in extra_bundled_sos:
                shutil.copy2(dep_so, so_dir / dep_so.name)
    else:
        openssl_bundled = False
        sqlite_bundled = False
        extra_bundled_sos = []
        warnings.append(
            "Android NDK is not installed: APK contains the verified Java bootstrap & DEX shell "
            "without native lib/arm64-v8a/libjav_app.so. Install NDK to compile native JAV code."
        )

    # 6. Inject classes.dex (and native lib/arm64-v8a/libjav_app.so if built) into APK ZIP
    dex_file = dex_dir / "classes.dex"
    if not dex_file.is_file():
        raise RuntimeError("d8 did not produce classes.dex.")
    with zipfile.ZipFile(unsigned_apk, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(dex_file, arcname="classes.dex")
        if native_so_bundled:
            so_dir = build_dir / "jniLibs" / "arm64-v8a"
            for so_path in sorted(so_dir.glob("*.so")):
                zf.write(so_path, arcname=f"lib/arm64-v8a/{so_path.name}")

    # 7. Align with zipalign
    aligned_apk = build_dir / "aligned.apk"
    if aligned_apk.exists():
        aligned_apk.unlink()
    _run([tc.zipalign, "-f", "4", str(unsigned_apk), str(aligned_apk)], "zipalign")  # type: ignore[list-item]

    # 8. Sign with apksigner (debug keystore lives in ~/.android or build dir, never committed)
    mode = "release" if release else "debug"
    final_apk = output_apk or (build_dir / f"{project_dir.name}-{mode}.apk")
    final_apk.parent.mkdir(parents=True, exist_ok=True)
    if release:
        ks = keystore_path
        alias = key_alias or ""
        ks_pass = os.environ[keystore_pass_env]
    else:
        ks = build_dir / "debug.keystore"
        _ensure_debug_keystore(ks, tc.keytool)  # type: ignore[arg-type]
        alias = "androiddebugkey"
        ks_pass = "android"

    _run(
        [
            tc.apksigner, "sign",  # type: ignore[list-item]
            "--ks", str(ks),
            "--ks-key-alias", alias,
            "--ks-pass", f"pass:{ks_pass}",
            "--key-pass", f"pass:{ks_pass}",
            "--out", str(final_apk),
            str(aligned_apk),
        ],
        "apksigner sign",
    )

    ver_proc = subprocess.run([tc.apksigner, "verify", str(final_apk)], capture_output=True, text=True, timeout=30)  # type: ignore[list-item]
    sig_ok = ver_proc.returncode == 0
    if not sig_ok:
        raise RuntimeError(f"APK signature verification failed:\n{ver_proc.stderr}")

    meta_path = final_apk.parent / f"{final_apk.name}.javandroid.json"
    meta = {
        "app_name": cfg.app_name,
        "package_id": cfg.package_id,
        "version_name": cfg.version_name,
        "version_code": cfg.version_code,
        "min_sdk": cfg.min_sdk,
        "target_sdk": cfg.target_sdk,
        "build_mode": mode,
        "native_so_bundled": native_so_bundled,
        "abis": bundled_abis,
        "modules": compiled_modules,
        "openssl_bundled": openssl_bundled,
        "sqlite_bundled": sqlite_bundled,
        "android_abi_version": 5,
        "linux_abi_version": 9,
        "signature_verified": sig_ok,
        "aab_supported": False,
        "play_store_ready": False,
        "warnings": warnings,
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return AndroidBuildResult(
        apk_path=final_apk,
        metadata_path=meta_path,
        package_id=cfg.package_id,
        app_name=cfg.app_name,
        version_name=cfg.version_name,
        build_mode=mode,
        native_so_bundled=native_so_bundled,
        abis=tuple(bundled_abis),
        size_bytes=final_apk.stat().st_size,
        signature_verified=sig_ok,
        warnings=tuple(warnings),
        modules=tuple(compiled_modules),
    )


def inspect_apk(apk_path: Path, *, toolchain: AndroidToolchainReport | None = None) -> dict[str, object]:
    """Inspect contents, native ABIs, and signature of a built `.apk`."""
    if not apk_path.is_file():
        raise FileNotFoundError(f"APK not found: {apk_path}")
    tc = toolchain or detect_android_toolchain()
    with zipfile.ZipFile(apk_path, "r") as zf:
        names = zf.namelist()
    abis = sorted({n.split("/")[1] for n in names if n.startswith("lib/") and n.endswith(".so") and len(n.split("/")) >= 3})
    sig_ok = False
    if tc.apksigner:
        p = subprocess.run([tc.apksigner, "verify", str(apk_path)], capture_output=True, text=True, timeout=30)
        sig_ok = p.returncode == 0
    return {
        "path": str(apk_path),
        "size_bytes": apk_path.stat().st_size,
        "has_manifest": "AndroidManifest.xml" in names,
        "has_dex": "classes.dex" in names,
        "native_abis": abis,
        "signature_verified": sig_ok,
        "entry_count": len(names),
    }
