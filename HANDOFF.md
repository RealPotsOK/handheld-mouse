# GestureGame project handoff

Updated November 20, 2026. Workspace `/Users/jerryca/Projects/Core Projects/GestureGame`.

GestureGame is an exercise-input prototype for games. It uses a camera to detect steps and head direction, and a handheld controller for buttons and wrist aiming. The Mac hosts a browser dashboard and a local test game. The broader design aims to map those inputs to different games through reusable profiles.

| Workstream | Current state | Handoff |
| --- | --- | --- |
| Tracking and game controls | The Control Center and Forward Run Lab implement camera tracking, gesture enrollment, movement, aiming, and opt-in macOS input. | [Application handoff](docs/HANDOFF-APPLICATION.md) |
| Controller firmware and enclosure | The ESP-01S three-button bench test worked. The UDP integration and ESP32 BLE sketches are present. The latest sculpted grip is available as a FreeCAD model. | [Controller handoff](button-handler/HANDOFF.md) |
| Controller and head-mouse specification | The language-neutral contract for the controller frame protocol, pointer fusion, safety rules, and macOS and Windows output. Future native or cross-platform apps must follow it. | [Specification](docs/CONTROLLER_MOUSE_SPEC.md) |
| Architecture and design documentation | The architecture notes and eight-document V1 design and disclosure package are in `docs/`. | [Documentation handoff](docs/HANDOFF-DOCUMENTATION.md) |

For a local demo, follow the [setup instructions](README.md#desktop) and open [Control Center](http://127.0.0.1:8000/) or [Forward Run Lab](http://127.0.0.1:8000/game). The default configuration supports diagnostics without emitting OS keyboard events. On November 20, 28 Python tests, all three JavaScript test scripts, and Ruff checks for `src`, `tests`, and `scripts` passed. The app and controller handoffs record the remaining physical checks.
