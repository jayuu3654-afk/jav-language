"""JAV v2.1.0 freestanding native-core runtime builder (zero GCC, zero GNU as/ld, zero libc)."""

from __future__ import annotations

from pathlib import Path

from native.toolchain import ELFObject, assemble_x86_64, write_archive, write_elf64_rel

_CORE_ASM_PATH = Path(__file__).resolve().parent / "jav_core_x86_64.s"


def assemble_core_runtime() -> ELFObject:
    """Assemble the freestanding Linux x86-64 core runtime with JAV's custom assembler."""
    src = _CORE_ASM_PATH.read_text(encoding="utf-8")
    return assemble_x86_64(src, filename=str(_CORE_ASM_PATH))


def build_core_archive(output_path: Path | None = None) -> tuple[bytes, Path | None]:
    """Build freestanding `libjav_core.a` using JAV's custom assembler, ELF writer & archive writer."""
    obj = assemble_core_runtime()
    o_bytes = write_elf64_rel(obj)
    ar_bytes = write_archive([("jav_core_x86_64.o", o_bytes)])
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(ar_bytes)
    return ar_bytes, output_path
