"""Linker and runtime builder exports for JAV native compilation."""

from native.linker.linker import (
    build_shared_library,
    build_static_library,
    ensure_native_runtime,
    link_executable,
)

__all__ = [
    "ensure_native_runtime",
    "link_executable",
    "build_static_library",
    "build_shared_library",
]
