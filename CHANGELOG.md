# Changelog

All notable changes to the JAV programming language are documented here.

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
