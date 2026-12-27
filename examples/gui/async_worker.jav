import gui
import thread
import atomic

function bg_work(flag as atomic_i64) -> number
    thread.sleep(50)
    flag.store(1)
    return 1
end

function main
    set win to gui.create_window("JAV Background Worker Dispatch", 560, 280, 1)
    set layout to gui.vertical(12, 20)
    set status to gui.label("Working...")
    layout.add(status)
    win.set_content(layout)

    set done to atomic.i64(0)
    function update_ui
        status.set_text("Background task finished safely on UI thread!")
    end

    set h to thread.spawn(bg_work, done)
    win.show()
    while done.load() is equal to 0
        gui.poll(10)
    end
    gui.dispatch(update_ui)
    gui.poll(10)
    thread.join(h)
    gui.run()
    return 0
end

main()
