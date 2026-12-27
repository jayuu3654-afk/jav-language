# JAV Native ABI (`v1.4.0`, ABI v9, x86-64 & ARM64)

`JAV_RT_ABI_VERSION` is **`9`** (queried via `jav_rt_abi_version()` and `jav_lib_abi_version()`). Adds opaque native GUI handles (`JAV_TAG_GUI_WINDOW..CANVAS = 27..30`) while preserving tags `0..26` and non-GUI link flags.

| Constant | Value | IR Type | Representation |
|---|---|---|---|
| `JAV_TAG_NONE` .. `JAV_TAG_SHM` | `0` .. `26` | (unchanged) | Same as ABI v8 |
| `JAV_TAG_GUI_WINDOW` | `27` | `gui_window` | `JavGuiWindow*` (UI-thread confined) |
| `JAV_TAG_GUI_WIDGET` | `28` | `gui_widget` | `JavGuiWidget*` (17 Qt6 widgets) |
| `JAV_TAG_GUI_LAYOUT` | `29` | `gui_layout` | `JavGuiLayout*` (4 layout containers) |
| `JAV_TAG_GUI_CANVAS` | `30` | `gui_canvas` | `JavGuiCanvas*` (`QPainter` 2D vector canvas) |

## Linking Dependencies (Linux x86-64)

Non-GUI executables still link **`-pthread -lm -lssl -lcrypto -ldl -lrt`** (zero Qt linkage). GUI programs dynamically load **`libjav_gui_qt6.so`** (which links `libQt6Widgets.so.6`, `libQt6Gui.so.6`, `libQt6Core.so.6`) via `dlopen()`. **Zero `libpython` dependency.**
