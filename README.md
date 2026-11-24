# GestureGame controller mouse

Use the handheld GestureGame controller (XIAO ESP32S3 + MPU-6050, five buttons) as a mouse on
macOS. Rolling and pitching your wrist moves the pointer. A small local web page arms it; there is
no camera or gaze tracking.

The camera tracking, gaze calibration, full Control Center and Forward Run Lab live on the
`main` branch. This branch (`controller-only`) keeps just the controller mouse.

## Run it

Grant Accessibility permission to the terminal you launch it from (System Settings > Privacy &
Security > Accessibility), plug in the controller (or turn it on for Bluetooth), then:

```bash
uv run gesture-game          # USB
uv run gesture-game --ble    # Bluetooth LE (run from Terminal.app and allow Bluetooth)
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Keep the controller still for a second after
power-up while it calibrates the gyro, release all buttons, and select **Arm**. The page shows the
controller link, which buttons are down, and whether pointer movement is on. **Disarm** stops it,
and **Recalibrate gyro** (while disarmed) re-zeroes the gyro. Only a page opened on this Mac
through localhost can arm the mouse.

Pointer movement starts **off**: nothing moves until you press the thumb button.

| Input | Action |
| --- | --- |
| Thumb button, MOVE | Press to turn pointer movement on. Press again to turn it off. You don't need to hold it. |
| Roll / pitch the wrist (movement on) | Moves the pointer. Slow motion is precise, fast flicks travel further. Twisting (yaw) also moves it sideways. |
| Moving the whole handle | Ignored: only rotation moves the pointer. |
| Index finger, LEFT | Left button. Hold and move the wrist to drag. Press twice quickly to double-click. |
| Middle finger, RIGHT | Right button. Hold to right-drag. |
| Quick, still ring tap, SCROLL | Middle-click |
| Ring held + tilt | Scroll; the tilt angle sets the speed. The pointer stays still while the ring is held. In an open context menu each tilt steps the highlight, and index then activates it. |
| Top tap | Escape |
| Top held 0.7–2.5 s, then released | Back (mouse back button; Cmd+[ in Safari and Finder) |

If the controller's signal is lost for 250 ms, held buttons are released and the mouse disarms.
Arm it again from the page when the controller is back.

## Settings

Set these as environment variables (see `.env.example`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `GESTURE_HOST` / `GESTURE_PORT` | `127.0.0.1` / `8000` | Address of the arming page |
| `GESTURE_CONTROLLER_TRANSPORT` | `usb` | `usb` or `ble` (same as `--ble`) |
| `GESTURE_CONTROLLER_BLE_NAME` | first found | Pick one controller, e.g. `GestureGame-A626` (same as `--name`) |
| `GESTURE_CONTROLLER_PORT` | auto-detect | USB serial device (same as `--serial`) |
| `GESTURE_MOUSE_AXIS_X` / `_Y` | `+x` / `+y` | Sensor axis for horizontal / vertical motion. Flip the sign if a direction is reversed. |
| `GESTURE_MOUSE_AXIS_YAW` | `-z` | Twist axis added to horizontal motion, or `off` |
| `GESTURE_MOUSE_GAIN` | `1.0` | Pointer speed multiplier |

## Controller hardware

The [controller firmware](button-handler/firmware/XIAO_ESP32S3_Controller/XIAO_ESP32S3_Controller.ino)
streams input frames at 200 Hz over USB serial and Bluetooth LE at the same time.

| Part | XIAO pin |
| --- | --- |
| GY-521 VCC / GND / AD0 | 3V3 / GND / GND |
| GY-521 SDA / SCL | D4 / D5 |
| Top (GAZE bit) / thumb (MOVE) | D10 / D9, other leg to GND |
| Index (LEFT) / middle (RIGHT) / ring (SCROLL) | D0 / D8 / D7, other leg to GND |
| 3.7 V LiPo battery (optional) | BAT+ / BAT− pads under the board; charges over USB |
| Antenna | Plug the included U.FL antenna into the board; Bluetooth is unreliable without it |

Flash it:

```bash
arduino-cli compile --fqbn esp32:esp32:XIAO_ESP32S3 --upload -p /dev/cu.usbmodem213401 button-handler/firmware/XIAO_ESP32S3_Controller
```

Watch raw controller input (only one program can hold the serial port at a time):

```bash
uv run python scripts/controller-monitor.py          # USB
uv run python scripts/controller-monitor.py --ble    # Bluetooth
```

## Tests

```bash
uv run --extra dev pytest
uv run --extra dev ruff check src tests scripts
```
