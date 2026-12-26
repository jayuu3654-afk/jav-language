"""User-friendly error definitions for the JAV programming language."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SourceLocation:
    """Represents a location inside a JAV source file."""

    filename: str = "<stdin>"
    line: int = 1
    column: int = 1


class JavError(Exception):
    """Base error class for all JAV language errors."""

    error_type: str = "Error"

    def __init__(
        self,
        message: str,
        *,
        filename: str = "<stdin>",
        line: int | None = None,
        column: int | None = None,
        suggestion: str | None = None,
        source_line: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.filename = filename
        self.line = line
        self.column = column
        self.suggestion = suggestion
        self.source_line = source_line

    def attach_context(
        self,
        *,
        filename: str | None = None,
        line: int | None = None,
        column: int | None = None,
        source_lines: list[str] | None = None,
    ) -> None:
        """Fill in missing location metadata and extract the offending source line."""
        if filename is not None and self.filename == "<stdin>":
            self.filename = filename
        if self.line is None and line is not None:
            self.line = line
        if self.column is None and column is not None:
            self.column = column
        if (
            self.source_line is None
            and source_lines is not None
            and self.line is not None
            and 1 <= self.line <= len(source_lines)
        ):
            self.source_line = source_lines[self.line - 1]

    def format_user_message(self) -> str:
        """Render a clean, beginner-friendly error message without Python tracebacks."""
        if self.line is not None:
            header = f"Error in {self.filename}, line {self.line}:"
        else:
            header = f"Error in {self.filename}:"

        lines = [header, self.message]

        if self.source_line is not None:
            lines.append("")
            lines.append(f"  {self.source_line}")
            if self.column is not None and self.column >= 1:
                pointer_pad = " " * (self.column - 1)
                lines.append(f"  {pointer_pad}^")

        if self.suggestion:
            lines.append("")
            lines.append(f"Suggestion: {self.suggestion}")

        return "\n".join(lines)

    def __str__(self) -> str:
        return self.format_user_message()


class JavLexError(JavError):
    """Raised when the lexer encounters invalid characters or malformed tokens."""

    error_type = "SyntaxError"


class JavParseError(JavError):
    """Raised when the parser encounters invalid JAV grammar."""

    error_type = "SyntaxError"


class JavRuntimeError(JavError):
    """Raised during execution of a JAV program."""

    error_type = "RuntimeError"


class JavNameError(JavRuntimeError):
    """Raised when referencing an undeclared variable or function."""

    error_type = "NameError"


class JavTypeError(JavRuntimeError):
    """Raised when an operation is applied to incompatible value types."""

    error_type = "TypeError"


class JavIndexError(JavRuntimeError):
    """Raised when indexing or accessing an invalid list position or dictionary key."""

    error_type = "IndexError"


class JavZeroDivisionError(JavRuntimeError):
    """Raised when dividing or taking modulo by zero."""

    error_type = "MathError"


class JavImportError(JavRuntimeError):
    """Raised when a module cannot be found, parsed, or causes a circular import."""

    error_type = "ImportError"


class JavSecurityError(JavRuntimeError):
    """Raised when a program attempts an unsafe operation (e.g. path traversal or disallowed URL scheme)."""

    error_type = "SecurityError"


class JavFileError(JavRuntimeError):
    """Raised when a file or directory operation fails."""

    error_type = "FileError"


class JavDataError(JavRuntimeError):
    """Raised when parsing or serializing structured data such as JSON fails."""

    error_type = "DataError"


class JavNetworkError(JavRuntimeError):
    """Raised when an HTTP or network operation fails or times out."""

    error_type = "NetworkError"


class JavAssertionError(JavRuntimeError):
    """Raised when an `expect` assertion inside a JAV test fails."""

    error_type = "AssertionError"


class JavPackageError(JavError):
    """Raised when package manifest validation, installation, or resolution fails."""

    error_type = "PackageError"


class JavMemoryError(JavRuntimeError):
    """Raised when the logical JAV heap limit is exceeded or an object lifecycle error occurs."""

    error_type = "MemoryError"


class JavResourceError(JavRuntimeError):
    """Raised when managing or cleaning up a tracked runtime resource fails."""

    error_type = "ResourceError"


class JavCancelledError(JavRuntimeError):
    """Raised when an asynchronous JAV task is cancelled."""

    error_type = "CancelledError"
