# JSON parsing, serialization, and safe file I/O

import json

# Parse JSON text into a JAV dictionary
set raw to '{"language": "JAV", "version": "0.2.0", "features": ["files", "json", "http"]}'
set info to json.parse with raw

show "Language: " + info.language
show "Version: " + info.version
show "Features: " + info.features

# Read a JSON file
set user to json.read_file with "examples/sample_data/user.json"
show "User name: " + user.name
show "First skill: " + user.skills[0]

# Modify and write JSON safely
set user.age to user.age + 1
json.write_file with "examples/output/user_updated.json", user, 2
show "Pretty JSON:"
show json.stringify with user, 2

# Invalid JSON produces a friendly error
try
    json.parse with "{bad json}"
catch err
    show "Caught JSON error: " + err
end
