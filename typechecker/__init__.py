"""Optional type system utilities shared by the interpreter and static analyzer."""

from typechecker.types import (
    CANONICAL_TYPES,
    TYPE_ALIASES,
    check_value_type,
    normalize_type_name,
    types_compatible,
    value_matches_type,
)

__all__ = [
    "CANONICAL_TYPES",
    "TYPE_ALIASES",
    "normalize_type_name",
    "value_matches_type",
    "check_value_type",
    "types_compatible",
]
