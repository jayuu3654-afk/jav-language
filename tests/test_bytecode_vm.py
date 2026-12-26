"""Tests for JAV v0.4.0 bytecode compiler, verifier, serializer, disassembler, and VM CLI."""

from __future__ import annotations

import ast
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from bytecode import (
    BytecodeVerificationError,
    CodeObject,
    Instruction,
    OpCode,
    compile_source,
    disassemble,
    dump_jbc,
    load_jbc,
    verify_code_object,
)
from bytecode.serializer import JBC_FORMAT_VERSION, JBC_MAGIC, deserialize_bytes, serialize_bytes
from compiler.errors import JavImportError, JavRuntimeError, JavSecurityError
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_vm(source: str, *, sandbox: Path | None = None, search_paths: list[Path] | None = None) -> list[str]:
    out: list[str] = []
    vm = VirtualMachine(output_fn=out.append, sandbox_root=sandbox, search_paths=search_paths)
    vm.run_source(source, filename="vm_test.jav")
    return out


def test_compile_serialize_roundtrip_and_disassemble(tmp_path: Path) -> None:
    source = """
    let age as number = 16
    function double(x as number) -> number
        return x * 2
    end
    show double(age)
    """
    code = compile_source(source, filename="sample.jav")
    verify_code_object(code)

    dis = disassemble(code)
    assert "LOAD_CONST" in dis
    assert "DEFINE_TYPED" in dis
    assert "MAKE_FUNCTION" in dis
    assert "function double(x: number) -> number" in dis

    jbc_path = tmp_path / "sample.jbc"
    dump_jbc(code, jbc_path)
    loaded = load_jbc(jbc_path)

    out: list[str] = []
    VirtualMachine(output_fn=out.append).execute(loaded)
    assert out == ["32"]


def test_verifier_catches_invalid_bytecode() -> None:
    # Empty instruction stream
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(CodeObject(name="empty", filename="bad.jbc", constants=[], instructions=[]))

    # Invalid opcode
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(name="bad_op", filename="bad.jbc", constants=[], instructions=[Instruction(999, None)])  # type: ignore[arg-type]
        )

    # Constant index out of range
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(name="bad_const", filename="bad.jbc", constants=[], instructions=[Instruction(OpCode.LOAD_CONST, 5)])
        )

    # Jump target out of bounds
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(name="bad_jump", filename="bad.jbc", constants=[], instructions=[Instruction(OpCode.JUMP, 99)])
        )

    # Stack underflow
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(name="underflow", filename="bad.jbc", constants=[], instructions=[Instruction(OpCode.BINARY_ADD, None)])
        )

    # POP_TRY without SETUP_TRY
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(
                name="bad_try",
                filename="bad.jbc",
                constants=[],
                instructions=[Instruction(OpCode.POP_TRY, None), Instruction(OpCode.HALT, None)],
            )
        )

    # Invalid return type metadata
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(
                name="bad_ret",
                filename="bad.jbc",
                constants=[],
                instructions=[Instruction(OpCode.HALT, None)],
                return_type="unicorn",
            )
        )

    # MAKE_FUNCTION pointing to non-CodeObject constant
    with pytest.raises(BytecodeVerificationError):
        verify_code_object(
            CodeObject(
                name="bad_fn",
                filename="bad.jbc",
                constants=[42],
                instructions=[Instruction(OpCode.MAKE_FUNCTION, 0), Instruction(OpCode.HALT, None)],
            )
        )


def test_serializer_rejects_corrupted_tampered_and_wrong_version() -> None:
    code = compile_source('show "hello"')
    raw = serialize_bytes(code)

    # Truncated header
    with pytest.raises(BytecodeVerificationError):
        deserialize_bytes(raw[:10])

    # Bad magic bytes
    with pytest.raises(BytecodeVerificationError):
        deserialize_bytes(b"NOPE" + raw[4:])

    # Incompatible format version
    bad_ver = JBC_MAGIC + struct.pack(">H", JBC_FORMAT_VERSION + 9) + raw[6:]
    with pytest.raises(BytecodeVerificationError):
        deserialize_bytes(bad_ver)

    # Tampered payload fails SHA-256 integrity check
    tampered = raw[:-2] + (b"X" if raw[-2:-1] != b"X" else b"Y") + raw[-1:]
    with pytest.raises(BytecodeVerificationError) as exc:
        deserialize_bytes(tampered)
    assert "SHA-256" in str(exc.value)

    # Truncated payload fails length check
    with pytest.raises(BytecodeVerificationError):
        deserialize_bytes(raw[:-5])


def test_vm_package_import_and_stdlib_sandbox(tmp_path: Path) -> None:
    # Local package
    pkg_dir = tmp_path / "jav_packages" / "greeter"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "jav_package.toml").write_text(
        '[package]\nname = "greeter"\nversion = "1.0.0"\nentry = "main.jav"\n',
        encoding="utf-8",
    )
    (pkg_dir / "main.jav").write_text(
        'function hi(name as text) -> text\n    return "Salam " + name\nend\n',
        encoding="utf-8",
    )
    out = _run_vm('import greeter\nshow greeter.hi("Javed")\n', sandbox=tmp_path)
    assert out == ["Salam Javed"]

    # File sandbox still enforced under VM
    with pytest.raises(JavSecurityError):
        _run_vm('import files\nshow files.read with "../../etc/passwd"\n', sandbox=tmp_path)

    # Missing module error
    with pytest.raises(JavImportError):
        _run_vm("import no_such_mod\n", sandbox=tmp_path)


def test_vm_cli_compile_verify_disassemble_and_run(tmp_path: Path) -> None:
    src = tmp_path / "prog.jav"
    jbc = tmp_path / "prog.jbc"
    src.write_text('let n as number = 7\nshow n * 6\n', encoding="utf-8")

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )

    assert cli("compile", str(src), "--output", str(jbc)).returncode == 0
    assert jbc.is_file()

    assert cli("verify", str(jbc)).returncode == 0
    dis = cli("disassemble", str(jbc))
    assert dis.returncode == 0
    assert "BINARY_MUL" in dis.stdout

    vm_run = cli("run", str(src), "--engine", "vm")
    assert vm_run.returncode == 0
    assert vm_run.stdout.strip() == "42"

    jbc_run = cli("run", str(jbc))
    assert jbc_run.returncode == 0
    assert jbc_run.stdout.strip() == "42"

    # Bad engine flag fails clearly
    bad_eng = cli("run", str(src), "--engine", "unknown")
    assert bad_eng.returncode == 1
    assert "Unknown execution engine" in bad_eng.stderr


def test_vm_stack_trace_recorded_on_uncaught_error() -> None:
    vm = VirtualMachine(output_fn=lambda _: None)
    with pytest.raises(JavRuntimeError):
        vm.run_source(
            "function inner\n    fail \"boom\"\nend\nfunction outer\n    inner()\nend\nouter()\n",
            filename="trace.jav",
        )
    assert vm.last_stack_trace is not None
    assert "inner" in vm.last_stack_trace
    assert "outer" in vm.last_stack_trace


def test_no_eval_exec_or_pickle_in_runtime_and_vm() -> None:
    for folder in ("compiler", "standard_library", "bytecode", "vm", "typechecker"):
        for py_file in (ROOT / folder).glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    assert node.func.id not in ("eval", "exec"), f"{node.func.id}() in {py_file}:{node.lineno}"
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            assert alias.name != "pickle", f"Forbidden pickle import in {py_file}"
                    else:
                        assert node.module != "pickle", f"Forbidden pickle import in {py_file}"
