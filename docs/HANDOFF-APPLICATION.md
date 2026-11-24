# GestureGame application handoff

[Project handoff](../HANDOFF.md) · November 20, 2026

The FastAPI host captures a USB camera, runs body and optional face tracking, serves the Control Center and Forward Run Lab, and owns the receiver and OS input lifecycles. The browser runs gesture matching, step detection, and aiming. An optional Ubuntu worker can run inference over an SSH tunnel.

## Implemented behavior

- **Control Center (`/`)** is a React and TypeScript app in [`web/`](../web/). Vite builds it into `src/gesture_game/static/app/`. It has a setup checklist (Overview) and separate pages for Camera & tracking, Controller, Mouse & gaze, Keyboard output, and Body gestures. A status bar is always visible and includes **Disarm all**. The `/calibrate` route runs the full-screen gaze calibration. **Gesture Studio** (`/studio`) still uses the original page, unchanged. It teaches Still and four directions, checks example consistency, validates with fresh attempts, and stores profiles in the browser. It can also save local video and frame timestamps. [Control Center source](../web/src/), [Gesture Studio](../src/gesture_game/static/studio.html), [gesture matcher](../src/gesture_game/static/gestures.mjs), [recording code](../src/gesture_game/recording.py)
- **Forward Run Lab (`/game`)** calibrates a still stance, then uses alternating ankle lifts to start forward movement. Stopping or losing tracking releases movement. When face tracking is enabled, calibrated head yaw steers the runner. The Run Lab has its own calibration and step detector. [Game page](../src/gesture_game/static/game.html), [game logic](../src/gesture_game/static/game.mjs), [motion and steering](../src/gesture_game/static/motion.mjs)
- **Aiming** uses head direction for the reticle and switches to relative wrist rotation while the BLE aim button is held. Release or disconnection returns control to head aim. The head-only macOS pointer test supports Esc, focus loss, and head-tracking loss as stop conditions. [Aiming](../src/gesture_game/static/aim.mjs), [BLE client](../src/gesture_game/static/ble_handle.mjs), [macOS pointer output](../src/gesture_game/pointer_output.py)
- **Controller mouse** reads the XIAO ESP32S3 controller over USB serial at 200 Hz. When it is armed, two clutch buttons decide what moves the macOS pointer: holding button 1 (GAZE) glides the pointer to where the user looks and follows the gaze, and holding button 2 (MOVE) lets wrist gyro motion move it with an acceleration curve. With neither held, the pointer stays still. Button 3 is the left button; button 4 right-clicks on a tap and scrolls when held while the wrist turns. Holding buttons 1 + 4, signal loss, or Disarm releases buttons and disarms. The clutch scheme replaced automatic head jumps on November 20 and still needs a hands-on check. Accessibility permission and `GESTURE_MOUSE_ENABLED=true` are required. Unit tests cover the fusion logic. The live service was checked with the real controller up to the Accessibility gate. The user confirmed that pointer direction, speed, and head jumps felt right. Head jumps cover all displays. The [gaze calibration page](../web/src/pages/Calibrate.tsx) fits a model from head pose and iris position using five dots per screen and reports validation accuracy. Unit tests cover the gaze model and calibration logic. A real-camera calibration on the three-display setup still needs testing. [Controller receiver](../src/gesture_game/controller.py), [mouse fusion](../src/gesture_game/mouse_control.py), [Core Graphics output](../src/gesture_game/mouse_output.py), [usage](../README.md#control-the-macos-mouse-with-the-controller-and-head), [specification](CONTROLLER_MOUSE_SPEC.md)
- **Keyboard output** is opt-in on macOS. The default mapping uses `W` for forward and ESP-01S buttons for `1`, `2`, and `3`. The host supervises arming and releases keys when the corresponding gesture, page, or handle input expires. Pause, disarm, and shutdown release held keys. [Keyboard output](../src/gesture_game/keyboard_output.py), [handle receiver](../src/gesture_game/handle.py)

## File locations

| Area | Location |
| --- | --- |
| App entry point, API, and defaults | [app.py](../src/gesture_game/app.py), [config.py](../src/gesture_game/config.py), [.env.example](../.env.example) |
| Camera and perception | [cameras.py](../src/gesture_game/cameras.py), [mac_capture.py](../src/gesture_game/mac_capture.py), [tracker.py](../src/gesture_game/tracker.py), [head_pose.py](../src/gesture_game/head_pose.py) |
| Optional Ubuntu inference | [worker.py](../src/gesture_game/worker.py), [run-worker.sh](../scripts/run-worker.sh), [Ubuntu setup](../README.md#optional-ubuntu-worker) |
| Local recordings and recovered profile | [`data/`](../data/), which contains `gesture-profile-recovered.json` |
| Diagnostics and replay | [tests](../tests/), [UDP simulator](../scripts/simulate-handle.py), [gesture data analysis](../scripts/analyze-gesture-data.mjs) |

## Run and verify

From the project root, connect the camera and grant macOS camera permission. Run the following, then open the [Control Center](http://127.0.0.1:8000/) or the [Run Lab](http://127.0.0.1:8000/game). See the [README](../README.md) for enabling the ESP-01S receiver and arming real keys.

```bash
uv sync --extra worker --extra dev
GESTURE_FACE_TRACKING=true uv run --extra worker gesture-game
```

The November 20 checks passed with 28 Python tests, three Node test scripts, and Ruff. Pytest reported one Starlette TestClient deprecation warning. Remaining acceptance work includes measuring stop and restart behavior at play distance, checking the head mouse on the Mac desktop, and exercising the BLE handoff while walking with the physical handle. The Windows virtual gamepad and Diablo II profile validation are still planned. [Architecture and delivery sequence](ARCHITECTURE.md#12-delivery-sequence)
