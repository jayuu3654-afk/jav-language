"""Call frames and exception handlers for the JAV Virtual Machine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bytecode.code_object import CodeObject
from vm.memory import Scope

UNSET_LOCAL = object()


@dataclass(frozen=True)
class ExceptionHandler:
    """Active `try ... catch` handler recorded inside a call frame."""

    handler_ip: int
    stack_depth: int


@dataclass
class CallFrame:
    """Single activation record on the VM call stack."""

    code: CodeObject
    scope: Scope
    ip: int = 0
    handlers: list[ExceptionHandler] = field(default_factory=list)
    stop_on_return: bool = False  # True for nested module/invoke entry frames
    locals: list[Any] = field(default_factory=list)
