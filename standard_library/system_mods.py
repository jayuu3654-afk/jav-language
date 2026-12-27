"""OS, process, environment, platform, system, and safe FFI modules for Interpreter/VM."""

from __future__ import annotations

import ctypes
import os
import platform as _plat
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from compiler.errors import JavRuntimeError, JavSecurityError, JavTypeError
from compiler.runtime import JavModule, JavNativeFunction


def _plat_os() -> str:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("win"):
        return "windows"
    return sys.platform


def _plat_arch() -> str:
    m = _plat.machine().lower()
    if m in ("amd64", "x86_64"):
        return "x86_64"
    if m in ("arm64", "aarch64"):
        return "aarch64"
    return m


def _plat_abi() -> str:
    return "aapcs64" if _plat_arch() == "aarch64" else ("sysv" if _plat_os() == "linux" else "unknown")


def _os_stat(path: Any) -> dict[str, Any]:
    p = Path(str(path))
    if not p.exists():
        return {"exists": False, "is_file": False, "is_dir": False, "size": 0, "mtime": 0}
    st = p.stat()
    return {
        "exists": True,
        "is_file": p.is_file(),
        "is_dir": p.is_dir(),
        "size": int(st.st_size),
        "mtime": int(st.st_mtime),
    }


def _env_get(name: Any, default: Any = "") -> str:
    k = str(name)
    if not k or "=" in k or "\x00" in k:
        return str(default)
    return os.environ.get(k, str(default))


def _env_has(name: Any) -> bool:
    k = str(name)
    if not k or "=" in k:
        return False
    return k in os.environ


def _env_set(name: Any, value: Any) -> bool:
    k = str(name)
    if not k or "=" in k or "\x00" in k:
        raise JavSecurityError("Invalid environment variable name.")
    os.environ[k] = str(value)
    return True


def _env_keys() -> list[str]:
    return list(os.environ.keys())


def _proc_run(program: Any, args: Any = None, timeout: Any = 30.0) -> dict[str, Any]:
    prog = str(program)
    if not prog or "\x00" in prog:
        raise JavSecurityError("Invalid executable name for process.run.")
    arg_list = [str(a) for a in (args or [])]
    to_val = float(timeout) if float(timeout) > 0 else 30.0
    if to_val > 300.0:
        raise JavRuntimeError("Process timeout cannot exceed 300 seconds.")
    try:
        proc = subprocess.run(
            [prog, *arg_list],
            capture_output=True,
            text=True,
            timeout=to_val,
            shell=False,
        )
        return {
            "exit_code": int(proc.returncode),
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "timed_out": False,
        }
    except subprocess.TimeoutExpired:
        return {"exit_code": -1, "stdout": "", "stderr": "", "timed_out": True}
    except OSError as err:
        return {"exit_code": 127, "stdout": "", "stderr": str(err), "timed_out": False}


def _proc_exit(code: Any = 0) -> None:
    raise SystemExit(int(code))


def _system_info() -> dict[str, Any]:
    return {
        "os": _plat_os(),
        "arch": _plat_arch(),
        "abi": _plat_abi(),
        "hostname": socket.gethostname(),
        "cpu_count": os.cpu_count() or 1,
        "page_size": int(os.sysconf("SC_PAGESIZE")) if hasattr(os, "sysconf") else 4096,
        "pid": os.getpid(),
        "cwd": os.getcwd(),
    }


def _map_ctypes(tname: str) -> Any:
    if tname in ("void", "none"):
        return None
    if tname in ("i64", "int", "number"):
        return ctypes.c_int64
    if tname == "i32":
        return ctypes.c_int32
    if tname in ("bool", "boolean"):
        return ctypes.c_bool
    if tname in ("f64", "double", "decimal"):
        return ctypes.c_double
    if tname in ("cstr", "text", "string"):
        return ctypes.c_char_p
    if tname in ("ptr", "pointer"):
        return ctypes.c_void_p
    raise JavTypeError(f"Unsupported FFI type '{tname}'.")


class _PyFfiLib:
    def __init__(self, path: str) -> None:
        self.lib = ctypes.CDLL(path)
        self.path = path
        self.closed = False


class _PyFfiFn:
    def __init__(self, lib: _PyFfiLib, name: str, fn: Any, ret_t: str, param_ts: list[str]) -> None:
        self.lib = lib
        self.name = name
        self.fn = fn
        self.ret_t = ret_t
        self.param_ts = param_ts


def _ffi_load(path: Any) -> _PyFfiLib:
    p = str(path)
    if not p or "\x00" in p:
        raise JavSecurityError("Invalid shared library path.")
    try:
        return _PyFfiLib(p)
    except OSError as err:
        raise JavRuntimeError(f"Cannot load library '{p}': {err}")


def _ffi_close(lib: Any) -> bool:
    if isinstance(lib, _PyFfiLib) and not lib.closed:
        lib.closed = True
        return True
    return False


def _ffi_has_symbol(lib: Any, sym: Any) -> bool:
    return isinstance(lib, _PyFfiLib) and not lib.closed and hasattr(lib.lib, str(sym))


def _ffi_function(lib: Any, sym: Any, ret_type: Any, param_types: Any) -> _PyFfiFn:
    if not isinstance(lib, _PyFfiLib) or lib.closed:
        raise JavRuntimeError("FFI library handle is null or closed.")
    sname = str(sym)
    rt = str(ret_type)
    pts = [str(p) for p in param_types]
    if not hasattr(lib.lib, sname):
        raise JavRuntimeError(f"Missing native symbol '{sname}'.")
    fn = getattr(lib.lib, sname)
    fn.restype = _map_ctypes(rt)
    fn.argtypes = [_map_ctypes(p) for p in pts]
    return _PyFfiFn(lib, sname, fn, rt, pts)


def _ffi_call(fn: Any, args: Any) -> Any:
    if not isinstance(fn, _PyFfiFn) or fn.lib.closed:
        raise JavRuntimeError("FFI function handle is invalid or closed.")
    if len(args) != len(fn.param_ts):
        raise JavTypeError(f"FFI function '{fn.name}' expects {len(fn.param_ts)} arg(s), got {len(args)}.")
    conv: list[Any] = []
    for v, pt in zip(args, fn.param_ts):
        if pt in ("cstr", "text", "string"):
            conv.append(str(v).encode("utf-8"))
        else:
            conv.append(v)
    res = fn.fn(*conv)
    if fn.ret_t in ("cstr", "text", "string"):
        return res.decode("utf-8", errors="replace") if res is not None else ""
    return res


def build_os_module() -> JavModule:
    return JavModule(
        name="os",
        exports={
            "name": JavNativeFunction("os.name", _plat_os, 0, 0),
            "arch": JavNativeFunction("os.arch", _plat_arch, 0, 0),
            "abi": JavNativeFunction("os.abi", _plat_abi, 0, 0),
            "cwd": JavNativeFunction("os.cwd", os.getcwd, 0, 0),
            "hostname": JavNativeFunction("os.hostname", socket.gethostname, 0, 0),
            "pid": JavNativeFunction("os.pid", os.getpid, 0, 0),
            "cpu_count": JavNativeFunction("os.cpu_count", lambda: os.cpu_count() or 1, 0, 0),
            "page_size": JavNativeFunction("os.page_size", lambda: int(os.sysconf("SC_PAGESIZE")) if hasattr(os, "sysconf") else 4096, 0, 0),
            "env_get": JavNativeFunction("os.env_get", _env_get, 1, 2),
            "env_has": JavNativeFunction("os.env_has", _env_has, 1, 1),
            "env_set": JavNativeFunction("os.env_set", _env_set, 2, 2),
            "stat": JavNativeFunction("os.stat", _os_stat, 1, 1),
            "run": JavNativeFunction("os.run", _proc_run, 1, 3),
        },
    )


def build_process_module() -> JavModule:
    return JavModule(
        name="process",
        exports={
            "pid": JavNativeFunction("process.pid", os.getpid, 0, 0),
            "run": JavNativeFunction("process.run", _proc_run, 1, 3),
            "exit": JavNativeFunction("process.exit", _proc_exit, 0, 1),
        },
    )


def build_environment_module() -> JavModule:
    return JavModule(
        name="environment",
        exports={
            "get": JavNativeFunction("environment.get", _env_get, 1, 2),
            "has": JavNativeFunction("environment.has", _env_has, 1, 1),
            "set": JavNativeFunction("environment.set", _env_set, 2, 2),
            "keys": JavNativeFunction("environment.keys", _env_keys, 0, 0),
        },
    )


def build_platform_module() -> JavModule:
    return JavModule(
        name="platform",
        exports={
            "os": JavNativeFunction("platform.os", _plat_os, 0, 0),
            "arch": JavNativeFunction("platform.arch", _plat_arch, 0, 0),
            "abi": JavNativeFunction("platform.abi", _plat_abi, 0, 0),
            "is_linux": JavNativeFunction("platform.is_linux", lambda: _plat_os() == "linux", 0, 0),
            "cpu_count": JavNativeFunction("platform.cpu_count", lambda: os.cpu_count() or 1, 0, 0),
            "page_size": JavNativeFunction("platform.page_size", lambda: int(os.sysconf("SC_PAGESIZE")) if hasattr(os, "sysconf") else 4096, 0, 0),
            "hostname": JavNativeFunction("platform.hostname", socket.gethostname, 0, 0),
        },
    )


def build_system_module() -> JavModule:
    return JavModule(
        name="system",
        exports={
            "info": JavNativeFunction("system.info", _system_info, 0, 0),
            "hostname": JavNativeFunction("system.hostname", socket.gethostname, 0, 0),
            "cpu_count": JavNativeFunction("system.cpu_count", lambda: os.cpu_count() or 1, 0, 0),
            "page_size": JavNativeFunction("system.page_size", lambda: int(os.sysconf("SC_PAGESIZE")) if hasattr(os, "sysconf") else 4096, 0, 0),
            "pid": JavNativeFunction("system.pid", os.getpid, 0, 0),
            "cwd": JavNativeFunction("system.cwd", os.getcwd, 0, 0),
        },
    )


def build_ffi_module() -> JavModule:
    return JavModule(
        name="ffi",
        exports={
            "load": JavNativeFunction("ffi.load", _ffi_load, 1, 1),
            "close": JavNativeFunction("ffi.close", _ffi_close, 1, 1),
            "has_symbol": JavNativeFunction("ffi.has_symbol", _ffi_has_symbol, 2, 2),
            "function": JavNativeFunction("ffi.function", _ffi_function, 4, 4),
            "call": JavNativeFunction("ffi.call", _ffi_call, 2, 2),
        },
    )
