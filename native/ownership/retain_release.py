"""Automatic RETAIN / RELEASE insertion pass for JAV IR (ARC)."""

from __future__ import annotations

from native.ir.functions import IRFunction
from native.ir.instructions import IROp, IRInstr
from native.ir.module import IRModule
from native.ownership.ownership_analysis import analyze_function_ownership
from native.ownership.ownership_model import OWNED_PRODUCER_OPS, is_managed_type


def insert_arc_in_function(fn: IRFunction) -> None:
    """Insert explicit `RETAIN` and `RELEASE` instructions across all CFG blocks.

    Safety invariants:
    - Function prologue zero-initializes all owned managed slots to NULL (0).
    - Every `COPY dst = src` on a managed slot does: RETAIN src, RELEASE dst, COPY dst = src.
      (Handles self-assignment safely and frees prior value immediately.)
    - Every owned-producer op (`STR_CONCAT`, `LIST_NEW`, `DICT_NEW`, `CALL`, etc.)
      writing to an owned slot `dst` emits `RELEASE dst` first so loop temporaries
      never leak across iterations.
    - Every `RET val` retains `val` (if managed) before releasing all owned local
      slots so returned locals/params survive callee teardown safely.
    - Entry function (`__jav_main`) also releases all owned slots before exiting
      so LeakSanitizer and `jav memory --native --leaks` report 0 leaks!
    """
    info = analyze_function_ownership(fn)
    if not info.managed_slots:
        return

    owned_sorted = sorted(info.owned_slots)

    for blk in fn.blocks:
        # Skip blocks already processed
        if any(ins.op in (IROp.RETAIN, IROp.RELEASE) for ins in blk.instructions):
            continue

        new_instrs: list[IRInstr] = []
        for ins in blk.instructions:
            line, col = ins.line, ins.column

            # Case 1: Function return -> retain returned value, release owned locals, return
            if ins.op == IROp.RET:
                if ins.args:
                    ret_slot = ins.args[0]
                    ret_type = fn.slots[ret_slot].ir_type
                    if is_managed_type(ret_type) and not fn.is_entry:
                        new_instrs.append(
                            IRInstr(
                                op=IROp.RETAIN,
                                args=(ret_slot,),
                                arg_types=(ret_type,),
                                ir_type=ret_type,
                                line=line,
                                column=col,
                            )
                        )
                for slot_idx in owned_sorted:
                    st = fn.slots[slot_idx].ir_type
                    new_instrs.append(
                        IRInstr(
                            op=IROp.RELEASE,
                            args=(slot_idx,),
                            arg_types=(st,),
                            ir_type=st,
                            line=line,
                            column=col,
                        )
                    )
                new_instrs.append(ins)
                continue

            # Case 2: Assignment / Copy to a managed owned slot
            if ins.op == IROp.COPY and ins.dst is not None and ins.dst in info.owned_slots:
                dst_type = fn.slots[ins.dst].ir_type
                src_slot = ins.args[0]
                src_type = fn.slots[src_slot].ir_type
                if is_managed_type(src_type):
                    new_instrs.append(
                        IRInstr(
                            op=IROp.RETAIN,
                            args=(src_slot,),
                            arg_types=(src_type,),
                            ir_type=src_type,
                            line=line,
                            column=col,
                        )
                    )
                new_instrs.append(
                    IRInstr(
                        op=IROp.RELEASE,
                        args=(ins.dst,),
                        arg_types=(dst_type,),
                        ir_type=dst_type,
                        line=line,
                        column=col,
                    )
                )
                new_instrs.append(ins)
                continue

            # Case 3: Owned producer overwriting a managed owned slot
            if ins.dst is not None and ins.dst in info.owned_slots and ins.op in OWNED_PRODUCER_OPS:
                dst_type = fn.slots[ins.dst].ir_type
                # Special case: `set xs to append(xs, val)` returns the same list slot;
                # never release `dst` before `append` reads it!
                if not (ins.op == IROp.CALL and ins.dst in ins.args):
                    new_instrs.append(
                        IRInstr(
                            op=IROp.RELEASE,
                            args=(ins.dst,),
                            arg_types=(dst_type,),
                            ir_type=dst_type,
                            line=line,
                            column=col,
                        )
                    )
                new_instrs.append(ins)
                continue

            # Case 4: `CONST` of an immortal string into an owned slot -> release prior dynamic value!
            if ins.op == IROp.CONST and ins.dst is not None and ins.dst in info.owned_slots:
                dst_type = fn.slots[ins.dst].ir_type
                new_instrs.append(
                    IRInstr(
                        op=IROp.RELEASE,
                        args=(ins.dst,),
                        arg_types=(dst_type,),
                        ir_type=dst_type,
                        line=line,
                        column=col,
                    )
                )
                new_instrs.append(ins)
                continue

            new_instrs.append(ins)

        blk.instructions = new_instrs


def insert_arc_in_module(module: IRModule) -> IRModule:
    """Apply automatic retain/release insertion across every function in `module`."""
    for fn in module.functions:
        insert_arc_in_function(fn)
    return module
