# Native Widget System — JAV v1.4.0 (`JavGuiWidget`, `JAV_TAG_GUI_WIDGET = 28`)

All 17 native Qt 6.8.2 widgets exposed through opaque handles (zero raw Qt objects exposed):

| Constructor | Qt6 Widget | Key Methods |
|---|---|---|
| `gui.label([text])` | `QLabel` | `set_text`, `get_text` |
| `gui.button([text])` | `QPushButton` | `on_click`, `emit_click` |
| `gui.input([placeholder])` | `QLineEdit` | `set_text`, `get_text`, `on_change` |
| `gui.textarea([text])` | `QPlainTextEdit` | `set_text`, `get_text`, `on_change` |
| `gui.checkbox([text])` | `QCheckBox` | `set_checked`, `is_checked`, `on_change` |
| `gui.radio([text])` | `QRadioButton` | `set_checked`, `is_checked`, `on_change` |
| `gui.dropdown()` | `QComboBox` | `add_item`, `clear_items`, `item_count`, `set_selected`, `get_selected` |
| `gui.slider([min, max])` | `QSlider` | `set_value`, `get_value`, `set_range`, `on_change` |
| `gui.progress([min, max])` | `QProgressBar` | `set_value`, `get_value`, `set_range` |
| `gui.image([path])` | `QLabel + QPixmap` | displays PNG/SVG/JPG images |
| `gui.scroll()` | `QScrollArea` | `set_child(widget_or_layout)` |
| `gui.list()` | `QListWidget` | `add_item`, `clear_items`, `item_count`, `set_selected`, `get_selected` |
| `gui.table([rows, cols])` | `QTableWidget` | `set_header`, `set_cell`, `get_cell` |
| `gui.separator([orient])` | `QFrame` | `"horizontal"` or `"vertical"` |
| `gui.tabs()` | `QTabWidget` | `add_tab(title, child)` |
| `gui.menu([title])` | `QMenu` | `add_action(title[, shortcut[, cb]])` |
| `gui.toolbar([title])` | `QToolBar` | `add_tool(title[, cb])` |

Common methods: `set_enabled`, `is_enabled`, `set_visible`, `set_min_size`, `set_max_size`, `set_tooltip`, `focus`, `set_style`, `set_accessible`, `destroy`.

Parent-cascade deletion safety: Qt deletes child widgets when a parent window is destroyed; `jav_gui_qt6.cpp` tracks live pointers via `QObject::destroyed` so subsequent JAV handle releases never double-free or dereference dangling pointers.
