"""Liveness and slot ownership analysis for JAV IR functions."""

from __future__ import annotations

from dataclasses import dataclass

from native.ir.functions import IRFunction
from native.ownership.ownership_model import is_managed_type


@dataclass(frozen=True)
class FunctionOwnershipInfo:
    """Per-function summary of managed, borrowed, and owned slots."""

    param_slots: frozenset[int]
    managed_slots: frozenset[int]
    owned_slots: frozenset[int]


def analyze_function_ownership(fn: IRFunction) -> FunctionOwnershipInfo:
    """Classify every slot in `fn` as scalar, borrowed parameter, or owned local."""
    param_indices = frozenset(p.index for p in fn.params)
    managed = frozenset(s.index for s in fn.slots if is_managed_type(s.ir_type))
    owned = managed - param_indices
    return FunctionOwnershipInfo(
        param_slots=param_indices,
        managed_slots=managed,
        owned_slots=owned,
    )
