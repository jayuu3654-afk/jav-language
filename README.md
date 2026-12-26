# JAV Programming Language

**JAV** is a simple, readable, English-inspired general-purpose programming language built from scratch in Python (no `eval()` or `exec()`).

The front-end (`tokens`, `lexer`, `ast_nodes`, `parser`) is cleanly separated from the execution engine (`runtime`, `interpreter`, `standard_library`) so a bytecode VM, transpiler, or native compiler can be added in the future without rewriting the grammar or AST.

## Quick Start

```bash
# Run the first milestone example
python3 jav.py run examples/hello.jav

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
| `text` | `"Hello"`, `'JAV'` (supports `\n`, `\t`, `\r`, `\"`, `\'`, `\\`) |
| `boolean` | `true`, `false` |
| `nothing` | `nothing` |
| `list` | `[1, 2, 3]`, `["a", "b"]` |
| `dictionary` | `{name: "Javed", age: 16}` or `{"name": "Javed"}` |

### Variables & Assignment
```jav
set score to 100
set score to score + 10
set items[0] to "mango"
set person.age to 17
```

### Operators

- **Arithmetic:** `+`, `-`, `*`, `/`, `%`, `**` (right-associative), unary `-`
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

### Modules & Standard Library
```jav
import math
import text as t
import "utils.jav" as utils

show math.sqrt with 81
show t.upper with "jav"
show utils.square with 6
```
Built-in modules:
- `math`: `pi`, `e`, `sqrt`, `pow`, `floor`, `ceil`, `round`, `abs`, `min`, `max`, `sin`, `cos`, `tan`
- `text`: `upper`, `lower`, `trim`, `split`, `join`, `replace`, `starts_with`, `ends_with`, `contains`, `length`
- `random`: `number`, `decimal`, `choice`, `shuffle`
- `time`: `now`, `year`, `month`, `day`, `formatted`

Local `.jav` module imports are cached and checked for circular imports.

### Global Built-in Functions
`ask`, `length`, `type_of`, `to_number`, `to_decimal`, `to_text`, `to_bool`, `range_of`, `append`, `pop_item`, `keys_of`, `values_of`, `has_key`, `abs_val`, `round_num`, `floor_num`, `ceil_num`, `sum_of`, `min_of`, `max_of`, `sort_list`, `reverse_list`, `upper`, `lower`, `trim`, `split_text`, `join_text`, `replace_text`.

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

## Grammar Summary (EBNF)

```ebnf
program         := statement* EOF
statement       := show_stmt | set_stmt | if_stmt | repeat_stmt | while_stmt
                 | for_stmt | function_stmt | return_stmt | stop_stmt
                 | skip_stmt | import_stmt | try_stmt | fail_stmt | expr_stmt

show_stmt       := "show" expr ("," expr)*
set_stmt        := "set" assign_target "to" expr
assign_target   := IDENT ("[" expr "]" | "." IDENT)*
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
postfix         := primary ("(" arg_list? ")" | "[" expr "]" | "." IDENT)*
primary         := NUMBER | STRING | "true" | "false" | "nothing" | IDENT
                 | "(" expr ")" | list_literal | dict_literal
```

### Reserved Keywords
`set`, `to`, `show`, `if`, `else`, `end`, `repeat`, `while`, `for`, `in`, `function`, `with`, `return`, `call`, `stop`, `skip`, `import`, `as`, `try`, `catch`, `fail`, `true`, `false`, `nothing`, `is`, `not`, `and`, `or`, `equals`, `contains`.

## Architecture

```text
compiler/
    errors.py        # JavError hierarchy & beginner-friendly error formatter
    tokens.py        # TokenType enum, keyword table, Token dataclass
    lexer.py         # Hand-written tokenizer
    ast_nodes.py     # Pure, runtime-independent AST dataclasses
    parser.py        # Recursive-descent parser
    runtime.py       # Lexical Environment, values, control signals
    interpreter.py   # Tree-walking AST interpreter & module loader
standard_library/
    builtins.py      # Global built-in functions
    modules.py       # math, text, random, time modules
examples/            # Working .jav sample programs
tests/               # pytest suite (lexer, parser, interpreter, errors, modules, cli)
jav.py               # CLI & interactive multi-line REPL
main.py              # Entry point wrapper
```

## Key Design Decisions

1. **Both `with` and `(...)` call syntax:** `greet with "Javed"` matches JAV's English style, while `greet("Javed")` works naturally for arithmetic-heavy expressions and learners coming from other languages.
2. **Paren-less `with` binds tightly to argument expressions:** `show "Sum: " + add with 5, 3` evaluates `add(5, 3)` first and concatenates the result; `add with 2 + 3, 4 * 5` passes `5` and `20`. Use parentheses when combining a `with` call as the left operand of another binary operator: `(add with 1, 2) + 3`.
3. **Function-level scoping with block sharing:** `set` inside `if`/`repeat`/`while`/`for` updates variables in the enclosing scope; `set` inside a `function` creates/updates locals without clobbering globals. Closures capture their defining environment.
4. **No `eval()` or `exec()`:** Verified automatically by `tests/test_interpreter.py`.
5. **Zero runtime dependencies:** Only Python 3.12+ standard library is required to run JAV programs (`pytest` is only needed for running tests).

## Running Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest
```

## Roadmap

Current version (`v0.1.0`) delivers the core language interpreter, standard library basics, CLI, REPL, examples, and tests. Planned future phases (not yet implemented):
- Bytecode compiler and virtual machine (decoupled from Python)
- File I/O, JSON, and HTTP standard library modules
- Static type hints / optional checker and formatter
- Native backend exploration (C / LLVM) before building higher-level frameworks (Android, AI/ML, Web, Desktop, Games)
