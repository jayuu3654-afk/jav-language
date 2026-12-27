import gui

function main
    gui.set_theme("dark")
    set win to gui.create_window("JAV Desktop Notes App", 900, 620, 1)
    set file_menu to gui.menu("File")
    function quit_app
        gui.quit()
    end
    file_menu.add_action("Quit", "Ctrl+Q", quit_app)
    win.add_menu(file_menu)

    set tb to gui.toolbar("Main")
    tb.add_tool("Exit", quit_app)
    win.add_toolbar(tb)

    set root to gui.vertical(10, 16)
    set header to gui.label("JAV Notes (Dark Theme)")
    header.set_style("font-size: 18px; font-weight: bold;")
    root.add(header)

    set editor to gui.textarea("Type your notes here...")
    root.add(editor, 1)

    set status to gui.label("Ready")
    root.add(status)

    set copy_btn to gui.button("Copy to Clipboard")
    function do_copy
        gui.clipboard_set(editor.get_text())
        status.set_text("Copied to clipboard")
    end
    copy_btn.on_click(do_copy)
    root.add(copy_btn)

    win.set_content(root)
    win.show()
    gui.run()
    return 0
end

main()
