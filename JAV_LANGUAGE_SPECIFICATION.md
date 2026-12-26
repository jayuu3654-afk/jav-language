# JAV Language Specification (v0.4.0)

This specification defines the observable syntax, types, scoping, evaluation, error, and module semantics that both the reference **tree-walking interpreter** and the **JAV Virtual Machine (VM)** must satisfy.

## 1. Lexical Structure

- Encoding: UTF-8 source files (`.jav`). Line endings `\r\n` and `\n` are normalized.
- Comments: `# ...` and `// ...` until end of line.
- Identifiers: `[A-Za-z_][A-Za-z0-9_]*`.
- Reserved keywords: `set`, `let`, `to`, `show`, `if`, `else`, `end`, `repeat`, `while`, `for`, `in`, `function`, `with`, `return`, `call`, `stop`, `skip`, `import`, `as`, `try`, `catch`, `fail`, `true`, `false`, `nothing`, `is`, `not`, `and`, `or`, `equals`, `contains`.
- Literals:
  - Numbers: integers (`42`) and decimals (`3.14`).
  - Strings: `'...'` or `"..."` with escapes `\n`, `\t`, `\r`, `\\`, `\"`, `\'`, `\0`.
  - Booleans: `true`, `false`.
  - Empty value: `nothing`.
- Punctuation & operators: `+`, `-`, `*`, `/`, `%`, `**`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `=`, `->`, `(`, `)`, `[`, `]`, `{`, `}`, `,`, `:`, `.`.

## 2. Values and Runtime Types

| Canonical Type | Aliases | Runtime Representation | `type_of(x)` |
|---|---|---|---|
| `text` | `string` | UTF-8 string | `"text"` |
| `number` | `int` | integer or decimal (excludes `bool`) | `"number"` / `"decimal"` |
| `decimal` | `float` | floating-point decimal | `"decimal"` |
| `bool` | `boolean` | `true` or `false` | `"boolean"` |
| `list` | — | ordered mutable sequence | `"list"` |
| `dict` | `dictionary` | mutable key-value map (hashable keys only) | `"dictionary"` |
| `none` | `nothing` | `nothing` | `"nothing"` |
| `function` | — | closure or native built-in function | `"function"` |
| `module` | — | namespace mapping of exports | `"module"` |
| `any` | — | matches any value | (dynamic) |

- **Equality**: `true == 1` and `false == 0` are both `false`.
- **Truthiness**: `false`, `nothing`, `0`, `0.0`, `""`, `[]`, `{}` are falsy; all other values are truthy.
- **Formatting**: cyclic lists/dicts render safely as `[...]` / `{...}`.

## 3. Expressions and Precedence (Lowest to Highest)

1. `or` (short-circuiting, returns `bool`)
2. `and` (short-circuiting, returns `bool`)
3. unary `not` (returns `bool`)
4. comparisons (`==`, `!=`, `<`, `<=`, `>`, `>=`, `equals`, `contains`, `in`, `not in`, `is [not] [above|below|greater than|less than|equal to|at least|at most|above or equal to|below or equal to]`)
5. `+`, `-`
   - `+`: numeric addition, text concatenation (auto-formats non-text operand), or list concatenation.
6. `*`, `/`, `%`
   - `*`: numeric multiplication or text repetition with non-negative `int`.
   - `/`, `%`: numeric only; division by zero raises `JavZeroDivisionError`.
7. unary `-`
8. `**` (right-associative; catches `0 ** -1` and `OverflowError`)
9. `call? postfix (with arg, ...)?`
10. postfix: `(args)`, `[index]`, `.member` (keyword lexemes allowed as member names and dict keys)
11. primary literals, identifiers, `(expr)`, list literals, dict literals

## 4. Statements and Blocks

- `show expr (, expr)*`: formats each value, joins with `" "`, writes line to output stream.
- `set target [as type] to expr` and `let target [as type] (= | to) expr`:
  - Evaluates `expr`, validates type annotation (and any previously declared type in the current scope), assigns target.
  - No silent conversions on type mismatch (`JavTypeError`).
- `if cond ... (else if cond ...)* (else ...)? end`
- `repeat count [times|time] ... end`: `count` must be a non-negative integer (not `bool`).
- `while cond ... end`
- `for [each] var in iterable ... end`: iterates lists, strings (chars), or dict keys.
- `stop` / `skip`: exits/continues nearest enclosing loop (raises `JavRuntimeError` outside loops).
- `function name [(params) | with params] [-> return_type] ... end`: creates closure capturing current lexical environment.
- `return [expr]`: exits current function validating optional `-> return_type` (implicit `nothing` return if omitted or falling off end).
- `import (IDENT | STRING) [as IDENT]`: searches (1) stdlib, (2) `jav_packages/<name>/`, (3) relative/search/cwd `.jav` files; detects circular imports and caches modules.
- `try ... catch [name] ... end` and `fail expr`.
- `test "name" ... end`: skipped during `run`; executed in isolated child scope during `jav test`.
- `expect actual <matcher> [expected]`: raises `JavAssertionError` on mismatch.

## 5. Scoping Rules

- Blocks (`if`, `repeat`, `while`, `for`, `try`) share the enclosing function or module scope.
- Each function call creates a new local scope whose parent is the function's captured closure environment.
- Reads (`LOAD_NAME`) walk outward through parent scopes to globals; writes (`STORE_NAME`) bind/update in the current scope so inner function locals do not accidentally overwrite globals.
- Standalone `ExprStmt` containing a bare identifier or member expression referring to a zero-argument user function invokes that function automatically.

## 6. Error Semantics

All language errors inherit from `JavError` (catchable by `try ... catch`) and carry `filename`, `line`, `column`, `source_line`, and optional `suggestion`. Subclasses: `JavLexError`, `JavParseError`, `JavRuntimeError`, `JavNameError`, `JavTypeError`, `JavIndexError`, `JavZeroDivisionError`, `JavImportError`, `JavSecurityError`, `JavFileError`, `JavDataError`, `JavNetworkError`, `JavAssertionError`, `JavPackageError`.
