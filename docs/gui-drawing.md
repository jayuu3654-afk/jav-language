# 2D Drawing & Graphics — JAV v1.4.0 (`JavGuiCanvas`, `JAV_TAG_GUI_CANVAS = 30`)

`gui.canvas([width[, height]])` creates a retained-command vector canvas rendered natively with Qt6 **`QPainter`** (antialiased).

Methods:
- `clear([color])`
- `draw_line(x1, y1, x2, y2, color[, width])`
- `draw_rect(x, y, w, h, color)`
- `draw_rounded_rect(x, y, w, h, radius, color)`
- `draw_circle(cx, cy, r, color)`
- `draw_text(text, x, y[, color[, size]])`
- `draw_image(path, x, y, w, h)`
- Transforms & clipping: `save()`, `restore()`, `translate(dx, dy)`, `rotate(deg)`, `scale(sx, sy)`, `clip(x, y, w, h)`
- Export: `render_png(path) -> bool` (verified in headless offscreen tests)

Scope note: 2D vector drawing only; a 3D/GPU engine is intentionally out of scope for v1.4.0.
