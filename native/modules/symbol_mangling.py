"""Deterministic symbol mangling for linked native JAV modules."""

from __future__ import annotations

import re

_NON_IDENT = re.compile(r"[^A-Za-z0-9_]")


def sanitize_symbol(name: str) -> str:
    return _NON_IDENT.sub("_", name)


def mangle_function_name(module_name: str, fn_name: str) -> str:
    """Return a globally unique IR function name for a module's exported function."""
    mod = sanitize_symbol(module_name)
    fn = sanitize_symbol(fn_name)
    return f"mod_{mod}__{fn}"
