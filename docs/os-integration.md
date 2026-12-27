# JAV v1.1.0 OS Integration Guide

Implemented through the Platform Abstraction Layer (`native/runtime/include/jav_platform.h` + `native/runtime/src/jav_sys.c`) and mirrored in Python (`standard_library/system_mods.py`).

## Modules

- **`import os`**: `os.name()`, `os.arch()`, `os.abi()`, `os.cwd()`, `os.hostname()`, `os.pid()`, `os.cpu_count()`, `os.page_size()`, `os.env_get(k[, def])`, `os.env_has(k)`, `os.env_set(k, v)`, `os.stat(path)`, `os.run(cmd[, args[, timeout]])`.
- **`import process`**: `process.pid()`, `process.run(cmd[, args[, timeout]])`, `process.exit(code)`.
- **`import environment`**: `environment.get(k[, def])`, `environment.has(k)`, `environment.set(k, v)`, `environment.keys()`.
- **`import platform`**: `platform.os()`, `platform.arch()`, `platform.abi()`, `platform.is_linux()`, `platform.cpu_count()`, `platform.page_size()`, `platform.hostname()`.
- **`import system`**: `system.info()`, `system.hostname()`, `system.cpu_count()`, `system.page_size()`, `system.pid()`, `system.cwd()`.

## Process Security

- `process.run` / `os.run` uses `fork()` + `execvp()` with an explicit argument array (`shell=False` on Python). **Zero shell string concatenation — immune to shell injection.**
- Enforces configurable timeouts (default 30s, max 300s), kills timed-out children with `SIGKILL`, and caps captured stdout/stderr at 4 MB.
- `environment.set` rejects empty names, `=`, and NUL bytes.
