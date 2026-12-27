"""Tests for JAV v2.1.0 — Freestanding Native Core Runtime (zero GCC, GNU as/ld, or libc)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from native.executable import compile_to_native
from native.runtime_core import build_core_archive
from native.toolchain import read_archive

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_v21_core_archive_builds_without_gnu_tools(tmp_path: Path) -> None:
    ar_bytes, ar_path = build_core_archive(tmp_path / "libjav_core.a")
    assert ar_path is not None and ar_path.is_file()
    members = read_archive(ar_bytes)
    assert [m[0] for m in members] == ["jav_core_x86_64.o"]

    ar_t = subprocess.run(["ar", "t", str(ar_path)], capture_output=True, text=True, check=True)
    assert ar_t.stdout.strip() == "jav_core_x86_64.o"


def test_v21_freestanding_jav_executable_end_to_end(tmp_path: Path) -> None:
    src = tmp_path / "freestanding.jav"
    src.write_text(
        'function fact(n as number) -> number\n'
        '    if n <= 1\n'
        '        return 1\n'
        '    end\n'
        '    return n * fact(n - 1)\n'
        'end\n'
        'show "Hello freestanding JAV!"\n'
        'show fact(6)\n'
        'show 0 - 42\n'
        'show true\n'
        'show false\n',
        encoding="utf-8",
    )
    exe = tmp_path / "freestanding_bin"
    res = compile_to_native(src, output_path=exe, opt_level=1, runtime_profile="native-core")
    assert res.executable_path.is_file()
    assert res.size_bytes <= 16384

    # Must execute directly on Linux kernel with zero libc / dynamic loader
    proc = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    assert proc.stdout.strip().splitlines() == [
        "Hello freestanding JAV!",
        "720",
        "-42",
        "true",
        "false",
    ]

    # Confirm static binary (no PT_INTERP / no libc.so.6)
    ldd = subprocess.run(["ldd", str(exe)], capture_output=True, text=True)
    assert "not a dynamic executable" in (ldd.stdout + ldd.stderr).lower()

    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["runtime_profile"] == "native-core"
    assert meta["runtime_abi"] == 9
    assert meta["freestanding"] is True
    assert meta["uses_libc"] is False
    assert meta["uses_gcc"] is False
    assert meta["uses_gnu_as"] is False
    assert meta["uses_gnu_ld"] is False
    assert meta["toolchain_independent"] is True
    assert meta["external_tools_used"] == []
    assert meta["external_dependencies"] == []


def test_v21_cli_runtime_profile_native_core(tmp_path: Path) -> None:
    src = tmp_path / "cli_core.jav"
    exe = tmp_path / "cli_core_bin"
    src.write_text('show "cli-native-core"\nshow 19 + 23\n', encoding="utf-8")
    bld = _cli("build", str(src), "--target", "native", "--runtime-profile", "native-core", "-o", str(exe))
    assert bld.returncode == 0, bld.stderr
    assert exe.is_file()
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    assert out.stdout.strip().splitlines() == ["cli-native-core", "42"]
