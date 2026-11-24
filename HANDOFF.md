# GestureGame project handoff

Branch `controller-only`, updated November 24, 2026.

This branch keeps only the handheld controller mouse: wrist rotation moves the macOS pointer,
the thumb button toggles movement on and off, and it runs headless from a terminal. Camera
tracking, gaze, the Control Center website, the Forward Run Lab, the ESP-01S handle receiver and
hand-translation (linear acceleration) pointing were removed here; they remain on `main`.

| Workstream | Current state | Handoff |
| --- | --- | --- |
| Controller mouse | `uv run gesture-game`; see the [README](README.md). | [README](README.md) |
| Controller firmware and enclosure | Firmware sketches and CAD in `button-handler/`. | [Controller docs](button-handler/docs/README.md) |
| Design documentation | Architecture notes and the V1 design package in `docs/` (they describe the full camera + gaze system on `main`). | [Documentation handoff](docs/HANDOFF-DOCUMENTATION.md) |
