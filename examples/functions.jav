# Functions, return values, recursion, and closures

function greet with name
    show "Hello " + name
end

greet with "Javed"

function add with a, b
    return a + b
end

set total to add with 12, 8
show "12 + 8 = " + total

function say_hi
    show "Hi without arguments!"
end

say_hi

# Recursion: factorial
function factorial with n
    if n is at most 1
        return 1
    end
    return n * factorial with n - 1
end

show "5! = " + factorial with 5

# Closure
function make_adder with amount
    function adder with value
        return value + amount
    end
    return adder
end

set add_ten to make_adder with 10
show "7 + 10 = " + add_ten with 7
