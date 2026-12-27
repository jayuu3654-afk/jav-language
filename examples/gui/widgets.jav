import gui

set win to gui.create_window("JAV Widgets Showcase", 820, 640, 1)
set root to gui.vertical(10, 16)

root.add(gui.label("All 17 Native Widgets (Qt6 Backend)"))
set inp to gui.input("Enter your name")
root.add(inp)
set ta to gui.textarea("Multiline text editor...")
root.add(ta)
set chk to gui.checkbox("Remember me")
chk.set_checked(1)
root.add(chk)
root.add(gui.radio("Option A"))

set dd to gui.dropdown()
dd.add_item("Light")
dd.add_item("Dark")
dd.add_item("System")
root.add(dd)

set sl to gui.slider(0, 100)
sl.set_value(42)
root.add(sl)

set pb to gui.progress(0, 100)
pb.set_value(65)
root.add(pb)

root.add(gui.separator("horizontal"))

set tbl to gui.table(2, 2)
tbl.set_header(0, "Key")
tbl.set_header(1, "Value")
tbl.set_cell(0, 0, "Engine")
tbl.set_cell(0, 1, "Qt6 Native")
root.add(tbl)

set tabs to gui.tabs()
tabs.add_tab("Info", gui.label("Inside Tab 1"))
root.add(tabs)

win.set_content(root)
win.show()
gui.run()
