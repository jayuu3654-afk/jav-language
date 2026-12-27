"""Comprehensive tests for JAV v0.8.0 native compiler features:
- Trial-deletion cycle GC (C harness + JAV programs under ASan/LSan)
- ARC-safe checked exception handling (`try`/`catch`, nested, deep unwind)
- Native closures & mutable capture cells (`JavClosure`, `JavCell`)
- Native standard library (`math`, `files` sandbox, pure-C11 `json`)
- SSE2 floating-point register allocation (`%xmm8`–`%xmm15` + call-crossing spill)
- Simple English CLI (`build`, `help <cmd>`, `memory --native --gc --gc-stats`)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from compiler.interpreter import Interpreter
from native import JavIRVerificationError, compile_source_to_ir, compile_to_native
from native.backend.register_allocation import (
    FloatInterval,
    FloatRegAllocResult,
    allocate_float_registers,
    verify_float_regalloc,
)
from native.ir import IRFunction, IRType
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_all_three(
    source: str,
    tmp_path: Path,
    *,
    opt_level: int = 1,
    use_regalloc: bool = True,
    sanitize_address: bool = False,
    extra_env: dict[str, str] | None = None,
) -> tuple[str, str, str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    i_lines: list[str] = []
    v_lines: list[str] = []
    Interpreter(output_fn=i_lines.append, sandbox_root=tmp_path).run_source(source, filename="v08_diff.jav")
    VirtualMachine(output_fn=v_lines.append, sandbox_root=tmp_path).run_source(source, filename="v08_diff.jav", optimize=True)

    src_file = tmp_path / "prog.jav"
    exe_file = tmp_path / "prog_bin"
    src_file.write_text(source, encoding="utf-8")
    build = compile_to_native(
        src_file,
        output_path=exe_file,
        opt_level=opt_level,
        use_regalloc=use_regalloc,
        sanitize_address=sanitize_address,
    )

    env = dict(os.environ)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    env["JAV_SANDBOX_ROOT"] = str(tmp_path)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run([str(build.executable_path)], cwd=str(tmp_path), capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, f"Native failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "live=0 " in proc.stderr, f"Native leak reported:\n{proc.stderr}"
    assert "addresssanitizer" not in proc.stderr.lower()
    assert "leaksanitizer" not in proc.stderr.lower()

    i_out = "\n".join(i_lines) + ("\n" if i_lines else "")
    v_out = "\n".join(v_lines) + ("\n" if v_lines else "")
    assert v_out == i_out, f"VM diverged:\nI={i_out!r}\nV={v_out!r}"
    assert proc.stdout == i_out, f"Native diverged:\nI={i_out!r}\nN={proc.stdout!r}"
    return i_out, v_out, proc.stdout


# ---------------------------------------------------------------------------
# 1. Native Trial-Deletion Cycle GC (C Harness + ASan/LSan)
# ---------------------------------------------------------------------------


def test_native_cycle_gc_c_harness_asan(tmp_path: Path) -> None:
    rt_inc = ROOT / "native" / "runtime" / "include"
    rt_src = ROOT / "native" / "runtime" / "src" / "jav_rt.c"
    rt_std = ROOT / "native" / "runtime" / "src" / "jav_stdlib.c"
    rt_async = ROOT / "native" / "runtime" / "src" / "jav_async.c"
    rt_sys = ROOT / "native" / "runtime" / "src" / "jav_sys.c"
    rt_thr = ROOT / "native" / "runtime" / "src" / "jav_thread.c"
    rt_net13 = ROOT / "native" / "runtime" / "src" / "jav_net_v13.c"
    rt_dbipc = ROOT / "native" / "runtime" / "src" / "jav_db_ipc.c"
    rt_gui = ROOT / "native" / "runtime" / "src" / "jav_gui.c"
    harness = tmp_path / "gc_harness.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "jav_rt.h"

int main(void) {
    jav_rt_init();
    assert(jav_rt_abi_version() == 9);
    assert(offsetof(JavClosure, fn_ptr) == 48);

    /* 1. Self-referential list cycle: unreachable after release -> GC collects it */
    JavList *self_list = jav_rt_list_new(4);
    JavStr *lbl = jav_rt_str_from_cstr("node");
    jav_rt_list_append(self_list, (int64_t)(uintptr_t)lbl, JAV_TAG_STR);
    jav_rt_str_release(lbl);
    jav_rt_list_append(self_list, (int64_t)(uintptr_t)self_list, JAV_TAG_LIST);
    jav_rt_list_release(self_list); /* drops external root; refcount still 1 due to self-edge */
    assert(jav_rt_live_list() == 1);

    /* 2. Externally reachable cycle MUST be preserved */
    JavList *keep = jav_rt_list_new(4);
    jav_rt_list_append(keep, (int64_t)(uintptr_t)keep, JAV_TAG_LIST);

    /* 3. Mutual dict <-> list cycle (unreachable after release) */
    JavDict *d = jav_rt_dict_new(4);
    JavList *l = jav_rt_list_new(4);
    JavStr *k = jav_rt_str_from_cstr("lst");
    jav_rt_dict_set(d, (int64_t)(uintptr_t)k, JAV_TAG_STR, (int64_t)(uintptr_t)l, JAV_TAG_LIST, "gc.c", 1);
    jav_rt_str_release(k);
    jav_rt_list_append(l, (int64_t)(uintptr_t)d, JAV_TAG_DICT);
    jav_rt_dict_release(d);
    jav_rt_list_release(l);

    /* 4. Disabled GC collects nothing */
    jav_rt_gc_disable();
    assert(jav_rt_gc_collect() == 0);
    jav_rt_gc_enable();

    /* 5. Collect: self_list + d + l (=3) collected; `keep` preserved! */
    int64_t collected = jav_rt_gc_collect();
    assert(collected == 3);
    assert(jav_rt_live_list() == 1); /* `keep` still alive */
    assert(jav_rt_live_dict() == 0);
    assert(jav_rt_live_str() == 0);

    /* 6. Release `keep` and collect again -> 0 live allocations! */
    jav_rt_list_release(keep);
    assert(jav_rt_gc_collect() == 1);
    assert(jav_rt_live_allocs() == 0);

    /* 7. Stress: 500 cyclic closures/cells + dicts */
    for (int i = 0; i < 500; i++) {
        JavClosure *cl = jav_rt_closure_new(NULL, 1);
        JavCell *cell = jav_rt_cell_new((int64_t)(uintptr_t)cl, JAV_TAG_CLOSURE);
        jav_rt_closure_set_env(cl, 0, (int64_t)(uintptr_t)cell, JAV_TAG_CELL);
        jav_rt_cell_release(cell);
        jav_rt_closure_release(cl);
    }
    assert(jav_rt_gc_collect() == 1000);
    assert(jav_rt_live_allocs() == 0);

    JavGCStats st = jav_rt_gc_stats();
    assert(st.collected == 1004);
    assert(st.cycles == 3);

    /* 8. JSON circular serialization detection */
    JavList *cyc_json = jav_rt_list_new(2);
    jav_rt_list_append(cyc_json, (int64_t)(uintptr_t)cyc_json, JAV_TAG_LIST);
    jav_rt_try_push();
    JavStr *bad_j = jav_rt_json_stringify((int64_t)(uintptr_t)cyc_json, JAV_TAG_LIST, 0, "gc.c", 99);
    assert(jav_rt_exc_has() == 1);
    JavStr *emsg = jav_rt_exc_message();
    assert(strstr(emsg->data, "circular") != NULL);
    jav_rt_str_release(emsg);
    jav_rt_str_release(bad_j);
    jav_rt_exc_clear();
    jav_rt_try_pop();
    jav_rt_list_release(cyc_json);
    assert(jav_rt_gc_collect() == 1);
    assert(jav_rt_live_allocs() == 0);

    jav_rt_shutdown();
    printf("GC_HARNESS_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "gc_harness"
    comp = subprocess.run(
        [
            "gcc", "-std=c11", "-O0", "-g", "-fsanitize=address", "-fno-omit-frame-pointer",
            f"-I{rt_inc}", "-o", str(exe), str(harness), str(rt_src), str(rt_std), str(rt_async), str(rt_sys), str(rt_thr), str(rt_net13), str(rt_dbipc), str(rt_gui), "-pthread", "-lm", "-lssl", "-lcrypto", "-ldl", "-lrt",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert comp.returncode == 0, comp.stderr
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "GC_HARNESS_OK" in proc.stdout
    assert "addresssanitizer" not in proc.stderr.lower()
    assert "leaksanitizer" not in proc.stderr.lower()


def test_jav_program_cyclic_lists_reclaimed_by_gc_asan(tmp_path: Path) -> None:
    source = """
    set i to 0
    while i < 200
        set a to []
        append with a, a
        set d to {}
        set d["self"] to d
        set i to i + 1
    end
    show "cycles done", i
    """
    _run_all_three(
        source,
        tmp_path / "jav_cyc",
        sanitize_address=True,
        extra_env={"JAV_RT_REPORT_GC_STATS": "1"},
    )


# ---------------------------------------------------------------------------
# 2. Native Exception Handling (`try` / `catch`, nested, deep unwind)
# ---------------------------------------------------------------------------


def test_native_exceptions_differential_and_asan(tmp_path: Path) -> None:
    source = """
    function boom_deep(n as number) -> number
        set tmp to "frame-" + to_text(n)
        if n is equal to 0
            fail "deep failure"
        end
        return boom_deep(n - 1)
    end

    try
        set x to 10 / 0
        show "unreachable"
    catch err
        show "div0:", err
    end

    try
        set xs to [1, 2]
        show xs[9]
    catch err
        show "idx:", err contains "out of range"
    end

    try
        set d to {a: 1}
        show d["missing"]
    catch err
        show "dict:", err contains "Key not found"
    end

    try
        boom_deep(3)
    catch err
        show "deep:", err
    end

    try
        try
            fail "inner"
        catch e1
            show "c1:", e1
        end
        fail "outer"
    catch e2
        show "c2:", e2
    end
    """
    _run_all_three(source, tmp_path / "exc_asan", sanitize_address=True)


# ---------------------------------------------------------------------------
# 3. Native Closures & Mutable Capture Cells
# ---------------------------------------------------------------------------


def test_native_closures_and_mutable_state_asan(tmp_path: Path) -> None:
    # 1. 3-way differential parity on lexical value capture (`make_adder`)
    imm_source = """
    function make_adder(x as number)
        function add(y as number) -> number
            return x + y
        end
        return add
    end

    set add5 to make_adder(5)
    set add10 to make_adder(10)
    show add5(3), add10(3)
    """
    _run_all_three(imm_source, tmp_path / "cl_imm", sanitize_address=True)

    # 2. Native mutable capture cells (`JavCell`) + sibling closure sharing under ASan/LSan
    mut_source = """
    function make_counter(start as number)
        set count to start
        function inc() -> number
            set count to count + 1
            return count
        end
        return inc
    end

    set c to make_counter(10)
    show c(), c(), c()

    function run_shared() -> number
        set total to 0
        function push_val(v as number) -> number
            set total to total + v
            return total
        end
        function peek_val() -> number
            return total
        end
        show push_val(4), push_val(6), peek_val()
        return peek_val()
    end
    show run_shared()
    """
    src_file = tmp_path / "cl_mut.jav"
    exe_file = tmp_path / "cl_mut_bin"
    src_file.write_text(mut_source, encoding="utf-8")
    compile_to_native(src_file, output_path=exe_file, sanitize_address=True)
    env = dict(os.environ)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    proc = subprocess.run([str(exe_file)], capture_output=True, text=True, env=env, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert "live=0 " in proc.stderr
    assert "addresssanitizer" not in proc.stderr.lower()
    assert proc.stdout == "11 12 13\n4 10 10\n10\n"


# ---------------------------------------------------------------------------
# 4. Native Standard Library (`math`, `files` sandbox, pure-C11 `json`)
# ---------------------------------------------------------------------------


def test_native_stdlib_math_files_json_asan(tmp_path: Path) -> None:
    source = """
    import math
    import files
    import json

    show math.floor(3.9), math.ceil(3.1), math.sqrt(16), math.pow(2, 8)
    show math.min(5, 2), math.max(5, 2), math.abs(-7.5)
    show math.round(3.14159, 2), math.sin(0), math.cos(0)
    show math.pi is above 3.14, math.e is above 2.71

    try
        show math.sqrt(-4)
    catch err
        show "math_err:", err contains "negative"
    end

    # Sandboxed files
    files.make_dir("sub")
    files.write("sub/note.txt", "hello ")
    files.append("sub/note.txt", "jav")
    show files.exists("sub/note.txt"), files.is_file("sub/note.txt"), files.is_dir("sub")
    show files.read("sub/note.txt")
    show files.list_dir("sub")

    try
        show files.read("../outside.txt")
    catch err
        show "sandbox:", err contains "sandbox"
    end

    # Pure C11 JSON
    set data to {name: "Javed", score: 42, ok: true}
    json.write_file("sub/data.json", data, 2)
    set loaded to json.read_file("sub/data.json")
    let loaded_name as text = loaded.name
    show loaded_name, loaded.score
    set parsed to json.parse('{"city": "Delhi", "code": 91}')
    let parsed_city as text = parsed.city
    show parsed_city, parsed.code

    try
        show json.parse("{bad json")
    catch err
        show "json_err:", err contains "Invalid JSON"
    end
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    src_file = tmp_path / "stdlib.jav"
    exe_file = tmp_path / "stdlib_bin"
    src_file.write_text(source, encoding="utf-8")
    compile_to_native(src_file, output_path=exe_file, sanitize_address=True)

    env = dict(os.environ)
    env["JAV_SANDBOX_ROOT"] = str(tmp_path)
    env["JAV_RT_REPORT_LEAKS"] = "1"
    proc = subprocess.run([str(exe_file)], cwd=str(tmp_path), capture_output=True, text=True, env=env, timeout=15)
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "live=0 " in proc.stderr
    assert "addresssanitizer" not in proc.stderr.lower()
    expected = (
        "3 4 4.0 256.0\n"
        "2.0 5.0 7.5\n"
        "3.14 0.0 1.0\n"
        "true true\n"
        "math_err: true\n"
        "true true true\n"
        "hello jav\n"
        "['note.txt']\n"
        "sandbox: true\n"
        "Javed 42\n"
        "Delhi 91\n"
        "json_err: true\n"
    )
    assert proc.stdout == expected


# ---------------------------------------------------------------------------
# 5. SSE2 Floating-Point Register Allocation
# ---------------------------------------------------------------------------


def test_float_regalloc_verifier_rejects_bad_assignments() -> None:
    fn = IRFunction(name="flt", return_type=IRType.F64)
    s0 = fn.new_slot("a", IRType.F64)
    s1 = fn.new_slot("b", IRType.F64)

    with pytest.raises(JavIRVerificationError, match="invalid register"):
        verify_float_regalloc(
            fn,
            FloatRegAllocResult(
                slot_to_xmm={s0.index: "%xmm0"},
                intervals=[FloatInterval(slot=s0.index, start=0, end=2, crosses_call=False)],
            ),
        )

    with pytest.raises(JavIRVerificationError, match="crosses a call"):
        verify_float_regalloc(
            fn,
            FloatRegAllocResult(
                slot_to_xmm={s0.index: "%xmm8"},
                intervals=[FloatInterval(slot=s0.index, start=0, end=5, crosses_call=True)],
            ),
        )

    with pytest.raises(JavIRVerificationError, match="Float register conflict"):
        verify_float_regalloc(
            fn,
            FloatRegAllocResult(
                slot_to_xmm={s0.index: "%xmm8", s1.index: "%xmm8"},
                intervals=[
                    FloatInterval(slot=s0.index, start=0, end=4, crosses_call=False),
                    FloatInterval(slot=s1.index, start=2, end=6, crosses_call=False),
                ],
            ),
        )


def test_sse2_float_regalloc_used_and_matches_off(tmp_path: Path) -> None:
    source = """
    function poly(x as decimal, y as decimal) -> decimal
        set a to x * x
        set b to y * y
        set c to a + b
        set d to c * 2.5 - x
        return d
    end
    show poly(3.0, 4.0)
    """
    ir = compile_source_to_ir(source, opt_level=2)
    poly_fn = [f for f in ir.functions if f.name == "poly"][0]
    flt = allocate_float_registers(poly_fn, enabled=True)
    assert len(flt.used_xmm_regs) >= 1
    assert all(r.startswith("%xmm") for r in flt.used_xmm_regs)

    on = _run_all_three(source, tmp_path / "xmm_on", opt_level=2, use_regalloc=True)
    off = _run_all_three(source, tmp_path / "xmm_off", opt_level=2, use_regalloc=False)
    assert on == off


# ---------------------------------------------------------------------------
# 6. Simple English CLI (`build`, `help <cmd>`, `memory --native --gc`)
# ---------------------------------------------------------------------------


def test_simple_english_cli_v08(tmp_path: Path) -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=30,
        )

    assert "1.7.0" in cli("version").stdout
    assert "Usage: jav build" in cli("help", "build").stdout
    assert "Usage: jav test" in cli("help", "test").stdout
    assert "Usage:" in cli("help", "memory").stdout
    assert cli("help", "nonexistent_cmd").returncode == 1

    src = tmp_path / "hello_build.jav"
    exe = tmp_path / "hello_build_bin"
    src.write_text('show "built with jav build"\n', encoding="utf-8")
    b = cli("build", str(src), "-o", str(exe), "-O2")
    assert b.returncode == 0, b.stderr
    assert "abi:       v9" in b.stdout
    run_p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    assert run_p.stdout == "built with jav build\n"

    mem = cli("memory", "--native", "--stats", "--leaks", "--gc", "--gc-stats", "--objects")
    assert mem.returncode == 0, mem.stderr
    assert "ABI v9" in mem.stdout
    assert "JAV Native Cycle GC Stats:" in mem.stdout
    assert "Collected objects: 1" in mem.stdout
    assert "Live objects:      0 " in mem.stdout
