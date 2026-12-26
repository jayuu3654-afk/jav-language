"""Human-readable disassembler for compiled JAV CodeObjects."""

from __future__ import annotations

from bytecode.code_object import CodeObject
from bytecode.instructions import OpCode


def disassemble(code: CodeObject, *, indent: str = "") -> str:
    """Format a CodeObject and all nested function CodeObjects as readable text."""
    lines: list[str] = []
    header = f"{indent}=== {code.name} ({code.filename}) ==="
    if code.is_function:
        sig_parts = [
            f"{p}: {code.param_types[p]}" if p in code.param_types else p
            for p in code.params
        ]
        ret = f" -> {code.return_type}" if code.return_type else ""
        header = f"{indent}=== function {code.name}({', '.join(sig_parts)}){ret} ==="
    lines.append(header)

    if code.constants:
        lines.append(f"{indent}Constants:")
        for idx, const in enumerate(code.constants):
            if isinstance(const, CodeObject):
                lines.append(f"{indent}  [{idx}] <code {const.name}>")
            else:
                lines.append(f"{indent}  [{idx}] {const!r}")

    lines.append(f"{indent}Instructions:")
    for ip, instr in enumerate(code.instructions):
        op_name = instr.opcode.name
        operand_text = ""
        if instr.operand is not None:
            if instr.opcode in (OpCode.LOAD_CONST, OpCode.MAKE_FUNCTION, OpCode.MAKE_ASYNC_FUNCTION) and isinstance(instr.operand, int):
                if 0 <= instr.operand < len(code.constants):
                    c = code.constants[instr.operand]
                    hint = f"<code {c.name}>" if isinstance(c, CodeObject) else repr(c)
                    operand_text = f" {instr.operand} ({hint})"
                else:
                    operand_text = f" {instr.operand}"
            elif instr.opcode in (OpCode.LOAD_FAST, OpCode.STORE_FAST) and isinstance(instr.operand, int):
                if 0 <= instr.operand < len(code.local_names):
                    operand_text = f" {instr.operand} ({code.local_names[instr.operand]})"
                else:
                    operand_text = f" {instr.operand}"
            else:
                operand_text = f" {instr.operand!r}"
        lines.append(f"{indent}  {ip:04d}  {op_name:<20}{operand_text:<28} ; line {instr.line}")

    nested = [c for c in code.constants if isinstance(c, CodeObject)]
    for fn_code in nested:
        lines.append("")
        lines.append(disassemble(fn_code, indent=indent + "  "))

    return "\n".join(lines)
