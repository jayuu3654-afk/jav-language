"""Readable VM stack trace and error context helpers."""

from __future__ import annotations

from compiler.errors import JavError
from vm.frames import CallFrame


def attach_vm_context(err: JavError, frame: CallFrame, ip: int) -> None:
    """Attach accurate source location and line snippet from the failing VM instruction."""
    code = frame.code
    if 0 <= ip < len(code.instructions):
        instr = code.instructions[ip]
        err.attach_context(
            filename=code.filename,
            line=instr.line,
            column=instr.column,
            source_lines=code.source_lines or None,
        )
    else:
        err.attach_context(
            filename=code.filename,
            source_lines=code.source_lines or None,
        )


def format_vm_stack_trace(frames: list[CallFrame]) -> str:
    """Render a clean human-readable JAV call stack trace."""
    lines = ["Call stack (most recent call last):"]
    for frame in frames:
        ip = max(0, frame.ip - 1)
        line = frame.code.instructions[ip].line if 0 <= ip < len(frame.code.instructions) else 1
        lines.append(f"  at {frame.code.name} ({frame.code.filename}, line {line})")
    return "\n".join(lines)
