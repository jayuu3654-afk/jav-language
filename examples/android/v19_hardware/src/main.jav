# JAV v1.9.0 Android Hardware APIs Example
import android
import android_ui
import android_permissions
import android_device
import android_sensors
import android_location
import android_camera
import android_notify

function main()
    let root = android_ui.vertical(20)
    let heading = android_ui.text("JAV v1.9.0 Hardware Status")
    let sdk = android_device.sdk()
    let accel_ok = android_sensors.available("accelerometer")
    let cam_perm = android_permissions.is_granted("camera")
    let loc_perm = android_location.has_permission()
    let status = android_ui.text(
        "SDK=" + to_text(sdk) +
        " accel=" + to_text(accel_ok) +
        " cam_perm=" + to_text(cam_perm) +
        " loc_perm=" + to_text(loc_perm)
    )
    android_ui.add(root, heading)
    android_ui.add(root, status)
    android_ui.set_content(root)
end

main()
