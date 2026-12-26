# Repeat, while, for-each, skip, and stop loops

show "--- Repeat loop ---"
repeat 3 times
    show "Hello from JAV"
end

show "--- While loop ---"
set count to 1
while count is at most 5
    show "Count: " + count
    set count to count + 1
end

show "--- For each loop ---"
set fruits to ["mango", "banana", "apple"]
for each fruit in fruits
    show "Fruit: " + fruit
end

show "--- Skip and Stop ---"
for each n in range_of with 1, 10
    if n % 2 is equal to 0
        skip
    end
    if n is above 7
        stop
    end
    show "Odd number: " + n
end
