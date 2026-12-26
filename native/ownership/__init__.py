"""Automatic Reference Counting (ARC) ownership analysis, insertion, and verification."""

from native.ownership.ownership_analysis import FunctionOwnershipInfo, analyze_function_ownership
from native.ownership.ownership_model import OWNED_PRODUCER_OPS, OwnershipKind, is_managed_type
from native.ownership.retain_release import insert_arc_in_function, insert_arc_in_module
from native.ownership.verifier import verify_ownership

__all__ = [
    "OwnershipKind",
    "OWNED_PRODUCER_OPS",
    "is_managed_type",
    "FunctionOwnershipInfo",
    "analyze_function_ownership",
    "insert_arc_in_function",
    "insert_arc_in_module",
    "verify_ownership",
]
