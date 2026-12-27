"""Built-in importable standard library modules for JAV."""

from __future__ import annotations

import datetime
import math
import random
from pathlib import Path
from typing import Any

from compiler.errors import JavRuntimeError, JavTypeError, JavZeroDivisionError
from compiler.runtime import JavModule, JavNativeFunction, is_number, jav_type_name
from standard_library.concurrency_mod import build_concurrency_module
from standard_library.files_mod import build_files_module
from standard_library.http_mod import build_http_module
from standard_library.json_mod import build_json_module
from standard_library.system_mods import (
    build_environment_module,
    build_ffi_module,
    build_os_module,
    build_platform_module,
    build_process_module,
    build_system_module,
)
from standard_library.thread_mod import build_thread_module
from standard_library.builtins import (
    _builtin_abs_val,
    _builtin_ceil_num,
    _builtin_floor_num,
    _builtin_join_text,
    _builtin_length,
    _builtin_lower,
    _builtin_max_of,
    _builtin_min_of,
    _builtin_replace_text,
    _builtin_round_num,
    _builtin_split_text,
    _builtin_trim,
    _builtin_upper,
    _require_text,
)


def _math_sqrt(value: Any) -> float:
    if not is_number(value):
        raise JavTypeError(f"math.sqrt expects a number, got {jav_type_name(value)}.")
    if value < 0:
        raise JavRuntimeError(
            "Cannot take the square root of a negative number.",
            suggestion="Pass a number that is 0 or above.",
        )
    return math.sqrt(value)


def _math_pow(base: Any, exp: Any) -> int | float:
    if not is_number(base) or not is_number(exp):
        raise JavTypeError("math.pow expects two numbers.")
    try:
        return base ** exp
    except ZeroDivisionError:
        raise JavZeroDivisionError(
            "Cannot raise zero to a negative power.",
            suggestion="Use a non-negative exponent when the base is 0.",
        )
    except OverflowError:
        raise JavRuntimeError(
            "Number is too large to calculate.",
            suggestion="Use smaller numbers in math.pow.",
        )


def _math_trig(name: str, fn: Any) -> JavNativeFunction:
    def _wrapper(value: Any) -> float:
        if not is_number(value):
            raise JavTypeError(f"math.{name} expects a number, got {jav_type_name(value)}.")
        return float(fn(value))

    return JavNativeFunction(name, _wrapper, min_args=1, max_args=1)


def _build_math_module() -> JavModule:
    return JavModule(
        name="math",
        exports={
            "pi": math.pi,
            "e": math.e,
            "sqrt": JavNativeFunction("math.sqrt", _math_sqrt, 1, 1),
            "pow": JavNativeFunction("math.pow", _math_pow, 2, 2),
            "floor": JavNativeFunction("math.floor", _builtin_floor_num, 1, 1),
            "ceil": JavNativeFunction("math.ceil", _builtin_ceil_num, 1, 1),
            "round": JavNativeFunction("math.round", _builtin_round_num, 1, 2),
            "abs": JavNativeFunction("math.abs", _builtin_abs_val, 1, 1),
            "min": JavNativeFunction("math.min", _builtin_min_of, 1, None),
            "max": JavNativeFunction("math.max", _builtin_max_of, 1, None),
            "sin": _math_trig("sin", math.sin),
            "cos": _math_trig("cos", math.cos),
            "tan": _math_trig("tan", math.tan),
        },
    )


def _text_starts_with(text: Any, prefix: Any) -> bool:
    return _require_text(text, "text.starts_with").startswith(_require_text(prefix, "text.starts_with"))


def _text_ends_with(text: Any, suffix: Any) -> bool:
    return _require_text(text, "text.ends_with").endswith(_require_text(suffix, "text.ends_with"))


def _text_contains(text: Any, sub: Any) -> bool:
    return _require_text(sub, "text.contains") in _require_text(text, "text.contains")


def _build_text_module() -> JavModule:
    return JavModule(
        name="text",
        exports={
            "upper": JavNativeFunction("text.upper", _builtin_upper, 1, 1),
            "lower": JavNativeFunction("text.lower", _builtin_lower, 1, 1),
            "trim": JavNativeFunction("text.trim", _builtin_trim, 1, 1),
            "split": JavNativeFunction("text.split", _builtin_split_text, 1, 2),
            "join": JavNativeFunction("text.join", _builtin_join_text, 1, 2),
            "replace": JavNativeFunction("text.replace", _builtin_replace_text, 3, 3),
            "starts_with": JavNativeFunction("text.starts_with", _text_starts_with, 2, 2),
            "ends_with": JavNativeFunction("text.ends_with", _text_ends_with, 2, 2),
            "contains": JavNativeFunction("text.contains", _text_contains, 2, 2),
            "length": JavNativeFunction("text.length", _builtin_length, 1, 1),
        },
    )


def _rand_number(low: Any, high: Any) -> int:
    if not (isinstance(low, int) and not isinstance(low, bool)) or not (
        isinstance(high, int) and not isinstance(high, bool)
    ):
        raise JavTypeError(
            "random.number expects two whole numbers.",
            suggestion="Example: random.number with 1, 10",
        )
    if low > high:
        raise JavRuntimeError(
            "random.number minimum cannot be greater than maximum.",
            suggestion="Swap the two numbers so the smaller comes first.",
        )
    return random.randint(low, high)


def _rand_decimal() -> float:
    return random.random()


def _rand_choice(items: Any) -> Any:
    if not isinstance(items, list) or len(items) == 0:
        raise JavTypeError(
            "random.choice expects a non-empty list.",
            suggestion='Example: random.choice with ["red", "blue"]',
        )
    return random.choice(items)


def _rand_shuffle(items: Any) -> list[Any]:
    if not isinstance(items, list):
        raise JavTypeError(
            "random.shuffle expects a list.",
            suggestion="Example: random.shuffle with [1, 2, 3]",
        )
    copy = list(items)
    random.shuffle(copy)
    return copy


def _build_random_module() -> JavModule:
    return JavModule(
        name="random",
        exports={
            "number": JavNativeFunction("random.number", _rand_number, 2, 2),
            "decimal": JavNativeFunction("random.decimal", _rand_decimal, 0, 0),
            "choice": JavNativeFunction("random.choice", _rand_choice, 1, 1),
            "shuffle": JavNativeFunction("random.shuffle", _rand_shuffle, 1, 1),
        },
    )


def _time_now() -> float:
    return datetime.datetime.now().timestamp()


def _time_year() -> int:
    return datetime.datetime.now().year


def _time_month() -> int:
    return datetime.datetime.now().month


def _time_day() -> int:
    return datetime.datetime.now().day


def _time_formatted(fmt: Any = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.datetime.now().strftime(_require_text(fmt, "time.formatted"))


def _build_time_module() -> JavModule:
    return JavModule(
        name="time",
        exports={
            "now": JavNativeFunction("time.now", _time_now, 0, 0),
            "year": JavNativeFunction("time.year", _time_year, 0, 0),
            "month": JavNativeFunction("time.month", _time_month, 0, 0),
            "day": JavNativeFunction("time.day", _time_day, 0, 0),
            "formatted": JavNativeFunction("time.formatted", _time_formatted, 0, 1),
        },
    )


STDLIB_FACTORIES: dict[str, Any] = {
    "math": _build_math_module,
    "text": _build_text_module,
    "random": _build_random_module,
    "time": _build_time_module,
    "files": build_files_module,
    "json": build_json_module,
    "http": build_http_module,
    "concurrency": build_concurrency_module,
    "ffi": build_ffi_module,
    "os": build_os_module,
    "process": build_process_module,
    "environment": build_environment_module,
    "platform": build_platform_module,
    "system": build_system_module,
    "thread": build_thread_module,
}


def get_stdlib_module(
    name: str,
    *,
    sandbox_root: Path | None = None,
    scheduler: Any = None,
) -> JavModule | None:
    """Return a built-in standard library module by name, or None if unknown."""
    if name == "files":
        return build_files_module((sandbox_root or Path.cwd()).resolve())
    if name == "json":
        return build_json_module((sandbox_root or Path.cwd()).resolve())
    if name == "concurrency":
        return build_concurrency_module(scheduler)
    factory = STDLIB_FACTORIES.get(name)
    if factory is None:
        return None
    return factory()
