# Standard Library & Security Model

## Global Built-in Functions

Available without `import`:
- **I/O & inspection:** `ask(prompt)`, `length(x)`, `type_of(x)`
- **Conversions:** `to_number(x)`, `to_decimal(x)`, `to_text(x)`, `to_bool(x)`
- **Numbers:** `abs_val(n)`, `round_num(n, digits)`, `floor_num(n)`, `ceil_num(n)`, `sum_of(list)`, `min_of(...)`, `max_of(...)`
- **Lists:** `range_of(...)`, `append(list, item)`, `pop_item(list, index)`, `sort_list(list)`, `reverse_list(x)`
- **Dictionaries:** `keys_of(dict)`, `values_of(dict)`, `has_key(dict, key)`
- **Text:** `upper(s)`, `lower(s)`, `trim(s)`, `split_text(s, sep)`, `join_text(list, sep)`, `replace_text(s, old, new)`

## Importable Modules

### `math`
`pi`, `e`, `sqrt`, `pow`, `floor`, `ceil`, `round`, `abs`, `min`, `max`, `sin`, `cos`, `tan`

### `text`
`upper`, `lower`, `trim`, `split`, `join`, `replace`, `starts_with`, `ends_with`, `contains`, `length`

### `random`
`number(low, high)`, `decimal()`, `choice(list)`, `shuffle(list)`

### `time`
`now()`, `year()`, `month()`, `day()`, `formatted(fmt)`

### `files` (Sandboxed File I/O)
- `files.read(path)` — read UTF-8 text (max 10 MB)
- `files.write(path, content)` — write UTF-8 text (creates parent folders inside sandbox)
- `files.append(path, content)` — append UTF-8 text
- `files.exists(path)` — check existence inside sandbox
- `files.is_file(path)` / `files.is_dir(path)` — type checks
- `files.make_dir(path)` — create directory inside sandbox
- `files.list_dir(path = ".")` — list sorted entry names

### `json`
- `json.parse(text)` — parse JSON text; rejects `NaN`/`Infinity`; reports line/column on errors
- `json.stringify(value, indent = nothing)` — serialize JAV values; rejects circular refs and functions/modules
- `json.read_file(path)` — sandboxed read + parse
- `json.write_file(path, value, indent = 2)` — serialize + sandboxed write

### `http`
- `http.get(url, headers = nothing, timeout = 10)`
- `http.post(url, body = nothing, headers = nothing, timeout = 10)`
  - Dictionaries and lists passed as `body` are automatically serialized as JSON with `Content-Type: application/json` (if not overridden).
- Returns `{status, ok, body, headers, url}` for 2xx, 4xx, and 5xx responses.

## Security Model & Limitations

1. **No arbitrary code execution:** Neither `eval()` nor `exec()` is used anywhere in JAV's implementation, and no shell execution APIs are exposed.
2. **File sandbox (application-level):** `files` and `json` file helpers resolve symlinks and block `..` traversal, null bytes, and absolute paths outside the sandbox root (`--sandbox <dir>` or current working directory / script folder), with a 10 MB read limit. This is **application-level path containment**, not OS-level container isolation.
3. **HTTP safety limits:** Only `http://` and `https://` schemes are allowed, CRLF header injection is rejected, timeouts default to 10s (max 120s), and responses are capped at 10 MB. There is no built-in SSRF IP blocklist — do not pass untrusted user URLs directly in server deployments.
4. **Recursion cap:** User function call depth is capped at 200 frames to raise clean errors instead of crashing Python.
