"""Differential tests verifying Interpreter and Bytecode VM match identically."""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.errors import JavError
from compiler.interpreter import Interpreter
from vm import VirtualMachine

ROOT = Path(__file__).resolve().parent.parent


def _run_both(
    source: str,
    *,
    filename: str = "diff.jav",
    sandbox_root: Path | None = None,
    search_paths: list[Path] | None = None,
) -> tuple[list[str], list[str]]:
    interp_out: list[str] = []
    vm_out: list[str] = []
    interp = Interpreter(output_fn=interp_out.append, sandbox_root=sandbox_root, search_paths=search_paths)
    vm = VirtualMachine(output_fn=vm_out.append, sandbox_root=sandbox_root, search_paths=search_paths)
    interp.run_source(source, filename=filename)
    vm.run_source(source, filename=filename)
    return interp_out, vm_out


def _assert_same_output(
    source: str,
    *,
    filename: str = "diff.jav",
    sandbox_root: Path | None = None,
    search_paths: list[Path] | None = None,
) -> list[str]:
    i_out, v_out = _run_both(source, filename=filename, sandbox_root=sandbox_root, search_paths=search_paths)
    assert v_out == i_out, f"VM diverged from interpreter!\nInterpreter: {i_out}\nVM: {v_out}"
    return i_out


def _assert_same_error(source: str, *, filename: str = "err.jav", sandbox_root: Path | None = None) -> None:
    i_err: JavError | None = None
    v_err: JavError | None = None
    try:
        Interpreter(output_fn=lambda _: None, sandbox_root=sandbox_root).run_source(source, filename=filename)
    except JavError as err:
        i_err = err
    try:
        VirtualMachine(output_fn=lambda _: None, sandbox_root=sandbox_root).run_source(source, filename=filename)
    except JavError as err:
        v_err = err

    assert i_err is not None and v_err is not None, f"Expected both engines to error: interp={i_err}, vm={v_err}"
    assert type(v_err) is type(i_err), f"Error type mismatch: interp={type(i_err)}, vm={type(v_err)}"
    assert v_err.message == i_err.message, f"Error message mismatch: interp={i_err.message!r}, vm={v_err.message!r}"


def test_differential_core_language() -> None:
    source = """
    set name to "Javed"
    let age as number = 16
    show "Hello " + name, age
    show 2 + 3 * 4 ** 2, 2 ** 3 ** 2, -age, "ha" * 3
    show 10 / 4, 10 % 3
    show true is equal to 1, false is equal to 0, nothing is nothing
    show false and (10 / 0 is above 1)
    show true or (10 / 0 is above 1)
    show not false, not 0, not ""
    if age is above 18
        show "adult"
    else if age is at least 13
        show "teen"
    else
        show "child"
    end
    """
    _assert_same_output(source)


def test_differential_loops_and_try_unwind() -> None:
    source = """
    set sum to 0
    repeat 5 times
        if sum is equal to 2
            skip
        end
        set sum to sum + 1
    end
    show sum

    # Skip inside repeat increments counter properly
    set count to 0
    repeat 5 times
        try
            set count to count + 1
            if count is equal to 3
                skip
            end
            if count is equal to 5
                stop
            end
            show "r:" + count
        catch err
            show err
        end
    end

    # Stop inside for-each loop inside try
    set out to []
    for each n in [1, 2, 3, 4, 5]
        try
            if n is equal to 2
                skip
            end
            if n is equal to 4
                stop
            end
            append with out, n
        catch e
            show e
        end
    end
    show out

    # While loop
    set w to 0
    while w is below 3
        set w to w + 1
        show "w:" + w
    end
    """
    _assert_same_output(source)


def test_differential_functions_recursion_closures_and_types() -> None:
    source = """
    set global_x to 100
    function shadow
        set global_x to 7
        return global_x
    end
    show shadow(), global_x

    function zero_arg
        show "called bare"
    end
    zero_arg

    function fib(n as number) -> number
        if n is at most 1
            return n
        end
        return fib(n - 1) + fib(n - 2)
    end
    show fib(8)

    function make_adder with base as number -> function
        function inner with x as number -> number
            return base + x
        end
        return inner
    end
    let add5 = make_adder with 5
    show add5(12), add5 with 3
    show type_of(add5)
    """
    _assert_same_output(source)


def test_differential_collections_files_json_and_exceptions(tmp_path: Path) -> None:
    source = """
    import json
    import files
    import math
    import text

    let items as list = [3, 1, 2]
    set items[1] to 9
    let info as dict = {contains: true, nums: items}
    set info.extra to "ok"
    show info.contains, info.nums[-1], info.extra
    show items contains 9, 9 in items, 7 not in items

    set cyc to [1]
    append with cyc, cyc
    show cyc

    files.write with "sample.txt", "hello vm"
    show files.read with "sample.txt"
    json.write_file with "data.json", {k: "v", n: 42}, 2
    let loaded = json.read_file with "data.json"
    show loaded.k, loaded.n

    show math.sqrt(25), text.upper("jav")

    function boom
        fail "custom fail"
    end
    try
        boom()
    catch err
        show "caught:" + err
    end
    """
    _assert_same_output(source, sandbox_root=tmp_path)


def test_differential_all_offline_examples() -> None:
    examples = [
        "hello.jav",
        "variables.jav",
        "conditions.jav",
        "loops.jav",
        "functions.jav",
        "collections.jav",
        "modules.jav",
        "errors.jav",
        "files_io.jav",
        "json_demo.jav",
        "typed_demo.jav",
    ]
    for name in examples:
        path = ROOT / "examples" / name
        source = path.read_text(encoding="utf-8")
        _assert_same_output(
            source,
            filename=str(path),
            sandbox_root=ROOT,
            search_paths=[path.parent],
        )


@pytest.mark.parametrize(
    "source",
    [
        "show unknown_var",
        "show 10 / 0",
        'show 5 - "abc"',
        'let x as number = "16"',
        'let x as number = 1\nset x to "bad"',
        'function f(a as number) -> number\n    return a\nend\nshow f("nope")',
        'function f() -> number\n    return "nope"\nend\nshow f()',
        "set d to {}\nset d[[1, 2]] to 3",
        "set xs to [1]\nshow xs[5]",
        "function loop\n    return loop()\nend\nloop()",
        "repeat -1 times\n    show 1\nend",
        "show 0 ** -1",
        "expect 2 to_equal 3",
    ],
)
def test_differential_matching_errors(source: str) -> None:
    _assert_same_error(source)
