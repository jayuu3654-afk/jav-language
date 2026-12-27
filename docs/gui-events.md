# Event System & Callbacks — JAV v1.4.0

Supported events:
- Window: `on_close(fn)`, `on_resize(fn)`, `shortcut(key_seq, fn)`
- Widgets: `on_click(fn)`, `on_change(fn)`, `on_key_press(fn)`, `on_key_release(fn)`, `on_mouse_press(fn)`, `on_mouse_release(fn)`, `on_focus(fn)`, `on_blur(fn)`
- Testing helper: `btn.emit_click()`

Safety guarantees:
- Callback closures (`JavClosure*`) are retained by the native handle (`cb_node_new`) so captured `JavCell` state stays alive until the handle is destroyed.
- Destroying a widget/window marks all callback nodes dead and releases closures safely.
- Top-level function identifiers passed as callbacks are automatically wrapped in a 0-env IR closure trampoline (`__jav_clwrap_*`).
- Uncontrolled recursion is stopped at depth 16 (`g_event_depth`).
- Exceptions thrown inside callbacks are caught, printed cleanly to stderr, and cleared without corrupting Qt's C++ event loop.
