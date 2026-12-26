# Native Multi-Module Linking

JAV v0.7.0 compiles and links local multi-file `.jav` programs into a single standalone ELF64 executable.

## Architecture (`native/modules/`)

- `module_graph.py`:
  - `resolve_local_module`: resolves relative paths, same-directory files, search paths, and local `jav_packages/<name>/` entries (without running install scripts).
  - `load_module_graph`: builds a topologically ordered `list[NativeModuleUnit]`, detecting circular imports and missing modules explicitly.
  - Built-in Python-hosted stdlib modules (`math`, `http`, `files`, `json`, etc.) fail explicitly with `JavNativeCompileError` rather than falling back silently.
- `symbol_mangling.py`:
  - `mangle_function_name(module_name, fn_name)` produces deterministic global IR symbols: `mod_<sanitized_module>__<sanitized_fn>` (emitted as `jav_fn_mod_...` in assembly).
- `native/lowering/ast_lowering.py` (`lower_module_graph`):
  - Lowers dependency functions before the entry module.
  - Detects duplicate function declarations within a module.
  - Resolves `alias.fn(...)` calls directly to `IROp.CALL` on the mangled symbol.
  - Wraps non-function top-level statements in dependencies inside `mod_<module>__init()`, invoked in topological order from `__jav_main`.

## CLI Usage

```bash
python jav.py compile main.jav --target native --output app
```

Build metadata (`app.javbuild.json`) records the ordered list of linked modules under `"modules"`.

## Limitations

- Only local `.jav` source modules and local `jav_packages/<name>/` pure-JAV modules are linked.
- No public package registry or dynamic shared-library (`.so`) module loading yet.
- Module-level mutable globals shared across files are not yet supported in native code; pass values via function arguments/returns.
