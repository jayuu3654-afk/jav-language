# JAV v1.4.0 Architecture — Native GUI Framework (`ABI v9`)

## Baseline Audit (Commit `c097286`, v1.3.0, ABI v8)

- **Baseline test suite**: **192 passed in 48.68s** (`.venv/bin/pytest -q`).
- **Host**: Linux x86-64, Intel Core i5-7200U (4 logical cores), `gcc` 14.2.0, `g++` 14.2.0, Python 3.13.5, `DISPLAY=:0.0`.
- **GUI Backend Evaluation**:

| Candidate | Runtime `.so` | Dev Headers | Headless Test Plugin | Selected? |
|---|---|---|---|---|
| **Qt6 (`6.8.2`)** | Installed (`libQt6Widgets`, `Gui`, `Core`, `Svg`, `DBus`) | **Installed** (`/usr/include/x86_64-linux-gnu/qt6`) | **Yes (`libqoffscreen.so`)** | **Yes (Primary)** |
| GTK4 | `libgtk-4.so.1` (runtime only) | Missing | Not available | No |
| SDL3 | Missing | Missing | N/A | No |
| SDL2 | `libSDL2-2.0.so.0` (runtime only) | Missing | N/A | No |

## Backend-Independent Design

- **`native/runtime/include/jav_gui.h`**: Pure C vtable (`JavGuiBackend`) defining window management, 17 native widgets, 4 layouts, event hooks, thread-safe UI dispatch queue, 2D vector drawing canvas, themes/styles, dialogs, clipboard, notifications, shortcuts, and accessibility metadata. **Zero Qt types exposed.**
- **`native/runtime/src/jav_gui.c`** (in `libjav_rt.a`): Manages refcounted, GC-tracked handles (`JAV_TAG_GUI_WINDOW=27`, `WIDGET=28`, `LAYOUT=29`, `CANVAS=30`), validates handle liveness and UI-thread confinement, holds `JavClosure*` callbacks with GC edge traversal, guards against recursive event dispatch, and loads `libjav_gui_qt6.so` dynamically via `dlopen()` (so non-GUI JAV executables link zero Qt libraries).
- **`native/runtime/src/jav_gui_qt6.cpp`** → **`native/runtime/build/libjav_gui_qt6.so`**: Pure C++17 Qt 6.8.2 backend using lambdas + `QMetaObject::invokeMethod(..., Qt::QueuedConnection)` (zero `moc`, zero Python). Future backends (GTK4, SDL3, Win32, Cocoa) only need to implement `jav_gui_backend_table()`.

## Why ABI v9?

Adds tags `27..30` (`GUI_WINDOW`, `GUI_WIDGET`, `GUI_LAYOUT`, `GUI_CANVAS`). Existing tags `0..26` and calling conventions remain unchanged. Non-GUI executables still link `-pthread -lm -lssl -lcrypto -ldl -lrt`.
