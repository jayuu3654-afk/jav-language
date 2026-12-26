"""Optional static and runtime type definitions for JAV v0.3.0.

Type Rules:
- `text`     : string values
- `number`   : integers and decimals (excludes booleans)
- `decimal`  : decimal (floating-point) numbers only
- `bool`     : `true` or `false` (alias: `boolean`)
- `list`     : list values
- `dict`     : dictionary values (alias: `dictionary`)
- `none`     : `nothing` (alias: `nothing`)
- `function` : user-defined or built-in functions
- `module`   : imported modules
- `any`      : matches any value (opt-in dynamic escape hatch)

No silent conversions are performed when checking annotated types.
"""

from __future__ import annotations

from typing import Any

from compiler.errors import JavTypeError
from compiler.runtime import (
    JavFunction,
    JavModule,
    JavNativeFunction,
    is_number,
    jav_type_name,
)

CANONICAL_TYPES: frozenset[str] = frozenset(
    {
        "text",
        "number",
        "decimal",
        "bool",
        "list",
        "dict",
        "none",
        "function",
        "module",
        "any",
    }
)

TYPE_ALIASES: dict[str, str] = {
    "text": "text",
    "string": "text",
    "number": "number",
    "int": "number",
    "decimal": "decimal",
    "float": "decimal",
    "bool": "bool",
    "boolean": "bool",
    "list": "list",
    "dict": "dict",
    "dictionary": "dict",
    "none": "none",
    "nothing": "none",
    "function": "function",
    "module": "module",
    "any": "any",
}


def normalize_type_name(
    raw_name: str,
    *,
    filename: str = "<stdin>",
    line: int | None = None,
    column: int | None = None,
) -> str:
    """Normalize a JAV type annotation name or raise a clear JavTypeError."""
    canonical = TYPE_ALIASES.get(raw_name.lower())
    if canonical is None:
        valid = ", ".join(sorted(["text", "number", "decimal", "bool", "list", "dict", "none", "any"]))
        raise JavTypeError(
            f"Unknown type annotation: '{raw_name}'.",
            filename=filename,
            line=line,
            column=column,
            suggestion=f"Use a supported type such as: {valid}.",
        )
    return canonical


def display_type_of(value: Any) -> str:
    """Return the canonical type annotation label matching a runtime value."""
    raw = jav_type_name(value)
    return TYPE_ALIASES.get(raw, raw)


def value_matches_type(value: Any, expected_type: str) -> bool:
    """Check whether a runtime value satisfies a canonical JAV type annotation."""
    canonical = TYPE_ALIASES.get(expected_type.lower(), expected_type.lower())
    if canonical == "any":
        return True
    if canonical == "none":
        return value is None
    if canonical == "bool":
        return isinstance(value, bool)
    if canonical == "number":
        return is_number(value)
    if canonical == "decimal":
        return isinstance(value, float)
    if canonical == "text":
        return isinstance(value, str)
    if canonical == "list":
        return isinstance(value, list)
    if canonical == "dict":
        return isinstance(value, dict)
    if canonical == "function":
        return isinstance(value, (JavFunction, JavNativeFunction)) or type(value).__name__ == "JavClosure"
    if canonical == "module":
        return isinstance(value, JavModule)
    return False


def check_value_type(
    value: Any,
    expected_type: str,
    *,
    context: str,
    filename: str = "<stdin>",
    line: int | None = None,
    column: int | None = None,
) -> None:
    """Validate a runtime value against an expected annotation without coercing it."""
    canonical = normalize_type_name(expected_type, filename=filename, line=line, column=column)
    if not value_matches_type(value, canonical):
        actual = display_type_of(value)
        raise JavTypeError(
            f"Type mismatch for {context}: expected {canonical}, got {actual}.",
            filename=filename,
            line=line,
            column=column,
            suggestion=f"Provide a value of type '{canonical}' (JAV does not silently convert mismatched types).",
        )


def types_compatible(actual: str | None, expected: str | None) -> bool:
    """Static compatibility check used by the analyzer.

    Returns True when either side is unknown (`None`) or `any` so dynamic
    untyped JAV code never triggers false-positive type errors.
    """
    if actual is None or expected is None:
        return True
    act = TYPE_ALIASES.get(actual.lower(), actual.lower())
    exp = TYPE_ALIASES.get(expected.lower(), expected.lower())
    if exp == "any" or act == "any":
        return True
    if act == exp:
        return True
    # `decimal` is a subtype of `number`
    if exp == "number" and act == "decimal":
        return True
    return False
