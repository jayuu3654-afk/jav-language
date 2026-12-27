"""Comprehensive JAV v1.1.0 systems tests:
- Native C FFI (`dlopen`, `dlsym`, `libm.so.6`, custom C `.so`, `cstr`, `ptr`, invalid sig/symbol)
- Controlled opaque native pointers (alloc/read/write/bounds/double-free/null/borrowed rejection)
- OS, process, environment, platform & system modules (incl. safe argv & timeout, no shell injection)
- Static (`.a`) and shared (`.so`) native library builds (plus loading built `.so` via `ffi`!)
- Cross-module shared mutable globals (3-way differential parity: Interpreter, VM, Native)
- ARM64 Stage B code generation (`LIST_*`, `DICT_*`, `CLOSURE_*`, `TRY_*`, `GLOBAL_*`, `STDLIB_CALL`)
- Debugger `.javdebug.json` sidecar + `jav inspect-native --debug-info`
- All native workloads verified under GCC ASan/LSan (`live=0`)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from compiler.interpreter import Interpreter
from native import JavLinkError, TargetTriple, compile_to_native
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_native_asan(
    source: str,
    tmp_path: Path,
    name: str,
    *,
    opt_level: int = 1,
) -> subprocess.CompletedProcess[str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / f"{name}.jav"
    exe = tmp_path / f"{name}_bin"
    src.write_text(source, encoding="utf-8")
    build = compile_to_native(src, output_path=exe, opt_level=opt_level, sanitize_address=True)
    env = dict(os.environ)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    env["ASAN_OPTIONS"] = "detect_leaks=1"
    proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, f"{name} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "ERROR: AddressSanitizer" not in proc.stderr, proc.stderr
    assert "ERROR: LeakSanitizer" not in proc.stderr, proc.stderr
    assert "live=0 " in proc.stderr, f"Expected live=0, got:\n{proc.stderr}"
    return proc


# ---------------------------------------------------------------------------
# 1. Native C FFI (`libm.so.6`, `libc.so.6`, custom C `.so`) & Safe Pointers
# ---------------------------------------------------------------------------


def test_v11_native_ffi_and_custom_c_library_asan(tmp_path: Path) -> None:
    # Build a tiny real C shared library to exercise int, double, cstr, ptr, and mixed calls
    c_src = tmp_path / "custom.c"
    c_so = tmp_path / "libcustom.so"
    c_src.write_text(
        """
        #include <stdint.h>
        #include <string.h>
        int64_t add_i64(int64_t a, int64_t b) { return a + b; }
        double  scale_add(int64_t a, double b) { return (double)a * 2.0 + b; }
        int64_t str_len_c(const char *s) { return s ? (int64_t)strlen(s) : 0; }
        int64_t read_first_i64(int64_t *p) { return p ? p[0] : -1; }
        const char *greet_c(void) { return "hello-from-c"; }
        """,
        encoding="utf-8",
    )
    subprocess.run(
        ["gcc", "-shared", "-fPIC", "-O2", "-o", str(c_so), str(c_src)],
        check=True,
    )

    source = f"""
    import ffi

    # libm.so.6
    set lm to ffi.load("libm.so.6")
    show ffi.has_symbol(lm, "sqrt"), ffi.has_symbol(lm, "no_such_sym_xyz")
    set sqrt_fn to ffi.function(lm, "sqrt", "f64", ["f64"])
    let sq as decimal = ffi.call(sqrt_fn, [25.0])
    show sq

    # Custom C library
    set lc to ffi.load("{c_so}")
    set add_fn to ffi.function(lc, "add_i64", "i64", ["i64", "i64"])
    show ffi.call(add_fn, [19, 23])

    set mix_fn to ffi.function(lc, "scale_add", "f64", ["i64", "f64"])
    let mv as decimal = ffi.call(mix_fn, [5, 0.5])
    show mv

    set len_fn to ffi.function(lc, "str_len_c", "i64", ["cstr"])
    show ffi.call(len_fn, ["JAV-FFI"])

    set greet_fn to ffi.function(lc, "greet_c", "cstr", [])
    let gs as text = ffi.call(greet_fn, [])
    show gs

    # Safe owned pointer passed into C
    set buf to ffi.alloc(16)
    show ffi.ptr_ownership(buf), ffi.ptr_size(buf), ffi.is_null(buf)
    show ffi.write_i64(buf, 0, 777)
    set rf_fn to ffi.function(lc, "read_first_i64", "i64", ["ptr"])
    show ffi.call(rf_fn, [buf])
    show ffi.read_i64(buf, 0)
    show ffi.write_f64(buf, 8, 3.25)
    show ffi.read_f64(buf, 8)

    # Error checks: missing symbol, wrong arg count, out-of-bounds, double-free
    try
        show ffi.function(lm, "missing_symbol_123", "f64", ["f64"])
    catch e1
        show "miss:", e1 contains "Missing"
    end
    try
        show ffi.call(add_fn, [1])
    catch e2
        show "argc:", e2 contains "expects"
    end
    try
        show ffi.read_i64(buf, 12)
    catch e3
        show "oob:", e3 contains "bounds"
    end
    show ffi.free(buf), ffi.is_null(buf), ffi.ptr_ownership(buf)
    try
        show ffi.free(buf)
    catch e4
        show "dfree:", e4 contains "Double-free"
    end

    show ffi.close(lm), ffi.close(lc)
    """
    proc = _run_native_asan(source, tmp_path, "ffi_test")
    assert proc.stdout == (
        "true false\n"
        "5.0\n"
        "42\n"
        "10.5\n"
        "7\n"
        "hello-from-c\n"
        "owned 16 false\n"
        "true\n"
        "777\n"
        "777\n"
        "true\n"
        "3.25\n"
        "miss: true\n"
        "argc: true\n"
        "oob: true\n"
        "true true freed\n"
        "dfree: true\n"
        "true true\n"
    )


def test_v11_pointer_text_and_borrowed_free_rejected_asan(tmp_path: Path) -> None:
    source = """
    import ffi
    set p to ffi.alloc(16)
    show ffi.write_text(p, "hello")
    show ffi.read_text(p)
    set np to ffi.null_ptr()
    show ffi.is_null(np), ffi.ptr_ownership(np)
    try
        show ffi.free(np)
    catch e
        show "nullfree:", e contains "null"
    end
    show ffi.free(p)
    """
    proc = _run_native_asan(source, tmp_path, "ptr_text")
    assert proc.stdout == "5\nhello\ntrue borrowed\nnullfree: true\ntrue\n"


# ---------------------------------------------------------------------------
# 2. OS, Process, Environment, Platform & System Modules (incl. no shell injection)
# ---------------------------------------------------------------------------


def test_v11_os_env_process_platform_system_asan(tmp_path: Path) -> None:
    marker = tmp_path / "should_not_exist.txt"
    source = f"""
    import os
    import process
    import environment
    import platform
    import system

    show platform.os(), platform.arch(), platform.abi(), platform.is_linux()
    show os.pid() is above 0, os.cpu_count() is above 0, os.page_size() is above 0
    show environment.set("JAV_V11_TEST", "ok-value")
    show environment.has("JAV_V11_TEST"), environment.get("JAV_V11_TEST")

    set info to system.info()
    show info.os, info.arch, info.cpu_count is above 0

    set st to os.stat("{tmp_path}")
    show st.exists, st.is_dir, st.is_file

    # Safe argv execution — shell metacharacters MUST be printed literally, never executed!
    set r1 to process.run("echo", ["hello; touch {marker}"])
    show r1.exit_code, r1.timed_out, trim(r1.stdout) contains "touch"

    # Timeout enforcement
    set r2 to process.run("sleep", ["2"], 0.1)
    show r2.timed_out, r2.exit_code
    """
    proc = _run_native_asan(source, tmp_path, "sys_mods")
    assert not marker.exists(), "Shell injection occurred!"
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "linux x86_64 sysv true"
    assert lines[1] == "true true true"
    assert lines[2] == "true"
    assert lines[3] == "true ok-value"
    assert lines[4] == "linux x86_64 true"
    assert lines[5] == "true true false"
    assert lines[6] == "0 false true"
    assert lines[7] == "true -1"


def test_v11_os_interpreter_vm_native_parity(tmp_path: Path) -> None:
    source = """
    import platform
    import environment
    show platform.os(), platform.arch(), platform.is_linux()
    show environment.get("JAV_NO_SUCH_VAR_123", "fallback")
    """
    i_lines: list[str] = []
    v_lines: list[str] = []
    Interpreter(output_fn=i_lines.append).run_source(source, filename="os_parity.jav")
    VirtualMachine(output_fn=v_lines.append).run_source(source, filename="os_parity.jav", optimize=True)
    proc = _run_native_asan(source, tmp_path, "os_parity")
    expected = "\n".join(i_lines) + "\n"
    assert "\n".join(v_lines) + "\n" == expected
    assert proc.stdout == expected


# ---------------------------------------------------------------------------
# 3. Native Static (`.a`) and Shared (`.so`) Libraries
# ---------------------------------------------------------------------------


def test_v11_build_static_and_shared_libraries(tmp_path: Path) -> None:
    lib_src = tmp_path / "mathlib.jav"
    lib_src.write_text(
        """
        function triple(n as number) -> number
            return n * 3
        end
        function add_nums(a as number, b as number) -> number
            return a + b
        end
        """,
        encoding="utf-8",
    )
    static_out = tmp_path / "libmathlib.a"
    shared_out = tmp_path / "libmathlib.so"

    b_stat = compile_to_native(lib_src, output_path=static_out, target_kind="static-lib", opt_level=2)
    assert b_stat.executable_path.is_file()
    meta_stat = json.loads(b_stat.metadata_path.read_text(encoding="utf-8"))
    assert meta_stat["target_kind"] == "static-lib"
    assert "jav_fn_triple" in meta_stat["exported_symbols"]
    assert "jav_lib_abi_version" in meta_stat["exported_symbols"]

    b_sh = compile_to_native(lib_src, output_path=shared_out, target_kind="shared-lib", opt_level=2)
    assert b_sh.executable_path.is_file()
    meta_sh = json.loads(b_sh.metadata_path.read_text(encoding="utf-8"))
    assert meta_sh["target_kind"] == "shared-lib"
    assert meta_sh["abi_version"] == 9

    # Call the compiled JAV shared library through JAV's own C FFI!
    caller_src = f"""
    import ffi
    set lib to ffi.load("{shared_out}")
    set abi_fn to ffi.function(lib, "jav_lib_abi_version", "i64", [])
    set tri_fn to ffi.function(lib, "jav_fn_triple", "i64", ["i64"])
    set add_fn to ffi.function(lib, "jav_fn_add_nums", "i64", ["i64", "i64"])
    show ffi.call(abi_fn, []), ffi.call(tri_fn, [14]), ffi.call(add_fn, [17, 25])
    show ffi.close(lib)
    """
    proc = _run_native_asan(caller_src, tmp_path, "call_jav_so")
    assert proc.stdout == "9 42 42\ntrue\n"


# ---------------------------------------------------------------------------
# 4. Cross-Module Shared Mutable Globals (3-Way Parity!)
# ---------------------------------------------------------------------------


def test_v11_cross_module_shared_globals_parity(tmp_path: Path) -> None:
    (tmp_path / "state.jav").write_text(
        """
        set count to 10
        function get_count() -> number
            return count
        end
        """,
        encoding="utf-8",
    )
    main_src = """
    import "./state.jav" as st
    show st.count, st.get_count()
    set st.count to st.count + 5
    show st.count, st.get_count()
    set st.count to 99
    show st.count, st.get_count()
    """
    main_file = tmp_path / "main.jav"
    main_file.write_text(main_src, encoding="utf-8")

    i_lines: list[str] = []
    v_lines: list[str] = []
    Interpreter(output_fn=i_lines.append, search_paths=[tmp_path]).run_source(main_src, filename=str(main_file))
    VirtualMachine(output_fn=v_lines.append, search_paths=[tmp_path]).run_source(main_src, filename=str(main_file), optimize=True)

    exe = tmp_path / "glob_bin"
    compile_to_native(main_file, output_path=exe, sanitize_address=True)
    env = dict(os.environ)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    env["ASAN_OPTIONS"] = "detect_leaks=1"
    proc = subprocess.run([str(exe)], capture_output=True, text=True, env=env, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "live=0 " in proc.stderr, proc.stderr

    expected = "10 10\n15 15\n99 99\n"
    assert "\n".join(i_lines) + "\n" == expected
    assert "\n".join(v_lines) + "\n" == expected
    assert proc.stdout == expected


# ---------------------------------------------------------------------------
# 5. ARM64 Stage B Codegen & Debugger `.javdebug.json`
# ---------------------------------------------------------------------------


def test_v11_arm64_stage_b_codegen(tmp_path: Path) -> None:
    src = tmp_path / "arm_b.jav"
    asm = tmp_path / "arm_b.s"
    src.write_text(
        """
        import math
        set xs to [1, 2, 3]
        set d to {"k": 10}
        try
            show d.k, xs[0], math.sqrt(9.0), 7 % 3
        catch e
            show e
        end
        """,
        encoding="utf-8",
    )
    arm_tgt = TargetTriple(arch="aarch64", os_name="linux", abi="aapcs64", object_format="elf64")
    compile_to_native(src, output_path=asm, target=arm_tgt, emit_asm_only=True, debug=True, opt_level=0)
    text = asm.read_text(encoding="utf-8")
    assert "bl jav_rt_list_new" in text
    assert "bl jav_rt_dict_new" in text
    assert "bl jav_rt_try_push" in text
    assert "bl jav_rt_mod_i64" in text
    assert "bl jav_rt_math_sqrt" in text

    with pytest.raises(JavLinkError):
        compile_to_native(src, output_path=tmp_path / "arm_bin", target=arm_tgt, emit_asm_only=False)


def test_v11_debug_info_sidecar_and_cli(tmp_path: Path) -> None:
    src = tmp_path / "dbg_v11.jav"
    exe = tmp_path / "dbg_v11_bin"
    src.write_text(
        "function double_it(x as number) -> number\n    return x * 2\nend\nshow double_it(21)\n",
        encoding="utf-8",
    )
    compile_to_native(src, output_path=exe, debug=True, opt_level=0)
    dbg_file = tmp_path / "dbg_v11_bin.javdebug.json"
    assert dbg_file.is_file()
    info = json.loads(dbg_file.read_text(encoding="utf-8"))
    assert info["abi_version"] == 9
    fn_names = [f["function"] for f in info["functions"]]
    assert "double_it" in fn_names

    out = subprocess.run(
        [sys.executable, str(ROOT / "jav.py"), "inspect-native", str(exe), "--debug-info"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "double_it" in out
    assert "stack:" in out or "reg:" in out
