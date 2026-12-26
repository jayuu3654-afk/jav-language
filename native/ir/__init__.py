"""JAV Intermediate Representation (IR) package."""

from native.ir.basic_blocks import BasicBlock
from native.ir.functions import IRFunction
from native.ir.instructions import IROp, IRInstr, TERMINATOR_OPS
from native.ir.module import IRModule
from native.ir.optimizer import optimize_ir_module
from native.ir.printer import format_ir
from native.ir.types import IRType, map_annotation_to_ir
from native.ir.values import IRConst, IRSlot
from native.ir.verifier import verify_ir_module

__all__ = [
    "IRType",
    "IRSlot",
    "IRConst",
    "IROp",
    "IRInstr",
    "TERMINATOR_OPS",
    "BasicBlock",
    "IRFunction",
    "IRModule",
    "verify_ir_module",
    "optimize_ir_module",
    "format_ir",
    "map_annotation_to_ir",
]
