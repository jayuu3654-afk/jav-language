"""Authoritative registry of native C11 standard library modules for JAV v0.9.0."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from native.ir.types import IRType


@dataclass(frozen=True)
class NativeStdlibFn:
    """Descriptor for a C-runtime-backed native standard-library function."""

    c_symbol: str
    param_types: tuple[IRType, ...]
    return_type: IRType
    min_args: int | None = None
    has_loc: bool = False
    returns_f64_xmm: bool = False
    has_expected_tag: bool = False
    uses_box_val: bool = False


NATIVE_STDLIB_CONSTANTS: dict[str, dict[str, tuple[IRType, Any]]] = {
    "math": {
        "pi": (IRType.F64, math.pi),
        "e": (IRType.F64, math.e),
    },
}

NATIVE_STDLIB_FUNCTIONS: dict[str, dict[str, NativeStdlibFn]] = {
    "math": {
        "sqrt": NativeStdlibFn("jav_rt_math_sqrt", (IRType.F64,), IRType.F64, has_loc=True, returns_f64_xmm=True),
        "pow": NativeStdlibFn("jav_rt_math_pow", (IRType.F64, IRType.F64), IRType.F64, has_loc=True, returns_f64_xmm=True),
        "floor": NativeStdlibFn("jav_rt_math_floor", (IRType.F64,), IRType.I64),
        "ceil": NativeStdlibFn("jav_rt_math_ceil", (IRType.F64,), IRType.I64),
        "round": NativeStdlibFn("jav_rt_math_round", (IRType.F64, IRType.I64), IRType.F64, min_args=1, returns_f64_xmm=True),
        "abs": NativeStdlibFn("jav_rt_abs_f64", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "sin": NativeStdlibFn("jav_rt_math_sin", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "cos": NativeStdlibFn("jav_rt_math_cos", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "tan": NativeStdlibFn("jav_rt_math_tan", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "log": NativeStdlibFn("jav_rt_math_log", (IRType.F64,), IRType.F64, has_loc=True, returns_f64_xmm=True),
        "exp": NativeStdlibFn("jav_rt_math_exp", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "min": NativeStdlibFn("jav_rt_math_min", (IRType.F64, IRType.F64), IRType.F64, returns_f64_xmm=True),
        "max": NativeStdlibFn("jav_rt_math_max", (IRType.F64, IRType.F64), IRType.F64, returns_f64_xmm=True),
    },
    "files": {
        "exists": NativeStdlibFn("jav_rt_files_exists", (IRType.STR,), IRType.BOOL, has_loc=True),
        "is_file": NativeStdlibFn("jav_rt_files_is_file", (IRType.STR,), IRType.BOOL, has_loc=True),
        "is_dir": NativeStdlibFn("jav_rt_files_is_dir", (IRType.STR,), IRType.BOOL, has_loc=True),
        "file_size": NativeStdlibFn("jav_rt_files_size", (IRType.STR,), IRType.I64, has_loc=True),
        "read": NativeStdlibFn("jav_rt_files_read", (IRType.STR,), IRType.STR, has_loc=True),
        "read_text": NativeStdlibFn("jav_rt_files_read", (IRType.STR,), IRType.STR, has_loc=True),
        "write": NativeStdlibFn("jav_rt_files_write", (IRType.STR, IRType.STR), IRType.BOOL, has_loc=True),
        "write_text": NativeStdlibFn("jav_rt_files_write", (IRType.STR, IRType.STR), IRType.BOOL, has_loc=True),
        "append": NativeStdlibFn("jav_rt_files_append", (IRType.STR, IRType.STR), IRType.BOOL, has_loc=True),
        "append_text": NativeStdlibFn("jav_rt_files_append", (IRType.STR, IRType.STR), IRType.BOOL, has_loc=True),
        "delete_file": NativeStdlibFn("jav_rt_files_delete", (IRType.STR,), IRType.BOOL, has_loc=True),
        "make_dir": NativeStdlibFn("jav_rt_files_make_dir", (IRType.STR,), IRType.BOOL, has_loc=True),
        "create_directory": NativeStdlibFn("jav_rt_files_make_dir", (IRType.STR,), IRType.BOOL, has_loc=True),
        "list_dir": NativeStdlibFn("jav_rt_files_list_dir", (IRType.STR,), IRType.LIST, has_loc=True),
        "list_directory": NativeStdlibFn("jav_rt_files_list_dir", (IRType.STR,), IRType.LIST, has_loc=True),
    },
    "json": {
        "parse": NativeStdlibFn("jav_rt_json_parse_val", (IRType.STR,), IRType.DICT, has_loc=True, has_expected_tag=True),
        "stringify": NativeStdlibFn("jav_rt_json_stringify", (IRType.NONE,), IRType.STR, min_args=1, has_loc=True, uses_box_val=True),
        "read_file": NativeStdlibFn("jav_rt_json_read_file_val", (IRType.STR,), IRType.DICT, has_loc=True, has_expected_tag=True),
        "read_json": NativeStdlibFn("jav_rt_json_read_file_val", (IRType.STR,), IRType.DICT, has_loc=True, has_expected_tag=True),
        "write_file": NativeStdlibFn("jav_rt_json_write_file", (IRType.STR, IRType.NONE), IRType.BOOL, min_args=2, has_loc=True, uses_box_val=True),
        "write_json": NativeStdlibFn("jav_rt_json_write_file", (IRType.STR, IRType.NONE), IRType.BOOL, min_args=2, has_loc=True, uses_box_val=True),
    },
    "random": {
        "seed": NativeStdlibFn("jav_rt_random_seed", (IRType.I64,), IRType.NONE),
        "random": NativeStdlibFn("jav_rt_random_f64", (), IRType.F64, returns_f64_xmm=True),
        "decimal": NativeStdlibFn("jav_rt_random_f64", (), IRType.F64, returns_f64_xmm=True),
        "randint": NativeStdlibFn("jav_rt_random_randint", (IRType.I64, IRType.I64), IRType.I64, has_loc=True),
        "number": NativeStdlibFn("jav_rt_random_randint", (IRType.I64, IRType.I64), IRType.I64, has_loc=True),
        "uniform": NativeStdlibFn("jav_rt_random_uniform", (IRType.F64, IRType.F64), IRType.F64, has_loc=True, returns_f64_xmm=True),
        "choice": NativeStdlibFn("jav_rt_random_choice", (IRType.LIST,), IRType.I64, has_loc=True, has_expected_tag=True),
        "shuffle": NativeStdlibFn("jav_rt_random_shuffle", (IRType.LIST,), IRType.LIST),
        "secure_int": NativeStdlibFn("jav_rt_random_secure_i64", (IRType.I64, IRType.I64), IRType.I64, has_loc=True),
    },
    "time": {
        "now": NativeStdlibFn("jav_rt_time_now", (), IRType.F64, returns_f64_xmm=True),
        "monotonic_ms": NativeStdlibFn("jav_rt_time_monotonic_ms", (), IRType.F64, returns_f64_xmm=True),
        "sleep": NativeStdlibFn("jav_rt_time_sleep", (IRType.F64,), IRType.NONE, has_loc=True),
        "to_ms": NativeStdlibFn("jav_rt_time_to_ms", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "to_sec": NativeStdlibFn("jav_rt_time_to_sec", (IRType.F64,), IRType.F64, returns_f64_xmm=True),
        "year": NativeStdlibFn("jav_rt_time_year", (), IRType.I64),
        "month": NativeStdlibFn("jav_rt_time_month", (), IRType.I64),
        "day": NativeStdlibFn("jav_rt_time_day", (), IRType.I64),
        "formatted": NativeStdlibFn("jav_rt_time_formatted_utc", (IRType.STR,), IRType.STR, min_args=0),
        "parse_utc": NativeStdlibFn("jav_rt_time_parse_utc", (IRType.STR, IRType.STR), IRType.F64, has_loc=True, returns_f64_xmm=True),
    },
    "text": {
        "upper": NativeStdlibFn("jav_rt_str_upper", (IRType.STR,), IRType.STR),
        "lower": NativeStdlibFn("jav_rt_str_lower", (IRType.STR,), IRType.STR),
        "trim": NativeStdlibFn("jav_rt_str_trim", (IRType.STR,), IRType.STR),
        "split": NativeStdlibFn("jav_rt_str_split", (IRType.STR, IRType.STR), IRType.LIST),
        "join": NativeStdlibFn("jav_rt_str_join", (IRType.LIST, IRType.STR), IRType.STR),
        "replace": NativeStdlibFn("jav_rt_str_replace", (IRType.STR, IRType.STR, IRType.STR), IRType.STR),
        "starts_with": NativeStdlibFn("jav_rt_str_starts_with", (IRType.STR, IRType.STR), IRType.BOOL),
        "ends_with": NativeStdlibFn("jav_rt_str_ends_with", (IRType.STR, IRType.STR), IRType.BOOL),
        "contains": NativeStdlibFn("jav_rt_str_contains", (IRType.STR, IRType.STR), IRType.BOOL),
        "length": NativeStdlibFn("jav_rt_str_len", (IRType.STR,), IRType.I64),
        "char_len": NativeStdlibFn("jav_rt_text_char_len", (IRType.STR,), IRType.I64, has_loc=True),
        "is_valid_utf8": NativeStdlibFn("jav_rt_text_is_valid_utf8", (IRType.STR,), IRType.BOOL),
        "substring": NativeStdlibFn("jav_rt_text_substring", (IRType.STR, IRType.I64, IRType.I64), IRType.STR, has_loc=True),
        "find": NativeStdlibFn("jav_rt_text_find", (IRType.STR, IRType.STR), IRType.I64),
        "count": NativeStdlibFn("jav_rt_text_count", (IRType.STR, IRType.STR), IRType.I64),
        "repeat": NativeStdlibFn("jav_rt_str_repeat", (IRType.STR, IRType.I64), IRType.STR),
    },
    "http": {
        "get": NativeStdlibFn("jav_rt_http_get", (IRType.STR, IRType.DICT, IRType.F64), IRType.DICT, min_args=1, has_loc=True),
        "post": NativeStdlibFn("jav_rt_http_post", (IRType.STR, IRType.STR, IRType.DICT, IRType.F64), IRType.DICT, min_args=2, has_loc=True),
        "post_json": NativeStdlibFn("jav_rt_http_post_json", (IRType.STR, IRType.NONE, IRType.DICT, IRType.F64), IRType.DICT, min_args=2, has_loc=True, uses_box_val=True),
        "get_async": NativeStdlibFn("jav_rt_http_get_async", (IRType.STR, IRType.DICT, IRType.F64), IRType.TASK, min_args=1, has_loc=True),
        "post_async": NativeStdlibFn("jav_rt_http_post_async", (IRType.STR, IRType.STR, IRType.DICT, IRType.F64), IRType.TASK, min_args=2, has_loc=True),
    },
    "async": {
        "sleep": NativeStdlibFn("jav_rt_sleep_async", (IRType.F64,), IRType.TASK),
        "cancel": NativeStdlibFn("jav_rt_task_cancel", (IRType.TASK,), IRType.BOOL),
        "is_cancelled": NativeStdlibFn("jav_rt_task_is_cancelled", (IRType.TASK,), IRType.BOOL),
        "state": NativeStdlibFn("jav_rt_task_state", (IRType.TASK,), IRType.I64),
        "state_name": NativeStdlibFn("jav_rt_task_state_name", (IRType.TASK,), IRType.STR),
        "is_done": NativeStdlibFn("jav_rt_task_is_done", (IRType.TASK,), IRType.BOOL),
        "step": NativeStdlibFn("jav_rt_scheduler_step", (), IRType.NONE),
        "drain": NativeStdlibFn("jav_rt_scheduler_drain", (), IRType.NONE),
    },
    "concurrency": {
        "sleep": NativeStdlibFn("jav_rt_sleep_async", (IRType.F64,), IRType.TASK),
        "channel": NativeStdlibFn("jav_rt_channel_new", (IRType.I64,), IRType.CHANNEL, min_args=0, has_loc=True),
        "send": NativeStdlibFn("jav_rt_channel_send", (IRType.CHANNEL, IRType.NONE), IRType.TASK, has_loc=True, uses_box_val=True),
        "try_send": NativeStdlibFn("jav_rt_channel_try_send", (IRType.CHANNEL, IRType.NONE), IRType.BOOL, has_loc=True, uses_box_val=True),
        "receive": NativeStdlibFn("jav_rt_channel_receive", (IRType.CHANNEL,), IRType.TASK, has_loc=True),
        "close": NativeStdlibFn("jav_rt_channel_close", (IRType.CHANNEL,), IRType.BOOL),
        "is_closed": NativeStdlibFn("jav_rt_channel_is_closed", (IRType.CHANNEL,), IRType.BOOL),
        "size": NativeStdlibFn("jav_rt_channel_len", (IRType.CHANNEL,), IRType.I64),
        "mutex": NativeStdlibFn("jav_rt_mutex_new", (), IRType.MUTEX),
        "lock": NativeStdlibFn("jav_rt_mutex_lock", (IRType.MUTEX,), IRType.TASK),
        "unlock": NativeStdlibFn("jav_rt_mutex_unlock", (IRType.MUTEX,), IRType.BOOL, has_loc=True),
        "is_locked": NativeStdlibFn("jav_rt_mutex_is_locked", (IRType.MUTEX,), IRType.BOOL),
        "semaphore": NativeStdlibFn("jav_rt_sem_new", (IRType.I64,), IRType.SEM, min_args=0, has_loc=True),
        "acquire": NativeStdlibFn("jav_rt_sem_acquire", (IRType.SEM,), IRType.TASK),
        "release": NativeStdlibFn("jav_rt_sem_release_permit", (IRType.SEM,), IRType.BOOL),
        "available": NativeStdlibFn("jav_rt_sem_available", (IRType.SEM,), IRType.I64),
        "cancel": NativeStdlibFn("jav_rt_task_cancel", (IRType.TASK,), IRType.BOOL),
        "is_cancelled": NativeStdlibFn("jav_rt_task_is_cancelled", (IRType.TASK,), IRType.BOOL),
        "status": NativeStdlibFn("jav_rt_task_state_name", (IRType.TASK,), IRType.STR),
        "state": NativeStdlibFn("jav_rt_task_state", (IRType.TASK,), IRType.I64),
        "is_done": NativeStdlibFn("jav_rt_task_is_done", (IRType.TASK,), IRType.BOOL),
        "http_get": NativeStdlibFn("jav_rt_http_get_async", (IRType.STR, IRType.DICT, IRType.F64), IRType.TASK, min_args=1, has_loc=True),
        "http_post": NativeStdlibFn("jav_rt_http_post_async", (IRType.STR, IRType.STR, IRType.DICT, IRType.F64), IRType.TASK, min_args=2, has_loc=True),
    },
}

NATIVE_STDLIB_MODULES: frozenset[str] = frozenset(NATIVE_STDLIB_FUNCTIONS.keys())


def is_native_stdlib_module(name: str) -> bool:
    return name in NATIVE_STDLIB_MODULES
