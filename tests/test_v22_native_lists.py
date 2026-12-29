"""Tests for JAV v2.2.0 — Freestanding Managed Memory, Native Lists, Cycle Guard & 4-Way Parity."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from compiler.interpreter import Interpreter
from native.executable import compile_to_native
from native.runtime_core import build_core_archive
from native.toolchain import assemble_x86_64, link_elf64_exec
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_v22_freestanding_list_operations_and_four_way_parity(tmp_path: Path) -> None:
    source = (
        'let xs = [10, 20, 30]\n'
        'append with xs, 40\n'
        'append with xs, 50\n'
        'append with xs, 60\n'
        'show xs[0]\n'
        'show xs[5]\n'
        'show xs[-1]\n'
        'set xs[1] to 99\n'
        'show xs[1]\n'
        'show length(xs)\n'
        'show xs\n'
        'let names = ["alpha", "beta"]\n'
        'show names\n'
        'let empty = []\n'
        'show length(empty)\n'
        'show empty\n'
    )
    expected = [
        "10",
        "60",
        "60",
        "99",
        "6",
        "[10, 99, 30, 40, 50, 60]",
        "['alpha', 'beta']",
        "0",
        "[]",
    ]

    # 1. Interpreter
    interp = Interpreter()
    interp_out = interp.run_source(source, filename="parity.jav")
    # Capture stdout via subprocess for exact parity with VM & native
    src_file = tmp_path / "parity.jav"
    src_file.write_text(source, encoding="utf-8")
    out_interp = _cli("run", str(src_file), "--engine", "interpreter").stdout.strip().splitlines()
    out_vm = _cli("run", str(src_file), "--engine", "vm").stdout.strip().splitlines()
    assert out_interp == expected
    assert out_vm == expected

    # 2. Compatibility native runtime
    compat_bin = tmp_path / "compat_bin"
    compile_to_native(src_file, output_path=compat_bin, opt_level=1, runtime_profile="compatibility")
    out_compat = subprocess.run([str(compat_bin)], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    assert out_compat == expected

    # 3. Freestanding native-core runtime (ZERO GCC / as / ld / libc!)
    core_bin = tmp_path / "core_bin"
    res = compile_to_native(src_file, output_path=core_bin, opt_level=1, runtime_profile="native-core")
    assert res.size_bytes <= 16384
    out_core = subprocess.run([str(core_bin)], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    assert out_core == expected

    ldd = subprocess.run(["ldd", str(core_bin)], capture_output=True, text=True)
    assert "not a dynamic executable" in (ldd.stdout + ldd.stderr).lower()

    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["freestanding"] is True
    assert meta["uses_libc"] is False
    assert meta["uses_gcc"] is False
    assert meta["uses_gnu_as"] is False
    assert meta["uses_gnu_ld"] is False
    assert meta["toolchain_independent"] is True
    assert meta["external_tools_used"] == []


def test_v22_freestanding_oob_and_cycle_rejection(tmp_path: Path) -> None:
    oob_src = tmp_path / "oob.jav"
    oob_src.write_text("let xs = [1, 2]\nshow xs[5]\n", encoding="utf-8")
    oob_bin = tmp_path / "oob_bin"
    compile_to_native(oob_src, output_path=oob_bin, opt_level=1, runtime_profile="native-core")
    oob_proc = subprocess.run([str(oob_bin)], capture_output=True, text=True)
    assert oob_proc.returncode == 1
    assert "out of bounds" in oob_proc.stderr.lower()

    # Self-cycle is now supported in v2.3.0 with cycle-aware display and cycle GC
    cyc_src = tmp_path / "cyc.jav"
    cyc_src.write_text("let xs = []\nappend with xs, xs\nshow xs\n", encoding="utf-8")
    cyc_bin = tmp_path / "cyc_bin"
    compile_to_native(cyc_src, output_path=cyc_bin, opt_level=1, runtime_profile="native-core")
    cyc_proc = subprocess.run([str(cyc_bin)], capture_output=True, text=True)
    assert cyc_proc.returncode == 0, cyc_proc.stderr
    assert cyc_proc.stdout.strip() == "[[...]]"


def test_v22_freestanding_memory_stats_zero_leaks_and_double_free_guard(tmp_path: Path) -> None:
    """Verify exact live_objects == 0 and live_bytes == 0 after list alloc/append/release cycles."""
    asm_stats = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    movq $20, %r12
.Lstress:
    testq %r12, %r12
    jle .Lstress_done
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq %rbx, %rdi
    movq $10, %rsi
    movq $2, %rdx
    call jav_rt_list_append
    movq %rbx, %rdi
    call jav_rt_list_release
    subq $1, %r12
    jmp .Lstress
.Lstress_done:
    movq jav_core_live_objects(%rip), %rax
    testq %rax, %rax
    jne .Lleak_fail
    movq jav_core_live_bytes(%rip), %rax
    testq %rax, %rax
    jne .Lleak_fail
    movq jav_core_alloc_count(%rip), %rax
    movq jav_core_free_count(%rip), %rcx
    cmpq %rcx, %rax
    jne .Lleak_fail
    xorq %rax, %rax
    popq %r12
    popq %rbx
    popq %rbp
    ret
.Lleak_fail:
    movq $99, %rax
    popq %r12
    popq %rbx
    popq %rbp
    ret
"""
    core_ar, _ = build_core_archive()
    obj = assemble_x86_64(asm_stats, filename="stress.s")
    exe_bytes = link_elf64_exec([obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
    exe = tmp_path / "stress_bin"
    exe.write_bytes(exe_bytes)
    os.chmod(exe, 0o755)
    assert subprocess.run([str(exe)]).returncode == 0

    # Double free must be caught and exit(1) with stderr diagnostic
    asm_dbl = """
.text
.globl main
main:
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq %rbx, %rdi
    call jav_rt_list_release
    movq %rbx, %rdi
    call jav_rt_list_release
    xorq %rax, %rax
    ret
"""
    dbl_obj = assemble_x86_64(asm_dbl, filename="dbl.s")
    dbl_bytes = link_elf64_exec([dbl_obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
    dbl_exe = tmp_path / "dbl_bin"
    dbl_exe.write_bytes(dbl_bytes)
    os.chmod(dbl_exe, 0o755)
    dp = subprocess.run([str(dbl_exe)], capture_output=True, text=True)
    assert dp.returncode == 1
    assert "double release" in dp.stderr.lower() or "invalid handle" in dp.stderr.lower()


def test_v22_runtime_cli() -> None:
    assert _cli("runtime", "bogus").returncode == 1
    assert "native-core" in _cli("runtime", "info").stdout
    assert "jav_core_alloc_count" in _cli("runtime", "memory").stdout
    ver = _cli("runtime", "verify")
    assert ver.returncode == 0, ver.stderr
    assert "[1, 2, 3, 4]" in ver.stdout
    assert "libc/gcc/as/ld used: NO" in ver.stdout
