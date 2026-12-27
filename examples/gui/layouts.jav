import gui

set win to gui.create_window("JAV Layout Engine", 720, 480, 1)
set root to gui.vertical(12, 20)

set row to gui.horizontal(10, 4)
row.add(gui.button("Left"), 1)
row.add(gui.button("Center"), 2)
row.add(gui.button("Right"), 1)
root.add(row)

set grid to gui.grid(8, 8)
grid.add_grid(gui.label("Row 0, Col 0"), 0, 0)
grid.add_grid(gui.label("Row 0, Col 1"), 0, 1)
grid.add_grid(gui.label("Row 1, Col 0"), 1, 0)
grid.add_grid(gui.label("Row 1, Col 1"), 1, 1)
root.add(grid)

win.set_content(root)
win.show()
gui.run()
