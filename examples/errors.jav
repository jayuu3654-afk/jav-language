# Error handling with try / catch / fail

try
    set result to 10 / 0
    show result
catch err
    show "Caught math error: " + err
end

function divide_safe with a, b
    if b is equal to 0
        fail "Cannot divide by zero!"
    end
    return a / b
end

try
    show divide_safe with 20, 4
    show divide_safe with 20, 0
catch message
    show "Handled custom error: " + message
end

show "Program finished cleanly."
