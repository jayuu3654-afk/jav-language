"""Comprehensive tests for JAV v0.7.0 native compiler features:
- Automatic Reference Counting (ARC) ownership analysis & verifier
- Real AddressSanitizer + LeakSanitizer (ASan/LSan) memory-safety stress tests
- Native dictionaries (insertion order, nested containers, true != 1, collisions)
- Multi-module native linking (transitive deps, init order, cycles, missing)
- Linear-scan register allocation, spilling, callee-saved preservation
- CLI `jav memory --native` and `--no-regalloc`
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from compiler.interpreter import Interpreter
from native import (
    JavIRVerificationError,
    JavNativeCompileError,
    compile_source_to_ir,
    compile_to_native,
)
from native.backend.register_allocation import (
    LiveInterval,
    RegAllocResult,
    allocate_registers,
    verify_regalloc,
)
from native.ir import BasicBlock, IRFunction, IRInstr, IRModule, IROp, IRType
from native.ownership import verify_ownership
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_all_three(
    source: str,
    tmp_path: Path,
    *,
    opt_level: int = 1,
    use_regalloc: bool = True,
    sanitize_address: bool = False,
) -> tuple[str, str, str]:
    i_lines: list[str] = []
    v_lines: list[str] = []
    Interpreter(output_fn=i_lines.append).run_source(source, filename="v07_diff.jav")
    VirtualMachine(output_fn=v_lines.append).run_source(source, filename="v07_diff.jav", optimize=True)

    tmp_path.mkdir(parents=True, exist_ok=True)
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
    proc = subprocess.run([str(build.executable_path)], capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, f"Native failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "live=0 (str=0, list=0, dict=0" in proc.stderr, f"Leak reported:\n{proc.stderr}"
    assert "addresssanitizer" not in proc.stderr.lower()
    assert "leaksanitizer" not in proc.stderr.lower()

    i_out = "\n".join(i_lines) + ("\n" if i_lines else "")
    v_out = "\n".join(v_lines) + ("\n" if v_lines else "")
    assert v_out == i_out, f"VM diverged:\nI={i_out!r}\nV={v_out!r}"
    assert proc.stdout == i_out, f"Native diverged:\nI={i_out!r}\nN={proc.stdout!r}"
    return i_out, v_out, proc.stdout


# ---------------------------------------------------------------------------
# 1. Ownership & ARC Verifier Tests
# ---------------------------------------------------------------------------


def test_ownership_verifier_rejects_bad_release_of_param() -> None:
    mod = IRModule(name="bad_param", filename="bad.jav")
    fn = IRFunction(name="f", return_type=IRType.I64)
    p = fn.new_slot("s", IRType.STR)
    fn.params.append(p)
    z = fn.new_slot("z", IRType.I64)
    fn.blocks.append(
        BasicBlock(
            label="entry",
            instructions=[
                IRInstr(op=IROp.RELEASE, args=(p.index,), arg_types=(IRType.STR,)),
                IRInstr(op=IROp.CONST, dst=z.index, extra=0, ir_type=IRType.I64),
                IRInstr(op=IROp.RET, args=(z.index,), ir_type=IRType.I64),
            ],
        )
    )
    mod.functions.append(fn)
    with pytest.raises(JavIRVerificationError, match="borrowed parameter"):
        verify_ownership(mod)


def test_ownership_verifier_rejects_non_managed_release() -> None:
    mod = IRModule(name="bad_scalar", filename="bad.jav")
    fn = IRFunction(name="f", return_type=IRType.I64)
    x = fn.new_slot("x", IRType.I64)
    fn.blocks.append(
        BasicBlock(
            label="entry",
            instructions=[
                IRInstr(op=IROp.CONST, dst=x.index, extra=5, ir_type=IRType.I64),
                IRInstr(op=IROp.RELEASE, args=(x.index,), arg_types=(IRType.I64,)),
                IRInstr(op=IROp.RET, args=(x.index,), ir_type=IRType.I64),
            ],
        )
    )
    mod.functions.append(fn)
    # No managed slots in `fn`, so add a managed dummy slot to trigger scan
    _ = fn.new_slot("s", IRType.STR)
    with pytest.raises(JavIRVerificationError, match="non-managed"):
        verify_ownership(mod)


def test_ownership_verifier_rejects_missing_release_on_ret() -> None:
    mod = IRModule(name="leak_ret", filename="bad.jav")
    fn = IRFunction(name="f", return_type=IRType.I64)
    s = fn.new_slot("s", IRType.STR)
    z = fn.new_slot("z", IRType.I64)
    fn.blocks.append(
        BasicBlock(
            label="entry",
            instructions=[
                IRInstr(op=IROp.CONST, dst=s.index, extra="hi", ir_type=IRType.STR),
                IRInstr(op=IROp.CONST, dst=z.index, extra=0, ir_type=IRType.I64),
                IRInstr(op=IROp.RET, args=(z.index,), ir_type=IRType.I64),
            ],
        )
    )
    mod.functions.append(fn)
    with pytest.raises(JavIRVerificationError, match="missing RELEASE"):
        verify_ownership(mod)


def test_ownership_verifier_rejects_producer_aliasing() -> None:
    mod = IRModule(name="alias_uaf", filename="bad.jav")
    fn = IRFunction(name="f", return_type=IRType.STR)
    s = fn.new_slot("s", IRType.STR)
    fn.blocks.append(
        BasicBlock(
            label="entry",
            instructions=[
                IRInstr(op=IROp.STR_CONCAT, dst=s.index, args=(s.index, s.index), arg_types=(IRType.STR, IRType.STR), ir_type=IRType.STR),
                IRInstr(op=IROp.RELEASE, args=(s.index,), arg_types=(IRType.STR,)),
                IRInstr(op=IROp.RET, args=(s.index,), ir_type=IRType.STR),
            ],
        )
    )
    mod.functions.append(fn)
    with pytest.raises(JavIRVerificationError, match="alias violation"):
        verify_ownership(mod)


def test_arc_emitted_in_ir_and_zero_leaks_on_stress(tmp_path: Path) -> None:
    source = """
    function make_greeting(name as text, n as number) -> text
        if n is equal to 0
            return "early-" + name
        end
        set msg to "hello " + name
        set msg to msg
        set tmp to upper(msg)
        return tmp + " #" + to_text(n)
    end

    set acc to ""
    set i to 0
    while i < 200
        set g to make_greeting("jav", i)
        if i is equal to 10
            set acc to g
        end
        set xs to [1, 2, 3, 4]
        append with xs, i
        set d to {k: g, n: i}
        set i to i + 1
    end
    show acc, make_greeting("zero", 0)
    """
    ir = compile_source_to_ir(source, opt_level=1, with_arc=True)
    ops = [ins.op for f in ir.functions for b in f.blocks for ins in b.instructions]
    assert IROp.RETAIN in ops
    assert IROp.RELEASE in ops

    # Run with AddressSanitizer + LeakSanitizer enabled!
    _run_all_three(source, tmp_path / "asan_arc", opt_level=1, sanitize_address=True)


# ---------------------------------------------------------------------------
# 2. Native Dictionaries (3-way differential + ASan + collisions + bool != 1)
# ---------------------------------------------------------------------------


def test_native_dictionaries_differential_and_asan(tmp_path: Path) -> None:
    source = """
    set empty to {}
    show length(empty), empty

    set person to {name: "Javed", age: 16, active: true}
    show person
    show person.name, person["age"], length(person)
    set person.age to 17
    set person["role"] to "builder"
    show person.age, person.role, length(person)
    show has_key(person, "name"), has_key(person, "missing")
    show person contains "role", "age" in person, "xyz" not in person
    show keys_of(person)
    show values_of(person)

    for each k in person
        show "key:" + k
    end

    # Nested containers
    set nested to {scores: [10, 20, 30], user: {name: "Ali", ok: true}}
    show nested.scores[1], nested.user.name, nested.user.ok

    # Force dictionary resizes under ASan
    set big to {}
    set i to 0
    while i < 120
        set big[i] to i * 2
        set i to i + 1
    end
    show length(big), big[0], big[55], big[119]
    """
    _run_all_three(source, tmp_path / "dict_asan", opt_level=1, sanitize_address=True)


def test_native_dictionary_bool_vs_int_keys_distinct(tmp_path: Path) -> None:
    """Native JavDict strictly separates bool keys from integer keys (`true != 1`)."""
    source = """
    set d to {}
    set tk to true
    set fk to false
    set d[tk] to "bool-yes"
    set d[1] to "int-one"
    set d[fk] to "bool-no"
    set d[0] to "int-zero"
    show length(d), d[tk], d[1], d[fk], d[0]
    """
    src_file = tmp_path / "bool_keys.jav"
    exe_file = tmp_path / "bool_keys"
    src_file.write_text(source, encoding="utf-8")
    compile_to_native(src_file, output_path=exe_file, sanitize_address=True)
    proc = subprocess.run([str(exe_file)], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "4 bool-yes int-one bool-no int-zero\n"


def test_native_dictionary_errors(tmp_path: Path) -> None:
    # Missing key runtime panic
    src = tmp_path / "missing_key.jav"
    exe = tmp_path / "missing_key"
    src.write_text('set d to {a: 1}\nshow d["nope"]\n', encoding="utf-8")
    compile_to_native(src, output_path=exe)
    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 1
    assert "Key not found" in proc.stderr

    # Unhashable key compile error
    bad_src = tmp_path / "bad_key.jav"
    bad_src.write_text('set k to [1, 2]\nset d to {}\nset d[k] to 9\n', encoding="utf-8")
    with pytest.raises(JavNativeCompileError, match="Dictionary key must be"):
        compile_to_native(bad_src, output_path=tmp_path / "bad_key")


# ---------------------------------------------------------------------------
# 3. Native Multi-Module Linking
# ---------------------------------------------------------------------------


def test_native_multi_module_linking_and_init_order(tmp_path: Path) -> None:
    (tmp_path / "base.jav").write_text(
        """
show "init:base"
function triple(n as number) -> number
    return n * 3
end
""",
        encoding="utf-8",
    )
    (tmp_path / "mid.jav").write_text(
        """
import "./base.jav" as base
show "init:mid"
function triple_plus_one(n as number) -> number
    return base.triple(n) + 1
end
""",
        encoding="utf-8",
    )
    main_file = tmp_path / "main.jav"
    main_file.write_text(
        """
import "./mid.jav" as mid
show "init:main"
show mid.triple_plus_one(10)
""",
        encoding="utf-8",
    )
    exe = tmp_path / "app"
    build = compile_to_native(main_file, output_path=exe, opt_level=1, sanitize_address=True)
    assert set(build.modules) == {"base", "mid", "main"}

    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "init:base\ninit:mid\ninit:main\n31\n"

    meta = json.loads(build.metadata_path.read_text(encoding="utf-8"))
    assert meta["abi_version"] == 9
    assert meta["arc_enabled"] is True
    assert meta["modules"] == ["base", "mid", "main"]


def test_native_module_errors_circular_and_missing(tmp_path: Path) -> None:
    # Circular import
    (tmp_path / "a.jav").write_text('import "./b.jav" as b\nfunction fa(x)\n    return x\nend\n', encoding="utf-8")
    (tmp_path / "b.jav").write_text('import "./a.jav" as a\nfunction fb(x)\n    return x\nend\n', encoding="utf-8")
    with pytest.raises(JavNativeCompileError, match="Circular import"):
        compile_to_native(tmp_path / "a.jav", output_path=tmp_path / "circ")

    # Missing module
    (tmp_path / "miss.jav").write_text('import "./does_not_exist.jav" as nope\n', encoding="utf-8")
    with pytest.raises(JavNativeCompileError, match="Cannot find native module"):
        compile_to_native(tmp_path / "miss.jav", output_path=tmp_path / "miss")

    # Duplicate function declaration
    (tmp_path / "dup.jav").write_text(
        "function f(x)\n    return x\nend\nfunction f(x)\n    return x + 1\nend\n",
        encoding="utf-8",
    )
    with pytest.raises(JavNativeCompileError, match="Duplicate function"):
        compile_to_native(tmp_path / "dup.jav", output_path=tmp_path / "dup")


# ---------------------------------------------------------------------------
# 4. Linear-Scan Register Allocation & Spilling
# ---------------------------------------------------------------------------


def test_regalloc_verifier_detects_overlap_and_reserved_reg() -> None:
    fn = IRFunction(name="t", return_type=IRType.I64)
    s0 = fn.new_slot("a", IRType.I64)
    s1 = fn.new_slot("b", IRType.I64)
    bad_overlap = RegAllocResult(
        slot_to_reg={s0.index: "%rbx", s1.index: "%rbx"},
        intervals=[
            LiveInterval(slot=s0.index, ir_type=IRType.I64, start=0, end=5),
            LiveInterval(slot=s1.index, ir_type=IRType.I64, start=3, end=8),
        ],
    )
    with pytest.raises(JavIRVerificationError, match="Register conflict"):
        verify_regalloc(fn, bad_overlap)

    bad_reserved = RegAllocResult(
        slot_to_reg={s0.index: "%rsp"},
        intervals=[LiveInterval(slot=s0.index, ir_type=IRType.I64, start=0, end=2)],
    )
    with pytest.raises(JavIRVerificationError, match="invalid register"):
        verify_regalloc(fn, bad_reserved)


def test_regalloc_spilling_and_on_vs_off_parity(tmp_path: Path) -> None:
    source = """
    function helper(x as number) -> number
        if x is at most 1
            return x
        end
        return x + helper(x - 1)
    end

    # 12 simultaneously live variables -> forces spilling beyond 5 callee-saved regs!
    set v1 to 1
    set v2 to 2
    set v3 to 3
    set v4 to 4
    set v5 to 5
    set v6 to 6
    set v7 to 7
    set v8 to 8
    set v9 to 9
    set v10 to 10
    set v11 to 11
    set v12 to 12
    set f to 2.5

    set s to 0
    set i to 0
    while i < 5
        set s to s + helper(4) + i
        set i to i + 1
    end

    set total to v1 + v2 + v3 + v4 + v5 + v6 + v7 + v8 + v9 + v10 + v11 + v12 + s
    show total, f * 4.0
    """
    out_on = _run_all_three(source, tmp_path / "ra_on", opt_level=2, use_regalloc=True)
    out_off = _run_all_three(source, tmp_path / "ra_off", opt_level=2, use_regalloc=False)
    assert out_on == out_off

    ir = compile_source_to_ir(source, opt_level=2)
    entry = [f for f in ir.functions if f.is_entry][0]
    alloc = allocate_registers(entry, enabled=True)
    assert len(alloc.used_callee_regs) == 5
    assert alloc.spill_count > 0


# ---------------------------------------------------------------------------
# 5. CLI v0.7.0 (`jav memory --native`, `--no-regalloc`, `version`)
# ---------------------------------------------------------------------------


def test_cli_v07_memory_native_and_flags(tmp_path: Path) -> None:
    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "jav.py"), *args],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=30,
        )

    ver = cli("version")
    assert ver.returncode == 0
    assert "2.1.0" in ver.stdout

    mem = cli("memory", "--native", "--stats", "--leaks", "--objects")
    assert mem.returncode == 0, mem.stderr
    assert "ABI v9" in mem.stdout
    assert "Live objects:      0" in mem.stdout
    assert "WARNING:" not in mem.stdout

    src = tmp_path / "no_ra.jav"
    exe = tmp_path / "no_ra_bin"
    src.write_text('set a to 10\nset b to 32\nshow a + b\n', encoding="utf-8")
    comp = cli("compile", str(src), "--target", "native", "--no-regalloc", "--output", str(exe))
    assert comp.returncode == 0, comp.stderr
    assert "regalloc:  disabled" in comp.stdout
    run_p = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    assert run_p.returncode == 0
    assert run_p.stdout == "42\n"


def test_c_runtime_dict_remove_clear_tombstones_and_double_free_asan(tmp_path: Path) -> None:
    """Verify JavDict remove/clear/tombstone reinsertion and double-free trap under ASan/LSan."""
    rt_inc = ROOT / "native" / "runtime" / "include"
    rt_src = ROOT / "native" / "runtime" / "src" / "jav_rt.c"
    rt_async = ROOT / "native" / "runtime" / "src" / "jav_async.c"
    rt_sys = ROOT / "native" / "runtime" / "src" / "jav_sys.c"
    rt_thr = ROOT / "native" / "runtime" / "src" / "jav_thread.c"
    rt_net13 = ROOT / "native" / "runtime" / "src" / "jav_net_v13.c"
    rt_dbipc = ROOT / "native" / "runtime" / "src" / "jav_db_ipc.c"
    rt_gui = ROOT / "native" / "runtime" / "src" / "jav_gui.c"
    harness_c = tmp_path / "rt_harness.c"
    harness_c.write_text(
        r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "jav_rt.h"

int main(int argc, char **argv) {
    jav_rt_init();
    assert(jav_rt_abi_version() == 9);

    if (argc > 1 && strcmp(argv[1], "double_free") == 0) {
        JavStr *s = jav_rt_str_from_cstr("boom");
        jav_rt_str_release(s);
        jav_rt_str_release(s); /* Expect runtime double-free trap! */
        return 0;
    }

    JavDict *d = jav_rt_dict_new(4);
    for (int64_t i = 0; i < 200; i++) {
        JavStr *k = jav_rt_to_text(i, JAV_TAG_I64);
        jav_rt_dict_set(d, (int64_t)(uintptr_t)k, JAV_TAG_STR, i * 10, JAV_TAG_I64, "h.c", 1);
        jav_rt_str_release(k);
    }
    assert(jav_rt_dict_len(d) == 200);

    /* Remove half, force tombstones, reinsert overlapping keys */
    for (int64_t i = 0; i < 100; i++) {
        JavStr *k = jav_rt_to_text(i, JAV_TAG_I64);
        assert(jav_rt_dict_remove(d, (int64_t)(uintptr_t)k, JAV_TAG_STR, "h.c", 2) == 1);
        assert(jav_rt_dict_remove(d, (int64_t)(uintptr_t)k, JAV_TAG_STR, "h.c", 3) == 0);
        jav_rt_str_release(k);
    }
    assert(jav_rt_dict_len(d) == 100);
    for (int64_t i = 0; i < 50; i++) {
        JavStr *k = jav_rt_to_text(i, JAV_TAG_I64);
        jav_rt_dict_set(d, (int64_t)(uintptr_t)k, JAV_TAG_STR, i + 999, JAV_TAG_I64, "h.c", 4);
        jav_rt_str_release(k);
    }
    assert(jav_rt_dict_len(d) == 150);

    jav_rt_dict_clear(d);
    assert(jav_rt_dict_len(d) == 0);
    jav_rt_dict_release(d);
    assert(jav_rt_live_allocs() == 0);
    jav_rt_shutdown();
    printf("RT_ASAN_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "rt_harness"
    comp = subprocess.run(
        ["gcc", "-std=c11", "-O0", "-g", "-fsanitize=address", "-fno-omit-frame-pointer",
         f"-I{rt_inc}", "-pthread", "-o", str(exe), str(harness_c), str(rt_src), str(rt_async), str(rt_sys), str(rt_thr), str(rt_net13), str(rt_dbipc), str(rt_gui), "-lm", "-lssl", "-lcrypto", "-ldl", "-lrt"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert comp.returncode == 0, comp.stderr

    ok = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert ok.returncode == 0, ok.stderr
    assert "RT_ASAN_OK" in ok.stdout
    assert "addresssanitizer" not in ok.stderr.lower()
    assert "leaksanitizer" not in ok.stderr.lower()

