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
        succs: list[str] = []
        for ins in self.instructions:
            if ins.op == IROp.CHECK_EXC and ins.extra is not None:
                lbl = str(ins.extra)
                if lbl not in succs:
                    succs.append(lbl)
        last = self.instructions[-1]
        if last.op == IROp.JUMP:
            succs.append(str(last.extra))
        elif last.op == IROp.BRANCH:
            then_lbl, else_lbl = last.extra
            succs.extend([str(then_lbl), str(else_lbl)])
        return succs
