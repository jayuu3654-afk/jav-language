"""Authoritative registry of native stdlib modules (`math`, `files`, `json`)."""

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
    has_loc: bool = False       # appends (filename, line) C args
    returns_f64_xmm: bool = False
    has_expected_tag: bool = False  # for json.parse / json.read_file
    uses_box_val: bool = False      # for json.stringify / json.write_file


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
}

NATIVE_STDLIB_MODULES: frozenset[str] = frozenset(NATIVE_STDLIB_FUNCTIONS.keys())


def is_native_stdlib_module(name: str) -> bool:
    return name in NATIVE_STDLIB_MODULES
