# Native Standard Library (`math`, `files`, `json`)

Implemented directly in standard C11 (`native/runtime/src/jav_stdlib.c`) and registered in `native/stdlib/module_registry.py`. Zero Python dependencies in generated executables.

## `import math` (backed by `libm`)

- Constants: `math.pi`, `math.e`.
- Functions: `sqrt(x)`, `pow(base, exp)`, `floor(x)`, `ceil(x)`, `round(x[, digits])`, `abs(x)`, `min(a, b)`, `max(a, b)`, `sin(x)`, `cos(x)`, `tan(x)`, `log(x)`, `exp(x)`.
- `math.round` uses decimal formatting round-trip to match Python rounding (e.g. `math.round(3.14159, 2) == 3.14`).
- Domain errors (`math.sqrt(-4)`, `math.log(0)`, `math.pow(0, -1)`) raise catchable typed exceptions when inside `try`/`catch`.

## `import files` (sandboxed POSIX C11)

- Functions: `exists`, `is_file`, `is_dir`, `file_size`, `read` (`read_text`), `write` (`write_text`), `append` (`append_text`), `delete_file`, `make_dir` (`create_directory`), `list_dir` (`list_directory`).
- Every path is lexically normalized (`.`/`..` resolved) and verified via `realpath` (for existing paths/symlinks) against `JAV_SANDBOX_ROOT` (defaults to current working directory).
- Escaping the sandbox raises `SecurityError` (catchable in `try`/`catch`).
- Maximum read size: 16 MB.

## `import json` (pure C11 recursive-descent parser & serializer)

- Functions: `parse(text)`, `stringify(val[, indent])`, `read_file` (`read_json`), `write_file` (`write_json`).
- Supports `null`, `bool`, integers, floats, strings (full escapes + `\uXXXX` UTF-8 decoding), lists, and dictionaries.
- Malformed JSON raises `DataError` with line/column diagnostics.
- `stringify` detects circular lists/dicts and rejects `NaN`/`Infinity` with `DataError`.
- In typed native code, use optional type annotations for dynamic JSON string fields (e.g., `let name as text = loaded.name`).

## Not Yet Native

`http`, `random`, `time`, and `concurrency` remain explicitly unsupported on the native backend (raising `JavNativeCompileError`, never falling back silently to Python).
