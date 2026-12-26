"""Abstract interface reserved for future native OS threading backends.

This module intentionally does NOT pretend to provide parallel CPU threads
inside the current Python bootstrap host. Cooperative async tasks live in
`concurrency/scheduler.py`; true multi-core parallel threads will implement
`NativeThreadBackend` in a future native runtime.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable


class ThreadCapabilityError(RuntimeError):
    """Raised when a native OS threading operation is requested without a backend."""


class NativeThreadBackend(ABC):
    """Interface for a future systems-language OS thread runtime."""

    @abstractmethod
    def is_parallel_supported(self) -> bool:
        """Return True only when true multi-core execution is available."""

    @abstractmethod
    def spawn_thread(self, target: Callable[..., Any], *args: Any) -> Any:
        """Spawn an isolated native thread running `target(*args)`."""

    @abstractmethod
    def join_thread(self, handle: Any, timeout: float | None = None) -> Any:
        """Block until the native thread completes."""


class UnavailableNativeThreadBackend(NativeThreadBackend):
    """Default bootstrap placeholder honestly reporting native threads unavailable."""

    def is_parallel_supported(self) -> bool:
        return False

    def spawn_thread(self, target: Callable[..., Any], *args: Any) -> Any:
        raise ThreadCapabilityError(
            "Native OS parallel threads are not yet available in the Python bootstrap runtime. "
            "Use JAV cooperative async/await tasks and channels instead."
        )

    def join_thread(self, handle: Any, timeout: float | None = None) -> Any:
        raise ThreadCapabilityError("Native OS parallel threads are not available.")
