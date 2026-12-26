# JAV Native Compiler Limitations (`v0.8.0`)

The following features are **explicitly rejected** at compile time with `JavNativeCompileError` (never silently falling back to the interpreter or VM):

- Non-native stdlib modules: `http`, `random`, `time`, `text`, `concurrency` (`math`, `files`, and `json` **are** natively implemented in C11).
- `async function` / `await` expressions and concurrency primitives.
- `expect` assertions (run tests via `jav test`).
- Dynamic `any` or ambiguous heterogeneous variables whose static type cannot be determined (use optional type annotations for dynamic JSON string fields, e.g., `let name as text = obj.name`).
- Mutable globals shared across linked modules.
- Unhashable dictionary keys (`list`, `dict`).

## Platform & Runtime Limitations

- Current supported target: **`x86_64-linux-sysv`** (ELF64). macOS/ARM64/Windows backends are not yet implemented.
- Requires GNU `as`, `gcc`/`cc`, and `ar` at compile time (not at execution time).
- Generated executables dynamically link standard `libc.so` and `libm.so` (zero Python dependency).
- SSE2 register allocation (`%xmm8`–`%xmm15`) only covers non-call-crossing `f64` intervals; call-crossing floats and managed ARC slots remain on stack spill slots.
- `--debug` emits GNU assembler debug symbols (`-g`) and source-line assembly comments, but not full DWARF variable-location tables.
- Valgrind and `gdb` were not installed in the verification environment; memory-safety testing used GCC **AddressSanitizer + LeakSanitizer** (`-fsanitize=address`).
- Existing JAV parser quirk: bare keys in dictionary literals (`{true: "yes"}`) parse as strings (`"true"`). Native `JavDict` strictly enforces `true != 1` when using real boolean keys.
- Native mutable closure cells (`JavCell`) share state across nested/sibling closures; the Python interpreter and VM still treat assignments inside nested functions as local shadowing (`global_x` semantics).
