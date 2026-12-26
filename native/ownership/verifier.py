"""Ownership verifier ensuring ARC invariants hold before x86-64 codegen."""

from __future__ import annotations

from native.diagnostics import JavIRVerificationError
from native.ir.instructions import IROp
from native.ir.module import IRModule
from native.ownership.ownership_analysis import analyze_function_ownership
from native.ownership.ownership_model import OWNED_PRODUCER_OPS, is_managed_type


def verify_ownership(module: IRModule) -> None:
    """Verify every ownership-annotated IR function satisfies ARC safety rules."""
    for fn in module.functions:
        info = analyze_function_ownership(fn)
        if not info.managed_slots:
            continue

        for blk in fn.blocks:
            for ins in blk.instructions:
                # 0. Owned producers (except CALL returning arg0) must not alias dst with args
                if (
                    ins.dst is not None
                    and ins.dst in info.owned_slots
                    and ins.op in OWNED_PRODUCER_OPS
                    and ins.op != IROp.CALL
                    and ins.dst in ins.args
                ):
                    raise JavIRVerificationError(
                        f"Ownership alias violation: '{ins.op.value}' writes to owned slot "
                        f"%{fn.slots[ins.dst].name} while reading it in '{blk.label}'.",
                        filename=module.filename,
                        line=ins.line,
                    )

                # 1. RETAIN/RELEASE must only target managed refcounted slots
                if ins.op in (IROp.RETAIN, IROp.RELEASE):
                    if len(ins.args) != 1:
                        raise JavIRVerificationError(
                            f"Invalid {ins.op.value} arity in '{blk.label}'.",
                            filename=module.filename,
                            line=ins.line,
                        )
                    slot_idx = ins.args[0]
                    if not (0 <= slot_idx < len(fn.slots)):
                        raise JavIRVerificationError(
                            f"{ins.op.value} references invalid slot %{slot_idx} in '{blk.label}'.",
                            filename=module.filename,
                            line=ins.line,
                        )
                    if not is_managed_type(fn.slots[slot_idx].ir_type):
                        raise JavIRVerificationError(
                            f"{ins.op.value} applied to non-managed slot %{slot_idx} ({fn.slots[slot_idx].ir_type.value}).",
                            filename=module.filename,
                            line=ins.line,
                        )
                    # 2. Borrowed parameter slots must NEVER be RELEASEd by the callee
                    if ins.op == IROp.RELEASE and slot_idx in info.param_slots:
                        raise JavIRVerificationError(
                            f"Ownership violation: callee '{fn.name}' must not RELEASE borrowed parameter '%{fn.slots[slot_idx].name}'.",
                            filename=module.filename,
                            line=ins.line,
                        )

            # 3. Every RET must release every owned managed slot before returning
            if blk.instructions and blk.instructions[-1].op == IROp.RET:
                released_slots = {
                    ins.args[0]
                    for ins in blk.instructions[:-1]
                    if ins.op == IROp.RELEASE and ins.args
                }
                missing = info.owned_slots - released_slots
                if missing:
                    names = ", ".join(f"%{fn.slots[i].name}" for i in sorted(missing))
                    raise JavIRVerificationError(
                        f"Ownership leak in '{fn.name}' at block '{blk.label}': missing RELEASE for {names}.",
                        filename=module.filename,
                        line=blk.instructions[-1].line,
                    )
