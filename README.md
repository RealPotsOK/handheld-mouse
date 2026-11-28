# GestureGame controller mouse

Use the handheld GestureGame controller (XIAO ESP32S3 + MPU-6050, five buttons) as a mouse on
macOS. Rolling and pitching your wrist moves the pointer. A small local web page arms it; there is
no camera or gaze tracking.

The camera tracking, gaze calibration, full Control Center and Forward Run Lab live on the
`main` branch. This branch (`controller-only`) keeps just the controller mouse.

> **No program needed:** the [mouse firmware](button-handler/firmware/XIAO_ESP32S3_Mouse/README.md)
> makes the controller a real USB / Bluetooth mouse with everything the Mac app does built in
> (wiring, orientation, follow gravity, edge turning, both scroll modes, button actions), stored on
> the controller and changed from `button-handler/web/mouse-settings.html` in Chrome: the same page
> as the app's, built from it by `scripts/build-mouse-page.py`. The rest of this README is the Mac
> app, which needs the `XIAO_ESP32S3_Controller` firmware instead.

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
through localhost can arm the mouse or change settings.

Pointer movement starts **off**: nothing moves until you press the thumb button.

The table below is the default. The **Settings** section of the page changes it; see
[Settings](#settings).

| Input | Action |
| --- | --- |
| Thumb button, MOVE | Press to turn pointer movement on. Press again to turn it off. You don't need to hold it. |
| Roll / pitch the wrist (movement on) | Moves the pointer. Slow motion is precise, fast flicks travel further. Twisting (yaw) also moves it sideways. |
| Moving the whole handle | Ignored: only rotation moves the pointer. |
| Index finger, LEFT | Left button. Hold and move the wrist to drag. Press twice quickly to double-click. |
| Middle finger, RIGHT | Right button. Hold to right-drag. |
| Quick, still ring tap, SCROLL | Middle-click |
| Ring held + rotate | Scrolls exactly the way the pointer would move: turn up and it scrolls up, turn down and it scrolls down, stop and it stops. The pointer stays still while the ring is held. In an open context menu each tilt steps the highlight, and index then activates it. |
| Top tap | Escape |
| Top held 0.7–2.5 s, then released | Back (mouse back button; Cmd+[ in Safari and Finder) |

If the controller's signal is lost for 250 ms, held buttons are released and the mouse disarms.
Arm it again from the page when the controller is back, or turn on auto-arm.

## Settings

The **Settings** section of the page has:

- **Wiring**: which pin each button is on, for any grip. Every usable pin (D0–D3, D6–D10) lights
  up on the page while held. Select **Detect** next to a button and press it to assign its pin, or
  pick one; set buttons your grip doesn't have to "Not connected". Pins not assigned to a button
  are ignored (they do not block arming).
- **Sensor orientation**: how the motion sensor is mounted. **Detect orientation** asks you to hold
  the controller normally (finds up) and then roll it right (finds forward); or pick the sensor axes
  yourself. Only follow gravity uses it, to know which sensor axes are roll (forward), pitch (left)
  and twist (up). Every other axis setting (pointer and scroll axes, axis speeds, the X / Y / Z bars)
  is a raw sensor axis; the bars and the follow-gravity boxes show which sensor axis has which role.
  Settings saved before this (axes in roll / pitch / twist terms) are converted to the same raw
  sensor axes when they load.

- **Pointer axes**: which rotation moves the pointer left / right and up / down, plus an optional
  extra rotation for left / right (twist by default). Live X / Y / Z bars show which axis your
  movement uses; pick a reversed option if the pointer goes the wrong way.
- **Follow gravity**, per role (**All**, or any of **Roll**, **Pitch**, **Twist**; pitch and twist by
  default): GestureGame tracks which way is down (accelerometer, steadied by the gyro). Roll, pitch
  and twist are the sensor axes Sensor orientation names as forward, left and up. A checked one
  measures turning about a level, world-fixed direction instead of the sensor's own axis: roll about
  forward made level, pitch about left made level, twist about straight up. Held normally nothing
  changes. With pitch and twist checked, up / down stays world up / down however you roll it: rolled
  90° to the side, twist moves the pointer up and down instead of pitch. With roll and twist
  checked, the same happens between roll and twist when the nose points up or down. Unchecked: the
  raw sensor axis, whatever the pose (good lying down). Within about 12° of the nose pointing
  straight up or down every axis is raw. Scrolling follows it too. The page shows the current roll
  (0° = held normally).
- **Edge turning** (off by default; for games): like a joystick at the edges. Near the centre the
  controller aims as usual; turned past the **Left / right edge** (default 35°) or **Up / down edge**
  (default off) from the centre, the pointer keeps moving that way at **Edge speed** (1× = 40
  points/s per degree past the edge, bent by **Edge acceleration**) until you come back inside. The
  centre is where you hold it when movement goes on or the pause button is let go. The angle comes
  from the accelerometer where it can (tilts, not turns about straight up), so it doesn't drift; the
  page shows how far from the centre you are. Games get the motion as relative mouse deltas, so it
  keeps turning past the screen edge.
- **Pointer speed** and **X / Y / Z axis speed** (each sensor axis on top of the pointer speed, so
  one rotation can be faster than another), 0.1× to 5×. There is no dead zone: the slowest
  rotation moves the pointer.
- **Acceleration**, 0–100%: how much further fast flicks go than slow movement (6 points per
  degree when slow up to 22 when fast at 100%, the default; a constant 12 at 0%, all times the
  pointer speed).
- **Up / down scroll** and **left / right scroll**: which rotation scrolls (default pitch and
  roll), separate from the pointer axes, or Off.
- **Scroll mode**: **Follow the motion** (default) scrolls exactly the way the pointer would move.
  **Speed** works like a joystick: press the scroll button, tilt up a little and it keeps scrolling
  up at a steady speed until you tilt back to where you pressed or let go; tilt further to scroll
  faster. **Scroll speed** (1× = 30 px/s per degree), **Dead zone** (default 2°, how far you can
  tilt from where you pressed before it scrolls) and **Acceleration** (0–100%: speed grows with the
  tilt to the power 1 + 2 × it, so 50% is the square; slower for small tilts, the same 5° past the
  dead zone, faster beyond) set it up. It
  follows the tilt directly, so Scroll smoothing only applies to Follow the motion. The scroll axes
  and follow gravity apply in both modes.
- **Scroll distance** (Follow the motion): how far the page scrolls for a rotation (1× scrolls 2% of the distance the
  pointer would move for the same rotation). Pointer speed, the axis speeds and acceleration apply
  to scrolling too.
- **Scroll smoothing**: averages the scroll motion over this long (default 80 ms, 0–300 ms) so it
  glides instead of jumping; 0 turns it off.
- **Buttons**: an action for each of the five buttons: toggle pointer movement, left click, right
  click, scroll (hold and rotate, tap for middle click), Escape / Back, pause pointer while held
  (freezes the pointer only while the button is down), middle click, Escape, Back, or nothing.
- **Arm automatically when the controller connects**: arms once each time the controller is
  plugged in or turned on (and at startup if it is already connected), after the gyro calibrates
  and with no button held. Movement still starts off. If you select **Disarm**, it stays disarmed
  until the controller reconnects.

**Save** applies the changes at once, even while armed, and writes them to
`data/controller-settings.json` (in the folder you start GestureGame from). They load again the
next time you start it. **Reset to defaults** fills in the defaults; select **Save** to keep them.

These environment variables set the defaults and the server address (see `.env.example`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `GESTURE_HOST` / `GESTURE_PORT` | `127.0.0.1` / `8000` | Address of the page |
| `GESTURE_DATA_DIR` | `data` | Folder for `controller-settings.json` |
| `GESTURE_CONTROLLER_TRANSPORT` | `usb` | `usb` or `ble` (same as `--ble`) |
| `GESTURE_CONTROLLER_BLE_NAME` | first found | Pick one controller, e.g. `GestureGame-A626` (same as `--name`) |
| `GESTURE_CONTROLLER_PORT` | auto-detect | USB serial device (same as `--serial`) |
| `GESTURE_MOUSE_AXIS_X` / `_Y` / `_YAW` | `+x` / `+y` / `-z` | Default axes, before anything is saved from the page |
| `GESTURE_MOUSE_GAIN` | `1.0` | Default pointer speed, before anything is saved from the page |

## Controller hardware

The [controller firmware](button-handler/firmware/XIAO_ESP32S3_Controller/XIAO_ESP32S3_Controller.ino)
streams input frames at 200 Hz over USB serial and Bluetooth LE at the same time.

| Part | XIAO pin |
| --- | --- |
| GY-521 VCC / GND / AD0 | 3V3 / GND / GND |
| GY-521 SDA / SCL | D4 / D5 |
| Buttons | Any of D0, D1, D2, D3, D6, D7, D8, D9, D10, other leg to GND. Assign them on the page (Settings > Wiring). Default (the original grip): top D10, thumb D9, index D0, middle D8, ring D7. |
| 3.7 V LiPo battery (optional) | BAT+ / BAT− pads under the board; charges over USB |
| Antenna | Plug the included U.FL antenna into the board; Bluetooth is unreliable without it |

Flash it. In Arduino IDE: board **XIAO_ESP32S3**, **Tools > USB Mode: Hardware CDC and JTAG**,
**USB CDC On Boot: Enabled** (the sketch stops with a message if USB Mode is USB-OTG, which is for
the mouse firmware). Or from the terminal:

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
