# JAV Programming Language

**JAV** is a simple, readable, English-inspired general-purpose programming language built from scratch in Python (no `eval()` or `exec()`).

The front-end (`tokens`, `lexer`, `ast_nodes`, `parser`) is cleanly separated from the execution engine (`runtime`, `interpreter`, `standard_library`) so a bytecode VM, transpiler, or native compiler can be added in the future without rewriting the grammar or AST.

Current version: **`v0.2.0`**

## Quick Start

```bash
# Run the first milestone example
python3 jav.py run examples/hello.jav

# Run v0.2.0 standard library examples
python3 jav.py run examples/files_io.jav
python3 jav.py run examples/json_demo.jav
python3 jav.py run examples/http_demo.jav

# Restrict file I/O to a specific folder
python3 jav.py run examples/files_io.jav --sandbox .

# Start the interactive REPL
python3 jav.py

# Check syntax without executing
python3 jav.py check examples/hello.jav

# Inspect lexer tokens or AST
python3 jav.py tokens examples/hello.jav
python3 jav.py ast examples/hello.jav

# Version and help
python3 jav.py version
python3 jav.py help
```

> Add `--debug` to `run` or `check` to include Python tracebacks when debugging the interpreter itself. By default, users only see clean JAV error messages.

## Syntax Overview

JAV avoids unnecessary semicolons, colons, and curly brackets. Blocks end with `end`.

```jav
set name to "Javed"
set age to 16

show "Hello " + name
show age

if age is above 15
    show "You are growing"
else
    show "You are young"
end

repeat 3 times
    show "Welcome to JAV"
end
```

### Comments
```jav
# Single-line comment
// Also a single-line comment
```

### Data Types
| JAV Type | Example |
|---|---|
| `number` | `0`, `16`, `-5` |
| `decimal` | `3.14`, `0.5` |
| `text` | `"Hello"`, `'JAV'` (supports `\n`, `\t`, `\r`, `\"`, `\'`, `\\`, `\0`) |
| `boolean` | `true`, `false` |
| `nothing` | `nothing` |
| `list` | `[1, 2, 3]`, `["a", "b"]` |
| `dictionary` | `{name: "Javed", age: 16}` or `{"name": "Javed"}` (keyword keys like `{contains: true}` are also allowed) |

### Variables & Assignment
```jav
set score to 100
set score to score + 10
set items[0] to "mango"
set person.age to 17
```

### Operators

- **Arithmetic:** `+`, `-`, `*`, `/`, `%`, `**` (right-associative; catches overflow and `0 ** -1` cleanly), unary `-`
- **String concatenation:** `"Hello " + name` (automatically formats non-text operands when concatenated with text; `"ha" * 3` repeats text)
- **Comparisons (English & symbols):**
  - Equality: `is`, `is equal to`, `equals`, `==`
  - Inequality: `is not`, `is not equal to`, `!=`
  - Greater than: `is above`, `is greater than`, `>`
  - Less than: `is below`, `is less than`, `<`
  - Greater or equal: `is at least`, `is above or equal to`, `>=`
  - Less or equal: `is at most`, `is below or equal to`, `<=`
  - Containment: `contains`, `in`, `not in`
- **Logic (short-circuiting):** `and`, `or`, `not`
- **Equality rule:** `true is equal to 1` and `false is equal to 0` are both `false`.

### Conditions
```jav
if score is at least 90
    show "Grade: A+"
else if score is at least 80
    show "Grade: A"
else
    show "Keep going"
end
```

### Loops
```jav
repeat 5 times
    show "Hello"
end

set count to 1
while count is at most 5
    show count
    set count to count + 1
end

for each fruit in ["mango", "banana", "apple"]
    show fruit
end
```
Use `stop` to exit a loop early and `skip` to jump to the next iteration.

### Functions
```jav
function greet with name
    show "Hello " + name
end

greet with "Javed"

function add with a, b
    return a + b
end

set total to add with 5, 3
show total
```
Parenthesis call syntax (`add(5, 3)`) is also supported alongside `with` (`add with 5, 3`). Zero-argument functions can be called as standalone statements (`say_hi`), with `call say_hi`, or with `say_hi()`.

### Error Handling
```jav
try
    set result to 10 / 0
catch err
    show "Caught: " + err
end

fail "Something went wrong"
```

Uncaught errors display clear file, line, source preview, and suggestion without Python tracebacks:

```text
Error in hello.jav, line 4:
Unknown variable: username

  show username
       ^

Suggestion: Check whether the variable has been declared.
```

## Standard Library

Import modules with `import <name>` or `import <name> as <alias>`. Local files use `import "utils.jav" as utils`.

### `math`
`pi`, `e`, `sqrt`, `pow`, `floor`, `ceil`, `round`, `abs`, `min`, `max`, `sin`, `cos`, `tan`

### `text`
`upper`, `lower`, `trim`, `split`, `join`, `replace`, `starts_with`, `ends_with`, `contains`, `length`

### `random`
`number`, `decimal`, `choice`, `shuffle`

### `time`
`now`, `year`, `month`, `day`, `formatted`

### `files` (Safe, Sandboxed File I/O — new in v0.2.0)
All paths are resolved inside the active workspace/sandbox folder (set via `--sandbox <dir>` or defaulting to the working directory / script folder for out-of-tree scripts).

```jav
import files

files.make_dir with "examples/output"
files.write with "examples/output/notes.txt", "Hello!\n"
files.append with "examples/output/notes.txt", "Second line\n"

if files.exists with "examples/output/notes.txt"
    show files.read with "examples/output/notes.txt"
end

show files.list_dir with "examples/output"
```

Functions:
- `files.read(path)` — reads a UTF-8 text file (up to 10 MB)
- `files.write(path, content)` — writes UTF-8 text (creates missing parent dirs inside sandbox)
- `files.append(path, content)` — appends UTF-8 text (creates file if missing)
- `files.exists(path)` — checks if a file or directory exists inside the sandbox
- `files.is_file(path)` — checks if a path is a file
- `files.is_dir(path)` — checks if a path is a directory
- `files.make_dir(path)` — creates a directory (and parents inside sandbox)
- `files.list_dir(path = ".")` — returns a sorted list of names inside a directory

### `json` (JSON Support — new in v0.2.0)
```jav
import json

set data to json.parse with '{"name": "Javed", "score": 95}'
show data.name

set encoded to json.stringify with data, 2
json.write_file with "examples/output/data.json", data, 2
set loaded to json.read_file with "examples/output/data.json"
```

Functions:
- `json.parse(text)` — parses JSON text into JAV dictionaries, lists, numbers, booleans, or `nothing`; rejects `NaN`/`Infinity` and reports line/column on invalid JSON
- `json.stringify(value, indent = nothing)` — converts JAV values to JSON text; detects circular references and unsupported types (`function`, `module`)
- `json.read_file(path)` — reads and parses a JSON file safely inside the sandbox
- `json.write_file(path, value, indent = 2)` — serializes and writes a JSON file safely inside the sandbox

### `http` (HTTP Client — new in v0.2.0)
Built on Python's standard `urllib` with zero external dependencies.

```jav
import http
import json

set res to http.get with "https://httpbin.org/get", {Accept: "application/json"}, 10
if res.ok
    show res.status
    show res.body
end

set post_res to http.post with "https://httpbin.org/post", {name: "Javed"}, nothing, 10
show post_res.status
```

Functions:
- `http.get(url, headers = nothing, timeout = 10)`
- `http.post(url, body = nothing, headers = nothing, timeout = 10)`
  - When `body` is a `dictionary` or `list`, it is automatically encoded as JSON and `Content-Type: application/json` is added if not already set.
  - When `body` is `text`, it is sent as UTF-8 bytes.

Response dictionary (returned for 2xx, 4xx, and 5xx HTTP statuses so programs can inspect errors cleanly):
- `status` (`number`), `ok` (`boolean`), `body` (`text`), `headers` (`dictionary`), `url` (`text`)

### Global Built-in Functions
`ask`, `length`, `type_of`, `to_number`, `to_decimal`, `to_text`, `to_bool`, `range_of`, `append`, `pop_item`, `keys_of`, `values_of`, `has_key`, `abs_val`, `round_num`, `floor_num`, `ceil_num`, `sum_of`, `min_of`, `max_of`, `sort_list`, `reverse_list`, `upper`, `lower`, `trim`, `split_text`, `join_text`, `replace_text`.

## Security Limitations

- **Application-level file sandbox:** `files` and `json` file helpers reject null bytes, path traversal (`..`), symlinks pointing outside the sandbox root, and absolute paths outside the allowed folder, and enforce a 10 MB read limit. This protects against accidental or simple path-escape access, **not** OS-level process isolation or container security.
- **No arbitrary code execution:** JAV does not use `eval()` or `exec()` and does not expose shell execution APIs.
- **HTTP restrictions:** Only `http://` and `https://` URLs are allowed (blocks `file://`, `ftp://`, etc.), CRLF header injection is rejected, timeouts are capped at 120 seconds (default 10s), and responses are capped at 10 MB. There is no built-in SSRF IP-blocklist, so do not pass untrusted user URLs directly in server environments.
- **Recursion & resource limits:** Function call depth is capped (200 frames) and self-referential lists/dicts print safely as `[...]`/`{...}`, though long `while`/`repeat` loops are not CPU-time limited.

## Grammar Summary (EBNF)

```ebnf
program         := statement* EOF
statement       := show_stmt | set_stmt | if_stmt | repeat_stmt | while_stmt
                 | for_stmt | function_stmt | return_stmt | stop_stmt
                 | skip_stmt | import_stmt | try_stmt | fail_stmt | expr_stmt

show_stmt       := "show" expr ("," expr)*
set_stmt        := "set" assign_target "to" expr
assign_target   := IDENT ("[" expr "]" | "." MEMBER_NAME)*
if_stmt         := "if" expr NL block ("else" "if" expr NL block)* ("else" NL block)? "end"
repeat_stmt     := "repeat" expr ("times" | "time")? NL block "end"
while_stmt      := "while" expr NL block "end"
for_stmt        := "for" "each"? IDENT "in" expr NL block "end"
function_stmt   := "function" IDENT ("with" param_list | "(" param_list? ")")? NL block "end"
return_stmt     := "return" expr?
import_stmt     := "import" (IDENT | STRING) ("as" IDENT)?
try_stmt        := "try" NL block "catch" IDENT? NL block "end"
fail_stmt       := "fail" expr

expr            := or_expr
or_expr         := and_expr ("or" and_expr)*
and_expr        := not_expr ("and" not_expr)*
not_expr        := "not" not_expr | comparison
comparison      := additive (comp_op additive)*
additive        := multiplicative (("+" | "-") multiplicative)*
multiplicative  := unary (("*" | "/" | "%") unary)*
unary           := "-" unary | power
power           := call_with ("**" unary)?
call_with       := "call"? postfix ("with" expr ("," expr)*)?
postfix         := primary ("(" arg_list? ")" | "[" expr "]" | "." MEMBER_NAME)*
primary         := NUMBER | STRING | "true" | "false" | "nothing" | IDENT
                 | "(" expr ")" | list_literal | dict_literal
```

### Reserved Keywords
`set`, `to`, `show`, `if`, `else`, `end`, `repeat`, `while`, `for`, `in`, `function`, `with`, `return`, `call`, `stop`, `skip`, `import`, `as`, `try`, `catch`, `fail`, `true`, `false`, `nothing`, `is`, `not`, `and`, `or`, `equals`, `contains`.

## Architecture

```text
compiler/
    errors.py        # JavError hierarchy (incl. Security, File, Data, Network)
    tokens.py        # TokenType enum, keyword table, Token dataclass
    lexer.py         # Hand-written tokenizer
    ast_nodes.py     # Pure, runtime-independent AST dataclasses
    parser.py        # Recursive-descent parser
    runtime.py       # Lexical Environment, values, dict-key validation, cycle-safe formatting
    interpreter.py   # Tree-walking AST interpreter & module loader
standard_library/
    sandbox.py       # Shared path sandboxing & file size limits
    builtins.py      # Global built-in functions
    modules.py       # Registry + math, text, random, time modules
    files_mod.py     # Safe File I/O module
    json_mod.py      # JSON parsing/serialization/file module
    http_mod.py      # urllib-based HTTP client module
examples/            # Working .jav sample programs + sample_data/
tests/               # pytest suite (core + stability + files + json + http)
jav.py               # CLI (--sandbox, --debug) & interactive multi-line REPL
main.py              # Entry point wrapper
```

## Changelog

### v0.2.0
- **Stability audit & fixes:**
  - Fixed unhashable dictionary key crashes (`list`/`dict` keys in literals, indexing, assignment, `in`/`contains`, `has_key`) — now raises clean `JavTypeError`.
  - Fixed `format_value` crashing with Python `RecursionError` on cyclic lists/dicts — now prints `[...]`/`{...}`.
  - Fixed parser bug where `or` after `is above`/`is below`/`is greater than`/`is less than` could be swallowed prematurely when not followed by `equal to`.
  - Fixed dictionary literals rejecting keyword keys such as `{contains: true}` or `{in: 1}`.
  - Fixed `min_of`/`max_of` silently mixing booleans and numbers.
  - Fixed raw `OverflowError`/`ZeroDivisionError` leaks in `**` and `math.pow`.
  - Fixed raw `OSError`/`UnicodeDecodeError` leaks when reading unreadable/non-UTF-8 `.jav` files or modules.
- **New standard library modules:** `files`, `json`, `http`.
- **New CLI option:** `--sandbox <dir>` on `run`.

### v0.1.0
- Initial lexer, parser, AST, tree-walking interpreter, CLI, REPL, core stdlib (`math`, `text`, `random`, `time`), examples, and tests.

## Running Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
```

## Roadmap (Future Releases)
- Bytecode compiler and virtual machine (decoupled from Python)
- Optional static type checker and code formatter
- Native backend exploration (C / LLVM) before higher-level frameworks (Android, AI/ML, Web, Desktop, Games)
