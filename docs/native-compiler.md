# JAV Native Compiler (`v0.6.0`)

## Selected Backend & Justification

Probed host environment: **Linux x86-64** (`GNU assembler 2.44`, `gcc 14.2.0`, `GNU ld 2.44`, `ar`, `file`, `ldd`). LLVM/Clang/Rust/Zig/llvmlite were **not** installed.

JAV `v0.6.0` uses a **direct x86-64 System V AMD64 assembly backend** (`native/backend/x86_64_sysv.py`):
- User JAV programs are **not** transpiled to C or Python.
- Pipeline: `JAV Source (.jav)` → `Lexer` → `Parser` → `AST` → `JAV IR (CFG / Basic Blocks)` → `IR Verifier` → `IR Optimizer (-O0/-O1/-O2)` → `x86-64 Assembly (.s)` → `GNU as (ELF64 .o)` → `gcc/ld link with libjav_rt.a` → **Standalone ELF64 Executable**.
- Zero external Python dependencies.
- `NativeBackend` abstract interface (`native/backend/backend_interface.py`) keeps future backends (AArch64, LLVM, WASM) cleanly decoupled from the frontend, IR, verifier, and optimizer.

## Supported Native Subset

- Primitives: integers (`i64`), decimals (`f64`), booleans (`bool`), strings (`str`), `nothing` (`none`).
- Variables: `set` and `let` with optional type annotations (`number`, `decimal`, `bool`, `text`, `list`, `none`).
- Arithmetic: `+`, `-`, `*`, `/`, `%`, `**`, unary `-`, string concat & repetition.
- Comparisons & logic: `==`, `!=`, `<`, `<=`, `>`, `>=`, `contains`, `in`, `not in`, short-circuit `and`/`or`, `not`.
- Control flow: `if`/`else if`/`else`/`end`, `while`, `repeat N times` (with negative-count check), `for each` over lists/strings, `stop`, `skip`.
- Functions: declarations, arbitrary argument counts (first 6 in SysV registers `%rdi`–`%r9`, extras spilled onto stack), return values, recursion, zero-arg bare calls.
- Lists: literals, negative indexing, bounds checks, mutation, `length`, `append`, `pop_item`.
- Built-ins wired to `libjav_rt.a`: `length`, `to_text`, `type_of`, `to_bool`, `abs_val`, `upper`, `lower`, `trim`, `ask`, `show`, `fail`.
- Test blocks (`test "..."`) are skipped during native compilation (matching `run`).

## CLI Usage

```bash
python3 jav.py targets
python3 jav.py inspect-ir examples/hello.jav -O1
python3 jav.py compile examples/hello.jav --target native -O2 --output hello_bin
python3 jav.py compile examples/hello.jav --target native --debug --output hello_dbg
python3 jav.py inspect-native hello_bin
python3 jav.py run examples/hello.jav --engine native -O2
```

Every build emits a `<exe>.javbuild.json` sidecar containing compiler version, target triple, optimization level, build mode, IR counts, executable size, and compile duration.

## Toolchain Dependencies

- Assembly: `as` (GNU binutils)
- Runtime build & linking: `gcc` (or `cc`), `ar`, standard `libc` + `libm`
- Inspection (optional): `file`, `ldd`

Generated executables depend **only** on standard C/math libraries (`libc.so`, `libm.so`) — **zero Python runtime dependency**.
