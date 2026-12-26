# JAV Type System (v0.3.0)

JAV remains **dynamically typed by default**. Type annotations are **optional** and checked both statically (by `jav analyze`) and at runtime (by the interpreter).

## Syntax

```jav
let name as text = "Javed"
let age as number = 16
let active as bool = true
let items as list = [1, 2, 3]
let user as dict = {name: "Javed"}
let empty as none = nothing

set score as number to 95

function add(a as number, b as number) -> number
    return a + b
end

function greet with person as text -> text
    return "Hello " + person
end
```

## Supported Types

| Annotation | Aliases | Matches |
|---|---|---|
| `text` | `string` | Strings |
| `number` | `int` | Whole numbers **and** decimals (excludes booleans) |
| `decimal` | `float` | Decimals (floating-point) only |
| `bool` | `boolean` | `true` or `false` |
| `list` | — | Lists |
| `dict` | `dictionary` | Dictionaries |
| `none` | `nothing` | `nothing` |
| `function` | — | User-defined and built-in functions |
| `module` | — | Imported modules |
| `any` | — | Any value (opt-in dynamic escape hatch) |

## Exact Validation Rules

1. **No silent conversions:** `let age as number = "16"` raises `JavTypeError` instead of converting `"16"` to `16`.
2. **Re-assignment checking:** Once a variable is declared with a type annotation in a scope, reassigning it to an incompatible value raises `JavTypeError`.
   ```jav
   let count as number = 1
   set count to "two"   # Raises JavTypeError
   ```
3. **Parameter checking:** Calling a function with annotated parameters validates every argument against its declared type.
4. **Return checking:** Returning an incompatible value from a function with `-> T` (or falling off the end when `T` is not `none`/`any`) raises `JavTypeError`.
5. **Untyped compatibility:** Functions and variables without annotations keep full dynamic behavior. In static analysis, unknown types never trigger false-positive errors.
6. **`bool` is not `number`:** Passing `true` where `number` is expected always fails.
