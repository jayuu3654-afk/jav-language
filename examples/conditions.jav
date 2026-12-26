# Conditions and readable comparisons

set age to 16
set score to 88
set has_id to true

if age is above 18
    show "Adult"
else if age is at least 13
    show "Teenager"
else
    show "Child"
end

if score is at least 90
    show "Grade: A+"
else if score is at least 80
    show "Grade: A"
else if score is at least 70
    show "Grade: B"
else
    show "Grade: C"
end

if age is below 18 and has_id
    show "Student discount approved"
end

if not (score is below 50)
    show "Passed the exam!"
end

set language to "JAV"
if language contains "AV"
    show "Language contains AV"
end
