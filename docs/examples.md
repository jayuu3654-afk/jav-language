# Example Programs

Run any example from the repository root with `python3 jav.py run <file>`:

| Example | What It Demonstrates |
|---|---|
| `examples/hello.jav` | Milestone 1: variables, `show`, `if`/`else`, `repeat` |
| `examples/variables.jav` | Types, arithmetic, string concatenation, `type_of` |
| `examples/conditions.jav` | `if` / `else if` / `else`, logical & English comparisons |
| `examples/loops.jav` | `repeat`, `while`, `for each`, `skip`, `stop` |
| `examples/functions.jav` | Functions, `return`, recursion, closures, zero-arg calls |
| `examples/collections.jav` | Lists, dictionaries, mutation, built-in collection helpers |
| `examples/modules.jav` + `utils.jav` | Importing `math`, `text`, and local `.jav` modules |
| `examples/errors.jav` | `try` / `catch` / `fail` error handling |
| `examples/files_io.jav` | Sandboxed `files` read/write/append/mkdir/list_dir + traversal block |
| `examples/json_demo.jav` | `json.parse`, `json.stringify`, `read_file`, `write_file`, error handling |
| `examples/http_demo.jav` | `http.get`, `http.post` with JSON, URL scheme check |
| `examples/typed_demo.jav` | v0.3.0 `let ... as <type> = ...`, typed functions, runtime type errors |
| `examples/math_test.jav` | v0.3.0 native `test` / `expect` suite (run via `jav.py test examples/math_test.jav --verbose`) |

Try formatting and analyzing any example:

```bash
python3 jav.py format examples/typed_demo.jav --check
python3 jav.py analyze examples/typed_demo.jav
python3 jav.py test examples/math_test.jav --verbose
```
