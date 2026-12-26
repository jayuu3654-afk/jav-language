# Changelog

All notable changes to the JAV programming language are documented here.

## [0.7.0] - 2026-12-26

### Added
- **Ownership Model & Automatic Reference Counting (`native/ownership/`)**: Formal ownership analysis, explicit IR `RETAIN`/`RELEASE` insertion (retain-before-release on `COPY`, producer pre-release, self-assignment & `append(xs, v)` safety, prologue zero-init), and `verify_ownership` enforcing no borrowed-param release, no non-managed release, no producer aliasing, and complete release on every `RET`.
- **Native Runtime ABI v2 (`native/runtime/` — `libjav_rt.a`)**: Added `jav_rt_abi_version()`, allocation tracking (`g_live_str/list/dict`, total allocs/frees, peak live), `JAV_RT_REPORT_STATS=1` / `JAV_RT_REPORT_LEAKS=1` diagnostics, NULL-safe retain/release, use-after-free & double-free traps, `jav_rt_list_get` +1 retention, and cached ASan/LSan archive (`libjav_rt_asan.a`).
- **Native Dictionaries (`JavDict`)**: Open-addressing FNV-1a hash table preserving insertion order (`head`/`tail`/`prev`/`next`), tombstones, resizing at 70% load factor, strict `true != 1` bool/int key separation, unhashable key rejection, nested container field-type propagation (`a.b.c`), `d.field`, `d[k]`, `length`, `has_key`, `contains`/`in`/`not in`, `keys_of`, `values_of`, `for each k in d`.
- **Native Multi-Module Linking (`native/modules/`)**: Local `.jav` and `jav_packages/<name>/` dependency discovery, topological ordering, circular-import & missing-module errors, duplicate function checks, deterministic symbol mangling (`mod_<module>__<fn>`), and topological module init functions (`mod_<module>__init`).
- **Linear-Scan Register Allocation (`native/backend/register_allocation/`)**: Allocates `i64`/`bool` slots across callee-saved GP registers (`%rbx`, `%r12`–`%r15`) with loop-aware live intervals, automatic spilling, `verify_regalloc`, 16-byte stack alignment, and `--no-regalloc` CLI toggle. Measured **1.55x speedup** (64.50 ms vs 100.06 ms) on a CPU-bound 20M-iteration loop.
- **CLI & Diagnostics**: Added `jav memory --native [--stats|--leaks|--objects]` and `--no-regalloc` flag; expanded `.javbuild.json` with `abi_version`, `arc_enabled`, `regalloc_enabled`, `regalloc_stats`, `sanitize_address`, and `modules`.
- **Tests, Benchmarks & Docs**: Added `tests/test_native_v07.py` (ownership verifier, ASan/LSan stress tests, dict parity + bool!=1 + C runtime remove/clear/tombstone harness, multi-module linking, regalloc spilling & verifier), updated `benchmarks/benchmark_native.py` to use **identical workloads** across all engines with medians, and added `docs/native-ownership.md`, `docs/native-dictionaries.md`, `docs/native-modules.md`, `docs/native-register-allocation.md`, `docs/native-memory-safety.md`.

### Changed
- Bumped version to `0.7.0`.
- Protected `RETAIN`, `RELEASE`, and `DICT_*` ops in `native/ir/optimizer.py` and cleaned up 7+ stack-argument runtime calls via `_emit_rt_call`.
- Updated `tests/test_native_compiler.py` (removed dictionaries from unsupported list).

### Known Limitations
- Native cyclic garbage collection (self-referential/mutually-referential lists/dicts) is deferred.
- Valgrind and `gdb` are unavailable in this environment; memory safety was verified via GCC AddressSanitizer + LeakSanitizer (`-fsanitize=address`).

## [0.6.0] - 2026-12-26

### Added
- **JAV IR (`native/ir/`)**: Target-independent typed 3-address IR (`i64`, `f64`, `bool`, `str`, `list`, `none`, `void`) with CFG basic blocks, terminators, IR verifier (`verify_ir_module`), and readable IR disassembler (`inspect-ir`).
- **IR Optimization Pipeline (`native/ir/optimizer.py`)**: Conservative `-O0`, `-O1` (constant propagation, folding, copy propagation, constant branch folding, unreachable block elimination), and `-O2` (local CSE, dead pure def elimination) with verifier run before and after optimization.
- **Direct x86-64 Machine-Code Backend (`native/backend/x86_64_sysv.py`)**: Emits AT&T-syntax x86-64 System V AMD64 assembly directly from JAV IR (zero C/Python transpilation of user code) and assembles real ELF64 `.o` object files via GNU `as`. Supports SSE2 `f64`, pure integer ops, SysV register args + stack spill for 7+ args, and immortal `.rodata` string literals.
- **Native Runtime (`native/runtime/` — `libjav_rt.a`)**: Standalone C11 ABI library (zero Python deps) with refcounted `JavStr` and `JavList`, runtime init/shutdown, floor modulo, integer pow, formatting (`%.17g` matching Python doubles), I/O, and formatted JAV panics.
- **Native Linker & Build Metadata (`native/linker/`, `native/executable.py`)**: Safe subprocess-array build of cached `libjav_rt.a` + static linking into standalone 22.7 KB ELF64 executables with `.javbuild.json` sidecar metadata.
- **CLI Commands**: `compile --target native [-O0|-O1|-O2] [--debug] [--output <exe>]`, `run --engine native`, `inspect-ir`, `inspect-native`, `targets`.
- **Verification & Benchmarks**: `tests/test_native_compiler.py` (3-way interpreter/VM/native differential tests, unsupported-feature errors, IR verifier, and mandatory standalone ELF64 independence test with `file` + `ldd`) and `benchmarks/benchmark_native.py`.
- **Docs**: `docs/native-compiler.md`, `docs/native-runtime.md`, `docs/native-abi.md`, `docs/native-optimization.md`, `docs/native-limitations.md`.

### Changed
- Bumped version to `0.6.0`.

## [0.5.0] - 2026-12-26

### Added
- **Logical Object Model & Memory Manager (`memory/`)**:
  - Clear separation between unboxed primitives and heap-managed objects (`ObjectKind`).
  - `JavHeap`, `JavAllocator`, `MemoryLimits`, `MemoryStats`, `RootSet`, `ManagedInstance`.
  - Safe double-free detection, emergency GC retry, and `ResourceHandle`/`ResourceRegistry` explicit cleanup.
- **Mark-and-Sweep Garbage Collector (`jav_gc/`)**:
  - Iterative BFS mark-and-sweep collector (`MarkSweepGC`) handling cyclic graphs, closures, fast local slots, cached modules, and scheduler tasks.
  - Named `jav_gc/` to avoid shadowing Python's built-in `gc` module.
- **Cooperative Async/Await & Concurrency (`concurrency/` + `standard_library/concurrency_mod.py`)**:
  - Contextual `async function` and `await` expressions.
  - `JavTask`, `JavFuture`, `CancellationToken`, `CooperativeScheduler` (timers, round-robin interleaving, deadlock detection), `JavChannel`, `JavMutex`, `JavSemaphore`, and non-blocking async HTTP futures.
  - `NativeThreadBackend` abstract interface for future native OS threading.
- **VM Optimizations & `JBC v2` (Backward-Compatible with `JBC v1`)**:
  - Indexed local variable slots (`LOAD_FAST`, `STORE_FAST`) for leaf functions.
  - Safe bytecode optimizer (`bytecode/optimizer.py`): constant folding, `NOP`/dead-const removal, jump threading.
  - Flattened inner VM dispatch loop with inline integer fast paths.
  - `JBC v2` opcodes (`LOAD_FAST`, `STORE_FAST`, `MAKE_ASYNC_FUNCTION`, `AWAIT_VALUE`); serializer loads both `v1` and `v2`.
- **CLI Commands**: `memory [--stats|--objects|--gc|--limits]` and `--optimize` flag on `compile` and `run --engine vm`.
- **Docs & Examples**: `docs/memory-gc.md`, `docs/concurrency.md`, `examples/async_demo.jav`, `examples/concurrency_demo.jav`.
- **New Error Types**: `JavMemoryError`, `JavResourceError`, `JavCancelledError`.

### Changed
- Bumped version to `0.5.0`.

## [0.4.0] - 2026-12-26

### Added
- **Architecture & Language Specs**: Added `JAV_LANGUAGE_SPECIFICATION.md`, `JAV_LONG_TERM_ARCHITECTURE.md`, and `docs/bytecode-design.md`.
- **Bytecode Compiler (`bytecode/`)**:
  - Independent stack-based `JBC v1` instruction set (`OpCode` enum, source locations, opcode docs).
  - AST-to-bytecode compiler supporting variables, expressions, short-circuit `and`/`or`, `if`/`else if`/`else`, `repeat`/`while`/`for each`, `stop`/`skip` (incl. inside `try`), functions, recursion, closures, lists, dicts, optional type annotations, module imports, `try`/`catch`/`fail`, `expect`, and skipping `test` blocks on run.
  - Constant pool with `bool`/`int` distinction, human-readable disassembler, and static bytecode verifier (opcode, operand, constant index, jump bounds, function metadata, stack-depth worklist, and `POP_TRY` balance).
  - Safe `.jbc` binary serializer (`JAVB` magic, uint16 version, uint32 flags, SHA-256 integrity checksum, uint32 length, strict JSON payload — zero `pickle`).
- **Virtual Machine (`vm/`)**:
  - Separate stack-based VM with explicit operand stack, call frames, lexical scopes, closures, exception handler unwinding, readable call-stack traces, stdlib bridge, and local package imports.
- **CLI Commands**: `compile`, `run --engine <interpreter|vm>`, `run <file.jbc>`, `disassemble`, `verify`.
- **Differential Tests & Benchmarks**: Added `tests/test_bytecode_vm.py`, `tests/test_differential.py`, and `benchmarks/benchmark_vm.py`.

### Fixed
- Captured call-frame stack snapshot before exception unwinding in `VirtualMachine` so `last_stack_trace` preserves the full call stack (`<module>` → `outer` → `inner`).
- Recognized VM `JavClosure` in `jav_type_name()` and `value_matches_type()` for `function` annotations.

### Changed
- Bumped version to `0.4.0`.

## [0.3.0] - 2026-12-26

### Added
- **Optional Type System (`typechecker/`)**:
  - `let name as text = "Javed"`, `set age as number to 16`, and untyped `let x = 5` alongside full backward compatibility with `set x to 5`.
  - Function parameter and return type annotations: `function add(a as number, b as number) -> number` and `function add with a as number, b as number -> number`.
  - Supported canonical types: `text`, `number`, `decimal`, `bool`, `list`, `dict`, `none`, `function`, `module`, `any` (with aliases `string`, `int`, `float`, `boolean`, `dictionary`, `nothing`).
  - Runtime type validation on annotated assignments, re-assignments, function arguments, and return values with zero silent type conversions.
- **Automatic Formatter (`formatter/`)**:
  - Token-aware, comment-preserving formatter with round-trip parse safety check.
  - CLI: `jav format <path>`, `jav format <path> --check`, `jav format <path> --write`.
  - Supports single files and whole-project recursive formatting.
- **Static Analyzer (`analyzer/`)**:
  - Zero-execution AST analyzer checking `E001` syntax errors, `E002` undefined variables, `E003` type mismatches (including call-site parameter types and return types), `E004` misplaced `return`/`stop`/`skip`, `W001` unused variables, `W002` unused functions, `W003` unused imports, `W004` unreachable code, `W005` suspicious comparisons / constant conditions, and `W006` duplicate declarations.
  - CLI: `jav analyze <path>` and `jav analyze <path> --strict`.
- **Local Package Manager (`packages/`)**:
  - Manifest `jav.toml`, lockfile `jav.lock.json` with SHA-256 integrity hashes, and local install directory `jav_packages/`.
  - Supports local directory packages and an optional local registry directory (`--registry <dir>`, `JAV_REGISTRY`, or `[registry].path`). Does **not** pretend a public registry exists.
  - Dependency conflict detection, metadata validation, atomic copy/rollback, and zero script execution.
  - Interpreter automatically resolves `import <pkg>` from `jav_packages/<pkg>/`.
  - CLI: `jav init`, `jav install`, `jav uninstall`, `jav list`, `jav update`.
- **Built-in Testing Framework (`testing/`)**:
  - Native `test "name" ... end` blocks and `expect` assertions (`to_equal`, `to_not_equal`, `to_be`, `to_contain`, `to_be_above`, `to_be_below`, `to_be_true`, `to_be_false`, `to_be_none`).
  - Auto-discovers `tests/*.jav`, `test_*.jav`, and `*_test.jav`; isolates each test in its own child scope; non-zero exit code on failure.
  - CLI: `jav test [<path>] [--verbose]`.
- **Documentation System (`docs/`)**:
  - Comprehensive guides covering installation, language syntax, type system, stdlib & security model, developer tools, and examples.

### Changed
- Bumped version to `0.3.0`.
- Added `JavAssertionError` and `JavPackageError` subclasses to `compiler/errors.py`.

## [0.2.0] - 2026-12-26

### Added
- `files` stdlib module (sandboxed `read`, `write`, `append`, `exists`, `is_file`, `is_dir`, `make_dir`, `list_dir`).
- `json` stdlib module (`parse`, `stringify`, `read_file`, `write_file`).
- `http` stdlib module (`get`, `post` via stdlib `urllib` with URL scheme checks, CRLF header checks, timeouts, and 10 MB cap).
- `--sandbox <dir>` CLI flag on `run`.
- `JavSecurityError`, `JavFileError`, `JavDataError`, and `JavNetworkError`.

### Fixed
- Unhashable dictionary keys now raise `JavTypeError` instead of raw Python `TypeError`.
- Cyclic lists/dicts format safely as `[...]`/`{...}` instead of causing `RecursionError`.
- Parser no longer swallows `or` after `is above`/`is below`/`is greater than`/`is less than` when `equal to` is absent.
- Dictionary literals now allow keyword keys such as `{contains: true}`.
- `min_of`/`max_of` reject mixed booleans and numbers.
- Handled `OverflowError`/`ZeroDivisionError` in `**` and `math.pow`, and `OSError`/`UnicodeDecodeError` in file/module reads.

## [0.1.0] - 2026-12-26

### Added
- Custom hand-written lexer, recursive-descent parser, runtime-independent AST, and tree-walking interpreter (no `eval()`/`exec()`).
- Core language features, global built-ins, `math`/`text`/`random`/`time` modules, CLI, interactive REPL, examples, and pytest suite.
