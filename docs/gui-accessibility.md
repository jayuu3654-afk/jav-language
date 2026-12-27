# GUI Accessibility — JAV v1.4.0

Supported via Qt6 `QAccessible` metadata:
- `widget.set_accessible(name, description[, role])` sets `accessibleName` and `accessibleDescription`.
- `widget.set_tooltip(text)` provides hover/assistive help text.
- `widget.focus()` sets keyboard focus; `gui.set_tab_order(w1, w2)` configures keyboard tab navigation.

## Honest Backend Limitation

Qt6 derives widget roles natively from the underlying `QWidget` subclass (`QPushButton`, `QCheckBox`, `QLineEdit`, etc.). Custom arbitrary role overrides passed via the `role` text parameter are accepted by the API but **not overridden inside Qt6's AT-SPI adapter** in v1.4.0.
