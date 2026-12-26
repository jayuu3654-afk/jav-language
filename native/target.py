"""Target triple and toolchain discovery for the JAV native compiler."""

from __future__ import annotations

import platform
import shutil
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class TargetTriple:
    """Describes a native compilation target (architecture, OS, ABI, object format)."""

    arch: str
    os_name: str
    abi: str
    object_format: str
    pointer_size: int = 8

    @property
    def triple(self) -> str:
        return f"{self.arch}-{self.os_name}-{self.abi}"

    @property
    def is_supported(self) -> bool:
        return self.os_name == "linux" and (
            (self.arch == "x86_64" and self.abi == "sysv")
            or (self.arch in ("aarch64", "arm64") and self.abi in ("aapcs64", "sysv"))
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "triple": self.triple,
            "arch": self.arch,
            "os": self.os_name,
            "abi": self.abi,
            "object_format": self.object_format,
            "pointer_size": self.pointer_size,
            "supported": self.is_supported,
        }


SUPPORTED_TARGETS: list[TargetTriple] = [
    TargetTriple(arch="x86_64", os_name="linux", abi="sysv", object_format="elf64", pointer_size=8),
    TargetTriple(arch="aarch64", os_name="linux", abi="aapcs64", object_format="elf64", pointer_size=8),
]


def detect_host_target() -> TargetTriple:
    """Detect the current host platform target triple."""
    raw_arch = platform.machine().lower()
    if raw_arch in ("amd64", "x86_64"):
        arch = "x86_64"
    elif raw_arch in ("arm64", "aarch64"):
        arch = "aarch64"
    else:
        arch = raw_arch

    if sys.platform.startswith("linux"):
        os_name = "linux"
        abi = "sysv"
        obj_fmt = "elf64"
    elif sys.platform == "darwin":
        os_name = "darwin"
        abi = "macho"
        obj_fmt = "macho64"
    elif sys.platform.startswith("win"):
        os_name = "windows"
        abi = "win64"
        obj_fmt = "coff64"
    else:
        os_name = sys.platform
        abi = "unknown"
        obj_fmt = "unknown"

    return TargetTriple(arch=arch, os_name=os_name, abi=abi, object_format=obj_fmt, pointer_size=8)


def probe_toolchain() -> dict[str, str | None]:
    """Check actual availability of native assembler, C compiler, archiver, and linker tools."""
    tools = ("as", "gcc", "cc", "ar", "ld", "file", "ldd", "readelf", "objdump", "clang", "llc")
    return {t: shutil.which(t) for t in tools}
