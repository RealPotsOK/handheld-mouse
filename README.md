# GestureGame tracking dashboard

Start with the [project handoff](HANDOFF.md) for the current prototype status, workstream handoffs, and file locations.

See [the system architecture](docs/ARCHITECTURE.md) for the game-independent camera,
ESP-01S, safety, game-profile, and virtual-output design.

Plug the USB camera into the Mac. By default, the Mac captures frames, runs body landmark inference, hosts the control center, and stores diagnostic recordings. Gesture matching runs in the browser.

## Desktop

```bash
uv sync --extra worker --extra dev
GESTURE_CAMERA_NAME='Web Camera' uv run --extra worker gesture-game
```

Open [the Control Center](http://127.0.0.1:8000). Its **Overview** page has a setup checklist.
The other pages cover the camera, controller, mouse and gaze, keyboard output, and body gestures. On macOS, grant camera access to the app or terminal launching the service. Named capture uses FFmpeg when installed. Use the camera dropdown to choose another camera. Set `GESTURE_FACE_TRACKING=true` to enable local face tracking as well.

The dashboard shows body visibility, estimated head angles, frame age, capture and inference rates, and the active backend. Select **Record landmarks** to save diagnostic NDJSON locally under `data/`. Gesture Studio has a separate **Save local video** control. In remote mode, the reported inference time includes the SSH round trip and frame encoding/decoding.

### Control Center web app

The Control Center is a React and TypeScript app in `web/`. The Python service serves the built copy
from `src/gesture_game/static/app/`. Rebuild it after changing the web code:

```bash
cd web && npm install && npm run build
```

For live reloading while you edit the web app, keep GestureGame running on port 8000. Run
`npm run dev` in `web/` and open http://127.0.0.1:5173. API, video, and Run Lab requests are proxied to
the service. Gesture Studio runs at `/studio`, and Forward Run Lab runs at `/game`.

## ESP-01S handle receiver

The host-side UDP receiver is implemented but disabled by default. Enable it during handle or
simulator testing:

```bash
GESTURE_HANDLE_ENABLED=true uv run --extra worker gesture-game
```

In another terminal, send a five-button state mask (`F1`, `F2`, `F3`, `F4`, and `T` use bits
0 through 4):

```bash
uv run python scripts/simulate-handle.py --buttons 0x11 --duration 5
```

The dashboard requires three valid packets before showing the handle as active and releases all
buttons within 250 ms after packets stop. See the
[ESP-01S integration protocol](button-handler/docs/ESP01S_INPUT_INTEGRATION.md) before implementing
the firmware packet format or authentication.

## Safe three-button keyboard output

Keyboard output is disabled by default. The control path uses only ESP button bits 0 through 2,
mapped to keyboard keys `1`, `2`, and `3`. The dashboard provides editable mappings and explicit
**Arm**, **Pause**, and **Disarm** controls. Arming is rejected unless the handle is active and all
three buttons are released. Handle loss, output failure, disarm, and application shutdown release
every held key.

On macOS, grant Accessibility permission to the terminal or packaged application that launches
GestureGame. Then opt in explicitly:

```bash
GESTURE_HANDLE_ENABLED=true GESTURE_KEYBOARD_ENABLED=true uv run --extra worker gesture-game
```

Open [the dashboard](http://127.0.0.1:8000), confirm the ESP-01S reports `ACTIVE`, review the key
mapping, and select **Arm**. Start in a harmless text editor. Keep the dashboard disarmed for camera,
receiver, and mapping diagnostics that do not require real operating-system key events.

The current system-key adapter targets macOS Core Graphics. Other platforms remain safely disabled
until they receive a dedicated adapter and failure-path testing.

## Forward Run Lab

Open [the local web game](http://127.0.0.1:8000/game) to validate the merged camera and handle path
before using an external game. Face the screen and stand still to calibrate. An ankle lift followed
by an opposite-leg lift starts movement and holds `W`. Standing still or losing tracking releases
`W`. ESP buttons F1-F3 map to `1`, `2`, and `3`.

The game has two modes:

- **Diagnostic simulation** is used while keyboard output is disabled. The runner responds to the
  proposed fused state without creating operating-system events.
- **Real OS keyboard events** is used only after macOS Accessibility permission is granted,
  `GESTURE_KEYBOARD_ENABLED=true` is set, and the user explicitly selects **Arm real keys**.

The game page sends focus and gesture leases every 100 ms. The Python service expires them after
250 ms. Page blur, tab closure, tracking loss, stale intent, ESP loss, Pause, Disarm, output failure,
or service shutdown neutralizes the corresponding keys. Arming requires an active handle, a fresh
focused game page, all three buttons released, and a neutral Forward gesture.

With `GESTURE_FACE_TRACKING=true`, the track also calibrates straight-ahead yaw and shows left,
center, or right steering while you march. Head tracking loss releases movement on this track.
Head steering moves the on-screen runner. The real keyboard adapter emits forward and handle keys.
Use **Recalibrate** after changing your stance or moving the camera.

### Test head control of the macOS mouse

Run `GESTURE_FACE_TRACKING=true uv run --extra worker gesture-game` on the Mac and open
[Forward Run Lab on localhost](http://127.0.0.1:8000/game). Sit facing the screen until the reticle
appears, then choose **Start head mouse** in the Aiming panel. Left/right head turns set the mouse's
horizontal position on the main display. Looking up/down sets its vertical position. Use **Esc** to
stop. Losing page focus or head tracking also stops the test. The test moves the pointer without
clicking and uses only head tracking.

### Bluetooth head and wrist aiming

The [ESP32 BLE sketch](button-handler/firmware/ESP32_MPU6050_BLE_Handle/ESP32_MPU6050_BLE_Handle.ino)
supports an MPU‑6050 and up to four active-low buttons. Select your specific board in Arduino IDE
with the Espressif `esp32` core. The sketch builds with core 3.3.12 on both generic dev modules.

| Default GPIO | ESP32‑C6 Dev Module | ESP32‑S3 Dev Module |
| --- | --- | --- |
| MPU‑6050 SDA / SCL | 6 / 7 | 8 / 9 |
| Aim button | 0 | 4 |
| Action buttons 1 / 2 / 3 | 1 / 2 / 3 | 5 / 6 / 7 |

Verify these GPIOs against your board pinout and edit the sketch constants if needed. Use a shared
ground and 3.3 V I²C logic. Ground AD0 for address `0x68`. Wire each momentary switch between its
GPIO and ground. With the board's sensor +X axis forward and +Z up, wrist yaw moves the reticle
horizontally and pitch moves it vertically. Edit the axis and sign constants for a different mount.

1. Flash the sketch and leave the handle still on power-up for gyro calibration.
2. Start `GESTURE_FACE_TRACKING=true uv run --extra worker gesture-game`. In desktop Chrome, open
   [Forward Run Lab on localhost](http://127.0.0.1:8000/game), select **Connect Bluetooth handle**,
   then select **GestureGame Aim**. Face the screen until the reticle appears.
3. Look near a point on the track. Hold the aim button and rotate your wrist to adjust the reticle.
   Move your head while holding the button, then release. The reticle immediately uses your current
   head direction. Press an action button while holding aim to check that both inputs work together.
4. Repeat while marching. Disconnect the handle while holding aim to check that head aim takes over.

The ESP32 samples the gyro at 100 Hz and sends full BLE input snapshots at 50 Hz and on debounced
button edges. Each snapshot includes the total relative rotation for the current hold, so a missed
notification can be recovered by the next one. The BLE buttons drive the in-page actions. The real
OS keyboard adapter continues to use the ESP‑01S UDP receiver.

## XIAO ESP32S3 controller (USB or Bluetooth)

The [controller firmware](button-handler/firmware/XIAO_ESP32S3_Controller/XIAO_ESP32S3_Controller.ino)
targets the Seeed XIAO ESP32S3 with an MPU-6050 (GY-521) and five buttons. It streams binary input
frames at 200 Hz over USB serial and Bluetooth LE at the same time, so it can run on a battery.

| Part | XIAO pin |
| --- | --- |
| GY-521 VCC / GND / AD0 | 3V3 / GND / GND |
| GY-521 SDA / SCL | D4 / D5 |
| Top (teach, GAZE bit) / thumb (MOVE) | D10 / D9, other leg to GND |
| Index (LEFT) / middle (RIGHT) / ring (SCROLL) | D0 / D8 / D7, other leg to GND |
| 3.7 V LiPo battery (optional) | BAT+ / BAT− pads under the board; charges over USB |
| Antenna | Plug the included U.FL antenna into the board; Bluetooth is unreliable without it |

Use [the wiring test](button-handler/firmware/XIAO_ESP32S3_WiringTest/XIAO_ESP32S3_WiringTest.ino)
to check new wiring. Then flash the controller firmware:

```bash
arduino-cli compile --fqbn esp32:esp32:XIAO_ESP32S3 --upload -p /dev/cu.usbmodem213401 button-handler/firmware/XIAO_ESP32S3_Controller
```

Keep the controller still for one second after power-up while it calibrates the gyro. During
calibration the LED blinks slowly. A fast blink means the IMU was not found. After calibration the
LED lights while any button is held. Watch live input in a terminal:

```bash
uv run python scripts/controller-monitor.py
```

Alternatively, start the app with `GESTURE_CONTROLLER_ENABLED=true` and open the **USB controller**
panel in the [Control Center](http://127.0.0.1:8000). Only one program can hold the serial port, so
close `arduino-cli monitor` first. The port is auto-detected by Espressif's USB vendor ID; set
`GESTURE_CONTROLLER_PORT` to override it.

### Bluetooth

The controller advertises as `GestureGame-XXXX` whenever it has power. On battery, the LED flashes
once a second while it waits for a connection. Three quick blinks mean it has just started. macOS only lets an app use Bluetooth after
you allow it, so run these from Terminal.app and select **Allow** when asked:

```bash
uv run python scripts/controller-monitor.py --ble
```

```bash
GESTURE_CONTROLLER_ENABLED=true GESTURE_CONTROLLER_TRANSPORT=ble uv run --extra worker gesture-game
```

Set `GESTURE_CONTROLLER_BLE_NAME=GestureGame-XXXX` to pick one controller when several are on.

### Control the macOS mouse with the controller and head

Mouse output is opt-in. Grant Accessibility permission to the terminal that launches GestureGame
(System Settings > Privacy & Security > Accessibility), then run:

```bash
GESTURE_CONTROLLER_ENABLED=true GESTURE_MOUSE_ENABLED=true GESTURE_FACE_TRACKING=true uv run --extra worker gesture-game
```

Open the [Control Center](http://127.0.0.1:8000), face the centre of the screen, keep the controller
still, and select **Arm mouse**. Arming records your current head direction as the screen centre.

| Input | Action |
| --- | --- |
| Thumb button, MOVE (press) | For the first 0.2 s the pointer jumps to where you look; the wrist is ignored |
| Keep holding thumb + roll / pitch the wrist | Only the controller moves the pointer; gaze is ignored until you release and press again. Slow motion is precise, and fast flicks travel further. |
| Keep holding thumb + twist (yaw) or move the whole handle | Twisting left or moving the handle left moves the pointer left; moving it up moves the pointer up |
| Thumb released | The pointer stays where it is |
| Thumb press while looking near the pointer, or while dragging | No gaze jump: the wrist nudges the pointer from the start |
| Index finger, LEFT | Left button. Hold and steer with the thumb to drag. Press twice quickly to double-click. |
| Middle finger, RIGHT | Right button (opens the context menu). Hold to right-drag. |
| Quick, still ring tap, SCROLL | Middle-click (opens a link in a new tab) |
| Ring held + tilt | Scroll; the tilt angle sets the speed, level or release to stop. In an open context menu each tilt steps the highlight, and index then activates it on the menu or closes the menu off it. |
| Top tap | Escape |
| Top held 0.7–2.5 s, then released | Back (mouse back button; Cmd+[ in Safari and Finder) |
| Ring held, double-tap top, looking at the pointer | Teaches gaze that you are looking there (hold still for half a second); the pointer does not move |
| Ring + top held for 1 s | Opens the Control Center (Mouse & gaze page) |

The full design is in `output/pdf/Five_Button_Handle_Operations_Plan.pdf`. Menu navigation and
Back in Safari/Finder use macOS Accessibility; when it cannot tell, the handle acts like a normal
mouse.

Mouse control disarms and releases held buttons from **Disarm**, when the controller is turned off
or its signal is lost for 250 ms, or when the service stops. Gaze pointing needs face tracking. Without it, the
wrist still moves the pointer. Use **Recenter head** after you move your chair.

Gaze pointing can reach external monitors. For accuracy, calibrate your gaze once:

1. Disarm mouse control.
2. Open **Mouse & gaze** and select **Calibrate gaze**. In desktop Chrome, this opens
   [the calibration page](http://127.0.0.1:8000/calibrate).
3. Allow Chrome to manage windows on all displays.
4. A dot appears at five places on each screen. Look straight at each dot until it turns green.
5. Press **Space** to move to the next screen.
6. Part 2 asks you to lean back in your chair as you usually do. After you continue, it waits
   until it sees you leaning back, counts down, then shows three more dots on each screen. This
   teaches it how your posture changes where you look. Part 3 asks you to sit up again for the
   check dots.
7. Look at the check dots (two per screen). The page then reports the accuracy, and **Try it** shows a ring where
   GestureGame thinks you are looking.

GestureGame tracks head direction, head position and the iris position in both eyes. It fits a 3D
gaze ray from your head to each display, so it keeps working when you lean back. The result
is saved in `data/gaze-calibration.json`. It is reused while the display arrangement stays the
same. Recalibrate after you move the camera.

Gaze also keeps learning while you work. Each time you press the thumb button, correct with the
wrist and click, the click shows where you really looked. A small offset adapts within a few
clicks, and every few clicks the model is refitted and kept only if it predicts better. The
**Mouse & gaze** page shows the clicks learned and the gaze error, also per display and for
upright vs leaning back. **Reset click learning**
goes back to the calibration. Learned data is saved in `data/gaze-refined.json`.

Four things teach gaze while you work:
- **Hold the ring finger and double-tap the top button while looking at the pointer.** The most trusted sample; use it
  wherever gaze lands badly.
- **Thumb press, wrist correction, click.** Even large corrections count, as long as they are
  within a few times the typical gaze error (shown as *Click data* on the Mouse & gaze page).
- **Thumb press, wrist correction, rest, release** without clicking: a weak sample.
- **Any other controller click**, using where you looked just before it.

Clicks are checked against each other: one that agrees with the clicks around it counts fully,
and one that contradicts them (you were looking elsewhere) fades out instead of bending the
correction.

A double-click sticks: right afterwards, the same gaze lands on the spot you taught (within a few
points), even if the 3D model is badly off there, and it stays that way after refits. The
correction depends on your whole gaze (head direction, eyes and head position), so it comes back
whenever you look there sitting that way again, and fades out for other gazes and distant
postures. Teaching again at almost the same gaze replaces the older point, so a mistaken teach is
easy to fix. One or two double-clicks at a seat also shift the rest of that screen for that seat
(on test data, one taught point halved the error elsewhere on the screen).

GestureGame keeps two predictors: the calibration plus corrections, and a refit of the 3D
model's head geometry plus corrections. On every double-click and every accepted click, both are
scored on where they would have put your gaze **before** learning that point: right screen or
not, and how far off (for a thumb click, how far the wrist would have had to move). After 10 such
events, the one with fewer wrong-screen jumps drives the pointer; it changes only when the other
is clearly ahead. Until then, a check on points it has not seen decides: **Unseen spot** (each
taught point predicted from the others) and **Unseen seat** (predicted from other head positions
only), counting wrong screens first. The Mouse & gaze page shows both predictors' scores, split
into seats you have taught from and new seats.

A correction is not limited to one screen: teaching near the edge of a screen also moves similar
gazes on the screen next to it, which on test data helped more than it hurt. Unseen seats improve
only once you have taught from several seats, and most of all with a calibration that covers
your usual seat. Every new position you teach from also improves the
shared 3D model, so gaze gets better everywhere. Nothing asks you to recalibrate; **Add this
posture** on the **Mouse & gaze** page is there if you ever want to add dots deliberately.

If one screen is much worse than the others, select **Redo screen N** on the calibration result,
or **redo** next to that screen on the **Mouse & gaze** page. It recalibrates only that screen, in
about 30 seconds, and keeps the other screens' calibration.

If a direction is reversed, flip its sign. For example, `GESTURE_MOUSE_AXIS_X=-x` or
`GESTURE_MOUSE_AXIS_Y=-y`. To use a different sensor axis for a mount, set the axis to `x`, `y`, or
`z` with a sign. `GESTURE_MOUSE_AXIS_YAW` (default `-z`, or `off`) adds twisting the handle to horizontal motion. `GESTURE_MOUSE_TRANSLATE_GAIN` (default `3000` points per metre, `0` turns it off) sets how far moving the whole handle moves the pointer. `GESTURE_MOUSE_GAIN` scales pointer speed, and the default is `1.0`. To use the
wrist alone, set `GESTURE_MOUSE_HEAD_MODE=off`.

## Teach a gesture profile

Open **Body gestures**, select **Open Gesture Studio**, and then select **Teach gestures**. Record Still, then one continuous 12-second recording per direction. Continue your torso/leg movement or hold your chosen posture throughout the recording. Rest between directions. The app extracts time windows and checks inconsistency, insufficient joint data, similarity to Still, and overlap with other directions. Review per-direction consistency and match confidence, then re-record flagged directions. Select **Continue to validation** when the analysis passes and perform fresh examples in random order before saving. Match confidence is a heuristic derived from example similarity and separation from other directions. Within-recording consistency uses windows from the same recording and does not measure independent accuracy. Normalized landmark sequences are saved with the browser profile and included in downloaded diagnostics.

The profile is stored in this browser. Practice selects an on-screen heading once per recognized gesture. Return to neutral between turns. Re-enroll after changing camera position or standing substantially farther away.

**Save local video** is checked in the studio. Each teaching or validation attempt saves an
unannotated MP4 without audio under `data/gesture-<id>/`. `clip.json` contains the prompted label,
enrollment ID, and phase. `frames.ndjson` maps each MP4 frame index to its camera capture timestamp.
`result.json` records the outcome and the landmark window used by the studio. Validation clips
are retained even when the current matcher misses. Uncheck the control for landmark-only teaching.

To compare learners, record several enrollments at play distance. Review the clips for label
accuracy and keep complete enrollments together when dividing training and evaluation data.
Compare the current posture matcher against a time-ordered template baseline and, once there are
enough independent examples, a small temporal classifier. Measure missed gestures, wrong-direction
activations, activation time, and rejection of everyday movements. Use the same source video and
landmark extractor for each learner so that the comparison isolates the learner.

## Optional Ubuntu worker

To use Ubuntu, open the tunnel with `ssh -N -L 127.0.0.1:18765:127.0.0.1:18765 ubuntu` and start the desktop app with `GESTURE_INFERENCE_MODE=remote`. In remote mode the displayed inference time includes the SSH round trip and JPEG encoding.

Copy the source to Ubuntu, then use Python 3.11 or 3.12.

```bash
python3 -m venv .venv
.venv/bin/pip install '.[worker]'
mkdir -p models
curl -fsSL https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task -o models/pose.task
curl -fsSL https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task -o models/face.task
bash scripts/run-worker.sh
```

The worker attempts MediaPipe GPU initialization when both models are present. Its `/health` response reports the initialized backend, including CPU fallback. Check the worker log for the OpenGL renderer if you need to confirm which GPU is in use.

```bash
uv run pytest
uv run ruff check .
```
