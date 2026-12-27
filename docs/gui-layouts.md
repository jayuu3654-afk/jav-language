# Layout Engine — JAV v1.4.0 (`JavGuiLayout`, `JAV_TAG_GUI_LAYOUT = 29`)

- `gui.vertical([spacing[, padding]])` (`QVBoxLayout`)
- `gui.horizontal([spacing[, padding]])` (`QHBoxLayout`)
- `gui.grid([spacing[, padding]])` (`QGridLayout`)
- `gui.fixed()` (absolute positioning container)

Methods:
- `layout.add(child[, stretch])` — accepts widgets, nested layouts, or canvases
- `layout.add_grid(child, row, col)` — places item in grid cell
- `layout.place(widget, x, y, w, h)` — places item in fixed layout
- `layout.set_margins(left, top, right, bottom)`
- `layout.set_spacing(spacing)`
