import gui

function main
    set win to gui.create_window("JAV Events & Closures", 520, 320, 1)
    set layout to gui.vertical(12, 20)
    set status to gui.label("Click count: 0")
    set btn to gui.button("Click Me")

    set count to 0
    function handle_click
        set count to count + 1
        status.set_text("Click count: " + to_text(count))
    end

    btn.on_click(handle_click)
    layout.add(status)
    layout.add(btn)
    win.set_content(layout)
    win.show()
    gui.run()
    return 0
end

main()
