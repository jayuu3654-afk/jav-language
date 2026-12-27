"""Builds `libjav_rt*.a` and links native executables, static libs, and shared libs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from native.diagnostics import JavLinkError

_NATIVE_ROOT = Path(__file__).resolve().parent.parent
_RT_INCLUDE = _NATIVE_ROOT / "runtime" / "include"
_RT_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_rt.c"
_RT_STDLIB_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_stdlib.c"
_RT_ASYNC_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_async.c"
_RT_NET_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_net.c"
_RT_SYS_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_sys.c"
_RT_THREAD_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_thread.c"
_RT_NET_V13_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_net_v13.c"
_RT_DB_IPC_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_db_ipc.c"
_RT_GUI_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_gui.c"
_RT_GUI_QT6_SRC = _NATIVE_ROOT / "runtime" / "src" / "jav_gui_qt6.cpp"
_RT_SOURCES = (
    _RT_SRC,
    _RT_STDLIB_SRC,
    _RT_ASYNC_SRC,
    _RT_NET_SRC,
    _RT_SYS_SRC,
    _RT_THREAD_SRC,
    _RT_NET_V13_SRC,
    _RT_DB_IPC_SRC,
    _RT_GUI_SRC,
)
_RT_BUILD_DIR = _NATIVE_ROOT / "runtime" / "build"


def ensure_native_runtime(
    *,
    debug: bool = False,
    sanitize_address: bool = False,
    sanitize_thread: bool = False,
    pic: bool = False,
) -> Path:
    """Compile C11 runtime sources into cached static archive `libjav_rt*.a`."""
    gcc_bin = shutil.which("gcc") or shutil.which("cc")
    ar_bin = shutil.which("ar")
    if not gcc_bin or not ar_bin:
        raise JavLinkError(
            "Native runtime toolchain missing (requires 'gcc' or 'cc', and 'ar').",
            suggestion="Install gcc and binutils (e.g., sudo apt install gcc binutils).",
        )

    _RT_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    if sanitize_thread:
        parts.append("tsan")
    elif sanitize_address:
        parts.append("asan")
    elif debug:
        parts.append("debug")
    if pic:
        parts.append("pic")
    suffix = ("_" + "_".join(parts)) if parts else ""
    rt_lib = _RT_BUILD_DIR / f"libjav_rt{suffix}.a"

    src_mtime = max(
        *(s.stat().st_mtime for s in _RT_SOURCES),
        (_RT_INCLUDE / "jav_rt.h").stat().st_mtime,
        (_RT_INCLUDE / "jav_gui.h").stat().st_mtime,
        (_RT_INCLUDE / "jav_platform.h").stat().st_mtime,
    )
    if rt_lib.is_file() and rt_lib.stat().st_mtime >= src_mtime:
        return rt_lib

    base_flags = [
        gcc_bin,
        "-c",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-pthread",
        "-O0" if (debug or sanitize_address or sanitize_thread) else "-O2",
        *(["-g"] if (debug or sanitize_address or sanitize_thread) else []),
        *(["-fPIC"] if pic else []),
        *(["-fsanitize=address", "-fno-omit-frame-pointer"] if sanitize_address else []),
        *(["-fsanitize=thread", "-fno-omit-frame-pointer"] if sanitize_thread else []),
        f"-I{_RT_INCLUDE}",
    ]
    objs: list[str] = []
    for src in _RT_SOURCES:
        obj = _RT_BUILD_DIR / f"{src.stem}{suffix}.o"
        objs.append(str(obj))
        cc_cmd = [*base_flags, "-o", str(obj), str(src)]
        try:
            proc = subprocess.run(cc_cmd, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            raise JavLinkError(f"Native runtime compilation timed out ({src.name}).")
        if proc.returncode != 0:
            raise JavLinkError(f"Failed to compile native runtime ({src.name}):\n{proc.stderr.strip()}")

    ar_cmd = [ar_bin, "rcs", str(rt_lib), *objs]
    try:
        proc = subprocess.run(ar_cmd, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise JavLinkError("Archiving libjav_rt.a timed out.")
    if proc.returncode != 0:
        raise JavLinkError(f"Failed to archive native runtime:\n{proc.stderr.strip()}")

    return rt_lib


def ensure_gui_backend() -> Path | None:
    """Compile `jav_gui_qt6.cpp` into `native/runtime/build/libjav_gui_qt6.so` if Qt6 dev headers exist."""
    gxx_bin = shutil.which("g++")
    qt_inc = Path("/usr/include/x86_64-linux-gnu/qt6")
    if not gxx_bin or not (qt_inc / "QtWidgets" / "QApplication").is_file():
        return None
    _RT_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    out_so = _RT_BUILD_DIR / "libjav_gui_qt6.so"
    src_mtime = max(_RT_GUI_QT6_SRC.stat().st_mtime, (_RT_INCLUDE / "jav_gui.h").stat().st_mtime)
    if out_so.is_file() and out_so.stat().st_mtime >= src_mtime:
        return out_so
    cmd = [
        gxx_bin,
        "-std=c++17",
        "-O2",
        "-fPIC",
        "-shared",
        "-Wall",
        "-Wextra",
        f"-I{_RT_INCLUDE}",
        f"-I{qt_inc}",
        f"-I{qt_inc / 'QtCore'}",
        f"-I{qt_inc / 'QtGui'}",
        f"-I{qt_inc / 'QtWidgets'}",
        "-o",
        str(out_so),
        str(_RT_GUI_QT6_SRC),
        "-lQt6Widgets",
        "-lQt6Gui",
        "-lQt6Core",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise JavLinkError(f"Failed to build Qt6 GUI backend (libjav_gui_qt6.so):\n{proc.stderr.strip()}")
    return out_so


def link_executable(
    obj_path: Path,
    output_exe: Path,
    *,
    runtime_lib: Path,
    debug: bool = False,
    sanitize_address: bool = False,
    sanitize_thread: bool = False,
) -> Path:
    """Link a compiled native `.o` object file and `libjav_rt.a` into an ELF64 binary."""
    gcc_bin = shutil.which("gcc") or shutil.which("cc")
    if not gcc_bin:
        raise JavLinkError(
            "System linker driver ('gcc' or 'cc') not found.",
            suggestion="Install gcc (e.g., sudo apt install gcc).",
        )

    cmd = [
        gcc_bin,
        "-pthread",
        *(["-g"] if (debug or sanitize_address or sanitize_thread) else []),
        *(["-fsanitize=address", "-fno-omit-frame-pointer"] if sanitize_address else []),
        *(["-fsanitize=thread", "-fno-omit-frame-pointer"] if sanitize_thread else []),
        "-o",
        str(output_exe),
        str(obj_path),
        str(runtime_lib),
        "-lm",
        "-lssl",
        "-lcrypto",
        "-ldl",
        "-lrt",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise JavLinkError("Native linking timed out.")
    if proc.returncode != 0:
        raise JavLinkError(f"Native linking failed:\n{proc.stderr.strip()}")
    return output_exe


def build_static_library(obj_path: Path, output_lib: Path) -> Path:
    """Archive a compiled native `.o` object file into a static `.a` library."""
    ar_bin = shutil.which("ar")
    if not ar_bin:
        raise JavLinkError("Archiver 'ar' not found.", suggestion="Install binutils.")
    if output_lib.exists():
        output_lib.unlink()
    proc = subprocess.run([ar_bin, "rcs", str(output_lib), str(obj_path)], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise JavLinkError(f"Static library creation failed:\n{proc.stderr.strip()}")
    return output_lib


def build_shared_library(
    obj_path: Path,
    output_so: Path,
    *,
    runtime_lib: Path,
    debug: bool = False,
) -> Path:
    """Link a PIC native `.o` object file and `libjav_rt_pic.a` into a shared `.so` library."""
    gcc_bin = shutil.which("gcc") or shutil.which("cc")
    if not gcc_bin:
        raise JavLinkError("System linker driver ('gcc' or 'cc') not found.")
    cmd = [
        gcc_bin,
        "-shared",
        "-fPIC",
        "-pthread",
        *(["-g"] if debug else []),
        "-o",
        str(output_so),
        str(obj_path),
        str(runtime_lib),
        "-lm",
        "-lssl",
        "-lcrypto",
        "-ldl",
        "-lrt",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise JavLinkError(f"Shared library linking failed:\n{proc.stderr.strip()}")
    return output_so
