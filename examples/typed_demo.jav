# Optional type annotations and `let` syntax in JAV v0.3.0

let name as text = "Javed"
let age as number = 16
let active as bool = true
let scores as list = [88, 92, 95]
let profile as dict = {name: name, age: age}
let empty as none = nothing

show "Name: " + name
show "Age: " + age
show "Active: " + active
show "Scores: " + scores
show "Profile: " + profile
show "Empty: " + empty

function add(a as number, b as number) -> number
    return a + b
end

function greet(person as text) -> text
    return "Hello, " + person + "!"
end

let total as number = add(12, 8)
show "12 + 8 = " + total
show greet(name)

# Type mismatches raise clear errors instead of silent conversions
try
    let bad as number = "not a number"
    show bad
catch err
    show "Caught type error: " + err
end
