# JAV Native Compiler Limitations (`v0.7.0`)

The following features are **explicitly rejected** at compile time with `JavNativeCompileError` (never silently falling back to the interpreter or VM):

- Built-in Python-hosted stdlib module imports (`import math`, `import http`, `import files`, `import json`, etc.) — local `.jav` and local `jav_packages/<name>/` modules **are** supported.
- `try` / `catch` exception-handling blocks (runtime errors terminate with exit code `1` and formatted stderr message).
- Nested functions and closures capturing outer variables.
- `async function` / `await` expressions and concurrency primitives.
- `expect` assertions (run tests via `jav.py test`).
- Dynamic `any` or ambiguous heterogeneous variables whose static type cannot be determined.
- Indirect/first-class function calls (`let f = fn; f()`).
- Mutable globals shared across linked modules.
- Unhashable dictionary keys (`list`, `dict`).

## Platform & Runtime Limitations

- Current supported target: **`x86_64-linux-sysv`** (ELF64). macOS/ARM64/Windows backends are not yet implemented.
- Requires GNU `as`, `gcc`/`cc`, and `ar` at compile time (not at execution time).
- Generated executables dynamically link standard `libc.so` and `libm.so` (zero Python dependency).
- **Cyclic native GC is not yet implemented:** ARC deterministically frees all acyclic `JavStr`, `JavList`, and `JavDict` objects to `0` live allocations, but self-referential or mutually-referential lists/dicts will remain allocated until process exit (reported by `JAV_RT_REPORT_LEAKS=1`).
- Linear-scan register allocation targets `i64`/`bool` slots across the 5 callee-saved GP registers (`%rbx`, `%r12`–`%r15`). `f64` (SSE2) and managed ARC slots remain in stack slots.
- `--debug` emits GNU assembler debug symbols (`-g`) and source-line assembly comments, but not full DWARF variable-location tables.
- Valgrind and `gdb` were not installed in the verification environment; memory-safety testing used GCC **AddressSanitizer + LeakSanitizer** (`-fsanitize=address`).
- Existing JAV parser quirk: bare keys in dictionary literals (`{true: "yes"}`) parse as strings (`"true"`). Native `JavDict` strictly enforces `true != 1` when using real boolean keys (unlike Python's `dict`).
