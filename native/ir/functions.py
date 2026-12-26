"""IR function representation."""

from __future__ import annotations

from dataclasses import dataclass, field

from native.ir.basic_blocks import BasicBlock
from native.ir.types import IRType
from native.ir.values import IRSlot


@dataclass
class IRFunction:
    """A compiled JAV function (or top-level `__jav_main`) as a CFG of basic blocks."""

    name: str
    params: list[IRSlot] = field(default_factory=list)
    slots: list[IRSlot] = field(default_factory=list)
    blocks: list[BasicBlock] = field(default_factory=list)
    return_type: IRType = IRType.VOID
    is_entry: bool = False
    filename: str = "<stdin>"
    line: int = 1

    def new_slot(self, name: str, ir_type: IRType) -> IRSlot:
        slot = IRSlot(index=len(self.slots), name=name, ir_type=ir_type)
        self.slots.append(slot)
        return slot

    def new_block(self, prefix: str) -> BasicBlock:
        blk = BasicBlock(label=f"{self.name}.{prefix}_{len(self.blocks)}")
        self.blocks.append(blk)
        return blk

    def block_map(self) -> dict[str, BasicBlock]:
        return {b.label: b for b in self.blocks}
