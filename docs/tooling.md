# Developer Tooling (v0.3.0)

## Formatter

Token-aware, comment-preserving formatter that checks round-trip parse safety before returning output:

```bash
python3 jav.py format examples/hello.jav          # Print formatted code
python3 jav.py format examples/hello.jav --check  # Exit 1 if unformatted
python3 jav.py format examples/ --write           # Format project in place
```

Formatting rules:
- 4-space indentation for blocks and multiline `[]` / `{}` / `()` literals
- Consistent spacing around operators, commas, colons, `=`, and `->`
- Tight `fn(args)` and `items[0]` spacing
- Preserves string literals, inline comments, standalone comments, and section blank lines (collapsing 3+ blank lines to 1)
- Skips `.git`, `.venv`, `__pycache__`, and `jav_packages`

## Static Analyzer

Analyzes `.jav` files using only the lexer, parser, and AST — **never executes code**:

```bash
python3 jav.py analyze program.jav
python3 jav.py analyze src/ --strict
```

| Code | Severity | Meaning |
|---|---|---|
| `E001` | error | Syntax or lexical error |
| `E002` | error | Undefined variable or function |
| `E003` | error | Type mismatch (assignment, call argument, return, invalid operator, unknown type) |
| `E004` | error | Misplaced `return`, `stop`, or `skip` |
| `W001` | warning | Unused variable |
| `W002` | warning | Unused function |
| `W003` | warning | Unused import |
| `W004` | warning | Unreachable code after `return`, `stop`, `skip`, or `fail` |
| `W005` | warning | Suspicious self-comparison, constant condition, or `bool` vs `number` equality |
| `W006` | warning | Duplicate parameter, function, dict key, or test name |

Default exit code is `1` on errors; `--strict` also exits `1` on warnings.

## Testing Framework

Write tests using `test "name" ... end` and `expect`:

```jav
function add(a as number, b as number) -> number
    return a + b
end

test "addition works"
    let result = add(5, 10)
    expect result to_equal 15
end
```

Supported matchers:
- `to_equal`, `to_not_equal`, `to_be`
- `to_contain`
- `to_be_above`, `to_be_below`
- `to_be_true`, `to_be_false`
- `to_be_none` / `to_be_nothing`

Run tests:
```bash
python3 jav.py test
python3 jav.py test tests/ --verbose
python3 jav.py test examples/math_test.jav --verbose
```

Each test runs in an isolated child scope. Exits with code `0` on full pass and `1` on any failure or error.

## Local Package Manager (`jav.toml`)

JAV provides a **local** package manager with reproducible lockfiles (`jav.lock.json`, SHA-256 hashes) and conflict detection. **There is no public JAV registry yet.**

```bash
# 1. Initialize a project (creates jav.toml and jav_packages/)
python3 jav.py init

# 2. Install from a local package folder
python3 jav.py install ./vendor/greetings

# 3. Install by name from a local registry directory
python3 jav.py install greetings --registry ./local_registry

# 4. Reproduce dependencies recorded in jav.toml
python3 jav.py install

# 5. Inspect, update, or remove packages
python3 jav.py list
python3 jav.py update
python3 jav.py uninstall greetings
```

A local package folder contains `jav_package.toml` (or `jav.toml`):

```toml
[package]
name = "greetings"
version = "1.0.0"
entry = "main.jav"
description = "Greeting helpers"

[dependencies]
# optional: core = "^1.0.0"
```

Safety guarantees:
- Validates package name, semantic version (`X.Y.Z`), and entry path containment before copying.
- Checks dependency version constraints (`==`, `>=`, `<=`, `>`, `<`, `^`, exact) and rolls back cleanly on failure.
- Never executes installation scripts.
- Displays package name, version, source path, and entry file on install.
