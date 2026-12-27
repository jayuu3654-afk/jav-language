import gui

set win to gui.create_window("JAV 2D Drawing Canvas", 640, 480, 1)
set cv to gui.canvas(600, 420)
cv.clear("#f5f7fb")
cv.draw_rounded_rect(30.0, 30.0, 260.0, 130.0, 16.0, "#3366ff")
cv.draw_circle(420.0, 110.0, 55.0, "#ffcc00")
cv.draw_line(30.0, 220.0, 540.0, 220.0, "#222222", 3.0)
cv.draw_text("Hello JAV Graphics!", 40.0, 280.0, "#111827", 22.0)
win.set_content(cv)
win.show()
gui.run()
