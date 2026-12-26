"""Builds `libjav_rt.a` and links native object files into standalone executables."""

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
_RT_SOURCES = (_RT_SRC, _RT_STDLIB_SRC, _RT_ASYNC_SRC, _RT_NET_SRC)
_RT_BUILD_DIR = _NATIVE_ROOT / "runtime" / "build"
_RT_LIB = _RT_BUILD_DIR / "libjav_rt.a"


def ensure_native_runtime(*, debug: bool = False, sanitize_address: bool = False) -> Path:
    """Compile C11 runtime sources into cached static archive `libjav_rt*.a`."""
    gcc_bin = shutil.which("gcc") or shutil.which("cc")
    ar_bin = shutil.which("ar")
    if not gcc_bin or not ar_bin:
        raise JavLinkError(
            "Native runtime toolchain missing (requires 'gcc' or 'cc', and 'ar').",
            suggestion="Install gcc and binutils (e.g., sudo apt install gcc binutils).",
        )

    _RT_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "_asan" if sanitize_address else ("_debug" if debug else "")
    rt_lib = _RT_BUILD_DIR / f"libjav_rt{suffix}.a"

    src_mtime = max(
        *(s.stat().st_mtime for s in _RT_SOURCES),
        (_RT_INCLUDE / "jav_rt.h").stat().st_mtime,
    )
    if rt_lib.is_file() and rt_lib.stat().st_mtime >= src_mtime:
        return rt_lib

    base_flags = [
        gcc_bin,
        "-c",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-O0" if (debug or sanitize_address) else "-O2",
        *(["-g"] if (debug or sanitize_address) else []),
        *(["-fsanitize=address", "-fno-omit-frame-pointer"] if sanitize_address else []),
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


def link_executable(
    obj_path: Path,
    output_exe: Path,
    *,
    runtime_lib: Path,
    debug: bool = False,
    sanitize_address: bool = False,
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
        *(["-g"] if (debug or sanitize_address) else []),
        *(["-fsanitize=address", "-fno-omit-frame-pointer"] if sanitize_address else []),
        "-o",
        str(output_exe),
        str(obj_path),
        str(runtime_lib),
        "-lm",
        "-lssl",
        "-lcrypto",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise JavLinkError("Native linking timed out.")
    if proc.returncode != 0:
        raise JavLinkError(f"Native linking failed:\n{proc.stderr.strip()}")
    return output_exe
