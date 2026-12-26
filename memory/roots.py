"""GC root discovery utilities for the JAV runtime and VM."""

from __future__ import annotations

from typing import Any, Callable


class RootSet:
    """Aggregates root providers supplying live object references for GC marking."""

    def __init__(self) -> None:
        self._providers: list[Callable[[], list[Any]]] = []

    def add_provider(self, provider: Callable[[], list[Any]]) -> None:
        self._providers.append(provider)

    def collect(self) -> list[Any]:
        roots: list[Any] = []
        for provider in self._providers:
            roots.extend(provider())
        return roots
