# Getting Started & CLI Reference

## Installation

JAV requires **Python 3.12+** and has **zero runtime dependencies**.

```bash
git clone https://github.com/jayuu3654-afk/jav-language.git
cd jav-language

# Optional: create a virtual environment for running pytest
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Running Your First Program

```bash
python3 jav.py run examples/hello.jav
```

> Tip: You can also run `python3 jav.py examples/hello.jav` or `python3 main.py run examples/hello.jav`.

## Interactive REPL

```bash
python3 jav.py
```

The REPL supports multi-line blocks (`if`, `repeat`, `while`, `for`, `function`, `try`, `test`) and built-in commands:
- `help` — show CLI help
- `version` — print version
- `vars` — display currently defined user variables
- `exit` / `quit` — exit the REPL

## Complete CLI Reference

| Command | Description |
|---|---|
| `jav.py` | Start interactive REPL |
| `jav.py run <file.jav> [--engine interpreter\|vm] [--sandbox <dir>] [--debug]` | Execute a JAV script (default: `interpreter`) |
| `jav.py run <file.jbc> [--sandbox <dir>] [--debug]` | Verify and execute compiled `.jbc` bytecode on the VM |
| `jav.py compile <file.jav> [--output <out.jbc>]` | Compile JAV source into verified `.jbc` bytecode |
| `jav.py disassemble <file.jbc\|file.jav>` | Print readable bytecode instructions |
| `jav.py verify <file.jbc>` | Check `.jbc` checksum, schema, and bytecode safety |
| `jav.py check <file.jav> [--debug]` | Parse and validate syntax without executing |
| `jav.py tokens <file.jav>` | Print the token stream from the lexer |
| `jav.py ast <file.jav>` | Print the parsed AST |
| `jav.py format <path>` | Print formatted code to stdout |
| `jav.py format <path> --check` | Check formatting; exit `1` if changes are needed |
| `jav.py format <path> --write` | Format file(s) in place |
| `jav.py analyze <path> [--strict]` | Statically analyze without executing (`--strict` fails on warnings too) |
| `jav.py test [<path>] [--verbose]` | Discover and run `test "..."` blocks |
| `jav.py init [--name <name>] [--force]` | Create a `jav.toml` project manifest |
| `jav.py install [<pkg_or_path>] [--registry <dir>]` | Install a local package or reproduce `jav.toml` |
| `jav.py uninstall <pkg>` | Remove an installed package |
| `jav.py list` | List installed packages |
| `jav.py update [<pkg>] [--registry <dir>]` | Update installed local package(s) |
| `jav.py version` | Print version information |
| `jav.py help` | Print usage help |

By default, errors display clean JAV messages with file, line, source preview, and suggestions. Pass `--debug` to see Python tracebacks while debugging the interpreter itself.
