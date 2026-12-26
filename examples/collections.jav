# Lists, dictionaries, and built-in functions

set numbers to [5, 2, 9, 1, 7]
show "Numbers: " + numbers
show "Length: " + length with numbers
show "Sorted: " + sort_list with numbers
show "Reversed: " + reverse_list with numbers
show "Sum: " + sum_of with numbers
show "Min: " + min_of with numbers
show "Max: " + max_of with numbers

append with numbers, 10
show "After append: " + numbers

set removed to pop_item with numbers
show "Popped: " + removed

set numbers[0] to 99
show "After update: " + numbers

# Dictionaries
set person to {
    name: "Javed",
    age: 16,
    city: "Dhaka"
}

show "Person: " + person
show "Name: " + person.name
show "Age: " + person["age"]

set person.age to 17
show "Updated age: " + person.age
show "Keys: " + keys_of with person
show "Values: " + values_of with person
show "Has city: " + has_key with person, "city"
