# Native JAV test suite example — run with: python3 jav.py test examples/math_test.jav

function add(a as number, b as number) -> number
    return a + b
end

function is_even(n as number) -> bool
    return n % 2 is equal to 0
end

test "addition works"
    let result = add(5, 10)
    expect result to_equal 15
end

test "text check"
    expect "hello" to_equal "hello"
    expect "hello world" to_contain "world"
end

test "boolean and comparison matchers"
    expect is_even(8) to_be_true
    expect is_even(7) to_be_false
    expect 10 to_be_above 5
    expect 3 to_be_below 9
    expect nothing to_be_none
end
