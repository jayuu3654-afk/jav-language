# Window Management — JAV v1.4.0 (`JavGuiWindow`, `JAV_TAG_GUI_WINDOW = 27`)

Methods on window handles returned by `gui.create_window(title[, w[, h[, resizable]]])`:

- `show()`, `hide()`, `close()`, `destroy()`
- `set_title(text)`, `get_title() -> text`
- `resize(w, h)`, `size() -> {"width", "height"}`, `set_min_size(w, h)`, `set_max_size(w, h)`
- `minimize()`, `maximize()`, `restore()`, `fullscreen(0 | 1)`
- `is_visible() -> bool`, `dpi_scale() -> decimal`, `set_icon(path)`
- `set_content(widget_or_layout_or_canvas)`
- `on_close(fn)`, `on_resize(fn)`, `shortcut(key_seq, fn)`
- `add_menu(menu_widget)`, `add_toolbar(toolbar_widget)`

Multiple independent windows are supported and tested under Qt 6.8.2 offscreen. Invalid dimensions (`<= 0` or `> 16384`) and operations on destroyed windows raise `GUIError`.
