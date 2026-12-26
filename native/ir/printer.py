"""Human-readable printer / disassembler for JAV IR modules."""

from __future__ import annotations

from native.ir.module import IRModule


def format_ir(module: IRModule) -> str:
    """Format an IRModule into readable textual IR (`jav inspect-ir`)."""
    lines: list[str] = [f"; JAV IR Module: {module.name} ({module.filename})"]
    if module.string_literals:
        lines.append("; String table:")
        for idx, s in enumerate(module.string_literals):
            lines.append(f";   @str.{idx} = {s!r}")

    for fn in module.functions:
        params = ", ".join(f"%{p.index}({p.name}): {p.ir_type.value}" for p in fn.params)
        lines.append("")
        lines.append(f"func @{fn.name}({params}) -> {fn.return_type.value} {{")
        for blk in fn.blocks:
            lines.append(f"{blk.label}:")
            for ins in blk.instructions:
                dst = f"%{ins.dst} = " if ins.dst is not None else ""
                args = ", ".join(f"%{a}" for a in ins.args)
                extra = f" {ins.extra!r}" if ins.extra is not None else ""
                lines.append(f"  {dst}{ins.op.value} {args}{extra}  ; line {ins.line}")
        lines.append("}")
    return "\n".join(lines)
