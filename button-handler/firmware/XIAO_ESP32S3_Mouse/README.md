# GestureGame Mouse firmware

Makes the controller a real mouse. It plugs in (USB) or pairs (Bluetooth) like any mouse and works
on any Mac or PC with nothing installed, no terminal and no Accessibility permission. All the
movement logic runs on the controller, and its settings are stored on it.

`XIAO_ESP32S3_Controller` (the firmware the GestureGame Mac app reads) is unchanged; flash that one
again to go back to the Mac app.

## Flash it

1. Open `XIAO_ESP32S3_Mouse.ino` in Arduino IDE (File > Open, or double-click it in Finder).
2. Board: **XIAO_ESP32S3**. Then in the **Tools** menu set:
   - **USB Mode: USB-OTG (TinyUSB)** (makes the USB port a mouse)
   - **USB CDC On Boot: Enabled** (the settings page talks over it)

   The sketch refuses to compile with a message naming the setting if either is wrong.
3. Select the port and Upload. If the upload can't find the board (likely the first time after
   this firmware, because the USB port is now a mouse), hold **BOOT** while plugging it in, then
   upload again.

## Use it

- Keep it still for a second after power-up while the gyro calibrates (LED blinks slowly).
- **USB:** plug it into the computer: it is a mouse straight away.
- **Bluetooth:** on battery (or plugged into a charger), pair **GestureGame Mouse XXXX** in the
  computer's Bluetooth settings once; it reconnects by itself after that. When it is plugged into
  a computer over USB it uses USB only.
- Pointer movement starts **off**: press the thumb button to turn it on (the LED lights while the
  pointer follows your wrist) and again to turn it off.

| LED | Meaning |
| --- | --- |
| Three quick blinks | Just started |
| Slow blink | Calibrating the gyro: hold still |
| Fast blink | Motion sensor not found: check its wiring |
| On | Pointer movement on |
| Flash once a second | Not connected to a computer (USB or Bluetooth) |

Default controls (each can be changed): thumb toggles movement; index left click (hold to drag);
middle finger right click; ring hold and rotate to scroll, quick still tap for middle click; top
tap for Escape, hold 0.7–2.5 s for Back.

## Change the settings

Open `button-handler/web/mouse-settings.html` **in Chrome or Edge** (drag the file into a Chrome
window, or right-click it in Finder > Open With > Google Chrome; Safari and Firefox can't talk to
the controller). Plug the controller in with USB, select **Connect** and pick it from the list.

Changes apply to the controller at once so you can try them; **Save to controller** stores them on
it (they survive power-off). The settings are the same as in the Mac app: axes, follow gravity,
pointer and per-axis speed, acceleration, scroll axes, distance and smoothing, and each button's
action (including pause while held).

## Differences from the Mac app

- **Scrolling** uses mouse-wheel notches, like any mouse. How far a notch scrolls (and macOS's
  wheel acceleration) is up to the computer, so it is less fine-grained than the Mac app's pixel
  scrolling. If it scrolls the wrong way (for example with natural scrolling), pick the reversed
  scroll axis.
- **The computer's own pointer acceleration** applies on top of the controller's. For the most
  predictable feel, turn it off (macOS: System Settings > Mouse > Advanced > Pointer acceleration)
  and set the controller's Acceleration to taste.
- **Back** is mouse button 4, which most browsers and apps understand. Safari and Finder ignore it
  (the Mac app sent Cmd+[ there).
- Stepping through right-click menus with the ring is not available (it needed macOS
  Accessibility).

## Tests

`test/run.sh` runs this firmware on a computer (g++, no ESP32) with a simulated motion sensor,
buttons, USB and Bluetooth, and checks what it sends: movement, toggle, pause, scrolling, clicks,
drag, Escape / Back timing, follow gravity when rolled, saving settings and the Bluetooth reports.
