# Multi-module example: main.jav + models/user.jav + services/counter.jav
import android
import android_ui
import "models/user.jav" as user
import "services/counter.jav" as counter

function main()
    let root = android_ui.vertical(24)
    let heading = android_ui.text(user.greeting_for("JAV v1.7"))
    android_ui.set_style(heading, "", "#111827", 24)
    let status = android_ui.text("Clicks: 0")
    let btn = android_ui.button("Increment Counter")
    let count = 0

    function on_tap()
        set count to counter.next_count(count)
        android_ui.set_text(status, "Clicks: " + to_text(count))
        show "TAP " + to_text(count)
    end

    function on_resumed()
        show "Activity resumed"
    end

    android.on_resume(on_resumed)
    android_ui.on_click(btn, on_tap)
    android_ui.add(root, heading)
    android_ui.add(root, status)
    android_ui.add(root, btn)
    android_ui.set_content(root)
end

main()
