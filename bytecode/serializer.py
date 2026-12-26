"""Safe binary serialization format (`.jbc`) for JAV bytecode.

Format Layout:
  [0..3]   Magic bytes: b"JAVB"
  [4..5]   Format version: uint16 big-endian (currently 1)
  [6..9]   Flags: uint32 big-endian (currently 0)
  [10..41] SHA-256 checksum (32 bytes) over raw UTF-8 JSON payload
  [42..45] Payload length: uint32 big-endian
  [46..N]  UTF-8 JSON payload (NO pickle, NO arbitrary object deserialization)

Every loaded `.jbc` file is checksum-verified AND statically verified via
`verify_code_object()` before returning.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

from bytecode.code_object import CodeObject
from bytecode.instructions import Instruction, OpCode
from bytecode.verifier import BytecodeVerificationError, verify_code_object
from compiler import __version__

JBC_MAGIC = b"JAVB"
JBC_FORMAT_VERSION = 2
SUPPORTED_JBC_VERSIONS = frozenset({1, 2})
_HEADER_FMT = ">4sHI32sI"
_HEADER_SIZE = struct.calcsize(_HEADER_FMT)
_MAX_PAYLOAD_BYTES = 50 * 1024 * 1024  # 50 MB safety cap


def _encode_const(value: Any) -> dict[str, Any]:
    if isinstance(value, CodeObject):
        return {"t": "code", "v": _encode_code(value)}
    if value is None:
        return {"t": "none", "v": None}
    if isinstance(value, bool):
        return {"t": "bool", "v": value}
    if isinstance(value, int):
        return {"t": "int", "v": value}
    if isinstance(value, float):
        return {"t": "float", "v": value}
    if isinstance(value, str):
        return {"t": "str", "v": value}
    raise BytecodeVerificationError(f"Cannot serialize unsupported constant type: {type(value).__name__}")


def _decode_const(raw: Any) -> Any:
    if not isinstance(raw, dict) or "t" not in raw or "v" not in raw:
        raise BytecodeVerificationError("Malformed constant entry in .jbc file.")
    kind = raw["t"]
    val = raw["v"]
    if kind == "none":
        return None
    if kind == "bool" and isinstance(val, bool):
        return val
    if kind == "int" and isinstance(val, int) and not isinstance(val, bool):
        return val
    if kind == "float" and isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if kind == "str" and isinstance(val, str):
        return val
    if kind == "code":
        return _decode_code(val)
    raise BytecodeVerificationError(f"Invalid constant tag or value in .jbc file: {kind!r}")


def _encode_operand(op: OpCode, operand: Any) -> Any:
    if op == OpCode.DEFINE_TYPED:
        return [operand[0], operand[1]]
    if op == OpCode.IMPORT_MODULE:
        return [operand[0], operand[1], operand[2]]
    return operand


def _decode_operand(op: OpCode, raw: Any) -> Any:
    if op == OpCode.DEFINE_TYPED:
        if not isinstance(raw, list) or len(raw) != 2:
            raise BytecodeVerificationError("Malformed DEFINE_TYPED operand in .jbc file.")
        return (raw[0], raw[1])
    if op == OpCode.IMPORT_MODULE:
        if not isinstance(raw, list) or len(raw) != 3:
            raise BytecodeVerificationError("Malformed IMPORT_MODULE operand in .jbc file.")
        return (raw[0], raw[1], raw[2])
    return raw


def _encode_code(code: CodeObject) -> dict[str, Any]:
    return {
        "name": code.name,
        "filename": code.filename,
        "constants": [_encode_const(c) for c in code.constants],
        "instructions": [
            [int(ins.opcode), _encode_operand(ins.opcode, ins.operand), ins.line, ins.column]
            for ins in code.instructions
        ],
        "params": code.params,
        "param_types": code.param_types,
        "return_type": code.return_type,
        "is_function": code.is_function,
        "is_async": code.is_async,
        "local_names": code.local_names,
        "source_lines": code.source_lines,
    }


def _decode_code(raw: Any) -> CodeObject:
    if not isinstance(raw, dict):
        raise BytecodeVerificationError("Malformed code object in .jbc file.")
    required = ("name", "filename", "constants", "instructions", "params", "param_types", "is_function")
    for field_name in required:
        if field_name not in raw:
            raise BytecodeVerificationError(f"Missing field '{field_name}' in .jbc code object.")

    constants = [_decode_const(c) for c in raw["constants"]]
    instructions: list[Instruction] = []
    if not isinstance(raw["instructions"], list):
        raise BytecodeVerificationError("Malformed instruction stream in .jbc file.")
    for entry in raw["instructions"]:
        if not isinstance(entry, list) or len(entry) != 4:
            raise BytecodeVerificationError("Malformed instruction tuple in .jbc file.")
        raw_op, raw_operand, line, col = entry
        if not isinstance(raw_op, int) or isinstance(raw_op, bool):
            raise BytecodeVerificationError(f"Invalid opcode value in .jbc file: {raw_op!r}")
        try:
            opcode = OpCode(raw_op)
        except ValueError:
            raise BytecodeVerificationError(f"Unknown opcode byte 0x{raw_op:02x} in .jbc file.")
        operand = _decode_operand(opcode, raw_operand)
        if not isinstance(line, int) or not isinstance(col, int):
            raise BytecodeVerificationError("Invalid source location metadata in .jbc file.")
        instructions.append(Instruction(opcode=opcode, operand=operand, line=line, column=col))

    return CodeObject(
        name=raw["name"],
        filename=raw["filename"],
        constants=constants,
        instructions=instructions,
        params=raw["params"],
        param_types=raw["param_types"],
        return_type=raw.get("return_type"),
        is_function=bool(raw["is_function"]),
        is_async=bool(raw.get("is_async", False)),
        local_names=list(raw.get("local_names", [])),
        source_lines=list(raw.get("source_lines", [])),
    )


def serialize_bytes(code: CodeObject) -> bytes:
    """Verify and serialize a CodeObject into `.jbc` binary bytes."""
    verify_code_object(code)
    payload_obj = {
        "format": "JAV_BYTECODE",
        "format_version": JBC_FORMAT_VERSION,
        "language_version": __version__,
        "code": _encode_code(code),
    }
    payload = json.dumps(payload_obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    header = struct.pack(_HEADER_FMT, JBC_MAGIC, JBC_FORMAT_VERSION, 0, digest, len(payload))
    return header + payload


def deserialize_bytes(data: bytes, *, source_name: str = "<bytes>") -> CodeObject:
    """Safely parse, checksum-verify, and statically verify `.jbc` binary bytes."""
    if len(data) < _HEADER_SIZE:
        raise BytecodeVerificationError(
            f"Corrupted bytecode file '{source_name}': header is too short.",
            filename=source_name,
        )

    magic, version, _flags, expected_digest, payload_len = struct.unpack(_HEADER_FMT, data[:_HEADER_SIZE])
    if magic != JBC_MAGIC:
        raise BytecodeVerificationError(
            f"Invalid bytecode file '{source_name}': bad magic identifier.",
            filename=source_name,
            suggestion="Only files compiled with 'jav compile' (.jbc) can be loaded.",
        )
    if version not in SUPPORTED_JBC_VERSIONS:
        raise BytecodeVerificationError(
            f"Incompatible bytecode format version {version} in '{source_name}' (supported: {sorted(SUPPORTED_JBC_VERSIONS)}).",
            filename=source_name,
            suggestion="Recompile the .jav source file with this version of JAV.",
        )
    if payload_len > _MAX_PAYLOAD_BYTES:
        raise BytecodeVerificationError(
            f"Bytecode file '{source_name}' exceeds maximum payload size.",
            filename=source_name,
        )
    payload = data[_HEADER_SIZE:]
    if len(payload) != payload_len:
        raise BytecodeVerificationError(
            f"Corrupted bytecode file '{source_name}': payload length mismatch.",
            filename=source_name,
        )

    actual_digest = hashlib.sha256(payload).digest()
    if actual_digest != expected_digest:
        raise BytecodeVerificationError(
            f"Corrupted or tampered bytecode file '{source_name}': SHA-256 checksum mismatch.",
            filename=source_name,
            suggestion="Recompile the original .jav source file.",
        )

    try:
        obj = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise BytecodeVerificationError(
            f"Corrupted bytecode payload in '{source_name}': {err}",
            filename=source_name,
        )

    if not isinstance(obj, dict) or obj.get("format") != "JAV_BYTECODE":
        raise BytecodeVerificationError(
            f"Invalid bytecode schema in '{source_name}'.",
            filename=source_name,
        )

    code = _decode_code(obj.get("code"))
    verify_code_object(code)
    return code


def dump_jbc(code: CodeObject, path: Path) -> Path:
    """Write a verified CodeObject to a `.jbc` file."""
    path.write_bytes(serialize_bytes(code))
    return path


def load_jbc(path: Path) -> CodeObject:
    """Read, checksum-verify, and statically verify a `.jbc` file."""
    if not path.is_file():
        raise BytecodeVerificationError(
            f"Bytecode file not found: '{path}'.",
            filename=str(path),
            suggestion="Compile a .jav file first with: jav compile program.jav",
        )
    try:
        raw = path.read_bytes()
    except OSError as err:
        raise BytecodeVerificationError(
            f"Could not read bytecode file '{path}': {err}",
            filename=str(path),
        )
    return deserialize_bytes(raw, source_name=str(path))
