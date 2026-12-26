"""Native backend registry and interface."""

from native.backend.arm64_aapcs64 import Arm64AAPCS64Backend
from native.backend.backend_interface import NativeBackend
from native.backend.x86_64_sysv import X86_64SysVBackend
from native.target import TargetTriple


def select_backend(target: TargetTriple) -> NativeBackend | None:
    """Return a native backend for `target`, or None if unsupported."""
    if target.arch == "x86_64" and target.os_name == "linux" and target.abi == "sysv":
        return X86_64SysVBackend()
    if target.arch in ("aarch64", "arm64") and target.os_name == "linux":
        return Arm64AAPCS64Backend()
    return None


__all__ = ["NativeBackend", "X86_64SysVBackend", "Arm64AAPCS64Backend", "select_backend"]
