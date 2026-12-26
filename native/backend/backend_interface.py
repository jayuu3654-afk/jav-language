"""Abstract backend interface enabling future multi-target native codegen."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from native.ir.module import IRModule
from native.target import TargetTriple


class NativeBackend(ABC):
    """Interface implemented by every native code-generation backend."""

    @abstractmethod
    def target_triple(self) -> TargetTriple:
        """Return the TargetTriple targeted by this backend."""

    @abstractmethod
    def emit_assembly(self, module: IRModule, *, debug: bool = False, use_regalloc: bool = True) -> str:
        """Lower a verified IRModule into target assembly text."""

    @abstractmethod
    def assemble(self, asm_source: str, output_obj: Path, *, debug: bool = False) -> Path:
        """Assemble target assembly into a native object file (`.o`)."""
