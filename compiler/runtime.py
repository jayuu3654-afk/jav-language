"""Runtime value types, lexical scoping, and control-flow signals for JAV."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import get_close_matches
from typing import Any, Callable

from compiler.ast_nodes import Statement
from compiler.errors import JavNameError, JavTypeError


class ReturnSignal(Exception):
    """Internal signal used to unwind a function call on `return`."""

    def __init__(self, value: Any) -> None:
        super().__init__("return")
        self.value = value


class StopSignal(Exception):
    """Internal signal used to break out of the nearest loop on `stop`."""


class SkipSignal(Exception):
    """Internal signal used to skip to the next loop iteration on `skip`."""


class Environment:
    """Lexical variable environment supporting nested scopes and closures."""

    def __init__(self, parent: Environment | None = None) -> None:
        self.parent = parent
        self.values: dict[str, Any] = {}
        self.declared_types: dict[str, str] = {}

    def define(self, name: str, value: Any, declared_type: str | None = None) -> None:
        """Bind a variable directly in the current scope."""
        self.values[name] = value
        if declared_type is not None:
            self.declared_types[name] = declared_type

    def assign(self, name: str, value: Any) -> None:
        """Assign to a variable in the current scope, or update a captured non-global local."""
        if name in self.values:
            self.values[name] = value
            return
        # Walk enclosing non-global scopes so nested closures share mutable state
        # identically across Interpreter, VM, and Native backends while protecting
        # module-level globals from accidental shadowing writes.
        if not name.startswith("\0"):
            env = self.parent
            while env is not None and env.parent is not None:
                if name in env.values:
                    env.values[name] = value
                    return
                env = env.parent
        self.values[name] = value

    def get_declared_type(self, name: str) -> str | None:
        """Return a variable's declared type annotation in the current scope, if any."""
        return self.declared_types.get(name)

    def get(
        self,
        name: str,
        *,
        filename: str = "<stdin>",
        line: int | None = None,
        column: int | None = None,
    ) -> Any:
        """Resolve a variable name by walking outward through enclosing scopes."""
        env: Environment | None = self
        while env is not None:
            if name in env.values:
                return env.values[name]
            env = env.parent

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

    def has_local(self, name: str) -> bool:
        return name in self.values

    def all_names(self) -> list[str]:
        """Collect visible names across the scope chain (used for typo hints)."""
        names: set[str] = set()
        env: Environment | None = self
        while env is not None:
            names.update(env.values.keys())
            env = env.parent
        return sorted(names)


@dataclass
class JavFunction:
    """User-defined JAV function carrying its closure environment."""

    name: str
    params: list[str]
    body: list[Statement]
    closure: Environment
    filename: str = "<stdin>"
    source_lines: list[str] = field(default_factory=list)
    param_types: dict[str, str] = field(default_factory=dict)
    return_type: str | None = None

    def __repr__(self) -> str:
        return f"<function {self.name}>"


@dataclass
class JavNativeFunction:
    """Built-in or standard-library function implemented in the host runtime."""

    name: str
    callback: Callable[..., Any]
    min_args: int = 0
    max_args: int | None = None

    def __repr__(self) -> str:
        return f"<builtin {self.name}>"


@dataclass
class JavModule:
    """Loaded JAV or standard-library module exposing exported bindings."""

    name: str
    exports: dict[str, Any]
    path: str | None = None
    env: Any = None

    def __repr__(self) -> str:
        return f"<module {self.name}>"


def is_number(value: Any) -> bool:
    """Return True for integers and decimals (explicitly excluding booleans)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_truthy(value: Any) -> bool:
    """JAV truthiness rules."""
    if value is None or value is False:
        return False
    if is_number(value):
        return value != 0
    if isinstance(value, (str, list, dict)):
        return len(value) > 0
    return True


def values_equal(left: Any, right: Any) -> bool:
    """Equality check that avoids Python's `True == 1` and `False == 0` quirk."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left is right
    return bool(left == right)


def jav_type_name(value: Any) -> str:
    """Return the beginner-friendly JAV type label for a runtime value."""
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "number"
    if isinstance(value, float):
        return "decimal"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dictionary"
    if isinstance(value, (JavFunction, JavNativeFunction)) or type(value).__name__ == "JavClosure":
        return "function"
    if isinstance(value, JavModule):
        return "module"
    cls_name = type(value).__name__
    if cls_name == "JavTask":
        return "task"
    if cls_name == "JavFuture":
        return "future"
    if cls_name == "JavChannel":
        return "channel"
    if cls_name == "JavMutex":
        return "mutex"
    if cls_name == "JavSemaphore":
        return "semaphore"
    return "unknown"


def validate_dict_key(key: Any) -> None:
    """Ensure a runtime value is valid and hashable as a JAV dictionary key."""
    if key is None or isinstance(key, (str, int, float, bool)):
        return
    raise JavTypeError(
        f"Dictionary key cannot be a {jav_type_name(key)}.",
        suggestion="Use text, numbers, booleans, or nothing as dictionary keys.",
    )


def format_value(value: Any, *, nested: bool = False, _seen: set[int] | None = None) -> str:
    """Format a JAV runtime value as human-readable text safely (handles cycles)."""
    if value is None:
        return "nothing"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return repr(value) if nested else value
    if is_number(value):
        return str(value)
    if isinstance(value, list):
        seen = set() if _seen is None else _seen
        obj_id = id(value)
        if obj_id in seen:
            return "[...]"
        seen.add(obj_id)
        try:
            inner = ", ".join(format_value(item, nested=True, _seen=seen) for item in value)
            return f"[{inner}]"
        finally:
            seen.discard(obj_id)
    if isinstance(value, dict):
        seen = set() if _seen is None else _seen
        obj_id = id(value)
        if obj_id in seen:
            return "{...}"
        seen.add(obj_id)
        try:
            items = ", ".join(
                f"{format_value(k, nested=True, _seen=seen)}: {format_value(v, nested=True, _seen=seen)}"
                for k, v in value.items()
            )
            return "{" + items + "}"
        finally:
            seen.discard(obj_id)
    if isinstance(value, JavFunction):
        return f"<function {value.name}>"
    if isinstance(value, JavNativeFunction):
        return f"<builtin {value.name}>"
    if isinstance(value, JavModule):
        return f"<module {value.name}>"
    return str(value)
