"""JSON parsing, serialization, and safe file helpers (`json`) for JAV."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from compiler.errors import JavDataError, JavTypeError
from compiler.runtime import JavModule, JavNativeFunction, is_number, jav_type_name
from standard_library.files_mod import _read_text_file, _write_text_file


def _reject_json_constant(token: str) -> Any:
    raise JavDataError(
        f"Invalid JSON value: '{token}' is not allowed in standard JSON.",
        suggestion="Replace NaN or Infinity with a normal number or null.",
    )


def _to_json_compatible(value: Any, *, _seen: set[int]) -> Any:
    """Validate and convert JAV runtime values into JSON-serializable Python values."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if is_number(value):
        if isinstance(value, float) and not math.isfinite(value):
            raise JavDataError(
                "Cannot convert infinite or NaN decimal to JSON.",
                suggestion="Use a finite number before calling json.stringify.",
            )
        return value
    if isinstance(value, list):
        obj_id = id(value)
        if obj_id in _seen:
            raise JavDataError(
                "Cannot convert a circular list to JSON.",
                suggestion="Remove self-references before calling json.stringify.",
            )
        _seen.add(obj_id)
        try:
            return [_to_json_compatible(item, _seen=_seen) for item in value]
        finally:
            _seen.discard(obj_id)
    if isinstance(value, dict):
        obj_id = id(value)
        if obj_id in _seen:
            raise JavDataError(
                "Cannot convert a circular dictionary to JSON.",
                suggestion="Remove self-references before calling json.stringify.",
            )
        _seen.add(obj_id)
        try:
            out: dict[str, Any] = {}
            for k, v in value.items():
                if isinstance(k, str):
                    key_str = k
                elif k is None:
                    key_str = "null"
                elif isinstance(k, bool):
                    key_str = "true" if k else "false"
                elif is_number(k):
                    key_str = str(k)
                else:
                    raise JavTypeError(
                        f"JSON dictionary key cannot be a {jav_type_name(k)}.",
                        suggestion="Use text or number keys when converting to JSON.",
                    )
                out[key_str] = _to_json_compatible(v, _seen=_seen)
            return out
        finally:
            _seen.discard(obj_id)

    raise JavTypeError(
        f"Cannot convert {jav_type_name(value)} to JSON.",
        suggestion="JSON supports text, numbers, decimals, booleans, nothing, lists, and dictionaries.",
    )


def parse_json_text(text: Any) -> Any:
    """Parse a JSON string into JAV values with beginner-friendly errors."""
    if not isinstance(text, str):
        raise JavTypeError(
            f"json.parse expects text, got {jav_type_name(text)}.",
            suggestion='Example: json.parse with \'{"name": "Javed"}\'',
        )
    try:
        return json.loads(text, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as err:
        raise JavDataError(
            f"Invalid JSON at line {err.lineno}, column {err.colno}: {err.msg}.",
            suggestion='Check for missing quotes around keys, trailing commas, or unclosed brackets/braces.',
        )


def stringify_json_value(value: Any, indent: Any = None) -> str:
    """Convert a JAV value into a JSON string."""
    if indent is not None:
        if not isinstance(indent, int) or isinstance(indent, bool) or indent < 0:
            raise JavTypeError(
                "json.stringify indent must be a non-negative whole number or nothing.",
                suggestion="Example: json.stringify with data, 2",
            )
    compatible = _to_json_compatible(value, _seen=set())
    return json.dumps(compatible, indent=indent, allow_nan=False, ensure_ascii=False)


def build_json_module(sandbox_root: Path) -> JavModule:
    """Create a `json` module whose file helpers respect `sandbox_root`."""

    def _parse(text: Any) -> Any:
        return parse_json_text(text)

    def _stringify(value: Any, indent: Any = None) -> str:
        return stringify_json_value(value, indent)

    def _read_file(path: Any) -> Any:
        raw = _read_text_file(path, sandbox_root, "json.read_file")
        try:
            return parse_json_text(raw)
        except JavDataError as err:
            raise JavDataError(
                f"Invalid JSON in file '{path}': {err.message}",
                suggestion=err.suggestion,
            )

    def _write_file(path: Any, value: Any, indent: Any = 2) -> bool:
        encoded = stringify_json_value(value, indent)
        return _write_text_file(path, encoded, sandbox_root, mode="w", fn_name="json.write_file")

    return JavModule(
        name="json",
        exports={
            "parse": JavNativeFunction("json.parse", _parse, 1, 1),
            "stringify": JavNativeFunction("json.stringify", _stringify, 1, 2),
            "read_file": JavNativeFunction("json.read_file", _read_file, 1, 1),
            "write_file": JavNativeFunction("json.write_file", _write_file, 2, 3),
        },
    )
