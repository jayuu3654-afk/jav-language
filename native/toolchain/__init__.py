"""JAV v2.0.0 independent native toolchain (x86-64 assembler, ELF64 writer, archive, linker)."""

from native.toolchain.archive import read_archive, write_archive
from native.toolchain.elf_linker import link_elf64_exec, link_files
from native.toolchain.elf_writer import ELFObject, ELFRelocation, ELFSection, ELFSymbol, read_elf64_rel, write_elf64_rel
from native.toolchain.errors import ArchiveError, AssemblerError, ELFError, LinkerError, ToolchainError
from native.toolchain.x86_assembler import assemble_x86_64

__all__ = [
    "ToolchainError",
    "AssemblerError",
    "ELFError",
    "ArchiveError",
    "LinkerError",
    "ELFSection",
    "ELFSymbol",
    "ELFRelocation",
    "ELFObject",
    "assemble_x86_64",
    "write_elf64_rel",
    "read_elf64_rel",
    "write_archive",
    "read_archive",
    "link_elf64_exec",
    "link_files",
]
