"""Automated end-to-end tests for the JAV interpreter."""

from __future__ import annotations

import pytest

from compiler.interpreter import Interpreter


def run_jav(source: str, *, inputs: list[str] | None = None) -> list[str]:
    outputs: list[str] = []
    input_iter = iter(inputs or [])
    interp = Interpreter(
        output_fn=outputs.append,
        input_fn=lambda prompt="": next(input_iter),
    )
    interp.run_source(source, filename="test.jav")
    return outputs


def test_first_milestone_program() -> None:
    source = """
    set name to "Javed"
    set age to 16

    show "Hello " + name
    show age

    if age is above 15
        show "You are growing"
    else
        show "You are young"
    end

    repeat 3 times
        show "Welcome to JAV"
    end
    """
    assert run_jav(source) == [
        "Hello Javed",
        "16",
        "You are growing",
        "Welcome to JAV",
        "Welcome to JAV",
        "Welcome to JAV",
    ]


def test_variables_types_and_arithmetic() -> None:
    source = """
    set a to 10
    set b to 4
    show a + b
    show a - b
    show a * b
    show a / b
    show a % b
    show 2 ** 3 ** 2
    show -a
    show "ha" * 3
    show "Age: " + 16
    show true is equal to 1
    show false is equal to 0
    show nothing is nothing
    show type_of(10), type_of(2.5), type_of("hi"), type_of(true), type_of(nothing)
    """
    assert run_jav(source) == [
        "14",
        "6",
        "40",
        "2.5",
        "2",
        "512",
        "-10",
        "hahaha",
        "Age: 16",
        "false",
        "false",
        "true",
        "number decimal text boolean nothing",
    ]


def test_conditions_and_logic_short_circuit() -> None:
    source = """
    set x to 0
    if false and (10 / x is above 1)
        show "bad"
    else
        show "short-circuit and"
    end

    if true or (10 / x is above 1)
        show "short-circuit or"
    end

    set score to 75
    if score is at least 90
        show "A"
    else if score is at least 70
        show "B"
    else
        show "C"
    end

    show not false
    show [1, 2, 3] contains 2
    show 4 not in [1, 2, 3]
    """
    assert run_jav(source) == [
        "short-circuit and",
        "short-circuit or",
        "B",
        "true",
        "true",
        "true",
    ]


def test_repeat_while_for_stop_skip() -> None:
    source = """
    set total to 0
    repeat 4 times
        set total to total + 10
    end
    show total

    set i to 1
    set out to []
    while i is at most 5
        if i is equal to 3
            set i to i + 1
            skip
        end
        if i is equal to 5
            stop
        end
        append with out, i
        set i to i + 1
    end
    show out

    # Nested loop stop only stops inner loop
    set hits to 0
    repeat 3 times
        repeat 5 times
            set hits to hits + 1
            if hits % 2 is equal to 0
                stop
            end
        end
    end
    show hits

    # Iterate dictionary keys
    set d to {a: 1, b: 2}
    set keys to []
    for each k in d
        append with keys, k
    end
    show keys
    """
    assert run_jav(source) == [
        "40",
        "[1, 2, 4]",
        "6",
        "['a', 'b']",
    ]


def test_functions_scoping_recursion_and_closures() -> None:
    source = """
    set global_x to 100
    function shadow_test
        set global_x to 5
        return global_x
    end
    show shadow_test()
    show call shadow_test
    show global_x

    function fib with n
        if n is at most 1
            return n
        end
        return (fib with n - 1) + (fib with n - 2)
    end
    show fib with 7

    function make_multiplier with factor
        function mult with x
            return x * factor
        end
        return mult
    end
    set triple to make_multiplier with 3
    show triple with 9
    show triple(4)

    # Return from inside a loop exits the function
    function find_first_even with nums
        for each n in nums
            if n % 2 is equal to 0
                return n
            end
        end
        return nothing
    end
    show find_first_even with [1, 3, 6, 8]
    """
    assert run_jav(source) == [
        "5",
        "5",
        "100",
        "13",
        "27",
        "12",
        "6",
    ]


def test_lists_dicts_and_builtins() -> None:
    source = """
    set items to [3, 1, 2]
    show sort_list with items
    show reverse_list with items
    show items[-1]
    set items[1] to 99
    show items
    show length with items
    show sum_of with [1, 2, 3, 4]
    show min_of with 5, 2, 8
    show max_of with [5, 2, 8]
    show pop_item with items
    show to_number with "42"
    show to_decimal with "3.5"
    show to_text with true
    show to_bool with 0
    show abs_val with -7
    show round_num with 3.14159, 2
    show floor_num with 3.9
    show ceil_num with 3.1
    show upper with "jav"
    show lower with "JAV"
    show trim with "  hi  "
    show split_text with "a,b,c", ","
    show join_text with ["a", "b", "c"], "-"
    show replace_text with "hello world", "world", "JAV"
    show range_of with 1, 5
    set user to {name: "Ali", age: 20}
    set user["city"] to "Dhaka"
    show user.name, user.city
    show has_key with user, "age"
    set answer to ask with "Name? "
    show "Hi " + answer
    """
    assert run_jav(source, inputs=["Javed"]) == [
        "[1, 2, 3]",
        "[2, 1, 3]",
        "2",
        "[3, 99, 2]",
        "3",
        "10",
        "2",
        "8",
        "2",
        "42",
        "3.5",
        "true",
        "false",
        "7",
        "3.14",
        "3",
        "4",
        "JAV",
        "jav",
        "hi",
        "['a', 'b', 'c']",
        "a-b-c",
        "hello JAV",
        "[1, 2, 3, 4]",
        "Ali Dhaka",
        "true",
        "Hi Javed",
    ]


def test_try_catch_and_fail() -> None:
    source = """
    try
        set x to 10 / 0
        show x
    catch err
        show "ERR: " + err
    end

    function check_age with age
        if age is below 0
            fail "Age cannot be negative"
        end
        return "valid"
    end

    try
        show check_age with -5
    catch e
        show e
    end

    try
        show check_age with 20
    catch e
        show "should not happen"
    end
    """
    assert run_jav(source) == [
        "ERR: Cannot divide by zero.",
        "Age cannot be negative",
        "valid",
    ]


def test_no_eval_or_exec_used_in_language_code() -> None:
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for folder in ("compiler", "standard_library"):
        for py_file in (root / folder).glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    assert node.func.id not in ("eval", "exec"), (
                        f"Forbidden {node.func.id}() call found in {py_file}:{node.lineno}"
                    )
