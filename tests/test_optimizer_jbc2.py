"""Tests for JBC v2 optimizer, fast local slots, JBC v1 backward compatibility, and safety."""

from __future__ import annotations

import ast
import hashlib
import json
import struct
from pathlib import Path

from bytecode import OpCode, compile_source, optimize_code_object, verify_code_object
from bytecode.serializer import JBC_MAGIC, deserialize_bytes, dump_jbc, load_jbc
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def test_constant_folding_and_peephole_preserve_semantics() -> None:
    source = """
    show 2 + 3 * 4
    show "hello " + "jav"
    show not false
    show -5
    show 10 / 0
    """
    # Wrap div-by-zero in try so optimizer does NOT fold it away
    safe_source = """
    show 2 + 3 * 4
    show "hello " + "jav"
    show not false
    show -5
    try
        show 10 / 0
    catch err
        show err
    end
    """
    raw = compile_source(safe_source, optimize=False)
    opt = compile_source(safe_source, optimize=True)
    verify_code_object(opt)
    assert len(opt.instructions) < len(raw.instructions)

    out_raw: list[str] = []
    out_opt: list[str] = []
    VirtualMachine(output_fn=out_raw.append).execute(raw)
    VirtualMachine(output_fn=out_opt.append).execute(opt)
    assert out_opt == out_raw
    assert out_opt == ["14", "hello jav", "true", "-5", "Cannot divide by zero."]


def test_leaf_function_uses_indexed_fast_local_slots() -> None:
    source = """
    function calc(a, b)
        set c to a + b
        return c * 2
    end
    show calc(10, 5)
    """
    code = compile_source(source, optimize=True)
    fn_code = next(c for c in code.constants if hasattr(c, "instructions"))
    ops = [ins.opcode for ins in fn_code.instructions]
    assert OpCode.LOAD_FAST in ops
    assert OpCode.STORE_FAST in ops

    out: list[str] = []
    VirtualMachine(output_fn=out.append).execute(code)
    assert out == ["30"]


def test_jbc_v1_backward_compatibility() -> None:
    # Construct an authentic JBC v1 binary payload (no `local_names` or `is_async` fields)
    v1_payload_obj = {
        "format": "JAV_BYTECODE",
        "format_version": 1,
        "language_version": "0.4.0",
        "code": {
            "name": "<module>",
            "filename": "legacy_v1.jav",
            "constants": [{"t": "str", "v": "hello from v1"}],
            "instructions": [
                [int(OpCode.LOAD_CONST), 0, 1, 1],
                [int(OpCode.SHOW), 1, 1, 1],
                [int(OpCode.HALT), None, 1, 1],
            ],
            "params": [],
            "param_types": {},
            "is_function": False,
        },
    }
    payload_bytes = json.dumps(v1_payload_obj, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(payload_bytes).digest()
    header = struct.pack(">4sHI32sI", JBC_MAGIC, 1, 0, digest, len(payload_bytes))

    loaded = deserialize_bytes(header + payload_bytes, source_name="legacy_v1.jbc")
    assert loaded.local_names == []
    assert loaded.is_async is False

    out: list[str] = []
    VirtualMachine(output_fn=out.append).execute(loaded)
    assert out == ["hello from v1"]


def test_jbc_v2_roundtrip_with_fast_locals(tmp_path: Path) -> None:
    source = """
    function sum_to(n)
        set acc to 0
        set i to 1
        while i is at most n
            set acc to acc + i
            set i to i + 1
        end
        return acc
    end
    show sum_to(10)
    """
    code = compile_source(source, optimize=True)
    path = tmp_path / "sum.jbc"
    dump_jbc(code, path)
    loaded = load_jbc(path)
    out: list[str] = []
    VirtualMachine(output_fn=out.append).execute(loaded)
    assert out == ["55"]


def test_no_eval_exec_or_pickle_anywhere_v05() -> None:
    for folder in ("compiler", "standard_library", "bytecode", "vm", "typechecker", "memory", "jav_gc", "concurrency"):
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
