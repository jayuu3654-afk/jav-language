# UI Thread Safety — JAV v1.4.0

GUI toolkits (including Qt6) require widget and window mutations on the **UI thread** (the thread that first initialized `QApplication`).

## Enforcement

- Every window, widget, layout, and canvas API checks `pthread_equal(pthread_self(), g_ui_thread)`.
- Calling `gui.label(...)`, `set_text(...)`, etc. from a background OS thread raises **`GUIThreadError`** immediately instead of corrupting memory.

## Safe Worker-to-UI Dispatch

- `gui.dispatch(fn)` and `gui.dispatch_after(delay_ms, fn)` enqueue callbacks onto Qt's thread-safe event queue via `QMetaObject::invokeMethod(..., Qt::QueuedConnection)`.
- Queued callbacks retain their `JavClosure*` until execution or shutdown cancellation.
- During `jav_rt_gui_shutdown()`, pending queued items are drained safely without running user code after shutdown begins.

Note: Cooperative `async`/`await` tasks run on a single thread's scheduler; OS `thread.spawn` workers run on separate OS threads and must use `gui.dispatch()` or `atomic.i64` to communicate with the UI.
