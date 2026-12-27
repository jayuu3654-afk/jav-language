# JAV v1.8.0 Android Native Runtime Parity Example
# Compiles natively into arm64-v8a libjav_app.so without jav_android_stubs.c.
import android
import android_ui
import net
import websocket
import http
import ipc
import sqlite
import atomic

function main()
    let counter = atomic.i64(10)
    let total = atomic.add(counter, 32)
    let root = android_ui.vertical(20)
    let heading = android_ui.text("JAV v1.8.0 Android ABI v4")
    let status = android_ui.text("Atomic value: " + to_text(total))
    android_ui.add(root, heading)
    android_ui.add(root, status)
    android_ui.set_content(root)
    show "V18_READY atomic=" + to_text(total)
end

main()
