# JAV Native Compiler Limitations (`v0.6.0`)

The following features are **explicitly rejected** at compile time with `JavNativeCompileError` (never silently falling back to the interpreter or VM):

- Dictionaries (`dict`) and dictionary literals/access
- `import` statements (stdlib modules, local `.jav` files, `jav_packages/`)
- `try` / `catch` exception-handling blocks (runtime errors terminate with exit code `1` and formatted stderr message)
- Nested functions and closures capturing outer variables
- `async function` / `await` expressions and concurrency primitives
- `expect` assertions (run tests via `jav.py test`)
- Dynamic `any` or ambiguous heterogeneous variables whose static type cannot be determined
- Indirect/first-class function calls (`let f = fn; f()`)

## Platform & Runtime Limitations

- Current supported target: **`x86_64-linux-sysv`** (ELF64). macOS/ARM64/Windows backends are not yet implemented.
- Requires GNU `as`, `gcc`/`cc`, and `ar` at compile time (not at execution time).
- Generated executables dynamically link standard `libc.so` and `libm.so` (zero Python dependency).
- Automatic compiler-emitted scope-exit `RELEASE` calls for temporary strings/lists inside long-running loops and a native mark-and-sweep GC are not yet implemented — long-running native loops creating many dynamic strings/lists will currently leak heap memory until process exit.
- No global register allocator yet (IR virtual slots live in stack frame offsets `-8*k(%rbp)` and load into registers per instruction).
- `--debug` emits GNU assembler debug symbols (`-g`) and source-line assembly comments, but not full DWARF variable-location tables.
