# JAV Programming Language

**JAV** is a simple, readable, beginner-friendly general-purpose programming language built from scratch in Python (no `eval()` or `exec()`, zero runtime dependencies).

Current version: **`v0.3.0`** — see [CHANGELOG.md](CHANGELOG.md) and full documentation in [docs/index.md](docs/index.md).

## Quick Start

```bash
# Run a program
python3 jav.py run examples/hello.jav

# Start the interactive REPL
python3 jav.py

# Developer tooling (v0.3.0)
python3 jav.py format examples/hello.jav --check
python3 jav.py analyze examples/typed_demo.jav
python3 jav.py test examples/math_test.jav --verbose
```

## Example

```jav
let name as text = "Javed"
let age as number = 16

show "Hello " + name

function add(a as number, b as number) -> number
    return a + b
end

if age is above 15
    show "Sum: " + add(5, 10)
end

test "addition works"
    expect add(5, 10) to_equal 15
end
```

Classic v0.1/v0.2 syntax (`set name to "Javed"`, `function add with a, b`) remains 100% supported.

## What's Included in v0.3.0

- **Core Language (`compiler/`)**: Custom lexer, recursive-descent parser, runtime-independent AST, and tree-walking interpreter.
- **Optional Type System (`typechecker/`)**: `text`, `number`, `decimal`, `bool`, `list`, `dict`, `none`, `function`, `module`, `any` with no silent coercion and full untyped backward compatibility.
- **Standard Library (`standard_library/`)**: 28 global built-ins plus `math`, `text`, `random`, `time`, sandboxed `files`, `json`, and `http`.
- **Automatic Formatter (`formatter/`)**: Token-aware, comment-preserving formatter with round-trip parse check (`jav.py format <path> [--check | --write]`).
- **Static Analyzer (`analyzer/`)**: Zero-execution AST diagnostics `E001`–`E004`, `W001`–`W006` (`jav.py analyze <path> [--strict]`).
- **Testing Framework (`testing/`)**: Native `test "..."` / `expect` assertions with isolated test scopes (`jav.py test [<path>] [--verbose]`).
- **Local Package Manager (`packages/`)**: `jav.toml` manifest, `jav.lock.json` with SHA-256 hashes, `jav_packages/`, conflict detection, no script execution (`jav.py init|install|uninstall|list|update`). No public registry exists yet.
- **Documentation (`docs/`)**: Complete guides for syntax, types, stdlib, security model, tooling, and CLI reference.

## Project Structure

```text
compiler/           # tokens, lexer, ast_nodes, parser, runtime, interpreter, errors
standard_library/   # builtins, sandbox, math, text, random, time, files, json, http
typechecker/        # optional static & runtime type validation
formatter/          # token-aware, comment-preserving code formatter
analyzer/           # zero-execution static analyzer
packages/           # local package manager (jav.toml / jav.lock.json)
testing/            # native JAV test discovery, isolation & runner
docs/               # Markdown documentation
examples/           # runnable .jav examples + sample_data/
tests/              # pytest automated test suite
jav.py              # CLI & interactive multi-line REPL
main.py             # entry point wrapper
CHANGELOG.md        # release history
```

## Security Limitations

- File operations in `files` and `json` use application-level path sandboxing (`--sandbox <dir>` or workspace/script folder), not OS-level container isolation.
- `http` allows only `http://`/`https://`, blocks CRLF headers, enforces timeouts (default 10s, max 120s) and a 10 MB response cap, but has no built-in SSRF IP blocklist.
- `jav.py install` never runs installation scripts and only supports local paths or a configured local registry directory.
- No Python `eval()` or `exec()` is used anywhere in the language runtime.

## Running Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
```

## Documentation

- [Documentation Home](docs/index.md)
- [Getting Started & CLI Reference](docs/getting-started.md)
- [Language Guide](docs/language-guide.md)
- [Type System](docs/type-system.md)
- [Standard Library & Security Model](docs/stdlib.md)
- [Developer Tooling](docs/tooling.md)
- [Example Walkthrough](docs/examples.md)
