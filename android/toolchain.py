"""Android SDK, NDK, JDK, Gradle, Build-Tools & ADB toolchain detection (no auto-downloads)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


def _ver_key(name: str) -> tuple[int, ...]:
    nums = [int(p) for p in re.findall(r"\d+", name)]
    return tuple(nums) if nums else (0,)


def _find_in_dir(base: Path | None, name: str) -> str | None:
    if base is None or not base.is_dir():
        return None
    cand = base / name
    return str(cand) if cand.is_file() and os.access(cand, os.X_OK) else None


@dataclass(frozen=True)
class AndroidToolchainReport:
    """Snapshot of Android build & deployment tools discovered on the host."""

    sdk_root: str | None
    ndk_root: str | None
    ndk_version: str | None
    java_home: str | None
    java_version: str | None
    javac: str | None
    keytool: str | None
    gradle: str | None
    gradle_version: str | None
    build_tools_versions: tuple[str, ...]
    latest_build_tools_dir: str | None
    platform_versions: tuple[str, ...]
    latest_android_jar: str | None
    aapt2: str | None
    d8: str | None
    zipalign: str | None
    apksigner: str | None
    adb: str | None
    emulator: str | None
    sdkmanager: str | None
    ndk_clang_arm64: str | None
    connected_devices: tuple[str, ...] = field(default_factory=tuple)

    @property
    def can_build_apk(self) -> bool:
        """True when SDK + JDK + aapt2 + d8 + zipalign + apksigner + android.jar exist."""
        return all(
            (
                self.sdk_root,
                self.javac,
                self.keytool,
                self.aapt2,
                self.d8,
                self.zipalign,
                self.apksigner,
                self.latest_android_jar,
            )
        )

    @property
    def can_compile_native_arm64(self) -> bool:
        """True only when Android NDK provides an aarch64 Clang toolchain."""
        return bool(self.ndk_root and self.ndk_clang_arm64)

    @property
    def can_deploy_device(self) -> bool:
        return bool(self.adb and len(self.connected_devices) > 0)

    @property
    def supported_abis(self) -> tuple[str, ...]:
        if self.can_compile_native_arm64:
            return ("arm64-v8a",)
        return ()

    def missing_items(self) -> list[str]:
        miss: list[str] = []
        if not self.sdk_root:
            miss.append("Android SDK (set ANDROID_HOME or ANDROID_SDK_ROOT)")
        if not self.javac:
            miss.append("Java JDK / javac (set JAVA_HOME)")
        if not self.aapt2:
            miss.append("aapt2 (Android SDK build-tools)")
        if not self.d8:
            miss.append("d8 (Android SDK build-tools)")
        if not self.zipalign:
            miss.append("zipalign (Android SDK build-tools)")
        if not self.apksigner:
            miss.append("apksigner (Android SDK build-tools)")
        if not self.latest_android_jar:
            miss.append("Android platform android.jar (SDK platforms/)")
        if not self.ndk_root or not self.ndk_clang_arm64:
            miss.append("Android NDK + aarch64-linux-android*-clang (required to compile native libjav_app.so)")
        if not self.adb:
            miss.append("adb (Android SDK platform-tools)")
        if not self.emulator:
            miss.append("Android emulator (optional when a physical device is connected)")
        return miss


def _cmd_first_line(cmd: list[str], timeout: int = 5) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (proc.stdout or proc.stderr).strip()
        for ln in out.splitlines():
            if ln.strip():
                return ln.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _detect_sdk_root() -> Path | None:
    for env_name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_name)
        if val and Path(val).is_dir():
            return Path(val).resolve()
    for cand in (Path.home() / "Android" / "Sdk", Path("/opt/android-sdk"), Path("/usr/lib/android-sdk")):
        if cand.is_dir():
            return cand.resolve()
    return None


def _detect_ndk(sdk_root: Path | None) -> tuple[Path | None, str | None, str | None]:
    ndk_env = os.environ.get("ANDROID_NDK_HOME") or os.environ.get("ANDROID_NDK_ROOT")
    ndk_dir: Path | None = None
    ndk_ver: str | None = None
    if ndk_env and Path(ndk_env).is_dir():
        ndk_dir = Path(ndk_env).resolve()
        ndk_ver = ndk_dir.name
    elif sdk_root and (sdk_root / "ndk").is_dir():
        vers = sorted((p for p in (sdk_root / "ndk").iterdir() if p.is_dir()), key=lambda p: _ver_key(p.name))
        if vers:
            ndk_dir = vers[-1]
            ndk_ver = ndk_dir.name

    clang_path: str | None = None
    if ndk_dir:
        bin_dir = ndk_dir / "toolchains" / "llvm" / "prebuilt" / "linux-x86_64" / "bin"
        if bin_dir.is_dir():
            clangs = sorted(bin_dir.glob("aarch64-linux-android*-clang"), key=lambda p: _ver_key(p.name))
            for c in reversed(clangs):
                if c.is_file() and os.access(c, os.X_OK):
                    clang_path = str(c)
                    break
    if not clang_path:
        clang_path = shutil.which("aarch64-linux-android-clang")
    return ndk_dir, ndk_ver, clang_path


def _detect_adb_devices(adb_bin: str | None) -> tuple[str, ...]:
    if not adb_bin:
        return ()
    try:
        proc = subprocess.run([adb_bin, "devices", "-l"], capture_output=True, text=True, timeout=5)
        devs: list[str] = []
        for ln in proc.stdout.splitlines()[1:]:
            ln = ln.strip()
            if ln and " device" in ln and not ln.startswith("*"):
                devs.append(ln.split()[0])
        return tuple(devs)
    except (OSError, subprocess.SubprocessError):
        return ()


def detect_android_toolchain() -> AndroidToolchainReport:
    """Inspect host Android SDK, NDK, JDK, Gradle, build-tools & connected devices."""
    sdk_root = _detect_sdk_root()
    ndk_dir, ndk_ver, ndk_clang = _detect_ndk(sdk_root)

    java_home_env = os.environ.get("JAVA_HOME")
    java_home_path = Path(java_home_env).resolve() if java_home_env and Path(java_home_env).is_dir() else None
    javac = _find_in_dir(java_home_path / "bin" if java_home_path else None, "javac") or shutil.which("javac")
    keytool = _find_in_dir(java_home_path / "bin" if java_home_path else None, "keytool") or shutil.which("keytool")
    java_bin = _find_in_dir(java_home_path / "bin" if java_home_path else None, "java") or shutil.which("java")
    java_ver = _cmd_first_line([java_bin, "-version"]) if java_bin else None

    gradle = shutil.which("gradle")
    gradle_ver: str | None = None
    if gradle:
        try:
            gp = subprocess.run([gradle, "--version"], capture_output=True, text=True, timeout=10)
            for ln in gp.stdout.splitlines():
                if ln.startswith("Gradle "):
                    gradle_ver = ln.strip()
                    break
        except (OSError, subprocess.SubprocessError):
            pass

    bt_versions: list[str] = []
    latest_bt_dir: Path | None = None
    if sdk_root and (sdk_root / "build-tools").is_dir():
        bts = sorted((p for p in (sdk_root / "build-tools").iterdir() if p.is_dir()), key=lambda p: _ver_key(p.name))
        bt_versions = [p.name for p in bts]
        if bts:
            latest_bt_dir = bts[-1]

    plat_versions: list[str] = []
    latest_jar: str | None = None
    if sdk_root and (sdk_root / "platforms").is_dir():
        plats = sorted((p for p in (sdk_root / "platforms").iterdir() if p.is_dir()), key=lambda p: _ver_key(p.name))
        plat_versions = [p.name for p in plats]
        for p in reversed(plats):
            jar = p / "android.jar"
            if jar.is_file():
                latest_jar = str(jar)
                break

    aapt2 = _find_in_dir(latest_bt_dir, "aapt2") or shutil.which("aapt2")
    d8 = _find_in_dir(latest_bt_dir, "d8") or shutil.which("d8")
    zipalign = _find_in_dir(latest_bt_dir, "zipalign") or shutil.which("zipalign")
    apksigner = _find_in_dir(latest_bt_dir, "apksigner") or shutil.which("apksigner")
    pt_dir = sdk_root / "platform-tools" if sdk_root else None
    adb = _find_in_dir(pt_dir, "adb") or shutil.which("adb")
    emulator = _find_in_dir(sdk_root / "emulator" if sdk_root else None, "emulator") or shutil.which("emulator")
    sdkmanager = (
        _find_in_dir(sdk_root / "cmdline-tools" / "latest" / "bin" if sdk_root else None, "sdkmanager")
        or shutil.which("sdkmanager")
    )
    devices = _detect_adb_devices(adb)

    return AndroidToolchainReport(
        sdk_root=str(sdk_root) if sdk_root else None,
        ndk_root=str(ndk_dir) if ndk_dir else None,
        ndk_version=ndk_ver,
        java_home=str(java_home_path) if java_home_path else None,
        java_version=java_ver,
        javac=javac,
        keytool=keytool,
        gradle=gradle,
        gradle_version=gradle_ver,
        build_tools_versions=tuple(bt_versions),
        latest_build_tools_dir=str(latest_bt_dir) if latest_bt_dir else None,
        platform_versions=tuple(plat_versions),
        latest_android_jar=latest_jar,
        aapt2=aapt2,
        d8=d8,
        zipalign=zipalign,
        apksigner=apksigner,
        adb=adb,
        emulator=emulator,
        sdkmanager=sdkmanager,
        ndk_clang_arm64=ndk_clang,
        connected_devices=devices,
    )


def format_doctor_report(rep: AndroidToolchainReport) -> str:
    """Format human-readable `jav android doctor` output."""
    lines = [
        "JAV v1.5.0 Android Doctor:",
        f"  SDK:               {rep.sdk_root or 'MISSING'}",
        f"  Platforms:         {', '.join(rep.platform_versions) if rep.platform_versions else 'MISSING'}",
        f"  Build-tools:       {', '.join(rep.build_tools_versions) if rep.build_tools_versions else 'MISSING'}",
        f"  NDK:               {rep.ndk_root or 'MISSING (native arm64-v8a libjav_app.so disabled)'}",
        f"  NDK ARM64 Clang:   {rep.ndk_clang_arm64 or 'MISSING'}",
        f"  JDK:               {rep.java_version or 'MISSING'} ({rep.java_home or 'no JAVA_HOME'})",
        f"  Gradle:            {rep.gradle_version or 'MISSING'}",
        f"  aapt2 / d8:        {'OK' if (rep.aapt2 and rep.d8) else 'MISSING'}",
        f"  zipalign/apksign:  {'OK' if (rep.zipalign and rep.apksigner) else 'MISSING'}",
        f"  ADB:               {rep.adb or 'MISSING'}",
        f"  Connected devices: {', '.join(rep.connected_devices) if rep.connected_devices else 'none'}",
        f"  Emulator:          {rep.emulator or 'MISSING'}",
        "",
        f"  Can build APK shell:         {'YES' if rep.can_build_apk else 'NO'}",
        f"  Can compile native arm64 .so: {'YES' if rep.can_compile_native_arm64 else 'NO (install Android NDK)'}",
        f"  Can deploy to device:        {'YES' if rep.can_deploy_device else 'NO'}",
    ]
    miss = rep.missing_items()
    if miss:
        lines.append("")
        lines.append("Missing / Optional:")
        for m in miss:
            lines.append(f"  - {m}")
        if not rep.can_compile_native_arm64 and rep.sdkmanager:
            lines.append("")
            lines.append("To enable native ARM64 .so compilation manually (not auto-installed):")
            lines.append('  sdkmanager "ndk;27.2.12479018"')
    return "\n".join(lines)
