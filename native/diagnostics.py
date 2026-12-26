"""Diagnostics and error types for the JAV native compiler."""

from __future__ import annotations

from compiler.errors import JavError


class JavNativeCompileError(JavError):
    """Raised when JAV source or IR cannot be compiled natively."""

    error_type = "NativeCompileError"


class JavIRVerificationError(JavError):
    """Raised when JAV IR fails structural or type verification."""

    error_type = "IRVerificationError"


class JavLinkError(JavError):
    """Raised when assembling or linking a native executable fails."""

    error_type = "LinkError"
