"""JAV Native Compiler, IR, x86-64 Backend, Runtime & Linker package."""

from native.diagnostics import (
    JavIRVerificationError,
    JavLinkError,
    JavNativeCompileError,
)
from native.executable import (
    NativeBuildResult,
    compile_source_to_ir,
    compile_to_native,
    inspect_native_executable,
)
from native.target import (
    SUPPORTED_TARGETS,
    TargetTriple,
    detect_host_target,
    probe_toolchain,
)

__all__ = [
    "TargetTriple",
    "SUPPORTED_TARGETS",
    "detect_host_target",
    "probe_toolchain",
    "NativeBuildResult",
    "compile_source_to_ir",
    "compile_to_native",
    "inspect_native_executable",
    "JavNativeCompileError",
    "JavIRVerificationError",
    "JavLinkError",
]
