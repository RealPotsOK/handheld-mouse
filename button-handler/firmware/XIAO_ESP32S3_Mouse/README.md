# GestureGame Mouse firmware

Makes the controller a real mouse with everything the GestureGame Mac app does built in. It plugs
in (USB) or pairs (Bluetooth) like any mouse and works on any Mac or PC with nothing running: no
terminal, no `uv run gesture-game`, no Accessibility permission. Settings are stored on the
controller and changed from a web page in Chrome.

Built in: wiring (any button on any pin), sensor orientation, raw sensor axes, follow gravity per
roll / pitch / twist, pointer and per-axis speed, acceleration, edge turning, scrolling (follow the
motion, or speed like a joystick, with dead zone and acceleration), and each button's action.

`XIAO_ESP32S3_Controller` (the firmware the Mac app reads) is unchanged; flash that one again to go
back to the Mac app.

## Flash it

1. Open `XIAO_ESP32S3_Mouse.ino` in Arduino IDE (File > Open, or double-click it in Finder).
2. Board: **XIAO_ESP32S3**. Then in the **Tools** menu set:
   - **USB Mode: USB-OTG (TinyUSB)** (makes the USB port a mouse)
   - **USB CDC On Boot: Enabled** (the settings page talks over it)

   The sketch refuses to compile with a message naming the setting if either is wrong.
3. Select the port and Upload. If the upload can't find the board (likely after this firmware is
   on it, because the USB port is now a mouse), hold **BOOT** while plugging it in, then upload
   again.

If you paired an earlier version over Bluetooth, remove "GestureGame Mouse" from the computer's
Bluetooth settings and pair it again (this version is a mouse only, no keyboard).

## Set it up

1. Open `button-handler/web/mouse-settings.html` **in Chrome or Edge** (drag the file into a Chrome
   window, or right-click it in Finder > Open With > Google Chrome; Safari and Firefox can't talk
   to the controller).
2. Plug the controller in with USB, select **Connect** and pick it from the list.
3. To bring over what you set up in the Mac app, select **Load app settings** and pick
   `data/controller-settings.json` from the GestureGame folder. Check it, then **Save**.

It is the same page as the Mac app's (wiring with Detect, Detect orientation, the live X / Y / Z
bars, edge turning, scrolling, buttons), and **Save** stores everything on the controller. It works
the same afterwards on any computer, over USB or Bluetooth.

## Use it

- Keep it still for a second after power-up while the gyro calibrates (LED blinks slowly).
- **USB:** plug it into the computer: it is a mouse straight away.
- **Bluetooth:** on battery (or plugged into a charger), pair **GestureGame Mouse XXXX** in the
  computer's Bluetooth settings once; it reconnects by itself after that. When it is plugged into
  a computer over USB it uses USB only.
- Pointer movement starts **off** at power-up: press the button set to Toggle pointer movement (the
  thumb by default) to turn it on.

| LED | Meaning |
| --- | --- |
| Three quick blinks | Just started |
| Slow blink | Calibrating the gyro: hold still |
| Fast blink | Motion sensor not found: check its wiring |
| On | Pointer movement on |
| Flash once a second | Not connected to a computer (USB or Bluetooth) |

## Differences from the Mac app

- **Scrolling** uses mouse-wheel notches, like any mouse, so very slow scrolling steps instead of
  gliding (the Mac app sends pixel scrolls). How far a notch scrolls, and macOS's wheel
  acceleration, are up to the computer. If it scrolls the wrong way (for example with natural
  scrolling), pick the reversed scroll axis.
- **The computer's own pointer acceleration** applies on top of the controller's. For the most
  predictable feel (and in games), turn it off (macOS: System Settings > Mouse > Advanced > Pointer
  acceleration) and set the controller's Acceleration to taste.
- **No keyboard:** Escape is not available, and **Back** is mouse button 4, which browsers and most
  apps understand (Safari and Finder don't).
- Stepping through right-click menus with the ring is not available, and there is no arming:
  the controller is always a mouse (Toggle pointer movement turns it on and off).
- The gyro range is ±1000°/s (the Mac app firmware uses ±500°/s), so fast flicks don't clip.

## Changing the page

`mouse-settings.html` is built from the Mac app's page (`src/gesture_game/static/index.html`) by
`scripts/build-mouse-page.py`, which puts a Web Serial layer in front of it. Edit the app's page,
then run `uv run python scripts/build-mouse-page.py`.

## Tests

`test/run.sh` runs this firmware on a computer (g++, no ESP32) with a simulated motion sensor,
buttons, USB and Bluetooth, and checks what it sends: movement on raw axes, wiring on other pins,
toggle, pause, both scroll modes, clicks, drag, Back, follow gravity when rolled, edge turning,
the settings protocol (JSON, refusals, save and load) and the Bluetooth reports.
