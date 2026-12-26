# Safe File I/O example using the built-in `files` module

import files

# Read an existing file inside the workspace
if files.exists with "examples/sample_data/greeting.txt"
    set content to files.read with "examples/sample_data/greeting.txt"
    show "Read sample file:"
    show trim with content
end

# Create a directory and write / append a file
files.make_dir with "examples/output"
files.write with "examples/output/notes.txt", "Line 1: Created by JAV v0.2.0\n"
files.append with "examples/output/notes.txt", "Line 2: Appended safely!\n"

show "Updated notes:"
show trim with files.read with "examples/output/notes.txt"

show "Files inside examples/sample_data:"
show files.list_dir with "examples/sample_data"

# Sandbox safety demo: path traversal is blocked
try
    show files.read with "../../etc/passwd"
catch err
    show "Blocked unsafe path: " + err
end
