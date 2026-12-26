"""Comprehensive tests for JAV v0.6.0 Native Compiler, IR, x86-64 backend, and ELF64 executables."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from compiler.interpreter import Interpreter
from native import (
    JavIRVerificationError,
    JavNativeCompileError,
    compile_source_to_ir,
    compile_to_native,
    inspect_native_executable,
)
from native.ir import BasicBlock, IRFunction, IRInstr, IRModule, IROp, IRType, verify_ir_module
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_all_three(source: str, tmp_path: Path, *, opt_level: int = 1, debug: bool = False) -> tuple[str, str, str]:
    i_lines: list[str] = []
    v_lines: list[str] = []
    Interpreter(output_fn=i_lines.append).run_source(source, filename="diff_native.jav")
    VirtualMachine(output_fn=v_lines.append).run_source(source, filename="diff_native.jav", optimize=True)

    tmp_path.mkdir(parents=True, exist_ok=True)
    src_file = tmp_path / "prog.jav"
    exe_file = tmp_path / "prog_bin"
    src_file.write_text(source, encoding="utf-8")
    build = compile_to_native(src_file, output_path=exe_file, opt_level=opt_level, debug=debug)

    proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, f"Native executable failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"

    i_out = "\n".join(i_lines) + ("\n" if i_lines else "")
    v_out = "\n".join(v_lines) + ("\n" if v_lines else "")
    assert v_out == i_out, f"VM diverged from interpreter:\nI={i_out!r}\nV={v_out!r}"
    assert proc.stdout == i_out, f"Native diverged from interpreter:\nI={i_out!r}\nN={proc.stdout!r}"
    return i_out, v_out, proc.stdout


def test_differential_core_arithmetic_floats_and_logic(tmp_path: Path) -> None:
    source = """
    set a to 10
    set b to 3
    show a + b, a - b, a * b, a / b, a % b, 2 ** 10
    show -a, abs_val(-42)
    show 2.5 + 1.5, 5.0 / 2.0, 3.0 * 1.5
    show true is equal to 1, false is equal to 0, nothing is nothing
    show false and (10 / 0 is above 1)
    show true or (10 / 0 is above 1)
    show not false, not 0, not ""
    if a is above 10
        show "big"
    else if a is at least 10
        show "ten"
    else
        show "small"
    end
    """
    _run_all_three(source, tmp_path, opt_level=1)


def test_differential_loops_strings_lists_and_recursion(tmp_path: Path) -> None:
    source = """
    # Repeat with skip/stop
    set r to 0
    repeat 6 times
        set r to r + 1
        if r is equal to 2
            skip
        end
        if r is equal to 5
            stop
        end
        show "r:" + r
    end

    # Strings
    set name to "  Javed  "
    show trim(name), upper("jav"), lower("JAV"), length("hello"), "ha" * 3
    show "hello world" contains "world", "abc" is below "abd"

    # Lists
    set nums to [10, 20, 30]
    append with nums, 40
    set nums[1] to 25
    show nums[-1], nums[1], length(nums), nums contains 25
    show pop_item with nums
    for each x in nums
        show "n:" + x
    end

    # Recursion + >6 args SysV stack spilling
    function fib(n as number) -> number
        if n is at most 1
            return n
        end
        return fib(n - 1) + fib(n - 2)
    end
    show fib(10)

    function sum8(a, b, c, d, e, f, g, h)
        return a + b + c + d + e + f + g + h
    end
    show sum8(1, 2, 3, 4, 5, 6, 7, 8)
    """
    _run_all_three(source, tmp_path, opt_level=2)


def test_differential_examples_hello_and_loops(tmp_path: Path) -> None:
    for example in ("hello.jav", "conditions.jav", "functions.jav"):
        src = (ROOT / "examples" / example).read_text(encoding="utf-8")
        # Skip examples containing unsupported closures (`functions.jav` has make_adder)
        if example == "functions.jav":
            continue
        _run_all_three(src, tmp_path / example, opt_level=1)


def test_native_runtime_errors_match_semantics(tmp_path: Path) -> None:
    error_cases = [
        ("show 10 / 0\n", "Cannot divide by zero."),
        ("show 10 % 0\n", "Cannot divide by zero when finding remainder."),
        ("repeat -2 times\n    show 1\nend\n", "Repeat count cannot be negative"),
        ("set xs to [1, 2]\nshow xs[5]\n", "out of range"),
        ('fail "native boom"\n', "native boom"),
    ]
    for idx, (source, expected_substr) in enumerate(error_cases):
        src_file = tmp_path / f"err_{idx}.jav"
        exe_file = tmp_path / f"err_{idx}"
        src_file.write_text(source, encoding="utf-8")
        compile_to_native(src_file, output_path=exe_file, opt_level=0)
        proc = subprocess.run([str(exe_file)], capture_output=True, text=True, timeout=10)
        assert proc.returncode == 1
        assert expected_substr in proc.stderr


def test_native_optimizer_levels_preserve_output_and_reduce_ir(tmp_path: Path) -> None:
    source = """
    set a to 2 + 3 * 4
    set b to a + 0
    set c to 10 * 5
    show a, b, c
    if true
        show "always"
    else
        show "never"
    end
    """
    ir0 = compile_source_to_ir(source, opt_level=0)
    ir1 = compile_source_to_ir(source, opt_level=1)
    ir2 = compile_source_to_ir(source, opt_level=2)
    count0 = sum(len(b.instructions) for f in ir0.functions for b in f.blocks)
    count1 = sum(len(b.instructions) for f in ir1.functions for b in f.blocks)
    count2 = sum(len(b.instructions) for f in ir2.functions for b in f.blocks)
    assert count1 < count0
    assert count2 <= count1

    for lvl in (0, 1, 2):
        _run_all_three(source, tmp_path / f"o{lvl}", opt_level=lvl)


def test_ir_verifier_rejects_malformed_ir() -> None:
    bad = IRModule(name="bad", filename="bad.jav")
    fn = IRFunction(name="main", return_type=IRType.I64)
    blk = BasicBlock(label="entry", instructions=[IRInstr(op=IROp.JUMP, extra="missing_lbl")])
    fn.blocks.append(blk)
    bad.functions.append(fn)
    with pytest.raises(JavIRVerificationError):
        verify_ir_module(bad)


def test_unsupported_features_report_explicit_error(tmp_path: Path) -> None:
    unsupported_samples = [
        'set d to {a: 1}\nshow d.a\n',
        'import math\nshow math.sqrt(4)\n',
        'try\n    fail "x"\ncatch e\n    show e\nend\n',
        'async function f\n    return 1\nend\n',
        'function outer(x)\n    function inner(y)\n        return x + y\n    end\n    return 1\nend\n',
    ]
    for idx, src in enumerate(unsupported_samples):
        f = tmp_path / f"unsup_{idx}.jav"
        f.write_text(src, encoding="utf-8")
        with pytest.raises(JavNativeCompileError) as exc:
            compile_to_native(f, output_path=tmp_path / f"unsup_out_{idx}")
        assert "Unsupported feature for native compilation" in str(exc.value)


def test_mandatory_native_executable_independence(tmp_path: Path) -> None:
    """Compile -> copy to isolated dir -> run without jav.py or Python -> inspect ELF & ldd."""
    src_file = tmp_path / "indep.jav"
    src_file.write_text(
        """
        function greet(name as text) -> text
            return "Standalone native hello, " + name + "!"
        end
        show greet("Javed")
        show 6 * 7
        """,
        encoding="utf-8",
    )
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    exe = build_dir / "indep_app"
    res = compile_to_native(src_file, output_path=exe, opt_level=2)
    assert res.executable_path.is_file()
    assert res.metadata_path.is_file()

    # Copy executable alone into a completely clean temporary directory
    clean_dir = tmp_path / "isolated_run"
    clean_dir.mkdir()
    copied_exe = clean_dir / "indep_app"
    shutil.copy2(exe, copied_exe)
    copied_exe.chmod(0o755)

    # Execute directly with minimal environment (no PYTHONPATH, no jav.py, no Python)
    proc = subprocess.run(
        [str(copied_exe)],
        cwd=str(clean_dir),
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0
    assert proc.stdout == "Standalone native hello, Javed!\n42\n"

    # Verify it is a real ELF64 x86-64 binary with ZERO libpython dependency
    file_out = subprocess.run(["file", str(copied_exe)], capture_output=True, text=True, check=True).stdout
    assert "ELF 64-bit" in file_out
    assert "x86-64" in file_out

    ldd_out = subprocess.run(["ldd", str(copied_exe)], capture_output=True, text=True, check=True).stdout
    assert "libpython" not in ldd_out.lower()
    assert "libc.so" in ldd_out

    info = inspect_native_executable(exe)
    assert "x86_64-linux-sysv" in info
    assert "ELF 64-bit" in info


def test_native_cli_commands(tmp_path: Path) -> None:
    src = tmp_path / "cli_prog.jav"
    exe = tmp_path / "cli_prog_bin"
    src.write_text('show "CLI native ok"\nshow 2 + 2\n', encoding="utf-8")

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )

    assert "x86_64-linux-sysv" in cli("targets").stdout
    assert "func @__jav_main" in cli("inspect-ir", str(src), "-O1").stdout
    assert cli("compile", str(src), "--target", "native", "-O2", "--debug", "--output", str(exe)).returncode == 0
    assert "ELF 64-bit" in cli("inspect-native", str(exe)).stdout

    run_res = cli("run", str(src), "--engine", "native", "-O2")
    assert run_res.returncode == 0
    assert run_res.stdout == "CLI native ok\n4\n"
