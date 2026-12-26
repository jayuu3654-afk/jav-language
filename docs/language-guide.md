# JAV Language Guide

JAV is designed for readability: no semicolons, no colons after block headers, and no curly braces for blocks. Every block ends with `end`.

## Comments

```jav
# Single-line comment
// Also a single-line comment
```

## Variables and Data Types

Both `set ... to ...` (classic v0.1/v0.2) and `let ... = ...` (v0.3) are supported:

```jav
set name to "Javed"
let age = 16
let height = 5.8
let active = true
let nickname = nothing
```

With optional type annotations:

```jav
let name as text = "Javed"
let age as number = 16
set active as bool to true
```

Supported primitive and collection types:
- `number` (whole numbers: `0`, `16`, `-5`)
- `decimal` (floating-point: `3.14`, `0.5`)
- `text` (single or double quotes; escapes: `\n`, `\t`, `\r`, `\"`, `\'`, `\\`, `\0`)
- `bool` / `boolean` (`true`, `false`)
- `nothing` (`none` in type annotations)
- `list` (`[1, 2, 3]`)
- `dict` / `dictionary` (`{name: "Javed", age: 16}` or `{"name": "Javed"}`)

## Operators

- **Arithmetic:** `+`, `-`, `*`, `/`, `%`, `**` (right-associative), unary `-`
- **Text:** `"Hello " + name` concatenates (auto-formats non-text values); `"ha" * 3` repeats text
- **Comparisons:**
  - `is`, `is equal to`, `equals`, `==`
  - `is not`, `is not equal to`, `!=`
  - `is above`, `is greater than`, `>`
  - `is below`, `is less than`, `<`
  - `is at least`, `is above or equal to`, `>=`
  - `is at most`, `is below or equal to`, `<=`
  - `contains`, `in`, `not in`
- **Logic (short-circuiting):** `and`, `or`, `not`
- **Equality note:** `true is equal to 1` and `false is equal to 0` are both `false`.

## Conditions

```jav
if score is at least 90
    show "Grade: A+"
else if score is at least 80
    show "Grade: A"
else
    show "Keep going"
end
```

## Loops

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
    if fruit is "banana"
        skip
    end
    show fruit
end
```

Use `stop` to break out of the nearest loop and `skip` to jump to the next iteration.

## Functions and Closures

```jav
function greet with name
    show "Hello " + name
end

greet with "Javed"

function add(a as number, b as number) -> number
    return a + b
end

let total = add(5, 3)
show total
```

Functions capture their defining environment (closures) and support recursion (capped at depth 200). Blocks (`if`, `repeat`, `while`, `for`, `try`) share the enclosing function/module scope; each function call creates its own local scope.

## Lists and Dictionaries

```jav
let nums = [10, 20, 30]
set nums[0] to 99
show nums[-1]

let user = {name: "Javed", age: 16}
set user.age to 17
show user.name, user["age"]
```

Unhashable keys (lists/dicts) raise `JavTypeError`. Cyclic lists and dictionaries print safely as `[...]` and `{...}`.

## Imports and Modules

```jav
import math
import text as t
import "utils.jav" as utils
```

Module resolution order:
1. Built-in standard library modules (`math`, `text`, `random`, `time`, `files`, `json`, `http`)
2. Installed local packages in `jav_packages/<name>/` (using `entry` from `jav_package.toml`/`jav.toml`)
3. Local `.jav` files relative to the current file, configured search paths, or working directory

Circular imports are detected and reported as `JavImportError`.

## Error Handling

```jav
try
    let x = 10 / 0
catch err
    show "Caught: " + err
end

fail "Invalid input"
```
