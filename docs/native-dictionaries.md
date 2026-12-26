# Native Dictionaries (`JavDict`)

JAV v0.7.0 adds first-class dictionary support to the native x86-64 compiler and `libjav_rt.a` (ABI v2).

## Data Structures

Defined in `native/runtime/include/jav_rt.h`:

- `JavHash` (`uint64_t`): FNV-1a 64-bit hash value.
- `JavDictEntry`: `{ state (EMPTY | OCCUPIED | TOMBSTONE), hash, key: JavBox, value: JavBox, prev, next }`.
- `JavDict`: `{ refcount, length, tombstones, capacity, head, tail, entries }`.

## Semantics & Design

- **Open addressing with linear probing** and power-of-two capacity, resizing at 70% load factor (counting tombstones).
- **Insertion order preserved** via an intrusive doubly-linked list (`head`, `tail`, `prev`, `next`) so `show dict`, `keys_of(dict)`, `values_of(dict)`, and `for each k in dict` match Python/JAV order.
- **Strict key equality & hashing:**
  - Supported key types: `none`, `bool`, `i64`, `f64`, `str`.
  - Unhashable keys (`list`, `dict`) are rejected both at compile time (`JavNativeCompileError`) and at runtime (`jav_rt_panic`).
  - `bool` uses a distinct hash seed from `i64` and `box_equals` enforces `true != 1` and `false != 0`.
  - `-0.0` is normalized to `0.0` before hashing.
- **Reference counting:**
  - `jav_rt_dict_set` retains keys and values before releasing overwritten values (self-overwrite safe).
  - `jav_rt_dict_get` returns a `+1` retained copy for managed values.
  - `jav_rt_dict_remove` releases key and value and leaves a `TOMBSTONE`.
  - `jav_rt_dict_clear` and `jav_rt_dict_release` release all occupied entries.

## Supported Operations in Native Code

- Literals: `{}`, `{name: "Javed", age: 16}`
- Read: `d.field`, `d[key]`
- Write / Update: `set d.field to val`, `set d[key] to val`
- Queries: `length(d)`, `has_key(d, k)`, `d contains k`, `k in d`, `k not in d`
- Extraction & iteration: `keys_of(d)`, `values_of(d)`, `for each k in d`
- Nested containers: dicts of lists, lists of dicts, and nested dicts (`a.b.c`) with compile-time child field-type propagation.
- Runtime API (also verified under ASan/LSan): `jav_rt_dict_remove`, `jav_rt_dict_clear`.

## Known Quirk vs Interpreter/VM

JAV's parser turns bare identifier-like keys in dict literals (including `{true: "yes"}`) into string keys (`"true"`). Because Python's `dict` equates `True == 1`, the interpreter/VM can accidentally resolve `d[true]` against key `1`. The native `JavDict` strictly enforces `true != 1` and keeps `bool` and `i64` keys separate.
