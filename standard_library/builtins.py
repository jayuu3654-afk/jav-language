"""Built-in functions available globally in every JAV program."""

from __future__ import annotations

import math
from typing import Any, Callable

from compiler.errors import JavIndexError, JavRuntimeError, JavTypeError
from compiler.runtime import (
    JavNativeFunction,
    format_value,
    is_number,
    is_truthy,
    jav_type_name,
    validate_dict_key,
)


def _builtin_length(value: Any) -> int:
    if isinstance(value, (str, list, dict)):
        return len(value)
    raise JavTypeError(
        f"Cannot get the length of a {jav_type_name(value)}.",
        suggestion="Pass text, a list, or a dictionary to length.",
    )


def _builtin_type_of(value: Any) -> str:
    return jav_type_name(value)


def _builtin_to_number(value: Any) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        try:
            return int(text)
        except ValueError:
            try:
                return int(float(text))
            except ValueError:
                raise JavTypeError(
                    f"Cannot convert '{value}' to a whole number.",
                    suggestion='Make sure the text contains digits like "42".',
                )
    raise JavTypeError(
        f"Cannot convert {jav_type_name(value)} to a whole number.",
        suggestion="Pass text containing digits, a decimal, or a boolean.",
    )


def _builtin_to_decimal(value: Any) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if is_number(value):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            raise JavTypeError(
                f"Cannot convert '{value}' to a decimal.",
                suggestion='Make sure the text contains a valid number like "3.14".',
            )
    raise JavTypeError(
        f"Cannot convert {jav_type_name(value)} to a decimal.",
        suggestion="Pass text containing a number, a whole number, or a boolean.",
    )


def _builtin_to_text(value: Any) -> str:
    return format_value(value)


def _builtin_to_bool(value: Any) -> bool:
    return is_truthy(value)


def _builtin_range_of(*args: Any) -> list[int]:
    if len(args) == 1:
        start, stop, step = 0, args[0], 1
    elif len(args) == 2:
        start, stop, step = args[0], args[1], 1
    else:
        start, stop, step = args[0], args[1], args[2]

    for arg in (start, stop, step):
        if not isinstance(arg, int) or isinstance(arg, bool):
            raise JavTypeError(
                "range_of expects whole number arguments.",
                suggestion="Example: range_of with 1, 5",
            )
    if step == 0:
        raise JavRuntimeError(
            "Step value in range_of cannot be zero.",
            suggestion="Use a positive or negative non-zero step.",
        )
    return list(range(start, stop, step))


def _builtin_append(items: Any, value: Any) -> list[Any]:
    if not isinstance(items, list):
        raise JavTypeError(
            f"append expects a list as the first argument, got {jav_type_name(items)}.",
            suggestion="Example: append with my_list, \"item\"",
        )
    items.append(value)
    return items


def _builtin_pop_item(items: Any, index: Any = None) -> Any:
    if not isinstance(items, list):
        raise JavTypeError(
            f"pop_item expects a list, got {jav_type_name(items)}.",
            suggestion="Example: pop_item with my_list",
        )
    if len(items) == 0:
        raise JavIndexError(
            "Cannot remove an item from an empty list.",
            suggestion="Check that length(my_list) is above 0 before calling pop_item.",
        )
    if index is None:
        return items.pop()
    if not isinstance(index, int) or isinstance(index, bool):
        raise JavTypeError(
            "pop_item index must be a whole number.",
            suggestion="Example: pop_item with my_list, 0",
        )
    if index < -len(items) or index >= len(items):
        raise JavIndexError(
            f"List index {index} is out of range for length {len(items)}.",
            suggestion=f"Use an index between 0 and {len(items) - 1}.",
        )
    return items.pop(index)


def _builtin_keys_of(mapping: Any) -> list[Any]:
    if not isinstance(mapping, dict):
        raise JavTypeError(
            f"keys_of expects a dictionary, got {jav_type_name(mapping)}.",
            suggestion="Pass a dictionary created with {key: value}.",
        )
    return list(mapping.keys())


def _builtin_values_of(mapping: Any) -> list[Any]:
    if not isinstance(mapping, dict):
        raise JavTypeError(
            f"values_of expects a dictionary, got {jav_type_name(mapping)}.",
            suggestion="Pass a dictionary created with {key: value}.",
        )
    return list(mapping.values())


def _builtin_has_key(mapping: Any, key: Any) -> bool:
    if not isinstance(mapping, dict):
        raise JavTypeError(
            f"has_key expects a dictionary as the first argument, got {jav_type_name(mapping)}.",
            suggestion='Example: has_key with person, "name"',
        )
    validate_dict_key(key)
    return key in mapping


def _builtin_abs_val(value: Any) -> int | float:
    if not is_number(value):
        raise JavTypeError(
            f"abs_val expects a number, got {jav_type_name(value)}.",
            suggestion="Example: abs_val with -10",
        )
    return abs(value)


def _builtin_round_num(value: Any, digits: Any = 0) -> int | float:
    if not is_number(value):
        raise JavTypeError(
            f"round_num expects a number, got {jav_type_name(value)}.",
            suggestion="Example: round_num with 3.14159, 2",
        )
    if not isinstance(digits, int) or isinstance(digits, bool):
        raise JavTypeError(
            "The second argument to round_num must be a whole number.",
            suggestion="Example: round_num with 3.14159, 2",
        )
    return round(value, digits) if digits > 0 else round(value)


def _builtin_floor_num(value: Any) -> int:
    if not is_number(value):
        raise JavTypeError(
            f"floor_num expects a number, got {jav_type_name(value)}.",
            suggestion="Example: floor_num with 3.9",
        )
    return math.floor(value)


def _builtin_ceil_num(value: Any) -> int:
    if not is_number(value):
        raise JavTypeError(
            f"ceil_num expects a number, got {jav_type_name(value)}.",
            suggestion="Example: ceil_num with 3.1",
        )
    return math.ceil(value)


def _builtin_sum_of(items: Any) -> int | float:
    if not isinstance(items, list):
        raise JavTypeError(
            f"sum_of expects a list of numbers, got {jav_type_name(items)}.",
            suggestion="Example: sum_of with [1, 2, 3]",
        )
    total: int | float = 0
    for item in items:
        if not is_number(item):
            raise JavTypeError(
                f"sum_of can only add numbers, but found {jav_type_name(item)}.",
                suggestion="Make sure every item in the list is a number or decimal.",
            )
        total += item
    return total


def _validate_comparable_items(items: list[Any], fn_name: str) -> None:
    if all(is_number(x) for x in items) or all(isinstance(x, str) for x in items):
        return
    raise JavTypeError(
        f"{fn_name} expects all values to be numbers or all values to be text.",
        suggestion="Avoid mixing booleans, text, and numbers in the same comparison.",
    )


def _builtin_min_of(*args: Any) -> Any:
    items = args[0] if len(args) == 1 and isinstance(args[0], list) else list(args)
    if not items:
        raise JavRuntimeError(
            "min_of requires at least one value.",
            suggestion="Pass a non-empty list or multiple values.",
        )
    _validate_comparable_items(items, "min_of")
    return min(items)


def _builtin_max_of(*args: Any) -> Any:
    items = args[0] if len(args) == 1 and isinstance(args[0], list) else list(args)
    if not items:
        raise JavRuntimeError(
            "max_of requires at least one value.",
            suggestion="Pass a non-empty list or multiple values.",
        )
    _validate_comparable_items(items, "max_of")
    return max(items)


def _builtin_sort_list(items: Any) -> list[Any]:
    if not isinstance(items, list):
        raise JavTypeError(
            f"sort_list expects a list, got {jav_type_name(items)}.",
            suggestion="Example: sort_list with [3, 1, 2]",
        )
    try:
        return sorted(items)
    except TypeError:
        raise JavTypeError(
            "Cannot sort a list with mixed incompatible types.",
            suggestion="Make sure all items are numbers or all items are text.",
        )


def _require_text(value: Any, fn_name: str) -> str:
    if not isinstance(value, str):
        raise JavTypeError(
            f"{fn_name} expects text, got {jav_type_name(value)}.",
            suggestion=f"Convert the value with to_text before calling {fn_name}.",
        )
    return value


def _builtin_upper(value: Any) -> str:
    return _require_text(value, "upper").upper()


def _builtin_lower(value: Any) -> str:
    return _require_text(value, "lower").lower()


def _builtin_trim(value: Any) -> str:
    return _require_text(value, "trim").strip()


def _builtin_split_text(value: Any, separator: Any = " ") -> list[str]:
    text = _require_text(value, "split_text")
    sep = _require_text(separator, "split_text")
    if sep == "":
        return list(text)
    return text.split(sep)


def _builtin_join_text(items: Any, separator: Any = "") -> str:
    if not isinstance(items, list):
        raise JavTypeError(
            f"join_text expects a list as the first argument, got {jav_type_name(items)}.",
            suggestion='Example: join_text with ["a", "b"], ", "',
        )
    sep = _require_text(separator, "join_text")
    return sep.join(format_value(item) for item in items)


def _builtin_replace_text(value: Any, old: Any, new: Any) -> str:
    text = _require_text(value, "replace_text")
    old_s = _require_text(old, "replace_text")
    new_s = _require_text(new, "replace_text")
    return text.replace(old_s, new_s)


def _builtin_reverse_list_clean(items: Any) -> list[Any] | str:
    if isinstance(items, list):
        return list(reversed(items))
    if isinstance(items, str):
        return items[::-1]
    raise JavTypeError(
        f"reverse_list expects a list or text, got {jav_type_name(items)}.",
        suggestion="Example: reverse_list with [1, 2, 3]",
    )


def create_builtins(
    input_fn: Callable[[str], str] = input,
) -> dict[str, JavNativeFunction]:
    """Create the dictionary of default global built-in functions."""

    def _builtin_ask(prompt: Any = "") -> str:
        return input_fn(format_value(prompt))

    return {
        "ask": JavNativeFunction("ask", _builtin_ask, min_args=0, max_args=1),
        "length": JavNativeFunction("length", _builtin_length, min_args=1, max_args=1),
        "type_of": JavNativeFunction("type_of", _builtin_type_of, min_args=1, max_args=1),
        "to_number": JavNativeFunction("to_number", _builtin_to_number, min_args=1, max_args=1),
        "to_decimal": JavNativeFunction("to_decimal", _builtin_to_decimal, min_args=1, max_args=1),
        "to_text": JavNativeFunction("to_text", _builtin_to_text, min_args=1, max_args=1),
        "to_bool": JavNativeFunction("to_bool", _builtin_to_bool, min_args=1, max_args=1),
        "range_of": JavNativeFunction("range_of", _builtin_range_of, min_args=1, max_args=3),
        "append": JavNativeFunction("append", _builtin_append, min_args=2, max_args=2),
        "pop_item": JavNativeFunction("pop_item", _builtin_pop_item, min_args=1, max_args=2),
        "keys_of": JavNativeFunction("keys_of", _builtin_keys_of, min_args=1, max_args=1),
        "values_of": JavNativeFunction("values_of", _builtin_values_of, min_args=1, max_args=1),
        "has_key": JavNativeFunction("has_key", _builtin_has_key, min_args=2, max_args=2),
        "abs_val": JavNativeFunction("abs_val", _builtin_abs_val, min_args=1, max_args=1),
        "round_num": JavNativeFunction("round_num", _builtin_round_num, min_args=1, max_args=2),
        "floor_num": JavNativeFunction("floor_num", _builtin_floor_num, min_args=1, max_args=1),
        "ceil_num": JavNativeFunction("ceil_num", _builtin_ceil_num, min_args=1, max_args=1),
        "sum_of": JavNativeFunction("sum_of", _builtin_sum_of, min_args=1, max_args=1),
        "min_of": JavNativeFunction("min_of", _builtin_min_of, min_args=1, max_args=None),
        "max_of": JavNativeFunction("max_of", _builtin_max_of, min_args=1, max_args=None),
        "sort_list": JavNativeFunction("sort_list", _builtin_sort_list, min_args=1, max_args=1),
        "reverse_list": JavNativeFunction("reverse_list", _builtin_reverse_list_clean, min_args=1, max_args=1),
        "upper": JavNativeFunction("upper", _builtin_upper, min_args=1, max_args=1),
        "lower": JavNativeFunction("lower", _builtin_lower, min_args=1, max_args=1),
        "trim": JavNativeFunction("trim", _builtin_trim, min_args=1, max_args=1),
        "split_text": JavNativeFunction("split_text", _builtin_split_text, min_args=1, max_args=2),
        "join_text": JavNativeFunction("join_text", _builtin_join_text, min_args=1, max_args=2),
        "replace_text": JavNativeFunction("replace_text", _builtin_replace_text, min_args=3, max_args=3),
    }
