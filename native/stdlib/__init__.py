"""Native C-runtime-backed standard library registry for JAV v0.8.0."""

from native.stdlib.module_registry import (
    NATIVE_STDLIB_CONSTANTS,
    NATIVE_STDLIB_FUNCTIONS,
    NATIVE_STDLIB_MODULES,
    NativeStdlibFn,
    is_native_stdlib_module,
)

__all__ = [
    "NATIVE_STDLIB_CONSTANTS",
    "NATIVE_STDLIB_FUNCTIONS",
    "NATIVE_STDLIB_MODULES",
    "NativeStdlibFn",
    "is_native_stdlib_module",
]
