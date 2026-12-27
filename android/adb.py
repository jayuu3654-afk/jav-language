"""Safe ADB device listing, APK install, launch & logcat access."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from android.toolchain import detect_android_toolchain


@dataclass(frozen=True)
class AdbDevice:
    serial: str
    state: str
    model: str = ""
    api: str = ""
    abi: str = ""


def _require_adb() -> str:
    tc = detect_android_toolchain()
    if not tc.adb:
        raise RuntimeError("ADB not found. Install Android SDK platform-tools or set ANDROID_HOME.")
    return tc.adb


def list_devices() -> list[AdbDevice]:
    adb = _require_adb()
    proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=10)
    out: list[AdbDevice] = []
    for ln in proc.stdout.splitlines()[1:]:
        ln = ln.strip()
        if not ln:
            continue
        parts = ln.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = api = abi = ""
        if state == "device":
            p = subprocess.run(
                [adb, "-s", serial, "shell", "getprop ro.product.model; getprop ro.build.version.sdk; getprop ro.product.cpu.abi"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            vals = [v.strip() for v in p.stdout.splitlines()]
            if len(vals) >= 3:
                model, api, abi = vals[0], vals[1], vals[2]
        out.append(AdbDevice(serial=serial, state=state, model=model, api=api, abi=abi))
    return out


def install_apk(apk_path: Path, *, serial: str | None = None) -> subprocess.CompletedProcess[str]:
    adb = _require_adb()
    if not apk_path.is_file():
        raise FileNotFoundError(f"APK not found: {apk_path}")
    cmd = [adb, *(["-s", serial] if serial else []), "install", "-r", str(apk_path)]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def launch_app(package_id: str, *, serial: str | None = None) -> subprocess.CompletedProcess[str]:
    adb = _require_adb()
    component = f"{package_id}/{package_id}.JavBootstrapActivity"
    cmd = [adb, *(["-s", serial] if serial else []), "shell", "am", "start", "-n", component]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30)


def read_logcat(*, lines: int = 80, serial: str | None = None) -> str:
    adb = _require_adb()
    cmd = [adb, *(["-s", serial] if serial else []), "logcat", "-d", "-t", str(max(1, lines))]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    return proc.stdout
