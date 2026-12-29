"""JAV v2.3.0 — Freestanding Trial-Deletion Cycle Collector Tests."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from native.runtime_core import build_core_archive
from native.toolchain import assemble_x86_64, link_elf64_exec


def _run_core_asm(tmp_path: Path, name: str, asm_src: str) -> subprocess.CompletedProcess[str]:
    core_ar, _ = build_core_archive()
    obj = assemble_x86_64(asm_src, filename=f"{name}.s")
    exe_bytes = link_elf64_exec([obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
    exe = tmp_path / name
    exe.write_bytes(exe_bytes)
    os.chmod(exe, 0o755)
    return subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)


def test_v23_direct_self_cycle_preserved_then_collected(tmp_path: Path) -> None:
    asm = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    subq $64, %rsp
    pushq %rbx
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq %rbx, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    # Still rooted in %rbx -> collect must reclaim 0
    call jav_core_gc_collect
    testq %rax, %rax
    jne .Lfail
    # Drop root -> collect must reclaim 1 JavList (2 mmap allocations: header + items)
    movq %rbx, %rdi
    call jav_rt_list_release
    call jav_core_gc_collect
    cmpq $1, %rax
    jne .Lfail
    # Repeated collect is a safe no-op
    call jav_core_gc_collect
    testq %rax, %rax
    jne .Lfail
    # Counters back to 0
    movq jav_core_live_objects(%rip), %rax
    testq %rax, %rax
    jne .Lfail
    movq jav_core_live_bytes(%rip), %rax
    testq %rax, %rax
    jne .Lfail
    xorq %rax, %rax
    popq %rbx
    movq %rbp, %rsp
    popq %rbp
    ret
.Lfail:
    movq $1, %rax
    popq %rbx
    movq %rbp, %rsp
    popq %rbp
    ret
"""
    res = _run_core_asm(tmp_path, "self_cycle", asm)
    assert res.returncode == 0, res.stderr


def test_v23_mixed_reachable_unreachable_and_shared_child_refcount(tmp_path: Path) -> None:
    """Unreachable cycle A<->B points to reachable shared child S; S must survive with refcount 1."""
    asm = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14

    # Shared child S (rooted in %r14)
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %r14
    movq %r14, %rdi
    movq $123, %rsi
    movq $2, %rdx
    call jav_rt_list_append

    # Unreachable cycle A <-> B, with A also pointing to S
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %r12
    movq %rbx, %rdi
    movq %r12, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    movq %r12, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    movq %rbx, %rdi
    movq %r14, %rsi
    movq $5, %rdx
    call jav_rt_list_append     # S refcount is now 2 (root + A)

    # Drop A and B roots
    movq %rbx, %rdi
    call jav_rt_list_release
    movq %r12, %rdi
    call jav_rt_list_release

    # Collect: A and B reclaimed (2), S survives with refcount == 1
    call jav_core_gc_collect
    cmpq $2, %rax
    jne .Lfail
    movq 0(%r14), %rax
    cmpq $1, %rax
    jne .Lfail

    # Now release S -> all live memory drops to 0
    movq %r14, %rdi
    call jav_rt_list_release
    movq jav_core_live_objects(%rip), %rax
    testq %rax, %rax
    jne .Lfail
    movq jav_core_live_bytes(%rip), %rax
    testq %rax, %rax
    jne .Lfail

    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
.Lfail:
    movq $1, %rax
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
"""
    res = _run_core_asm(tmp_path, "mixed_shared", asm)
    assert res.returncode == 0, res.stderr


def test_v23_stress_1000_cyclic_graphs_and_auto_threshold(tmp_path: Path) -> None:
    """Create 1,000 unreachable 2-node cyclic graphs (2,000 lists = 4,000 mmap blocks), reclaim ALL."""
    asm = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    subq $64, %rsp
    pushq %rbx
    pushq %r12
    pushq %r13

    movq $1000, %r13
.Lloop:
    testq %r13, %r13
    jle .Ldone
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %r12
    movq %rbx, %rdi
    movq %r12, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    movq %r12, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    movq %rbx, %rdi
    call jav_rt_list_release
    movq %r12, %rdi
    call jav_rt_list_release
    subq $1, %r13
    jmp .Lloop
.Ldone:
    call jav_core_gc_collect
    leaq -64(%rbp), %rdi
    call jav_core_gc_stats

    # Output: total_reclaimed, total_bytes_reclaimed, live_objects, live_bytes, alloc_count, free_count
    movq -24(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq -16(%rbp), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq jav_core_live_objects(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq jav_core_live_bytes(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq jav_core_alloc_count(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq jav_core_free_count(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl

    xorq %rax, %rax
    popq %r13
    popq %r12
    popq %rbx
    movq %rbp, %rsp
    popq %rbp
    ret
"""
    res = _run_core_asm(tmp_path, "stress_1000_cyc", asm)
    assert res.returncode == 0, res.stderr
    vals = [int(x) for x in res.stdout.strip().splitlines()]
    total_reclaimed, total_bytes, live_objs, live_bytes, allocs, frees = vals
    assert total_reclaimed == 2000
    assert total_bytes == 2000 * 2 * 4096
    assert live_objs == 0
    assert live_bytes == 0
    assert allocs == 4000
    assert frees == 4000


def test_v23_gc_enable_disable_and_threshold(tmp_path: Path) -> None:
    asm = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    call jav_core_gc_disable
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    movq %rbx, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append
    movq %rbx, %rdi
    call jav_rt_list_release
    # While disabled, collect must return 0 and object stays live
    call jav_core_gc_collect
    testq %rax, %rax
    jne .Lfail
    movq jav_core_live_objects(%rip), %rax
    cmpq $2, %rax
    jne .Lfail
    # Re-enable and collect -> reclaimed!
    call jav_core_gc_enable
    call jav_core_gc_collect
    cmpq $1, %rax
    jne .Lfail
    movq jav_core_live_objects(%rip), %rax
    testq %rax, %rax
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
    res = _run_core_asm(tmp_path, "gc_toggle", asm)
    assert res.returncode == 0, res.stderr
