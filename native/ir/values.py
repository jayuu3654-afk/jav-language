"""IR value, register/slot, and constant definitions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from native.ir.types import IRType


@dataclass(frozen=True)
class IRSlot:
    """Named virtual slot (local variable, parameter, or temporary) in a function."""

    index: int
    name: str
    ir_type: IRType

    def __repr__(self) -> str:
        return f"%{self.name}:{self.ir_type.value}"


@dataclass(frozen=True)
class IRConst:
    """Immediate typed constant value."""

    ir_type: IRType
    value: Any

    def __repr__(self) -> str:
        return f"{self.ir_type.value} {self.value!r}"
