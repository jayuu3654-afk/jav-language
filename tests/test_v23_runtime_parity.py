"""JAV v2.3.0 — 4-Way Parity (Interpreter / VM / Compatibility / native-core) & ELF Check."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

from native.executable import compile_to_native

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_v23_four_way_cyclic_display_and_freestanding_elf(tmp_path: Path) -> None:
    source = (
        "let xs = [1, 2]\n"
        "append with xs, xs\n"
        "show xs\n"
        "show length(xs)\n"
        "let a = []\n"
        "let b = []\n"
        "append with a, b\n"
        "append with b, a\n"
        "show a\n"
    )
    expected = [
        "[1, 2, [...]]",
        "3",
        "[[[...]]]",
    ]
    src = tmp_path / "cyc_parity.jav"
    src.write_text(source, encoding="utf-8")

    out_interp = _cli("run", str(src), "--engine", "interpreter").stdout.strip().splitlines()
    out_vm = _cli("run", str(src), "--engine", "vm").stdout.strip().splitlines()
    assert out_interp == expected
    assert out_vm == expected

    compat_bin = tmp_path / "compat_cyc"
    compile_to_native(src, output_path=compat_bin, opt_level=1, runtime_profile="compatibility")
    out_compat = subprocess.run([str(compat_bin)], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    assert out_compat == expected

    core_bin = tmp_path / "core_cyc"
    res = compile_to_native(src, output_path=core_bin, opt_level=1, runtime_profile="native-core")
    out_core = subprocess.run([str(core_bin)], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    assert out_core == expected

    # Freestanding ELF64 verification
    data = core_bin.read_bytes()
    assert data[:4] == b"\x7fELF"
    e_type, e_machine = struct.unpack_from("<HH", data, 16)
    assert e_type == 2 and e_machine == 62
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    ph_types = [struct.unpack_from("<I", data, e_phoff + i * e_phentsize)[0] for i in range(e_phnum)]
    assert 3 not in ph_types
    ldd = subprocess.run(["ldd", str(core_bin)], capture_output=True, text=True)
    assert "not a dynamic executable" in (ldd.stdout + ldd.stderr).lower()
    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["freestanding"] is True
    assert meta["toolchain_independent"] is True
    assert meta["external_tools_used"] == []
