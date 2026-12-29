"""JAV v2.2.1 Stabilization Tests — Allocator Safety, Indirect Cycles, Stress & CLI."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from native.executable import compile_to_native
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


def _build_core_asm(tmp_path: Path, name: str, asm_src: str) -> Path:
    core_ar, _ = build_core_archive()
    obj = assemble_x86_64(asm_src, filename=f"{name}.s")
    exe_bytes = link_elf64_exec([obj], entry_symbol="_start", archives=[("libjav_core.a", core_ar)])
    exe = tmp_path / name
    exe.write_bytes(exe_bytes)
    os.chmod(exe, 0o755)
    return exe


def test_v221_indirect_cycle_rejection_and_dag_allowed(tmp_path: Path) -> None:
    # v2.3.0: indirect cycles are now safely supported, displayed as `[...]`, and collected
    cyc2_src = tmp_path / "cyc2.jav"
    cyc2_src.write_text(
        "let a = []\n"
        "let b = []\n"
        "append with a, b\n"
        "append with b, a\n"
        "show a\n",
        encoding="utf-8",
    )
    cyc2_bin = tmp_path / "cyc2_bin"
    compile_to_native(cyc2_src, output_path=cyc2_bin, opt_level=1, runtime_profile="native-core")
    p2 = subprocess.run([str(cyc2_bin)], capture_output=True, text=True)
    assert p2.returncode == 0, p2.stderr
    assert p2.stdout.strip() == "[[[...]]]"

    # 2-node indirect cycle via set
    cyc_set_src = tmp_path / "cyc_set.jav"
    cyc_set_src.write_text(
        "let a = []\n"
        "let b = [0]\n"
        "append with a, b\n"
        "set b[0] to a\n"
        "show a\n",
        encoding="utf-8",
    )
    cyc_set_bin = tmp_path / "cyc_set_bin"
    compile_to_native(cyc_set_src, output_path=cyc_set_bin, opt_level=1, runtime_profile="native-core")
    ps = subprocess.run([str(cyc_set_bin)], capture_output=True, text=True)
    assert ps.returncode == 0, ps.stderr
    assert ps.stdout.strip() == "[[[...]]]"

    # 3-node indirect cycle: A -> B -> C -> A
    cyc3_src = tmp_path / "cyc3.jav"
    cyc3_src.write_text(
        "let a = []\n"
        "let b = []\n"
        "let c = []\n"
        "append with a, b\n"
        "append with b, c\n"
        "append with c, a\n"
        "show a\n",
        encoding="utf-8",
    )
    cyc3_bin = tmp_path / "cyc3_bin"
    compile_to_native(cyc3_src, output_path=cyc3_bin, opt_level=1, runtime_profile="native-core")
    p3 = subprocess.run([str(cyc3_bin)], capture_output=True, text=True)
    assert p3.returncode == 0, p3.stderr
    assert p3.stdout.strip() == "[[[[...]]]]"

    # Legitimate shared non-cyclic DAG MUST succeed and match interpreter/VM
    dag_src = tmp_path / "dag.jav"
    dag_src.write_text(
        "let shared = [7, 8]\n"
        "let a = [shared]\n"
        "let b = [shared]\n"
        "let root = [a, b]\n"
        "show root\n"
        "set shared[0] to 99\n"
        "show root\n",
        encoding="utf-8",
    )
    dag_bin = tmp_path / "dag_bin"
    compile_to_native(dag_src, output_path=dag_bin, opt_level=1, runtime_profile="native-core")
    pd = subprocess.run([str(dag_bin)], capture_output=True, text=True, check=True)
    out_interp = _cli("run", str(dag_src), "--engine", "interpreter").stdout.strip().splitlines()
    out_vm = _cli("run", str(dag_src), "--engine", "vm").stdout.strip().splitlines()
    expected = ["[[[7, 8]], [[7, 8]]]", "[[[99, 8]], [[99, 8]]]"]
    assert pd.stdout.strip().splitlines() == expected
    assert out_interp == expected
    assert out_vm == expected


def test_v221_allocator_and_handle_guards(tmp_path: Path) -> None:
    cases = [
        # Direct jav_core_free double-free
        (
            "dbl_core_free",
            """
.text
.globl main
main:
    movq $64, %rdi
    call jav_core_alloc
    movq %rax, %rbx
    movq %rbx, %rdi
    call jav_core_free
    movq %rbx, %rdi
    call jav_core_free
    xorq %rax, %rax
    ret
""",
            "double release",
        ),
        # Misaligned pointer passed to jav_core_free
        (
            "misaligned_free",
            """
.text
.globl main
main:
    movq $64, %rdi
    call jav_core_alloc
    addq $8, %rax
    movq %rax, %rdi
    call jav_core_free
    xorq %rax, %rax
    ret
""",
            "invalid handle",
        ),
        # Low / null-page invalid handle passed to jav_rt_list_release
        (
            "low_handle",
            """
.text
.globl main
main:
    movq $16, %rdi
    call jav_rt_list_release
    xorq %rax, %rax
    ret
""",
            "invalid handle",
        ),
        # Zero-size allocation
        (
            "alloc_zero",
            """
.text
.globl main
main:
    xorq %rdi, %rdi
    call jav_core_alloc
    xorq %rax, %rax
    ret
""",
            "out of memory",
        ),
        # Over-256-MiB allocation
        (
            "alloc_huge",
            """
.text
.globl main
main:
    movabsq $268435457, %rdi
    call jav_core_alloc
    xorq %rax, %rax
    ret
""",
            "out of memory",
        ),
        # List capacity overflow (16,777,217 * 16 > 256 MiB)
        (
            "list_cap_overflow",
            """
.text
.globl main
main:
    movabsq $16777217, %rdi
    call jav_rt_list_new
    xorq %rax, %rax
    ret
""",
            "out of memory",
        ),
        # Empty pop
        (
            "empty_pop",
            """
.text
.globl main
main:
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rdi
    call jav_rt_list_pop
    xorq %rax, %rax
    ret
""",
            "empty list",
        ),
    ]
    for name, asm_src, expected_err in cases:
        exe = _build_core_asm(tmp_path, name, asm_src)
        proc = subprocess.run([str(exe)], capture_output=True, text=True)
        assert proc.returncode == 1, f"{name}: expected rc=1, got {proc.returncode}"
        assert expected_err in proc.stderr.lower(), f"{name}: got stderr={proc.stderr!r}"


def test_v221_stress_1000_cycles_growth_nested_and_shared(tmp_path: Path) -> None:
    asm_stress = """
.text
.globl main
main:
    pushq %rbp
    movq %rsp, %rbp
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14

    # 1,000 cycles: new -> append 10 items (2x growth 4->8->16) -> get -> set -> pop -> clear -> release
    movq $1000, %r12
.Ls1:
    testq %r12, %r12
    jle .Ls1_done
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx
    xorq %r13, %r13
.Ls1_app:
    cmpq $10, %r13
    jge .Ls1_ops
    movq %rbx, %rdi
    movq %r13, %rsi
    movq $2, %rdx
    call jav_rt_list_append
    addq $1, %r13
    jmp .Ls1_app
.Ls1_ops:
    movq %rbx, %rdi
    movq $-1, %rsi
    movq $2, %rdx
    xorq %rcx, %rcx
    xorq %r8, %r8
    call jav_rt_list_get
    cmpq $9, %rax
    jne .Lfail_val

    movq %rbx, %rdi
    movq $0, %rsi
    movq $77, %rdx
    movq $2, %rcx
    xorq %r8, %r8
    xorq %r9, %r9
    call jav_rt_list_set

    movq %rbx, %rdi
    call jav_rt_list_pop
    cmpq $9, %rax
    jne .Lfail_val

    movq %rbx, %rdi
    call jav_rt_list_clear
    movq %rbx, %rdi
    call jav_rt_list_len
    testq %rax, %rax
    jne .Lfail_val

    movq %rbx, %rdi
    call jav_rt_list_release
    subq $1, %r12
    jmp .Ls1
.Ls1_done:

    # 500 cycles: nested lists with shared child (refcount correctness)
    movq $500, %r12
.Ls2:
    testq %r12, %r12
    jle .Ls2_done
    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %rbx         # shared child (rc=1)
    movq %rbx, %rdi
    movq $42, %rsi
    movq $2, %rdx
    call jav_rt_list_append

    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %r13         # parent A (rc=1)
    movq %r13, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append # child rc=2

    movq $4, %rdi
    call jav_rt_list_new
    movq %rax, %r14         # parent B (rc=1)
    movq %r14, %rdi
    movq %rbx, %rsi
    movq $5, %rdx
    call jav_rt_list_append # child rc=3

    movq %rbx, %rdi
    call jav_rt_list_release # child rc=2
    movq %r13, %rdi
    call jav_rt_list_release # parent A freed, child rc=1
    movq %r14, %rdi
    call jav_rt_list_release # parent B freed, child freed (rc=0)

    subq $1, %r12
    jmp .Ls2
.Ls2_done:

    # Verify counters returned strictly to zero with non-zero peak
    movq jav_core_live_objects(%rip), %rax
    testq %rax, %rax
    jne .Lfail_leak
    movq jav_core_live_bytes(%rip), %rax
    testq %rax, %rax
    jne .Lfail_leak
    movq jav_core_alloc_count(%rip), %rax
    movq jav_core_free_count(%rip), %rcx
    cmpq %rcx, %rax
    jne .Lfail_leak
    movq jav_core_peak_bytes(%rip), %rax
    testq %rax, %rax
    jle .Lfail_peak
    # Print alloc_count and peak_bytes for reporting
    movq jav_core_alloc_count(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl
    movq jav_core_peak_bytes(%rip), %rdi
    movq $2, %rsi
    call jav_rt_show_item
    call jav_rt_show_nl

    xorq %rax, %rax
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
.Lfail_val:
    movq $10, %rax
    jmp .Ldone
.Lfail_leak:
    movq $11, %rax
    jmp .Ldone
.Lfail_peak:
    movq $12, %rax
.Ldone:
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    popq %rbp
    ret
"""
    exe = _build_core_asm(tmp_path, "stress_1000", asm_stress)
    proc = subprocess.run([str(exe)], capture_output=True, text=True)
    assert proc.returncode == 0, f"stress failed rc={proc.returncode} stderr={proc.stderr}"
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 2
    alloc_count = int(lines[0])
    peak_bytes = int(lines[1])
    # 1000*(list+items+grow8+grow16=4) + 500*(3*2=6) = 7000 allocations
    assert alloc_count == 7000
    assert peak_bytes >= 4096


def test_v221_cli_help_and_error_handling(tmp_path: Path) -> None:
    # Command-specific help must exit 0
    for topic, needle in (
        ("runtime", "native-core"),
        ("memory", "ABI v9"),
        ("build", "--runtime-profile"),
    ):
        res = _cli("help", topic)
        assert res.returncode == 0, f"jav help {topic} failed: {res.stderr}"
        assert needle in res.stdout

    # Runtime subcommands
    assert _cli("runtime", "info").returncode == 0
    assert _cli("runtime", "check").returncode == 0
    assert "64-slot" in _cli("runtime", "doctor").stdout
    assert "jav_core_alloc_count" in _cli("runtime", "memory").stdout
    assert _cli("runtime", "verify").returncode == 0
    assert _cli("runtime", "invalid_sub").returncode == 1

    # Missing argument & invalid profile
    assert _cli("build").returncode == 1
    src = tmp_path / "ok.jav"
    src.write_text("show 1\n", encoding="utf-8")
    bad_prof = _cli("build", str(src), "--target", "native", "--runtime-profile", "does-not-exist")
    assert bad_prof.returncode == 1
    assert "unknown runtime profile" in bad_prof.stderr.lower()


def test_v221_elf64_freestanding_headers(tmp_path: Path) -> None:
    src = tmp_path / "elf_chk.jav"
    src.write_text("let xs = [1, 2, 3]\nshow xs\n", encoding="utf-8")
    exe = tmp_path / "elf_chk_bin"
    res = compile_to_native(src, output_path=exe, opt_level=1, runtime_profile="native-core")
    data = exe.read_bytes()
    assert data[:4] == b"\x7fELF"
    e_type, e_machine = struct.unpack_from("<HH", data, 16)
    assert e_type == 2      # ET_EXEC
    assert e_machine == 62  # EM_X86_64
    e_phoff = struct.unpack_from("<Q", data, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    ph_types = [struct.unpack_from("<I", data, e_phoff + i * e_phentsize)[0] for i in range(e_phnum)]
    assert 3 not in ph_types  # No PT_INTERP (no dynamic loader)
    ldd = subprocess.run(["ldd", str(exe)], capture_output=True, text=True)
    assert "not a dynamic executable" in (ldd.stdout + ldd.stderr).lower()
    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["toolchain_independent"] is True
    assert meta["external_tools_used"] == []
