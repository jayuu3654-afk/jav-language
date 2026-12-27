"""Structured errors for the JAV v2.0.0 custom native toolchain."""

from __future__ import annotations


class ToolchainError(Exception):
    """Base error for JAV assembler, ELF writer, archive, and linker failures."""

    def __init__(self, message: str, *, filename: str = "", line: int = 0) -> None:
        self.filename = filename
        self.line = line
        prefix = f"{filename}:{line}: " if filename and line > 0 else (f"{filename}: " if filename else "")
        super().__init__(f"{prefix}{message}")


class AssemblerError(ToolchainError):
    """Raised on invalid assembly syntax, unsupported opcode, bad operand, or duplicate label."""


class ELFError(ToolchainError):
    """Raised on malformed ELF64 input or unsupported ELF metadata."""


class ArchiveError(ToolchainError):
    """Raised on malformed static archive (`.a`) input."""


class LinkerError(ToolchainError):
    """Raised on duplicate symbols, unresolved symbols, unsupported relocations, or overflow."""
