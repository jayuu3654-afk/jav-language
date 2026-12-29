"""JAV v2.3.0 — Native Cyclic Graph Operations, String Ownership & GC CLI Tests."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from native.runtime_core import build_core_archive
from native.toolchain import assemble_x86_64, link_elf64_exec

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_v23_long_10_node_cycle_and_explicit_roots(tmp_path: Path) -> None:
    """Build a 10-node ring cycle A0->A1->...->A9->A0 using explicit root register/unregister."""
    asm = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    subq $96, %rsp
    pushq %rbx
    pushq %r12
    pushq %r13

    # Allocate 10 lists into -80(%rbp) .. -8(%rbp)
    xorq %r12, %r12
.Lmk:
    cmpq $10, %r12
    jge .Llink
    movq $4, %rdi
    call jav_rt_list_new
    movq %r12, %rcx
    shlq $3, %rcx
    leaq -80(%rbp), %rdx
    addq %rcx, %rdx
    movq %rax, 0(%rdx)
    addq $1, %r12
    jmp .Lmk

.Llink:
    xorq %r12, %r12
.Llk:
    cmpq $9, %r12
    jge .Lclose_ring
    movq %r12, %rcx
    shlq $3, %rcx
    leaq -80(%rbp), %rdx
    addq %rcx, %rdx
    movq 0(%rdx), %rdi
    movq 8(%rdx), %rsi
    movq $5, %rdx
    call jav_rt_list_append
    addq $1, %r12
    jmp .Llk

.Lclose_ring:
    movq -8(%rbp), %rdi
    movq -80(%rbp), %rsi
    movq $5, %rdx
    call jav_rt_list_append

    # Extra explicit root on A0
    movq -80(%rbp), %rdi
    call jav_core_root_register

    # Release the 10 local slots; A0 still holds explicit root -> entire ring survives!
    xorq %r12, %r12
.Ldrop:
    cmpq $10, %r12
    jge .Lchk_alive
    movq %r12, %rcx
    shlq $3, %rcx
    leaq -80(%rbp), %rdx
    addq %rcx, %rdx
    movq 0(%rdx), %rdi
    call jav_rt_list_release
    addq $1, %r12
    jmp .Ldrop

.Lchk_alive:
    call jav_core_gc_collect
    testq %rax, %rax
    jne .Lfail

    # Unregister explicit root on A0 -> entire 10-node ring is collected!
    movq -80(%rbp), %rdi
    call jav_core_root_unregister
    call jav_core_gc_collect
    cmpq $10, %rax
    jne .Lfail
    movq jav_core_live_objects(%rip), %rax
    testq %rax, %rax
    jne .Lfail
    movq jav_core_live_bytes(%rip), %rax
    testq %rax, %rax
    jne .Lfail

    xorq %rax, %rax
    popq %r13
    popq %r12
    popq %rbx
    movq %rbp, %rsp
    popq %rbp
    ret
.Lfail:
    movq $1, %rax
    popq %r13
    popq %r12
    popq %rbx
    movq %rbp, %rsp
    popq %rbp
    ret
"""
    core_ar, _ = build_core_archive()
    obj = assemble_x86_64(asm, filename="ring10.s")
    exe_bytes = link_elf64_exec([obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
    exe = tmp_path / "ring10"
    exe.write_bytes(exe_bytes)
    os.chmod(exe, 0o755)
    res = subprocess.run([str(exe)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_v23_string_ownership_inside_cyclic_list(tmp_path: Path) -> None:
    """Verify dynamic JavStr refcount is decremented when cyclic list containing it is reclaimed."""
    asm = """
.rodata
.Ls:
    .byte 104, 105
.data
.p2align 3
.Lstr_obj:
    .quad 1             # dynamic refcount = 1 (owned by test)
    .quad 2             # len = 2
    .quad .Ls
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    # Append dynamic string (rc -> 2)
    movq %rbx, %rdi
    leaq .Lstr_obj(%rip), %rsi
    movq $4, %rdx
    call jav_rt_list_append
    # Append self-cycle
    movq %rbx, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    # Release list root and collect
    movq %rbx, %rdi
    call jav_rt_list_release
    call jav_core_gc_collect
    cmpq $1, %rax
    jne .Lfail
    # String refcount MUST have returned to 1
    leaq .Lstr_obj(%rip), %rdx
    movq 0(%rdx), %rax
    cmpq $1, %rax
    jne .Lfail
    xorq %rax, %rax
    popq %rbx
    popq %rbp
    ret
.Lfail:
    movq $1, %rax
    popq %rbx
    popq %rbp
    ret
"""
    core_ar, _ = build_core_archive()
    obj = assemble_x86_64(asm, filename="cyc_str.s")
    exe_bytes = link_elf64_exec([obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
    exe = tmp_path / "cyc_str"
    exe.write_bytes(exe_bytes)
    os.chmod(exe, 0o755)
    res = subprocess.run([str(exe)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_v23_runtime_gc_cli_and_help() -> None:
    assert _cli("help", "gc").returncode == 0
    assert "trial-deletion" in _cli("help", "gc").stdout
    assert _cli("runtime", "gc").returncode == 0
    assert "Bacon-Rajan" in _cli("runtime", "gc").stdout
    stats = _cli("runtime", "gc", "stats")
    assert stats.returncode == 0, stats.stderr
    assert "reclaimed objs:  2" in stats.stdout
    assert "live after gc:   0" in stats.stdout
    assert "libc/gcc/as/ld used: NO" in stats.stdout
    col = _cli("runtime", "gc", "collect")
    assert col.returncode == 0, col.stderr
    assert "reclaimed objs:  2" in col.stdout
    assert _cli("runtime", "gc", "bogus").returncode == 1
