"""Structural and type verifier for JAV IR modules (runs before codegen)."""

from __future__ import annotations

from native.diagnostics import JavIRVerificationError
from native.ir.instructions import IROp, TERMINATOR_OPS
from native.ir.module import IRModule


def verify_ir_module(module: IRModule) -> None:
    """Validate every function, basic block, terminator, slot index, and call target."""
    if not module.functions:
        raise JavIRVerificationError(
            "IR module contains no functions.",
            filename=module.filename,
        )

    fn_map = module.function_map()
    if len(fn_map) != len(module.functions):
        raise JavIRVerificationError(
            "IR module contains duplicate function names.",
            filename=module.filename,
        )

    for fn in module.functions:
        if not fn.blocks:
            raise JavIRVerificationError(
                f"IR function '{fn.name}' has no basic blocks.",
                filename=module.filename,
                line=fn.line,
            )

        bmap = fn.block_map()
        if len(bmap) != len(fn.blocks):
            raise JavIRVerificationError(
                f"IR function '{fn.name}' has duplicate block labels.",
                filename=module.filename,
                line=fn.line,
            )

        num_slots = len(fn.slots)
        for blk in fn.blocks:
            if not blk.instructions:
                raise JavIRVerificationError(
                    f"Empty basic block '{blk.label}' in function '{fn.name}'.",
                    filename=module.filename,
                    line=fn.line,
                )

            for i, instr in enumerate(blk.instructions):
                is_last = i == len(blk.instructions) - 1
                if instr.op in TERMINATOR_OPS and not is_last:
                    raise JavIRVerificationError(
                        f"Terminator '{instr.op.value}' found before end of block '{blk.label}'.",
                        filename=module.filename,
                        line=instr.line,
                        column=instr.column,
                    )
                if not is_last:
                    pass
                elif instr.op not in TERMINATOR_OPS:
                    raise JavIRVerificationError(
                        f"Basic block '{blk.label}' does not end with a terminator (got '{instr.op.value}').",
                        filename=module.filename,
                        line=instr.line,
                        column=instr.column,
                    )

                # Validate slot references
                if instr.dst is not None and not (0 <= instr.dst < num_slots):
                    raise JavIRVerificationError(
                        f"Invalid destination slot %{instr.dst} in '{blk.label}'.",
                        filename=module.filename,
                        line=instr.line,
                    )
                for a in instr.args:
                    if not (0 <= a < num_slots):
                        raise JavIRVerificationError(
                            f"Invalid source slot %{a} in '{blk.label}'.",
                            filename=module.filename,
                            line=instr.line,
                        )

                # Validate branch targets
                if instr.op == IROp.JUMP:
                    if str(instr.extra) not in bmap:
                        raise JavIRVerificationError(
                            f"JUMP target block '{instr.extra}' does not exist in '{fn.name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
                elif instr.op == IROp.BRANCH:
                    then_lbl, else_lbl = instr.extra
                    if str(then_lbl) not in bmap or str(else_lbl) not in bmap:
                        raise JavIRVerificationError(
                            f"BRANCH targets ({then_lbl}, {else_lbl}) missing in '{fn.name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
                elif instr.op == IROp.CALL:
                    callee_name = str(instr.extra)
                    if callee_name not in fn_map:
                        raise JavIRVerificationError(
                            f"Call to unknown IR function '{callee_name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
                    callee = fn_map[callee_name]
                    if len(instr.args) != len(callee.params):
                        raise JavIRVerificationError(
                            f"IR call to '{callee_name}' expects {len(callee.params)} arg(s), got {len(instr.args)}.",
                            filename=module.filename,
                            line=instr.line,
                        )
                elif instr.op == IROp.CHECK_EXC:
                    if str(instr.extra) not in bmap:
                        raise JavIRVerificationError(
                            f"CHECK_EXC target block '{instr.extra}' does not exist in '{fn.name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
                elif instr.op == IROp.CLOSURE_NEW:
                    fn_name = instr.extra[0] if isinstance(instr.extra, tuple) else str(instr.extra)
                    if fn_name not in fn_map:
                        raise JavIRVerificationError(
                            f"CLOSURE_NEW targets unknown IR function '{fn_name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
                elif instr.op == IROp.ASYNC_TASK_NEW:
                    step_name = str(instr.extra)
                    if step_name not in fn_map:
                        raise JavIRVerificationError(
                            f"ASYNC_TASK_NEW targets unknown step function '{step_name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
                elif instr.op == IROp.THREAD_SPAWN:
                    fn_name = instr.extra[0] if isinstance(instr.extra, tuple) else str(instr.extra)
                    if fn_name not in fn_map:
                        raise JavIRVerificationError(
                            f"THREAD_SPAWN targets unknown IR function '{fn_name}'.",
                            filename=module.filename,
                            line=instr.line,
                        )
