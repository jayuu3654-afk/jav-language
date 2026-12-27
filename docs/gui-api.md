# Native GUI API Reference (`import gui`) — JAV v1.4.0 (ABI v9)

Backend-independent desktop GUI API backed by **Qt 6.8.2** (`libjav_gui_qt6.so`, loaded dynamically at runtime via `dlopen()`). Non-GUI JAV executables link zero Qt libraries.

- Lifecycle: `gui.init()`, `gui.run()`, `gui.poll([max_ms])`, `gui.quit()`
- Introspection: `gui.backend()`, `gui.backend_version()`, `gui.platform()`, `gui.is_ui_thread()`
- Theming: `gui.set_theme("light" | "dark" | "system")`
- Thread-safe dispatch: `gui.dispatch(fn)`, `gui.dispatch_after(ms, fn)`, `gui.pending_dispatches()`
- Windows: `gui.create_window(title[, width[, height[, resizable]]])`
- Widgets: `label`, `button`, `input`, `textarea`, `checkbox`, `radio`, `dropdown`, `slider`, `progress`, `image`, `scroll`, `list`, `table`, `separator`, `tabs`, `menu`, `toolbar`
- Layouts: `vertical`, `horizontal`, `grid`, `fixed`
- Graphics: `gui.canvas([width[, height]])`
- Dialogs & desktop: `open_file`, `save_file`, `pick_directory`, `message`, `confirm`, `clipboard_set`, `clipboard_get`, `notify`

See [gui-windows.md](gui-windows.md), [gui-widgets.md](gui-widgets.md), [gui-layouts.md](gui-layouts.md), [gui-events.md](gui-events.md), [gui-thread-safety.md](gui-thread-safety.md), [gui-drawing.md](gui-drawing.md), [gui-theming.md](gui-theming.md), [gui-packaging.md](gui-packaging.md), and [gui-accessibility.md](gui-accessibility.md).
