# GestureGame project handoff

Branch `controller-only`, updated November 24, 2026.

This branch keeps only the handheld controller mouse: wrist rotation moves the macOS pointer,
the thumb button toggles movement on and off, and a small local page at http://127.0.0.1:8000
arms it. Camera tracking, gaze, the full Control Center, the Forward Run Lab, the ESP-01S handle receiver and
hand-translation (linear acceleration) pointing were removed here; they remain on `main`.

| Workstream | Current state | Handoff |
| --- | --- | --- |
| Controller mouse | `uv run gesture-game`, then Arm at http://127.0.0.1:8000; see the [README](README.md). | [README](README.md) |
| Mouse firmware (no program) | `button-handler/firmware/XIAO_ESP32S3_Mouse` (v3): the controller is a USB / Bluetooth mouse by itself with all the Mac app's features; settings page `button-handler/web/mouse-settings.html` (Chrome, Web Serial), generated from the app's page by `scripts/build-mouse-page.py`. Logic tested in simulation (`test/run.sh`) and the page end to end against the simulated firmware; not yet on hardware. | [Mouse firmware](button-handler/firmware/XIAO_ESP32S3_Mouse/README.md) |
| Controller firmware and enclosure | Firmware sketches and CAD in `button-handler/`. | [Controller docs](button-handler/docs/README.md) |
| Design documentation | Architecture notes and the V1 design package in `docs/` (they describe the full camera + gaze system on `main`). | [Documentation handoff](docs/HANDOFF-DOCUMENTATION.md) |
