# HTTP GET / POST example using the built-in `http` module
# Uses a short timeout and handles offline/unreachable hosts gracefully.

import http
import json

# URL safety check (only http:// and https:// are allowed)
try
    http.get with "file:///etc/passwd"
catch err
    show "Blocked unsafe URL: " + err
end

# Example GET request (wrapped in try/catch so it also runs cleanly offline)
try
    set response to http.get with "https://httpbin.org/get", {Accept: "application/json"}, 5
    show "GET status: " + response.status
    show "GET ok: " + response.ok
    if response.ok
        set data to json.parse with response.body
        show "Response URL: " + data.url
    end
catch err
    show "GET request skipped/failed: " + err
end

# Example POST request with JSON body
try
    set payload to {message: "Hello from JAV v0.2.0", count: 3}
    set post_res to http.post with "https://httpbin.org/post", payload, nothing, 5
    show "POST status: " + post_res.status
    show "POST ok: " + post_res.ok
catch err
    show "POST request skipped/failed: " + err
end
