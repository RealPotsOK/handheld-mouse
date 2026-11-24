# Controller and head-mouse specification

[Project handoff](../HANDOFF.md) · Version 1.17 · November 24, 2026 · 1.17 adopts the five-button handle operations plan (output/pdf/Five_Button_Handle_Operations_Plan.pdf): top tap = Escape, top hold = Back, ring tap = middle-click, ring tilt angle scrolls or steps context menus, ring + top double-tap teaches, and ring + top held 1 s opens the console in place of the kill switch; thumb presses near the pointer or while dragging skip the gaze jump (§5.2, §5.4, §6). 1.1 extends head jumps to all displays. 1.2 replaces the pointer-centre calibration with eye-and-head gaze calibration (§5.5–5.6). 1.3 replaces automatic head jumps and always-on wrist motion with two clutch buttons: GAZE (button 1) and MOVE (button 2), and moves scrolling to holding RIGHT. 1.4 adds the Bluetooth LE transport (§3.3), battery power and the D0–D3 button layout. 1.5 adds a fifth button, SCROLL (flag bit 4), on the five-button controller; right click becomes immediate and the kill switch moves to GAZE + SCROLL. 1.16 judges refit vs calibration by wrong-screen landings first and mean distance second, scores both predictors on every teach and accepted click before learning it (shadow scoring) and lets real use decide after 10 events; corrects the description of screen crossing and screen tilt (§5.6–5.7). 1.15 replaces the fixed click cut-offs with a plausibility limit and consistency weighting, adds steer-and-rest samples (§5.7), adds a common head-position scale `log_kp` to the 3D model and loosens its solver tolerance (§5.6). 1.14 adds a wide (display-wide, same head position) part to the local correction, restricts 3D refits to the head-position geometry, chooses refit vs calibration + corrections by held-out error after each teach, and reports unseen-spot and unseen-seat errors (§5.7). 1.13 replaces the local-correction average with Gaussian-process interpolation in gaze-feature space, so a taught point is reproduced right after teaching; re-teaching the same gaze replaces the older point; the cap rises to 1500 pt (§5.7). 1.12 replaces the per-display/posture corrections with head-position-based local corrections, keeps samples spread over head positions, boosts taught points from new positions, and drops the new-posture warning (§5.7). 1.11 turns the top button into teach (double-click), adds per-display/posture corrections, learning from every controller click, and *Add this posture* (§5.6–5.7). 1.10 adds the eyelid gap (`eye_open`) as a vertical gaze feature (§5.6). 1.9 adds the 3D gaze-ray model (§5.6), replaces the lean left/right dots with a lean-back pass on every display, loosens capture, and breaks click errors down by display and posture (§5.7). 1.8 adds head position to the gaze model, posture dots to calibration (§5.6) and learning from thumb-correct-click (§5.7). 1.7 adds yaw to horizontal wrist motion and hand translation from the accelerometer (§5.2). 1.6 makes MOVE gaze-then-wrist: for the first 0.2 s after MOVE goes down the gaze places the pointer, then only the wrist moves it (§5.2).

This specification describes the handheld controller and the pointer control it drives without
depending on a programming language. The Python prototype is the reference implementation. A
future macOS or Windows app must follow this document so that it behaves the same. If the code and
this document disagree, fix one of them and record the change here.

| Area | Reference implementation |
| --- | --- |
| Firmware | [XIAO_ESP32S3_Controller.ino](../button-handler/firmware/XIAO_ESP32S3_Controller/XIAO_ESP32S3_Controller.ino) |
| Frame decoding and link health | [controller.py](../src/gesture_game/controller.py) |
| Pointer fusion and safety | [mouse_control.py](../src/gesture_game/mouse_control.py), [head_map.py](../src/gesture_game/head_map.py), [gaze.py](../src/gesture_game/gaze.py), [Calibrate.tsx](../web/src/pages/Calibrate.tsx) |
| macOS event output | [mouse_output.py](../src/gesture_game/mouse_output.py) |
| Conformance tests | [test_controller.py](../tests/test_controller.py), [test_mouse_control.py](../tests/test_mouse_control.py), [test_head_map.py](../tests/test_head_map.py), [test_gaze.py](../tests/test_gaze.py) |

The key words *must*, *should*, and *may* express requirement levels.

## 1. Hardware

| Part | Connection on the Seeed XIAO ESP32S3 |
| --- | --- |
| MPU-6050 (GY-521) | VCC to 3V3, GND to GND, AD0 to GND (I²C address `0x68`), SDA to D4 (GPIO5), SCL to D5 (GPIO6). I²C runs at 400 kHz. |
| Bit 0, GAZE, top button | D10 (GPIO9) |
| Bit 1, MOVE, thumb button | D9 (GPIO8) |
| Bit 2, LEFT, index finger | D0 (GPIO1) |
| Bit 3, RIGHT, middle finger | D8 (GPIO7) |
| Bit 4, SCROLL, ring finger | D7 (GPIO44) |
| User LED | GPIO21, active low |
| Battery | Single-cell 3.7 V LiPo on the BAT+ / BAT− pads under the board. The XIAO charges it from USB. |
| Antenna | The included external U.FL antenna. The regular XIAO ESP32S3 has no usable on-board antenna; without it the Bluetooth link stalls when the controller moves, and on battery the board restarted repeatedly. |

This is firmware layout `GG_LAYOUT 3`, the default. Two older four-button layouts have no SCROLL
button: `GG_LAYOUT 1`, the first breadboard prototype (D2, D1, D7, D3), and `GG_LAYOUT 2`
(D0, D1, D2, D3).

Each button is wired between its GPIO and GND. Inputs use internal pull-ups, so a pressed button
reads low. The bit numbers are part of the protocol. A different board or wiring must preserve the
bit meanings.

**Sensor axes.** Rates and angles use the MPU-6050's own X, Y, and Z axes. The host maps those axes to
screen directions (§5.1). The firmware does not reorient them. The default mapping assumes the
board lies flat, with +X pointing forward along the controller and +Z pointing up.

## 2. Firmware behaviour

### 2.1 IMU configuration

| Register | Value | Meaning |
| --- | --- | --- |
| `0x6B` PWR_MGMT_1 | `0x01` | Wake the sensor and use the X-gyro PLL clock |
| `0x1A` CONFIG | `0x03` | 44 Hz digital low-pass filter, 1 kHz internal rate |
| `0x19` SMPLRT_DIV | `4` | 200 Hz output |
| `0x1B` GYRO_CONFIG | `0x08` | ±500 °/s, 65.5 LSB per °/s |
| `0x1C` ACCEL_CONFIG | `0x08` | ±4 g, 8192 LSB per g |

`WHO_AM_I` (`0x75`) must read `0x68`. If configuration or a read fails, the IMU is
*unconfigured*. The firmware retries every 1000 ms and restarts calibration after recovery. Frames
are still sent while the IMU is unconfigured, with IMU-ready cleared.

### 2.2 Timing

The main tick runs every 5000 µs, which is 200 Hz. If the loop falls more than 4 ticks behind, the
schedule restarts from the current time and does not attempt to catch up. Each tick reads the
buttons, reads all 14 IMU bytes from `0x3B`, updates calibration and integration, and sends one
frame.

### 2.3 Gyro calibration and drift tracking

- **Startup calibration.** The firmware averages 200 consecutive samples, which takes 1 s. A sample
  restarts the count if any axis exceeds 25 °/s, or if any axis differs from the first sample of the
  current run by more than 2 °/s. IMU-ready is set when the 200-sample run is complete.
- **Host command `R`.** This byte clears IMU-ready and restarts startup calibration.
- **Stillness.** A sample is still when every axis is within 2.5 °/s of its bias.
  - The still flag is set after 20 consecutive still samples, which takes 100 ms.
  - After 300 consecutive still samples, which takes 1.5 s, the bias moves toward the current rate.
    The update is `bias += (rate - bias) * 0.002` for each sample.
- **Integration.** For each axis, `angle += (rate - bias) * dt`. The value of `dt` is measured by the
  device clock. Integration is skipped when `dt` exceeds 50 ms. The angle is cumulative from boot.
  It is not reset by buttons or holds.

### 2.4 Buttons

Debounce each button independently. A raw level must stay unchanged for 15 ms before it becomes the
reported state.

### 2.5 LED

The LED blinks every 100 ms when the IMU is unconfigured. It blinks every 400 ms during calibration.
After calibration, the LED is lit while any button is held. With no button held and no Bluetooth host
connected, it flashes for 120 ms once a second, so a battery-powered controller shows it is on and
advertising. Every start begins with three quick blinks, which makes repeated restarts visible.

## 3. Frame protocol, version 2

### 3.1 Payload

The payload is 26 bytes. Multi-byte fields are little-endian. The same payload must be used on every
transport.

| Offset | Size | Field | Meaning |
| --- | --- | --- | --- |
| 0 | u8 | `version` | `2` |
| 1 | u8 | `flags` | Bits 0 to 4 contain button states: GAZE, MOVE, LEFT, RIGHT, and SCROLL (1 = pressed). Bit 5 is reserved and must be 0. Four-button firmware never sets bit 4. Bit 6 is still. Bit 7 is IMU-ready. |
| 2 | u16 | `sequence` | Increments by 1 per frame and wraps at 65,536 |
| 4 | u32 | `device_us` | Device time in microseconds at sampling. Wraps at 2³². |
| 8 | 3 × i32 | `angle_mdeg` | Cumulative, bias-corrected rotation about sensor X, Y, and Z in millidegrees. Wraps modulo 2³². |
| 20 | 3 × i16 | `accel_mg` | Acceleration along sensor X, Y, and Z in milli-g |

Hosts must derive angular rate from consecutive frames. They must not assume that every frame is
received. Each axis uses the same calculation:

```
rate_dps[axis] = wrap32(angle[axis] - prev_angle[axis]) / 1000 / (wrap32(device_us - prev_device_us) / 1e6)
wrap32(v) = ((v + 2^31) mod 2^32) - 2^31
```

The host computes rates only when `0 < Δdevice_us ≤ 100 000`. Otherwise, rates are unavailable for
that frame. Cumulative angles let a dropped frame reduce resolution without losing motion.

### 3.2 USB serial framing

```
A5 5A | len (=26) | payload[26] | crc8
```

The CRC is CRC-8/SMBUS. It uses polynomial `0x07`, initial value `0x00`, no reflection, and no final
XOR. It covers `len` and `payload`, a total of 27 bytes.

- The device uses USB-Serial/JTAG CDC. It ignores the baud setting. Hosts open the port at 115200 for
  compatibility.
- Discovery uses USB vendor ID `0x303A` (Espressif). On macOS, the host uses the `/dev/cu.*` device.
- If the host is not reading and the USB transmit buffer cannot hold a complete frame, the device
  drops that frame. The device must never send a partial frame.
- **Receiver resynchronisation.** The receiver searches for `A5 5A`. If the length or CRC is wrong,
  it discards one byte and searches again. It must also discard any non-frame bytes, such as text.
- **Host to device:** the single ASCII byte `R` starts recalibration (§2.3).

### 3.3 Bluetooth LE

The firmware sends over USB and Bluetooth LE at the same time. It is a GATT peripheral that
advertises the service UUID and the name `GestureGame-XXXX`, where `XXXX` comes from the chip's MAC
address. It requests an ATT MTU of 247.

| Item | UUID | Properties |
| --- | --- | --- |
| Service | `aa790001-3603-46dd-97fa-1a24bf51fa5d` | Advertised |
| Input | `aa790002-3603-46dd-97fa-1a24bf51fa5d` | Notify: 1 to 4 whole 26-byte payloads back to back. The firmware sends 4 per notification, every 20 ms, while a host is connected. Two per notification (100 per second) lost about 45 % of samples on macOS, which uses a 15 ms connection interval. |
| Command | `aa790003-3603-46dd-97fa-1a24bf51fa5d` | Write, with or without response: `R` restarts gyro calibration. |
| Status | `aa790004-3603-46dd-97fa-1a24bf51fa5d` | Read: UTF-8 text such as `boot 3, last reset brownout`. The count restarts on power-on and increases on every other reset, so a rising count on battery means brownouts or crashes. |

Payloads carry no serial wrapper or CRC, because the BLE link layer already checks integrity. A host
splits a notification into 26-byte payloads, ignores a trailing partial payload, and skips any payload
that fails §3.1 validation. Sequence and gap handling are the same as for USB. On macOS the app that
launches the host process needs Bluetooth permission.

### 3.4 Test vectors

- `crc8("123456789") = 0xF4`
- The following frame has these values: buttons GAZE and MOVE, IMU-ready set, still clear, sequence
  `0x1234`, device time 1,000,000 µs, angles (1500, −2000, 123456) millidegrees, and acceleration
  (−60, −20, 1010) milli-g.

  ```
  a5 5a 1a 02 83 34 12 40 42 0f 00 dc 05 00 00 30 f8 ff ff 40 e2 01 00 c4 ff ec ff f2 03 81
  ```

## 4. Host link handling

| Rule | Value |
| --- | --- |
| Link states | `DISABLED`, `SEARCHING`, `CONNECTING`, `ACTIVE`, `STALE`, `STOPPED` |
| Activation | 3 valid frames after each connection |
| Stale timeout | 250 ms without a frame. The state becomes `STALE`, and all buttons count as released. |
| Duplicate or old frames | Ignore a frame when `(seq - prev_seq) mod 65536` is 0 or at least 32,768. |
| Sequence gaps | Count gaps only while `ACTIVE`. This excludes the backlog flushed on connection. |
| Reconnect | Search again every 1 s after the port is lost or no device is found. |
| Port ownership | Only one process can open the serial port. The app must report a clear error when the port is busy. |

Consumers such as the mouse fusion must see only frames received while `ACTIVE`.

## 5. Pointer fusion

All distances are in global display points. On macOS these are points. On Windows they are physical
pixels unless the app is per-monitor DPI aware (§7.2). Time values come from a host monotonic clock
unless noted otherwise.

### 5.1 Axis mapping

The horizontal and vertical rates come from the configured sensor axes:

```
h = sign_x * rate[axis_x]
v = sign_y * rate[axis_y]
```

Positive `h` moves the pointer right. Positive `v` moves the pointer down. The default mapping is
`axis_x = -y` and `axis_y = +x`, measured on the user's controller: rolling the wrist right
(right side down) moves right and pitching the nose down moves down. Each axis setting is the sensor axis `x`, `y`, or `z` with a sign.

### 5.2 Wrist motion

**Gaze-then-wrist.** When MOVE (thumb) goes down, the host starts an aim window of `move_aim_s`
(0.2 s). During the window the gaze places the pointer exactly like a GAZE press (§5.3: glide to
the target, follow it past the deadband) and wrist motion is ignored. After the window, while MOVE
stays held, only the wrist moves the pointer and the gaze is ignored. The next gaze placement needs
MOVE to be released and pressed again. With `head_mode = off` there is no aim window.

**Nudge and drag (1.17).** The press skips the gaze placement, and the wrist moves the pointer
from the first frame, when LEFT or RIGHT is held (a drag) or when the gaze target is within
`nudge_radius` (80 pt) of the pointer. That radius is ×4 when MOVE was released less than
`nudge_repress_s` (0.6 s) earlier. The aim window still records gaze for learning (§5.7), using
the gaze target at the press as the placed point.

The wrist rule below applies only while MOVE is held, the aim window has ended, and SCROLL is not
held. With MOVE released, wrist motion is ignored and the accumulated fraction is cleared.

```
speed = hypot(h, v)
if speed <= deadzone (1.5 °/s): no motion
eff   = speed - deadzone
blend = clamp(eff / fast_dps (150), 0, 1)
gain  = gain_slow (6 pt/°) + (gain_fast (22 pt/°) - gain_slow) * blend
dx, dy = (h, v) * gain * eff / speed * dt
```

`h` is roll plus yaw (`axis_x` + `axis_yaw`, default `+x` + `-z`); `v` is pitch (`axis_y`).

**Hand translation.** The host tracks gravity in the sensor frame: each frame the gyro rotates the
estimate by `-ω × g · dt`, and it is blended toward the measured acceleration with a 1 s time
constant (0.15 s while the frame is flagged still and `| |a| − 1 g | < 0.02 g`). Linear
acceleration is `a − g`, per axis, with a 0.05 g deadband subtracted. It is integrated into a
velocity that leaks with a 0.25 s time constant. When an axis's velocity crosses zero, the stroke
has ended: the velocity is set to 0 and pushes in the braking direction are ignored for 0.2 s, so
stopping the hand does not throw the pointer back. The pointer moves by
`velocity · translate_gain (3000 pt/m) · dt`, using `translate_x = −y` (left) and
`translate_y = −z` (up). The velocity is cleared whenever MOVE is released, during the aim window,
and while SCROLL is held. Translation adds to the wrist motion above.

The value of `dt` is the device-time difference between frames. Frames are ignored for motion when
`dt` is outside the range from 0 to 50 ms. Fractional motion is accumulated, and only whole points
are emitted. The new position is the *current OS pointer position* plus the emitted delta, so
trackpad and mouse movement still work. The position is clamped to the bounding box of all active
displays. `GESTURE_MOUSE_GAIN` scales both `gain_slow` and `gain_fast`.

### 5.3 Gaze pointing (`head_mode = clutch`)

**Gaze input.** Each camera sample supplies a single fresh face, with a frame younger than 250 ms.
It contains head yaw and pitch in degrees and the eye features `eye_x`, `eye_y`, and `open` from
§5.5. A gaze map converts the input to a point on the whole desktop, in global display points.

- **Uncalibrated (default).** The host uses head pose only, with the map
  `point = M · (yaw, pitch) + b`.
  - `M = diag(0.5·W_main/22°, 0.5·H_main/14°)`. In other words, turning the head 22° reaches the
    edge of the main display horizontally, and 14° reaches it vertically.
  - `b` makes the pose at arming map to the centre of the main display.
  - The map extends beyond the main display, so a large head turn can reach other displays.
- **Calibrated.** On arming, the host loads the gaze model from §5.6 if it was saved for the current
  display layout.
- **Blink handling.** A sample is a blink when `open < 0.12`, and its eye features are discarded.
  While the model uses eyes and the eyes were seen within the last 0.3 s, the host holds the target
  without updating it. After that, it uses the model's head-only part.
- **Recenter head.** The scale stays the same. The offset shifts so that the current input maps to
  the centre of the main display.

**Head target.** The host calculates `raw = snap(point)`. If `point` is not on any display, `snap`
returns the nearest point on a display. The target updates only when a new camera sample arrives:
`target += (raw - target) * 0.5`.

**Gaze placement.** Gaze moves the pointer only during the MOVE aim window (§5.2): at the press
the pointer glides to the target, and during the window it glides again whenever no glide is in
progress and the target is at least `0.05 · W_main` from where the last glide aimed. The top
button (GAZE bit) no longer moves the pointer (1.11); it teaches (§5.7).

Each glide lasts 110 ms using ease-out cubic, `1 - (1 - t)^3`, and can end on any display. Wrist
motion above the deadzone with MOVE held, a left- or right-button change, or holding SCROLL cancels an active
glide.

### 5.4 Buttons

| Controller | Pointer action |
| --- | --- |
| GAZE (top button) alone | Released before `back_s` (0.7 s): Escape. Released after 0.7–2.5 s (`back_cancel_s`): Back, once. Longer: nothing. |
| MOVE (thumb button, hold) | Gaze for the first 0.2 s, then wrist clutch (§5.2) |
| LEFT (index finger) | Left button down and up. While the button is held, moves are drag moves. In menu mode with the pointer on the menu, the press is Enter instead (below). |
| RIGHT (middle finger) | Right button down and up, sent as the button changes. While it is held, moves are right-drag moves. |
| SCROLL (ring finger) alone | Released within `ring_tap_s` (0.3 s) without tilting past the dead zone: middle-click. Held: the pointer does not move and the tilt scrolls or steps a menu; the release then sends nothing. |
| SCROLL held, GAZE tapped twice | Teach gaze at the pointer (§5.7). Ring must go down first and stay down through the second top release. Each top press ≤ 0.35 s, releases ≤ 0.45 s apart. |
| SCROLL + GAZE held together 1 s (either order) | Open the Gesture Control Console, once per hold. A cue shows from 0.5 s. Mouse control stays armed. |

**Chord rule.** Any overlap of SCROLL and GAZE makes both presses part of a chord: their releases
send no Escape, Back or middle-click, and the ring tilt stops scrolling. After a chord press is
released, new presses of either button within 0.45 s are swallowed too, so a fumbled chord ends
quietly. Releasing GAZE resets the 1 s console timer. The timing rules live in `button_gestures.py`.

**Back.** The host sends mouse button 4 (`kCGEventOtherMouseDown/Up`, button 3). If the front app
(Accessibility `AXFocusedApplication` title) is Safari or Finder, which ignore that button, it sends
Cmd+[ instead.

**Context menus.** A ring press starts menu mode only when the last RIGHT release was within 5 s,
the pointer has not moved since, and Accessibility reports an `AXMenu`/`AXMenuItem` at the pointer
or 6 pt diagonally from it. In menu mode the ring tilt sends arrow keys instead of scrolling: one
step when the dominant tilt reaches `menu_step_deg` (8°), re-armed below `menu_rearm_deg` (5°),
repeating after 0.45 s and then every 0.15 s while held. Pitch sends Up/Down, roll sends Left/Right.
A LEFT press after at least one step, with Accessibility reporting the menu at the pointer, sends
Enter and swallows the left button. Any other LEFT press is a normal click, which closes the menu
like a mouse. Menu mode ends on that press, on Escape, on a MOVE press, or after 5 s without ring
input. When Accessibility cannot answer, the handle behaves like a normal mouse.

- **Multi-click.** A left press within 0.4 s and 6 pt of the previous left press increments the
  click count, up to 3. The matching release reports the same count.
- **Scroll calculation (1.17).** The tilt is the angle between the low-passed gravity vector
  (accelerometer, α = 0.2 per frame) and its value when SCROLL went down, measured about the
  `axis_y` (pitch) and `axis_x` (roll) sensor axes, so it does not drift during a long hold. Only
  the larger of the two scrolls (axis lock). With `e = |tilt| − 4°` (`scroll_dead_deg`), the speed is
  `min(4000, 30·e + 6·e²)` px/s, accumulated and emitted in whole pixels. Nothing scrolls during the
  first 0.3 s of the hold (the tap window) or inside the dead zone. Nose up scrolls up and roll left
  scrolls left.

### 5.5 Eye features

These features use the 478-point refined face mesh: MediaPipe FaceMesh with `refine_landmarks`,
or FaceLandmarker. Each eye is defined by five landmarks:

| Eye | Image-left corner | Image-right corner | Upper lid | Lower lid | Iris centre |
| --- | --- | --- | --- | --- | --- |
| A | 33 | 133 | 159 | 145 | 468 |
| B | 362 | 263 | 386 | 374 | 473 |

The host uses pixel coordinates. Each eye uses this calculation:

```
axis = right − left;  w = |axis|;  u = axis / w;  n = (−u.y, u.x)
along    = ((iris − left) · u) / w          # 0 at the left corner, 1 at the right corner
vertical = ((iris − left) · n) / w          # positive means below the corner line
open     = |upper − lower| / w
```

The host averages both eyes: `eye_x = mean(along) − 0.5`, `eye_y = mean(vertical)`, and
`open = mean(open)`. The eye features are unavailable when either condition below is true:

- Fewer than 478 landmarks are present.
- An eye is narrower than 6 px, or `along` is outside the range −0.25 to 1.25.

The host computes eye features only when the head pose solve succeeds.

### 5.6 Gaze calibration and model

**Targets.** The calibration page reports the screens it can place windows on, using Chrome's
Window Management API in global points. Screens are ordered with the primary screen first, then
left to right and top to bottom. The host orders macOS displays the same way, so screen numbers
match on the Mouse page, in per-display errors and in redo links.

- **Calibration targets.** Each screen gets 5 targets, placed at the following fractions of the
  screen: (0.5, 0.5), (0.1, 0.12), (0.9, 0.12), (0.9, 0.88), and (0.1, 0.88).
- **Lean-back targets.** The page then asks the user to lean back in the chair as they usually
  do, and every screen gets 3 more targets at (0.5, 0.5), (0.15, 0.2), and (0.85, 0.8). They are
  fitted like the others; they give the model a second head position for the same targets.
- **Validation targets.** Two per screen, at (0.32, 0.64) and (0.7, 0.36). The model does not use
  them for fitting.
- **Redo one screen.** `/calibrate?screen=N` (1-based; `only_screen` in the start request) runs
  only that screen's regular, lean-back and check dots. The saved calibration's dots on other
  screens are kept with their weights, the model is refitted from both, and the other screens'
  check results are kept. It needs a saved calibration with training samples. The result card
  offers *Redo screen N* for each screen, worst first, and the Mouse page links each screen's
  error to it.
- **Parts.** The page runs three parts, each introduced by an instruction card that waits for
  Space or Continue: 1) sitting normally, 2) leaning back, 3) sitting normally again for the check
  dots. Each part, and each move to another screen, starts with a 3 s countdown (4 s while
  leaning back) that Space skips. In part 2 the countdown starts only once the live head distance
  is at least 4 cm farther than the median of the captured upright dots (`posture` in the
  calibration status); after 25 s it starts anyway. The lean-back dots settle for 1.5 s instead
  of 0.7 s, and the on-screen hint says *stay leaning back* or *lean back farther*.
- **Order on the page.** The page shows one screen in full screen at a time. Moving to another
  screen requires a key press or click, because the browser requires a user gesture. Validation
  starts on the screen that was used last.
- **Mouse control.** It must be disarmed while calibration runs.

**Capture.** This process runs for every target:

1. Samples are ignored for 0.7 s after the target appears, which allows the user to settle.
2. Blink samples are ignored.
3. The host keeps the samples from the last 0.6 s.
4. A target is captured when all of these are true:
   - The window contains at least 8 samples.
   - The yaw range and the pitch range are each no more than 3°.
   - If at least 6 samples have eyes, the `eye_x` and `eye_y` ranges are each no more than 0.06.
5. The recorded features are the median yaw, pitch, `eye_x`, `eye_y`, head position
   `head_x`, `head_y`, `head_z`, and eyelid gap `eye_open` (lid separation / eye width, from the
   samples with eyes; absent when the eyes are). The eye values are absent if too few samples had eyes; the
   position is absent if any sample lacked it.

**Head position.** The head-pose solve (`solvePnP`) also yields a translation. The host reports
the position of a point about 95 mm behind the eyes, roughly where the head turns, in cm in the
camera frame (x right, y down, z away). Turning the head barely moves it; leaning or moving nearer
or farther does. The scale is approximate because the focal length is assumed equal to the image
width, but it is consistent, which is all the linear model needs.
6. A target that is not captured within 9 s is skipped. The result message counts skipped dots.

**Model choice.** The host fits both the linear model below and the 3D gaze-ray model, and keeps
the 3D model unless its leave-one-out error is more than 10% worse. The 3D model needs the head
position on every sample and at least 8 samples; otherwise the linear model is used.

**3D gaze-ray model** (`gaze_geometry.py`). In the camera frame (approximate cm; x to the
camera's right, y down, z toward the user):

- Gaze angles: `θx = a_yaw·yaw + a_eye·eye_x`,
  `θy = b_pitch·pitch + b_eye·eye_y + b_open·(eye_open − open_ref)` (degrees). `open_ref` is the
  median `eye_open` of the training samples; a sample without it uses `open_ref`. The lids open
  wider when looking up, which carries vertical gaze that head pitch and `eye_y` barely show.
  `b_open` has a prior of 0 with σ 1000 and is fixed at 0 in the head-only variant. Older saves
  without `b_open` load with it at 0.
- Ray origin: the head position, corrected for the head's real pivot,
  `(kp·head_x + px·sin(yaw), kp·head_y + py·sin(pitch), kp·head_z)`. `kp = exp(log_kp)`
  (clamped to e^±1.5) is one common scale on the camera's head position, which comes from a
  guessed focal length and face size; prior 0 with σ 0.4. On the user's calibration it fits to
  0.64 and predicts a later seat 207 pt off instead of 237. Older saves load with it at 0.
- The Levenberg–Marquardt fit stops when an iteration improves the cost by less than 10⁻⁵
  (relative); on the user's calibration that gives the same leave-one-out error as 10⁻⁹ in 2 s
  instead of 18–68 s.
- Each display k is a plane at depth `z + dz_k`. The ray meets it at
  `X = hx + (head_z − z_k)·tan θx` and `Y = hy + (head_z − z_k)·tan θy`.
- Display point: `u = U_k + du_k − s_k·(X − X_k)` and `v = V_k + dv_k + s_k·(Y − Y_k)`, where
  `(U_k, V_k)` is the display centre, `s_k = s·exp(ρ_k)`, and `(X_k, Y_k)` is where the shared
  plane `u = cu − s·X`, `v = cv + s·Y` places that centre. With all per-display terms zero, every
  display lies on one shared plane.
- For a live sample the host evaluates every display and uses the one whose prediction lands on
  (or nearest to) it.
- Fitting: weighted least squares (Levenberg–Marquardt, numerical derivatives) from four sign
  starts for `a_yaw`, `b_pitch`. Priors, each worth one sample 150 pt off per sigma: `|a_yaw|`,
  `|b_pitch|` near 1 (σ 0.6); `s` near 40 pt/cm (σ 0.4 in log); `z` near 0 (σ 15 cm); `px`,
  `py` near 0 (σ 6 cm); `du`, `dv` (σ 200 pt), `ρ` (σ 0.25), `dz` (σ 15 cm) near 0. A head-only
  variant (eye gains fixed at 0) is fitted too and used for samples without eyes.
- On the first real data set (15 upright dots plus 15 clicks), the linear model averaged 226 pt
  on leaning-back clicks it had not seen and the 3D model 160 pt.
- Each display has its own depth `dz`, offset `du`, `dv` and scale `ρ`, but no tilt: a display
  turned toward the user is approximated by these terms.
- Per-display angles (monitors turned toward the user) and ±600 pt offsets were tried on a real
  two-posture calibration (24 dots): leave-one-out 377 and 338 pt against 329 pt without them, so
  they are not used. The main error source there is vertical: moving between the top and bottom
  of a display changed head pitch by 0–3° and `eye_y` by only 0.03–0.06.

**Linear model.** The host fits two ridge-regularised linear models from features to `(x, y)`:

- The **full** model uses features `(yaw, pitch, eye_x, eye_y)`, plus `eye_open` when every eye
  sample has it, plus the position. It is used only
  when at least 5 captured targets, and at least 60% of all targets, have eyes.
- The **head-only** model uses features `(yaw, pitch)` plus the position. It is always fitted and
  is used when a sample has no eyes.
- The position features `(head_x, head_y, head_z)` are included only when every sample has them.
  A live sample without a position uses the training mean for it.

Fitting details:

- Features are standardised with the training mean and standard deviation.
- The standard deviations have minimums of 1° for yaw and pitch, 0.01 for the eye features, and
  1 cm for the position.
- The fit solves `(ZᵀSZ + Λ)W = ZᵀSP`, where `S` holds per-sample weights (1 for calibration
  targets). `Λ` is diagonal: 0.05 for angles and eyes, 1.0 for position features, so position only
  gains weight when the data varies in position. The bias term is not penalised.
- At least 3 captured targets are required.

**Quality.** Two error measures describe the fitted model:

- **Training error** is the leave-one-out root-mean-square (RMS) error over the captured targets.
- **Validation error** is the RMS distance between the prediction and each validation target. It
  is also reported per screen.

The page rates the result **Good** below 150 pt, **Usable** below 300 pt, and **Poor** otherwise.
A *Try it* mode shows the live predicted gaze.

**Saving.** If saving fails, the session ends in `FAILED` with the reason instead of `DONE`.

**Storage.** The model is saved with the display layout key as `version: 3` JSON, including its
training samples so it can be refitted (§5.7). A 3D model is stored with `kind: "geometric"`,
its parameters and the display rectangles. `version: 2` files still load. In the prototype,
the file is `data/gaze-calibration.json`. If mouse control is armed when a new model is saved,
mouse control starts using it right away. A new calibration discards click learning.

### 5.7 Learning from use

Three kinds of samples pair gaze features with the point the user was looking at
(`gaze_learning.py`):

| Kind | How | Features | Weight | Accepted when |
| --- | --- | --- | --- | --- |
| Taught | Look at the pointer, hold ring, double-tap top (two presses, each ≤ 0.35 s, releases ≤ 0.45 s apart) | Median of the camera samples in the next 0.6 s | 1.0, never fades | ≥ 4 samples, head yaw/pitch spread ≤ 3°, and the pointer did not move during the capture |
| Thumb | MOVE press, wrist correction, LEFT or RIGHT press | Median of the 0.2 s aim window | 0.5 | Click within 3 s of the window's end and within the plausible limit of the placed point |
| Pause | MOVE press, wrist correction ≥ 15 pt, the pointer rests ≥ 0.5 s, MOVE released without a click | Median of the 0.2 s aim window | 0.15 | Within the plausible limit; a click in the same press replaces it |
| Click | Any other LEFT or RIGHT press (other button not held) | Median of the samples 0.5–0.05 s before the click (≥ 3) | 0.3 | The corrected prediction was within the plausible limit of the click |

**Plausible limit** = `min(700, max(250, 3 × typical))`, where `typical` is the median
leave-one-out residual of the samples under the display-level trend (below), clamped to
60–400 pt (150 before any sample). Rejections are counted (`rejected_clicks`: `too_far`,
`no_gaze`). On a simulation built from the user's taught points (3 clicks each, 15 % made while
looking elsewhere), the old fixed limits kept 40 % of clicks and predicted unseen taught points
275 pt off (median); the plausible limit keeps 69 % and gets 231 pt.

**Consistency weighting.** Each thumb, pause and click sample is checked against the trend of the
others: the leave-one-out residual `d` of a Gaussian process with the wide kernel part only
(this display, this seat), so a near-duplicate that disagrees cannot vouch for itself. Its noise
is divided by `max(0.1, 1 / (1 + (d / (2.5 × typical))²))`, iterated three times; taught points
are exempt. Clicks that agree with their neighbours count fully; one that contradicts them fades
to a tenth (`faded` counts those below one half). The correction is then solved with the full
kernel and these weights.

The pointer never moves while teaching. `head_mode = off` disables all of it.

**Local corrections.** Each sample caches its residual `r = point − model(features)` against the
model in use. The residuals are interpolated in gaze-feature space with a Gaussian process (zero
mean). Features are scaled by how far a sample reaches: head yaw and pitch by 6°, eye x and y by
0.06, head x, y, z by 8 cm. With `k(a, b) = exp(−½ |a − b|²)` over the features both sides
measured:

`correction(f) = k(f, X) · (K + N)⁻¹ R`, where `K = k(X, X)`, R are the residuals, and N is
diagonal: 0.02 / weight for taught points, 0.1 / weight for thumb and click samples.

The kernel has two parts, `k = k_narrow + 1.0 · k_wide`. `k_narrow` uses the widths above.
`k_wide` uses 40° for the head angles and 0.4 for the eyes, so it spans a whole display, but
keeps 8 cm for head position. One taught point therefore moves the whole display about halfway
toward its correction at that seat (and fully at the spot itself); two or three set the seat's
correction across the display. On the user's data (seat with 529 pt median error): 1, 2, 3 taught
points → 266, 181, 154 pt on the seat's other spots (narrow part alone: 497, 294, 293). A larger
wide share was worse there, because real errors vary across a display.

So a taught gaze is reproduced to within a few points right after teaching (and after any refit,
since residuals are recomputed against the new model); gazes between samples blend smoothly; far
from every sample the correction fades to 0 and the model alone decides. Because features, not the
predicted spot, decide what is near, two gazes the model maps to the same point keep their own
corrections, including when the model puts the gaze on the wrong display. There is no screen
gate: a correction taught near the edge of one display also moves a similar gaze on the next
display, and the wide part still carries about 20 % of its weight between gazes 35° of head yaw
apart. Gating the wide part to the predicted display was tried on the user's data and was worse
(unseen spot 163 pt and 18/21 right screens, against 148 pt and 20/21). The correction is capped
at 1500 pt. A new taught point replaces older taught points within 0.5 (scaled) of it. The solve is
cached and redone only when the samples or the model change. The host reports the teach error
before and after (`last_teach.error`, `last_teach.after`).

**Sample keeping.** Taught points are always kept. Click samples are grouped into cells by display,
head position in 5 cm steps, and third of the display (3 × 3); each cell keeps its newest 6, and at
most 400 click samples are kept overall (the oldest go first).

**Refits.** The model is refitted from the calibration dots (weight fading as
`1 / (1 + clicks / 10)`), taught points and the kept click samples, with the same kind of model as
the calibration. A 3D refit starts from the calibration and frees only `cu`, `cv`, `log_s`, `z`,
`px`, `py` and every display's `dz` (`refit_params`): how head position maps onto the screens. The
angle and eye gains, `rho` and the display offsets stay as calibrated. On the user's data a full
refit predicted unseen seats worse than the calibration alone (276 vs 236 pt); the restricted one
216. Refits run in a background thread; the mouse loop picks up a new model on its next frame,
and the corrections are then rebuilt against it.

**Held-out measurement** (`measure`, the last 30 taught points):

- *Unseen spot*: each taught point hidden in turn, predicted from everything else.
- *Unseen seat*: every sample whose head position is within 5 cm of the taught point's hidden,
  so it is predicted from other seats only.

Each reports the median and mean distance and how many predictions landed on the wrong display
(the display of the prediction, or the nearest one, against the target's), with the calibration
alone on the same points. Both are computed with a refit (one fit per hidden spot or seat, about
30 ms each) and without one (calibration + corrections).

**Which predictor drives the pointer.** Two predictors are kept: the calibration plus its local
corrections, and the newest geometry refit plus its own local corrections (residuals recomputed
against it). The refit is redone after every taught point and every 5 click samples (once there
are 10), in the background.

- *Shadow scoring.* On every taught point and every accepted thumb or ordinary click, both
  predictors are scored on where they would have put that gaze **before** the point is learned:
  right display or not, and distance (for a thumb click, the wrist travel that predictor would
  have needed). Each event also records whether the head was more than 8 cm from every known head
  position (*new seat*). The newest 200 events are saved with the samples.
- *Real use decides* once 10 of the newest 50 events score both predictors. The one in use is
  replaced only when the other has at least 2 fewer wrong displays, or no more wrong displays and
  at most 0.9× the median distance.
- *Before that,* after each taught point (from two on), the held-out check decides: the refit is
  used if it has fewer wrong displays over both checks, or as many and a mean distance at most
  95 % of the calibration's. The mean counts the big misses a median hides. Click refits alone
  never switch predictors before real use has decided.
- On startup the choice is re-made in the background. The Mouse & gaze page shows *Unseen spot*
  and *Unseen seat* (with right displays), *Using* (and what decided it) and *Before learning*:
  wrong displays and median distance per predictor, overall and for new seats.
- On the user's 29 samples replayed in order, the refit was scored at 1 wrong display and 177 pt
  median on 20 teaches, the calibration at 2 and 194 pt on 21; real use switched to the refit
  after the 22nd sample.
- A taught point gets `1 + 1 / n` times its weight in refits, where n counts calibration dots and
  taught points within 8 cm of its head position (including itself): up to 2× for a position
  nothing else covers.

**Head position report.** The host reports the posture (upright / leaning back) and the distance
from the live head position to the nearest calibrated or taught head position, for information
only. *Add this posture* (`/calibrate?add=posture`, `add_posture` in the start request) remains as
an optional button: two dots per display at (0.3, 0.35) and (0.7, 0.65), added to the saved
calibration's dots, no check dots, check results kept.

**Storage.** Samples (features, point, weight, kind, order), counts and the refined model are saved
in `data/gaze-refined.json` with the display layout key. The calibration file is never changed by
learning. *Reset click learning* (`POST /api/gaze/learning/reset`) deletes the refinement. A full
calibration starts learning over; adding a posture or redoing one screen keeps taught points and
clicks and drops only the refined model.

**Reporting.** The mouse snapshot includes `teach` (capturing / saved / failed and why),
`posture` (label, distance to the nearest calibrated position), and `gaze_learning`: counts by
kind, taught points, samples per display, whether the last taught point came from a new position,
mean error over
the last 20 samples, per display and per posture, and refits.

## 6. Safety rules

1. Mouse output is off by default. It requires an explicit enable setting and an explicit **Arm**
   action.
2. **Arm** is rejected unless all of these are true: the OS output is available, the controller is
   `ACTIVE`, the IMU is ready, and all controller buttons are released. Arming resets motion state.
   It loads the saved gaze model for the current display layout if one exists. Otherwise, it
   builds the default head map from the current pose.
3. **Disarm** releases every held mouse button. It happens on any of these events:
   - Selecting **Disarm** in the UI. Since 1.17 the controller has no kill-switch chord: holding
     GAZE + SCROLL for 1 s opens the console instead, where Disarm is one click away. Turning off or
     disconnecting the controller also disarms (next item).
   - The controller not being `ACTIVE`. A watchdog checks this every 50 ms.
   - An output error. In that case the state becomes `FAULT`.
   - The service stopping.
4. Only a local UI may arm mouse control. In the prototype, `/api/mouse/arm` accepts only loopback
   requests.
5. A port to another platform must keep every rule above. Optional automatic arming, for example
   holding a button for 2 s, must still check rule 2.

## 7. Platform output mapping

### 7.1 macOS (Core Graphics)

| Action | API |
| --- | --- |
| Read the pointer position | `CGEventCreate(NULL)` + `CGEventGetLocation` |
| Find displays | `CGGetActiveDisplayList`, `CGDisplayBounds`, `CGMainDisplayID` |
| Move or drag | `CGEventCreateMouseEvent` with `kCGEventMouseMoved` or `kCGEventLeft/RightMouseDragged`. Set `kCGMouseEventDeltaX/Y`. |
| Press or release a button | `kCGEventLeft/RightMouseDown/Up` with `kCGMouseEventClickState` = click count. Middle-click and Back use `kCGEventOtherMouseDown/Up` with button 2 and 3. |
| Escape, Enter, arrows, Cmd+[ | `CGEventCreateKeyboardEvent`; Cmd via `CGEventSetFlags(kCGEventFlagMaskCommand)` |
| Menu at the pointer, front app | `AXUIElementCopyElementAtPosition` on the system-wide element, walking `AXParent` for `AXMenu`; `AXFocusedApplication` → `AXTitle`. Needs `AXIsProcessTrusted`. |
| Open the console | AppleScript raises an existing console tab in Chrome or Safari; otherwise `open <url>/mouse` |
| Scroll | `CGEventCreateScrollWheelEvent2(..., kCGScrollEventUnitPixel, 2, vertical, horizontal, 0)` |
| Post an event | `CGEventPost(kCGHIDEventTap, event)` |
| Check permission | `CGPreflightPostEventAccess`. Use `CGRequestPostEventAccess` to prompt for access. |

**Permissions.** macOS needs Accessibility permission to post events. The camera needs Camera
permission and an `NSCameraUsageDescription` entry. Both permissions belong to the *launching app
bundle*. A distributed app must have a stable code signature, or macOS may drop the permissions
after updates.

### 7.2 Windows (planned)

| Action | API |
| --- | --- |
| Read the pointer position | `GetCursorPos` |
| Find displays | `EnumDisplayMonitors` + `GetMonitorInfo`. The virtual desktop uses `SM_XVIRTUALSCREEN` and related metrics. |
| Move or drag | `SendInput` with `MOUSEEVENTF_MOVE \| MOUSEEVENTF_ABSOLUTE \| MOUSEEVENTF_VIRTUALDESK`. Coordinates are normalised to 0–65535. Drag is a move while the button is down. |
| Press or release a button | `MOUSEEVENTF_LEFTDOWN/LEFTUP/RIGHTDOWN/RIGHTUP`. Windows derives double-clicks from timing, so the app does not send a click count. |
| Scroll | `MOUSEEVENTF_WHEEL` / `MOUSEEVENTF_HWHEEL`. Accumulate pixels and convert them to `WHEEL_DELTA` (120) units. Send partial deltas only if smooth scrolling is wanted. Horizontal sign: positive means right. |
| Middle-click, Back | `MOUSEEVENTF_MIDDLEDOWN/UP`; `MOUSEEVENTF_XDOWN/XUP` with `XBUTTON1` (Back works in nearly every Windows app, so no fallback list is needed) |
| Menu at the pointer | UI Automation `ElementFromPoint`, checking for `ControlType.Menu`/`MenuItem` up the parent chain |

**Platform notes:**

- The process must be **per-monitor DPI aware (v2)**. Without that setting, coordinates are scaled
  and jumps land in the wrong place.
- Windows needs no special permission for `SendInput`. User Interface Privilege Isolation (UIPI) blocks
  input to elevated windows unless GestureGame also runs elevated, or runs as a signed `uiAccess`
  app installed in Program Files.
- Games that read raw input may ignore absolute moves. A relative `MOUSEEVENTF_MOVE` without
  `ABSOLUTE` may be needed in a game mode.
- Users must allow camera access for desktop apps in Settings > Privacy & security > Camera.

## 8. Defaults and settings

| Setting | Default | Environment variable in the prototype |
| --- | --- | --- |
| Controller enabled | off | `GESTURE_CONTROLLER_ENABLED` |
| Controller transport | `usb` | `GESTURE_CONTROLLER_TRANSPORT` (`usb` or `ble`) |
| Controller port | auto (VID `0x303A`) | `GESTURE_CONTROLLER_PORT` |
| Bluetooth controller name | first found | `GESTURE_CONTROLLER_BLE_NAME` |
| Controller timeout | 250 ms | `GESTURE_CONTROLLER_TIMEOUT_MS` |
| Mouse output enabled | off | `GESTURE_MOUSE_ENABLED` |
| Axis X / Y | `+x` / `+y` | `GESTURE_MOUSE_AXIS_X` / `GESTURE_MOUSE_AXIS_Y` |
| Yaw axis | `-z` (`off` ignores it) | `GESTURE_MOUSE_AXIS_YAW` |
| Translation gain | `3000` pt/m (`0` off) | `GESTURE_MOUSE_TRANSLATE_GAIN` |
| Gain multiplier | 1.0 | `GESTURE_MOUSE_GAIN` |
| Head mode | `clutch` | `GESTURE_MOUSE_HEAD_MODE` (`clutch` or `off`; `warp` is accepted as `clutch`) |

The remaining constants in §5 are fixed in `MouseSettings`. A shipped app should keep the same
defaults and may expose them as advanced settings.

## 9. Porting guidance

The product targets both macOS and Windows. A Swift-only app would cover only macOS. These are the
practical options:

| Option | Shared logic | UI | Head pose | Notes |
| --- | --- | --- | --- | --- |
| **A. Shared core in Rust with Tauri tray app** (recommended to evaluate first) | One Rust core implements §3–§6. It uses the `serialport` and `btleplug` crates and has a small output trait for each OS. | Tauri system tray plus the existing HTML Control Center in a webview | ONNX Runtime face-landmark model on both OSes, or Apple Vision on macOS | One codebase. Installers are small. Code signing and notarization are supported on both platforms. |
| **B. Native app per OS** | The core logic is written twice, in Swift and C#. | SwiftUI menu bar app and WinUI or WPF tray app | Apple Vision on macOS. Windows uses ONNX. | Gives the best native feel at roughly twice the work. This spec and the test vectors keep the versions aligned. |
| **C. Packaged Python** | Uses the current code. | rumps/pywebview on macOS and pystray on Windows | MediaPipe | Fastest route. Installers are large, about 400 MB, and the packaging is fragile. |

Whichever option is chosen, the port must pass the conformance cases in the Python tests for frame
decoding, wraparound, stale handling, deadzone, clutches, clamping, click and drag, scroll, button
gestures (`tests/test_button_gestures.py`), menu mode, and gaze-clutch rules. To support this, the project should record real controller and head
sessions to files so that the prototype and a port can be compared using the same input.
