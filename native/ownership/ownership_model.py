"""Formal ownership model definitions for JAV native ARC."""

from __future__ import annotations

from enum import Enum

from native.ir.instructions import IROp
from native.ir.types import IRType


class OwnershipKind(str, Enum):
    """Ownership class of an IR value slot."""

    SCALAR = "scalar"       # Unboxed primitive; no retain/release
    OWNED = "owned"         # Owns +1 reference; must be released before overwrite/exit
    BORROWED = "borrowed"   # Non-owning alias (e.g. incoming function parameter)


# Instructions that produce a freshly owned (+1 refcount) managed object when dst is managed
OWNED_PRODUCER_OPS: frozenset[IROp] = frozenset(
    {
        IROp.STR_CONCAT,
        IROp.STR_REPEAT,
        IROp.STR_GET,
        IROp.STR_UPPER,
        IROp.STR_LOWER,
        IROp.STR_TRIM,
        IROp.TO_TEXT,
        IROp.TYPE_OF,
        IROp.ASK,
        IROp.LIST_NEW,
        IROp.LIST_POP,
        IROp.LIST_GET,
        IROp.DICT_NEW,
        IROp.DICT_GET,
        IROp.DICT_KEYS,
        IROp.DICT_VALUES,
        IROp.EXC_TAKE,
        IROp.CELL_NEW,
        IROp.CELL_GET,
        IROp.CLOSURE_NEW,
        IROp.CLOSURE_GET_ENV,
        IROp.CALL_CLOSURE,
        IROp.STDLIB_CALL,
        IROp.AWAIT_TASK,
        IROp.ASYNC_TASK_NEW,
        IROp.TASK_FRAME_GET,
        IROp.TASK_TAKE_RESULT,
        IROp.THREAD_SPAWN,
        IROp.GLOBAL_GET,
        IROp.CALL,
    }
)


def is_managed_type(ir_type: IRType) -> bool:
    """Return True for heap-managed reference-counted IR types."""
    return ir_type.is_refcounted
