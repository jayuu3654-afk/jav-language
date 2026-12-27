# Themes & Styling — JAV v1.4.0

- Global themes: `gui.set_theme("light" | "dark" | "system")` (uses Qt6 `Fusion` palette for consistent cross-desktop light/dark appearance; rejects unknown names with `GUIError`).
- Per-widget styling: `widget.set_style("color: white; background: #3366ff; border-radius: 6px; padding: 4px;")` (Qt Style Sheets / QSS supporting fonts, colors, borders, radius, padding, and states).
