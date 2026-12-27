"""Top-level IR module container."""

from __future__ import annotations

from dataclasses import dataclass, field

from native.ir.functions import IRFunction


@dataclass
class IRModule:
    """A complete JAV compilation unit ready for verification, optimization, and codegen."""

    name: str
    filename: str
    functions: list[IRFunction] = field(default_factory=list)
    string_literals: list[str] = field(default_factory=list)
    globals: list[tuple[str, IRType]] = field(default_factory=list)
    _str_index: dict[str, int] = field(default_factory=dict)

    def intern_string(self, value: str) -> int:
        if value in self._str_index:
            return self._str_index[value]
        idx = len(self.string_literals)
        self.string_literals.append(value)
        self._str_index[value] = idx
        return idx

    def function_map(self) -> dict[str, IRFunction]:
        return {f.name: f for f in self.functions}
