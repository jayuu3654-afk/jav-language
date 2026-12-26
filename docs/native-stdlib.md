# Native Standard Library (`v0.9.0`)

All modules below are implemented directly in standard C11 (`jav_stdlib.c`, `jav_net.c`, `jav_async.c`) and registered in `native/stdlib/module_registry.py`. Zero Python dependencies at runtime.

## Implemented Native Modules

1. **`import math`** (`libm`): `pi`, `e`, `sqrt`, `pow`, `floor`, `ceil`, `round`, `abs`, `min`, `max`, `sin`, `cos`, `tan`, `log`, `exp`.
2. **`import files`** (sandboxed POSIX): `exists`, `is_file`, `is_dir`, `file_size`, `read`/`read_text`, `write`/`write_text`, `append`/`append_text`, `delete_file`, `make_dir`/`create_directory`, `list_dir`/`list_directory`.
3. **`import json`** (pure C11): `parse` (with compile-time schema inference for literal JSON strings), `stringify`, `read_file`/`read_json`, `write_file`/`write_json`, `\uXXXX` UTF-8, circular-reference detection.
4. **`import random`** (Xoshiro256** deterministic PRNG + separate OS CSPRNG): `seed`, `random`/`decimal`, `randint`/`number`, `uniform`, `choice`, `shuffle`, and **`secure_int`** (`/dev/urandom`).
5. **`import time`** (UTC + `CLOCK_MONOTONIC`): `now`, `monotonic_ms`, `sleep`, `to_ms`, `to_sec`, `year`, `month`, `day`, `formatted` (UTC), `parse_utc`.
6. **`import text`** (UTF-8 aware): `upper`, `lower`, `trim`, `split`, `join`, `replace`, `starts_with`, `ends_with`, `contains`, `length` (bytes), **`char_len`** (Unicode codepoints), `is_valid_utf8`, `substring` (codepoint-safe), `find` (codepoint index), `count`, `repeat`.
7. **`import http`** (POSIX + OpenSSL 3, SSRF-safe): `get`, `post`, `post_json`, `get_async`, `post_async`. See [native-http.md](native-http.md).
8. **`import async`** (cooperative `poll()` scheduler): `sleep`, `cancel`, `state`, `is_done`, `step`, `drain`. See [native-async.md](native-async.md).

## Unsupported Native Modules

`concurrency` (channels/mutexes/semaphores) remains explicitly unsupported on the native backend (raises `JavNativeCompileError`, never falling back silently to Python).
