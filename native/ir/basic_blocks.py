"""Basic block representation for JAV IR control-flow graphs."""

from __future__ import annotations

from dataclasses import dataclass, field

from native.ir.instructions import IROp, IRInstr, TERMINATOR_OPS


@dataclass
class BasicBlock:
    """Straight-line sequence of IR instructions ending in a single terminator."""

    label: str
    instructions: list[IRInstr] = field(default_factory=list)

    @property
    def is_terminated(self) -> bool:
        return bool(self.instructions) and self.instructions[-1].op in TERMINATOR_OPS

    def successors(self) -> list[str]:
        if not self.instructions:
            return []
        last = self.instructions[-1]
        if last.op == IROp.JUMP:
            return [str(last.extra)]
        if last.op == IROp.BRANCH:
            then_lbl, else_lbl = last.extra
            return [str(then_lbl), str(else_lbl)]
        return []
