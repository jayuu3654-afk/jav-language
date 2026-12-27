"""Lexical scopes, closures, and iterator objects for the JAV Virtual Machine."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import get_close_matches
from typing import Any

from bytecode.code_object import CodeObject
from compiler.errors import JavNameError


class Scope:
    """Lexical variable scope frame stored in VM memory."""

    def __init__(self, parent: Scope | None = None) -> None:
        self.parent = parent
        self.values: dict[str, Any] = {}
        self.declared_types: dict[str, str] = {}

    def define(self, name: str, value: Any, declared_type: str | None = None) -> None:
        self.values[name] = value
        if declared_type is not None:
            self.declared_types[name] = declared_type

    def store(self, name: str, value: Any) -> None:
        """Store in the current scope, or update a captured non-global enclosing local."""
        if name in self.values:
            self.values[name] = value
            return
        # Match Interpreter & Native lexical closure semantics: mutate captured
        # non-global bindings, while leaving module-level globals shadowed.
        if not name.startswith("\0"):
            scope = self.parent
            while scope is not None and scope.parent is not None:
                if name in scope.values:
                    scope.values[name] = value
                    return
                scope = scope.parent
        self.values[name] = value

    def get_declared_type(self, name: str) -> str | None:
        return self.declared_types.get(name)

    def load(
        self,
        name: str,
        *,
        filename: str = "<stdin>",
        line: int | None = None,
        column: int | None = None,
    ) -> Any:
        scope: Scope | None = self
        while scope is not None:
            if name in scope.values:
                return scope.values[name]
            scope = scope.parent

        matches = get_close_matches(name, self.all_names(), n=1, cutoff=0.7)
        if matches:
            suggestion = f"Did you mean '{matches[0]}'? Otherwise check whether '{name}' has been declared."
        else:
            suggestion = "Check whether the variable has been declared."
        raise JavNameError(
            f"Unknown variable: {name}",
            filename=filename,
            line=line,
            column=column,
            suggestion=suggestion,
        )

    def all_names(self) -> list[str]:
        names: set[str] = set()
        scope: Scope | None = self
        while scope is not None:
            names.update(k for k in scope.values.keys() if not k.startswith("\0"))
            scope = scope.parent
        return sorted(names)


@dataclass
class JavClosure:
    """First-class VM function pairing a compiled CodeObject with its defining Scope."""

    code: CodeObject
    closure_scope: Scope
    is_async: bool = False
    name: str = field(init=False)

    def __post_init__(self) -> None:
        self.name = self.code.name

    def __repr__(self) -> str:
        prefix = "async function" if self.is_async else "function"
        return f"<{prefix} {self.name}>"


class JavIterator:
    """Explicit VM iterator object over lists, strings, and dictionary keys."""

    def __init__(self, items: list[Any]) -> None:
        self._items = items
        self._index = 0

    def has_next(self) -> bool:
        return self._index < len(self._items)

    def next_item(self) -> Any:
        value = self._items[self._index]
        self._index += 1
        return value
