"""Native multi-module discovery, dependency graph, and symbol mangling."""

from native.modules.module_graph import NativeModuleUnit, load_module_graph, resolve_local_module
from native.modules.symbol_mangling import mangle_function_name, sanitize_symbol

__all__ = [
    "NativeModuleUnit",
    "resolve_local_module",
    "load_module_graph",
    "mangle_function_name",
    "sanitize_symbol",
]
