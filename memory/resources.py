"""Safe managed resource tracking and cleanup (files, network handles, native)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from compiler.errors import JavResourceError


@dataclass
class ResourceHandle:
    """Tracked runtime resource ensuring deterministic cleanup without silent errors."""

    name: str
    kind: str
    close_fn: Callable[[], None]
    metadata: dict[str, Any] = field(default_factory=dict)
    closed: bool = False

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.close_fn()
        except Exception as err:
            raise JavResourceError(
                f"Failed to close {self.kind} resource '{self.name}': {err}",
                suggestion="Check whether the resource was already closed or disconnected.",
            )


class ResourceRegistry:
    """Tracks open resources and closes them in LIFO order on cleanup."""

    def __init__(self) -> None:
        self._resources: list[ResourceHandle] = []

    def register(self, handle: ResourceHandle) -> ResourceHandle:
        self._resources.append(handle)
        return handle

    def open_count(self) -> int:
        return sum(1 for r in self._resources if not r.closed)

    def close_all(self) -> None:
        errors: list[str] = []
        for handle in reversed(self._resources):
            if not handle.closed:
                try:
                    handle.close()
                except JavResourceError as err:
                    errors.append(err.message)
        self._resources.clear()
        if errors:
            raise JavResourceError(
                f"Resource cleanup encountered {len(errors)} error(s): {'; '.join(errors)}",
                suggestion="Ensure open resources are closed cleanly before exiting.",
            )
