"""Tests for JAV v2.0.0 — Custom x86-64 Assembler, ELF64 Writer, Archive & Linker."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from native.executable import compile_to_native
from native.toolchain import (
    AssemblerError,
    ArchiveError,
    ELFError,
    LinkerError,
    assemble_x86_64,
    link_elf64_exec,
    read_archive,
    read_elf64_rel,
    write_archive,
    write_elf64_rel,
)

ROOT = Path(__file__).resolve().parent.parent


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_v20_assembler_errors_and_elf_roundtrip(tmp_path: Path) -> None:
    with pytest.raises(AssemblerError, match="Unsupported x86-64 instruction"):
        assemble_x86_64(".text\n    bogus_op %rax, %rbx\n", filename="bad.s")

    with pytest.raises(AssemblerError, match="Duplicate label"):
        assemble_x86_64(".text\nfoo:\n    ret\nfoo:\n    ret\n", filename="dup.s")

    src = """
.text
.globl compute
.type compute, @function
compute:
    pushq %rbp
    movq %rsp, %rbp
    cvtsi2sdq %rdi, %xmm0
    cvtsi2sdq %rsi, %xmm1
    addsd %xmm1, %xmm0
    mulsd %xmm1, %xmm0
    movq %xmm0, %rax
    popq %rbp
    ret
"""
    obj = assemble_x86_64(src, filename="compute.s")
    raw = write_elf64_rel(obj)
    o_path = tmp_path / "compute.o"
    o_path.write_bytes(raw)

    # Independent verification with GNU readelf & objdump
    re_out = subprocess.run(["readelf", "-h", "-S", "-s", str(o_path)], capture_output=True, text=True, check=True).stdout
    assert "ELF64" in re_out
    assert "Advanced Micro Devices X86-64" in re_out
    assert "compute" in re_out

    od_out = subprocess.run(["objdump", "-d", str(o_path)], capture_output=True, text=True, check=True).stdout
    assert "cvtsi2sd" in od_out
    assert "addsd" in od_out
    assert "mulsd" in od_out

    parsed = read_elf64_rel(raw, filename="compute.o")
    assert any(s.name == "compute" for s in parsed.symbols)

    with pytest.raises(ELFError, match="magic"):
        read_elf64_rel(b"NOT_AN_ELF_FILE" * 8)


def test_v20_archive_writer_reader_and_gnu_ar_verify(tmp_path: Path) -> None:
    o1 = write_elf64_rel(assemble_x86_64(".text\n.globl a\na:\n    movq $1, %rax\n    ret\n"))
    o2 = write_elf64_rel(assemble_x86_64(".text\n.globl b\nb:\n    movq $2, %rax\n    ret\n"))
    long_name = "very_long_jav_module_object_name.o"
    ar_bytes = write_archive([("short.o", o1), (long_name, o2)])
    ar_path = tmp_path / "libjav_test.a"
    ar_path.write_bytes(ar_bytes)

    ar_t = subprocess.run(["ar", "t", str(ar_path)], capture_output=True, text=True, check=True)
    assert ar_t.stdout.strip().splitlines() == ["short.o", long_name]

    members = read_archive(ar_bytes)
    assert [m[0] for m in members] == ["short.o", long_name]

    with pytest.raises(ArchiveError, match="magic"):
        read_archive(b"not an archive")


def test_v20_custom_linker_exec_archive_and_diagnostics(tmp_path: Path) -> None:
    s_start = """
.text
.globl _start
_start:
    call helper_add
    movq %rax, %rdi
    movq $60, %rax
    syscall
"""
    s_helper = """
.text
.globl helper_add
helper_add:
    movq $19, %rax
    addq $23, %rax
    ret
"""
    o_start = assemble_x86_64(s_start, filename="start.s")
    o_helper = assemble_x86_64(s_helper, filename="helper.s")
    ar_helper = write_archive([("helper.o", write_elf64_rel(o_helper))])

    # Link directly from .o + .a archive (ZERO gcc/ld!)
    exe_bytes = link_elf64_exec([o_start], entry_symbol="_start", archives=[("libhelper.a", ar_helper)])
    exe = tmp_path / "jav_static_bin"
    exe.write_bytes(exe_bytes)
    os.chmod(exe, 0o755)
    assert subprocess.run([str(exe)]).returncode == 42

    # Duplicate symbol error
    with pytest.raises(LinkerError, match="Duplicate global symbol"):
        link_elf64_exec([o_helper, o_helper], entry_symbol="helper_add")

    # Undefined symbol error
    with pytest.raises(LinkerError, match="Undefined symbol"):
        link_elf64_exec([o_start], entry_symbol="_start")

    # Missing entry symbol error
    with pytest.raises(LinkerError, match="Entry symbol"):
        link_elf64_exec([o_helper], entry_symbol="_missing_entry")


def test_v20_end_to_end_jav_program_with_custom_toolchain(tmp_path: Path) -> None:
    src = tmp_path / "e2e.jav"
    src.write_text(
        'function fact(n as number) -> number\n'
        '    if n <= 1\n'
        '        return 1\n'
        '    end\n'
        '    return n * fact(n - 1)\n'
        'end\n'
        'show fact(6)\n'
        'show 3.5 + 1.25\n'
        'let xs = [10, 20, 30]\n'
        'show xs[1]\n',
        encoding="utf-8",
    )
    exe = tmp_path / "e2e_bin"
    res = compile_to_native(src, output_path=exe, opt_level=1, toolchain="jav")
    assert res.executable_path.is_file()
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    assert out.stdout.strip().splitlines() == ["720", "4.75", "20"]

    meta = json.loads(res.metadata_path.read_text(encoding="utf-8"))
    assert meta["toolchain_mode"] == "jav"
    assert meta["assembler"] == "jav-x86_64-assembler"
    assert meta["object_writer"] == "jav-elf64-writer"
    assert meta["toolchain_independent"] is False  # honest: runtime C still uses gcc/cc


def test_v20_toolchain_cli(tmp_path: Path) -> None:
    assert "jav-x86_64-assembler" not in _cli("toolchain", "bogus").stdout
    assert _cli("toolchain", "bogus").returncode == 1
    assert "Custom x86-64 assembler:  READY" in _cli("toolchain", "info").stdout
    assert "GNU as/ld invoked:   NO" in _cli("toolchain", "verify").stdout

    s_file = tmp_path / "tiny.s"
    s_file.write_text(".text\n.globl _start\n_start:\n    movq $7, %rdi\n    movq $60, %rax\n    syscall\n", encoding="utf-8")
    o_file = tmp_path / "tiny.o"
    bin_file = tmp_path / "tiny_bin"

    a = _cli("assemble", str(s_file), "-o", str(o_file))
    assert a.returncode == 0, a.stderr
    assert o_file.is_file()

    lk = _cli("link", str(o_file), "-o", str(bin_file))
    assert lk.returncode == 0, lk.stderr
    assert subprocess.run([str(bin_file)]).returncode == 7
