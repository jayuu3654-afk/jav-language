"""HTTP client standard library module (`http`) for JAV.

Uses Python's built-in urllib (zero external dependencies) with URL-scheme
restrictions, timeout limits, header validation, and beginner-friendly errors.
"""

from __future__ import annotations

import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from compiler.errors import JavNetworkError, JavSecurityError, JavTypeError
from compiler.runtime import JavModule, JavNativeFunction, format_value, is_number, jav_type_name
from standard_library.json_mod import stringify_json_value

DEFAULT_TIMEOUT = 10.0
MAX_TIMEOUT = 120.0
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MB safety limit
ALLOWED_SCHEMES = {"http", "https"}


def _validate_url(url: Any, fn_name: str) -> str:
    if not isinstance(url, str):
        raise JavTypeError(
            f"{fn_name} expects a URL as text, got {jav_type_name(url)}.",
            suggestion=f'Example: {fn_name} with "https://example.com"',
        )
    cleaned = url.strip()
    if not cleaned:
        raise JavNetworkError(
            "URL cannot be empty.",
            suggestion='Provide a full URL starting with "https://" or "http://".',
        )
    if any(ch in cleaned for ch in ("\r", "\n", "\0")):
        raise JavSecurityError(
            "URL contains invalid control characters.",
            suggestion="Remove newline or control characters from the URL.",
        )

    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise JavSecurityError(
            f"Blocked URL scheme '{parsed.scheme or 'none'}': only http:// and https:// are allowed.",
            suggestion='Start your URL with "https://" or "http://".',
        )
    if not parsed.netloc:
        raise JavNetworkError(
            f"Invalid URL '{url}': missing host name.",
            suggestion='Example: "https://api.example.com/data"',
        )
    return cleaned


def _validate_timeout(timeout: Any) -> float:
    if not is_number(timeout) or timeout <= 0:
        raise JavTypeError(
            "HTTP timeout must be a positive number of seconds.",
            suggestion="Example: pass 10 for a 10-second timeout.",
        )
    if timeout > MAX_TIMEOUT:
        raise JavNetworkError(
            f"HTTP timeout ({timeout}s) exceeds the maximum allowed ({int(MAX_TIMEOUT)}s).",
            suggestion=f"Use a timeout between 0.1 and {int(MAX_TIMEOUT)} seconds.",
        )
    return float(timeout)


def _normalize_headers(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    if not isinstance(headers, dict):
        raise JavTypeError(
            f"HTTP headers must be a dictionary, got {jav_type_name(headers)}.",
            suggestion='Example: {Authorization: "Bearer token"}',
        )
    normalized: dict[str, str] = {}
    for k, v in headers.items():
        if not isinstance(k, str):
            raise JavTypeError(
                f"HTTP header name must be text, got {jav_type_name(k)}.",
                suggestion='Use header names like "Content-Type" or "Accept".',
            )
        val_str = format_value(v)
        if any(ch in k for ch in ("\r", "\n", "\0")) or any(ch in val_str for ch in ("\r", "\n", "\0")):
            raise JavSecurityError(
                f"Invalid control character in HTTP header '{k}'.",
                suggestion="Remove newline characters from header names and values.",
            )
        normalized[k] = val_str
    return normalized


def _read_bounded_body(stream: Any) -> str:
    raw = stream.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise JavNetworkError(
            f"HTTP response is too large (limit is {MAX_RESPONSE_BYTES} bytes).",
            suggestion="Request a smaller endpoint or paginated result.",
        )
    return raw.decode("utf-8", errors="replace")


def _perform_request(
    method: str,
    url: Any,
    *,
    body: Any = None,
    headers: Any = None,
    timeout: Any = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    fn_name = f"http.{method.lower()}"
    target_url = _validate_url(url, fn_name)
    timeout_sec = _validate_timeout(timeout)
    req_headers = _normalize_headers(headers)

    # Set a clear default User-Agent if caller did not supply one
    if not any(k.lower() == "user-agent" for k in req_headers):
        req_headers["User-Agent"] = "JAV-HTTP/0.2.0"

    data_bytes: bytes | None = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data_bytes = stringify_json_value(body).encode("utf-8")
            if not any(k.lower() == "content-type" for k in req_headers):
                req_headers["Content-Type"] = "application/json"
        elif isinstance(body, str):
            data_bytes = body.encode("utf-8")
        else:
            raise JavTypeError(
                f"{fn_name} body must be a dictionary, list, text, or nothing — got {jav_type_name(body)}.",
                suggestion='Pass a dictionary for JSON bodies, e.g.: {name: "Javed"}',
            )

    request = urllib.request.Request(
        target_url,
        data=data_bytes,
        headers=req_headers,
        method=method,
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout_sec) as resp:
            resp_body = _read_bounded_body(resp)
            resp_headers = {str(k): str(v) for k, v in resp.headers.items()}
            status = int(resp.status)
            return {
                "status": status,
                "ok": 200 <= status < 300,
                "body": resp_body,
                "headers": resp_headers,
                "url": str(resp.geturl()),
            }
    except urllib.error.HTTPError as err:
        # Return 4xx/5xx responses cleanly so JAV programs can inspect status/body
        try:
            resp_body = _read_bounded_body(err)
        except Exception:
            resp_body = ""
        resp_headers = {str(k): str(v) for k, v in err.headers.items()} if err.headers else {}
        status = int(err.code)
        return {
            "status": status,
            "ok": 200 <= status < 300,
            "body": resp_body,
            "headers": resp_headers,
            "url": str(err.geturl() or target_url),
        }
    except (TimeoutError, socket.timeout):
        raise JavNetworkError(
            f"HTTP request to '{target_url}' timed out after {timeout_sec} second(s).",
            suggestion="Check your internet connection or try a larger timeout value.",
        )
    except ssl.SSLError as err:
        raise JavNetworkError(
            f"Secure connection (SSL/TLS) failed for '{target_url}': {err}",
            suggestion="Check that the server has a valid HTTPS certificate.",
        )
    except urllib.error.URLError as err:
        reason = err.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise JavNetworkError(
                f"HTTP request to '{target_url}' timed out after {timeout_sec} second(s).",
                suggestion="Check your internet connection or try a larger timeout value.",
            )
        raise JavNetworkError(
            f"Could not connect to '{target_url}': {reason}",
            suggestion="Check the URL, port, and internet connection.",
        )
    except OSError as err:
        raise JavNetworkError(
            f"Network error while contacting '{target_url}': {err}",
            suggestion="Check your internet connection and try again.",
        )


def build_http_module() -> JavModule:
    """Create the `http` standard library module."""

    def _get(url: Any, headers: Any = None, timeout: Any = DEFAULT_TIMEOUT) -> dict[str, Any]:
        return _perform_request("GET", url, headers=headers, timeout=timeout)

    def _post(
        url: Any,
        body: Any = None,
        headers: Any = None,
        timeout: Any = DEFAULT_TIMEOUT,
    ) -> dict[str, Any]:
        return _perform_request("POST", url, body=body, headers=headers, timeout=timeout)

    return JavModule(
        name="http",
        exports={
            "get": JavNativeFunction("http.get", _get, 1, 3),
            "post": JavNativeFunction("http.post", _post, 1, 4),
        },
    )
