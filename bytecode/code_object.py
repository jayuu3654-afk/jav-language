"""Compiled JAV bytecode unit (`CodeObject`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bytecode.instructions import Instruction


@dataclass
class CodeObject:
    """A compiled module or function body ready for verification and VM execution."""

    name: str
    filename: str
    constants: list[Any] = field(default_factory=list)
    instructions: list[Instruction] = field(default_factory=list)
    params: list[str] = field(default_factory=list)
    param_types: dict[str, str] = field(default_factory=dict)
    return_type: str | None = None
    is_function: bool = False
    is_async: bool = False
    local_names: list[str] = field(default_factory=list)
    source_lines: list[str] = field(default_factory=list)

    def __repr__(self) -> str:
        return (
            f"<CodeObject {self.name} ({len(self.instructions)} instr, "
            f"{len(self.constants)} const)>"
        )
