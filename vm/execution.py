"""Stateless opcode execution helpers for the JAV Virtual Machine."""

from __future__ import annotations

from typing import Any

from bytecode.instructions import OpCode
from compiler.errors import (
    JavAssertionError,
    JavIndexError,
    JavRuntimeError,
    JavTypeError,
    JavZeroDivisionError,
)
from compiler.runtime import (
    JavModule,
    format_value,
    is_number,
    jav_type_name,
    validate_dict_key,
    values_equal,
)


def _eval_contains(container: Any, item: Any) -> bool:
    if isinstance(container, str):
        if not isinstance(item, str):
            raise JavTypeError(
                f"Cannot check if text contains {jav_type_name(item)}.",
                suggestion="Search text using another text value.",
            )
        return item in container
    if isinstance(container, list):
        return any(values_equal(el, item) for el in container)
    if isinstance(container, dict):
        validate_dict_key(item)
        return item in container
    raise JavTypeError(
        f"Cannot check membership inside {jav_type_name(container)}.",
        suggestion="Use 'contains' or 'in' with text, a list, or a dictionary.",
    )


def exec_binary_op(op: OpCode, left: Any, right: Any) -> Any:
    """Execute arithmetic, comparison, or containment opcode."""
    if op == OpCode.BINARY_ADD:
        if is_number(left) and is_number(right):
            return left + right
        if isinstance(left, str) or isinstance(right, str):
            return format_value(left) + format_value(right)
        if isinstance(left, list) and isinstance(right, list):
            return left + right
        raise JavTypeError(
            f"Cannot add {jav_type_name(left)} and {jav_type_name(right)}.",
            suggestion="Use '+' for numbers, text concatenation, or combining two lists.",
        )

    if op == OpCode.BINARY_SUB:
        if is_number(left) and is_number(right):
            return left - right
        raise JavTypeError(
            f"Cannot subtract {jav_type_name(right)} from {jav_type_name(left)}.",
            suggestion="Use '-' only with numbers and decimals.",
        )

    if op == OpCode.BINARY_MUL:
        if is_number(left) and is_number(right):
            return left * right
        if isinstance(left, str) and isinstance(right, int) and not isinstance(right, bool):
            return left * right
        if isinstance(right, str) and isinstance(left, int) and not isinstance(left, bool):
            return right * left
        raise JavTypeError(
            f"Cannot multiply {jav_type_name(left)} and {jav_type_name(right)}.",
            suggestion="Use '*' with two numbers, or text with a whole number.",
        )

    if op == OpCode.BINARY_DIV:
        if not (is_number(left) and is_number(right)):
            raise JavTypeError(
                f"Cannot divide {jav_type_name(left)} by {jav_type_name(right)}.",
                suggestion="Use '/' only with numbers and decimals.",
            )
        if right == 0:
            raise JavZeroDivisionError(
                "Cannot divide by zero.",
                suggestion="Check that the divisor is not 0 before dividing.",
            )
        return left / right

    if op == OpCode.BINARY_MOD:
        if not (is_number(left) and is_number(right)):
            raise JavTypeError(
                f"Cannot calculate remainder for {jav_type_name(left)} and {jav_type_name(right)}.",
                suggestion="Use '%' only with numbers and decimals.",
            )
        if right == 0:
            raise JavZeroDivisionError(
                "Cannot divide by zero when finding remainder.",
                suggestion="Check that the divisor is not 0 before using '%'.",
            )
        return left % right

    if op == OpCode.BINARY_POW:
        if is_number(left) and is_number(right):
            try:
                return left ** right
            except ZeroDivisionError:
                raise JavZeroDivisionError(
                    "Cannot raise zero to a negative power.",
                    suggestion="Use a non-negative exponent when the base is 0.",
                )
            except OverflowError:
                raise JavRuntimeError(
                    "Number is too large to calculate.",
                    suggestion="Use smaller numbers in the exponent operation.",
                )
        raise JavTypeError(
            f"Cannot raise {jav_type_name(left)} to the power of {jav_type_name(right)}.",
            suggestion="Use '**' only with numbers and decimals.",
        )

    if op == OpCode.COMPARE_EQ:
        return values_equal(left, right)
    if op == OpCode.COMPARE_NEQ:
        return not values_equal(left, right)

    if op in (OpCode.COMPARE_LT, OpCode.COMPARE_LTE, OpCode.COMPARE_GT, OpCode.COMPARE_GTE):
        if (is_number(left) and is_number(right)) or (isinstance(left, str) and isinstance(right, str)):
            if op == OpCode.COMPARE_LT:
                return left < right
            if op == OpCode.COMPARE_LTE:
                return left <= right
            if op == OpCode.COMPARE_GT:
                return left > right
            return left >= right
        raise JavTypeError(
            f"Cannot compare {jav_type_name(left)} with {jav_type_name(right)}.",
            suggestion="Compare two numbers or two text values.",
        )

    if op == OpCode.CONTAINS:
        return _eval_contains(left, right)
    if op == OpCode.IN_CONTAINER:
        return _eval_contains(right, left)
    if op == OpCode.NOT_IN_CONTAINER:
        return not _eval_contains(right, left)

    raise JavRuntimeError(f"Unsupported binary opcode: {op.name}")


def exec_get_index(container: Any, index: Any) -> Any:
    if isinstance(container, (list, str)):
        if not isinstance(index, int) or isinstance(index, bool):
            raise JavTypeError(
                f"Index for {jav_type_name(container)} must be a whole number, got {jav_type_name(index)}.",
                suggestion="Use a whole number like 0 or 1 inside [ ].",
            )
        if index < -len(container) or index >= len(container):
            raise JavIndexError(
                f"Index {index} is out of range for length {len(container)}.",
                suggestion=f"Use an index between 0 and {max(0, len(container) - 1)}.",
            )
        return container[index]

    if isinstance(container, dict):
        validate_dict_key(index)
        if index not in container:
            raise JavIndexError(
                f"Key not found in dictionary: {format_value(index)}",
                suggestion="Use has_key to check if a key exists before accessing it.",
            )
        return container[index]

    raise JavTypeError(
        f"Cannot index into {jav_type_name(container)}.",
        suggestion="Indexing works on lists, text, and dictionaries.",
    )


def exec_set_index(container: Any, index: Any, value: Any) -> None:
    if isinstance(container, list):
        if not isinstance(index, int) or isinstance(index, bool):
            raise JavTypeError(
                "List index must be a whole number.",
                suggestion='Example: set items[0] to "apple"',
            )
        if index < -len(container) or index >= len(container):
            raise JavIndexError(
                f"List index {index} is out of range for length {len(container)}.",
                suggestion=f"Use an index between 0 and {max(0, len(container) - 1)}.",
            )
        container[index] = value
        return
    if isinstance(container, dict):
        validate_dict_key(index)
        container[index] = value
        return
    raise JavTypeError(
        f"Cannot assign by index on {jav_type_name(container)}.",
        suggestion="Index assignment works on lists and dictionaries.",
    )


def exec_get_attr(target: Any, name: str) -> Any:
    if isinstance(target, JavModule):
        if name not in target.exports:
            raise JavRuntimeError(
                f"Module '{target.name}' has no member '{name}'.",
                suggestion=f"Available in {target.name}: {', '.join(sorted(target.exports.keys()))}",
            )
        if target.env is not None and name in target.env.values:
            return target.env.values[name]
        return target.exports[name]
    if isinstance(target, dict):
        if name not in target:
            raise JavIndexError(
                f"Key '{name}' not found in dictionary.",
                suggestion=f"Available keys: {', '.join(format_value(k) for k in target.keys())}",
            )
        return target[name]
    raise JavTypeError(
        f"Cannot access '.{name}' on {jav_type_name(target)}.",
        suggestion="Dot access works on modules and dictionaries.",
    )


def exec_set_attr(target: Any, name: str, value: Any) -> None:
    if isinstance(target, dict):
        target[name] = value
        return
    if isinstance(target, JavModule):
        if name not in target.exports:
            raise JavRuntimeError(
                f"Module '{target.name}' has no member '{name}'.",
                suggestion=f"Available in {target.name}: {', '.join(sorted(target.exports.keys()))}",
            )
        target.exports[name] = value
        if target.env is not None:
            target.env.values[name] = value
        return
    raise JavTypeError(
        f"Cannot set field '{name}' on {jav_type_name(target)}.",
        suggestion="Dot assignment works on dictionaries and modules, e.g.: set person.age to 20",
    )


def exec_expect(matcher: str, actual: Any, expected: Any = None) -> None:
    if matcher == "to_be_true":
        if actual is not True:
            raise JavAssertionError(f"Expected true, got {format_value(actual, nested=True)}.")
        return
    if matcher == "to_be_false":
        if actual is not False:
            raise JavAssertionError(f"Expected false, got {format_value(actual, nested=True)}.")
        return
    if matcher in ("to_be_none", "to_be_nothing"):
        if actual is not None:
            raise JavAssertionError(f"Expected nothing, got {format_value(actual, nested=True)}.")
        return
    if matcher in ("to_equal", "to_be"):
        if not values_equal(actual, expected):
            raise JavAssertionError(
                f"Expected {format_value(expected, nested=True)}, got {format_value(actual, nested=True)}."
            )
        return
    if matcher == "to_not_equal":
        if values_equal(actual, expected):
            raise JavAssertionError(
                f"Expected value not to equal {format_value(expected, nested=True)}, but it did."
            )
        return
    if matcher == "to_contain":
        if not _eval_contains(actual, expected):
            raise JavAssertionError(
                f"Expected {format_value(actual, nested=True)} to contain {format_value(expected, nested=True)}."
            )
        return
    if matcher == "to_be_above":
        if not ((is_number(actual) and is_number(expected)) and actual > expected):
            raise JavAssertionError(
                f"Expected {format_value(actual, nested=True)} to be above {format_value(expected, nested=True)}."
            )
        return
    if matcher == "to_be_below":
        if not ((is_number(actual) and is_number(expected)) and actual < expected):
            raise JavAssertionError(
                f"Expected {format_value(actual, nested=True)} to be below {format_value(expected, nested=True)}."
            )
        return
    raise JavRuntimeError(f"Unknown assertion matcher: '{matcher}'.")
