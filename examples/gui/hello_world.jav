import gui

set win to gui.create_window("Hello JAV GUI", 640, 420, 1)
set layout to gui.vertical(12, 24)
set title to gui.label("Welcome to JAV v1.4.0 Native Desktop GUI!")
layout.add(title)
set btn to gui.button("Close")
function on_close
    gui.quit()
end
btn.on_click(on_close)
layout.add(btn)
win.set_content(layout)
win.show()
gui.run()
