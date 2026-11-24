# GestureGame architecture

## 1. Goal

GestureGame is a local exercise-input platform for games. A player walks or jogs in place, uses
head direction for coarse steering, and presses buttons on an ESP-01S handheld controller. The
system converts those human actions into ordinary controller input without reading game memory,
injecting code into a game, selecting actions automatically, or depending on a particular game.

Diablo II: Resurrected is the first integration profile, not the core architecture. Supporting a new
game should normally require a profile and validation, not changes to camera tracking, button
firmware, or the safety state machine.

## 2. Recommended system shape

Start as a **modular local application**, not a collection of network services. One `gesture-game`
process on the game computer owns session state, receives the ESP-01S input, runs or calls camera
inference, applies safety rules, and drives one virtual input device.

```text
                         LOCAL GAME COMPUTER

 USB camera                                                        Game
     |                                                               ^
     v                                                               |
 Capture -> Perception -> Motion recognition ----+            OS input API
                                                  |                  ^
 ESP-01S -> Wi-Fi -> Handle receiver -------------+-> Intent -> Safety -> Profile -> Output
                                                  |                  |
 Keyboard/UI emergency controls -----------------+                  |
                                                                     |
                              Control Center <--- State/diagnostics -+
                              Calibration
                              Session metrics
```

The optional inference worker remains a replaceable optimization. It may compute landmarks on
another local machine, but it must return observations only. The game computer remains the owner
of safety, current control state, and output.

### Why one local application first

- It minimizes latency and clock synchronization problems.
- Camera loss, handle loss, disarm, and application shutdown share one safety authority.
- The dashboard can explain exactly why an output is active or neutral.
- Installation and debugging are simpler for the first end-to-end prototype.
- Components can still be separated later because their interfaces are explicit.

Do not create a separate ESP tray application for the prototype. Add the UDP receiver to the
existing FastAPI application lifecycle. A separate host service is justified later only if it needs to
survive UI restarts, support multiple user sessions, or provide an operating-system-wide device.

## 3. Architectural rule: normalized intent before game mapping

The middle of the system must not know that button 0 means a Diablo skill or that forward movement
uses a particular virtual key. It publishes a game-independent `PlayerIntent`:

```text
PlayerIntent
  movement:
    active: true/false
    x: -1.0 .. 1.0
    y: -1.0 .. 1.0
    intensity: 0.0 .. 1.0
  actions:
    primary, secondary, action_3, action_4, interact, modifier
  controls:
    clutch, pause, emergency_stop
  quality:
    body, head, handle = OK | DEGRADED | LOST
```

A `GameProfile` maps that intent to a `VirtualDeviceState`. Examples:

- Diablo II profile: movement vector -> left analog stick; actions -> controller buttons.
- Another controller-native game: same intent, different button layout and dead zones.
- Keyboard/mouse game: movement -> keys and actions -> keys/buttons, if this is usable and allowed.
- Diagnostics profile: no OS input; display the proposed virtual state in the dashboard.

This boundary is what makes the project reusable. Game-specific behavior must not leak backward
into perception, motion recognition, or ESP-01S firmware.

## 4. Layers and responsibilities

| Layer | Responsibility | Must not do |
| --- | --- | --- |
| Device adapters | Camera capture, ESP-01S UDP, optional physical controls | Decide game mappings |
| Perception | Body and face landmarks, confidence, timestamps | Emit game input |
| Recognition | Walking state, cadence, steps, calibrated heading | Know the target game |
| Intent | Convert recognized human activity into normalized movement/actions | Install or call OS drivers |
| Safety supervisor | Arm/disarm, timeouts, stale input, neutralization | Infer gameplay context from the screen |
| Game profile | Map normalized intent to virtual axes/buttons/keys | Read camera frames or network packets |
| Output adapter | Commit one complete virtual-device snapshot to the OS | Invent actions or repeat macros |
| Experience | Setup, calibration, diagnostics, sessions, mappings | Bypass safety policy |
| Telemetry | Local metrics, logs, replay fixtures | Record raw video by default |

Dependencies point inward toward data contracts and pure policy. Hardware and operating-system
code stay at the edges so they can be replaced.

## 5. Runtime components

### 5.1 Control Center

Extend the existing FastAPI service and browser UI. It should provide:

- Hardware check for camera, inference backend, ESP-01S, and output adapter.
- Camera framing and player calibration.
- Live body, head, walking, handle, safety, and proposed-output state.
- Game profile selection and editable button mapping.
- Explicit **Arm**, **Pause**, **Disarm**, **Recalibrate**, and **End session** controls.
- Diagnostics-only mode as the default until the output adapter passes tests.
- Local session summary and opt-in recordings.

The browser is a control surface, not the real-time authority. Closing or refreshing it must not
leave controls latched. The Python service owns all timers and safety state.

### 5.2 Camera capture and perception

The capture adapter publishes only the newest frame plus a frame sequence and host monotonic
timestamp. Inference may run locally or through the existing loopback/SSH-tunneled worker.

Perception publishes observations, not intent:

- Body landmarks and visibility.
- Face/head pose and confidence.
- Frame/inference age and backend health.
- Multiple-person or ambiguous-person condition.

Backpressure policy: drop old frames and process the freshest one. A game controller benefits from
recent state, not from eventually processing every captured frame.

### 5.3 Motion and head recognition

Recognition should be deterministic code over timestamped observations:

- Walking state: `UNKNOWN`, `STOPPED`, `STARTING`, `WALKING`, `STOPPING`.
- Step events, cadence, and optional intensity.
- Relative calibrated yaw/pitch and normalized steering vector.
- Direction modes: continuous heading, direction lock, or manual override.

Recognition must be replayable from recorded landmark fixtures. Model inference and recognition
thresholds should be testable independently.

### 5.4 ESP-01S handle input

The ESP-01S scans the five buttons and sends authenticated full-state UDP snapshots. It does not
contain mappings, macros, or game names. The host receiver validates device, boot session,
sequence, authentication, and freshness.

The detailed protocol and fail-safe are defined in
[`button-handler/docs/ESP01S_INPUT_INTEGRATION.md`](../button-handler/docs/ESP01S_INPUT_INTEGRATION.md).
Important system rules are:

- State change sends immediately; unchanged state sends at 20 Hz.
- Host uses monotonic receive time and releases buttons after 250 ms without a valid report.
- Duplicate, old, malformed, or unauthorized packets do not refresh the watchdog.
- A controller restart begins a new session and cannot inherit a held button.
- Handle failure releases handle actions without hiding camera diagnostics.

### 5.5 Intent fusion

Fusion publishes one immutable snapshot on a fixed cadence, initially 60 Hz:

```text
movement.x = calibrated_heading.x * walk_gate * configured_intensity
movement.y = calibrated_heading.y * walk_gate * configured_intensity
actions    = current_debounced_handle_actions
```

It must consume the latest complete state of each input source. It must not process button clicks as
an unreliable queue of deltas. A held physical button remains a held semantic action until released
or timed out.

Recommended independence:

- Body lost or walking stopped -> neutral movement.
- Head lost -> neutral movement by default; optional direction hold only after safety testing.
- Handle lost -> release handle actions.
- Global disarm, emergency stop, app exit, or output error -> neutral everything.

### 5.6 Safety supervisor

Safety wraps intent before any game mapping. It is the only component permitted to authorize
non-neutral output.

| State | Entry condition | Allowed output |
| --- | --- | --- |
| `NOT_READY` | Missing calibration, profile, or required hardware | Neutral |
| `READY` | Valid sources and profile; user has not armed | Neutral |
| `ARMED_IDLE` | Explicitly armed; player not walking | Intentional handle actions only |
| `ACTIVE` | Armed; valid walking and heading | Movement plus handle actions |
| `PAUSED` | User pause/clutch or manual menu mode | Neutral movement; profile decides whether UI buttons pass |
| `DEGRADED` | Optional source lost but safe operation remains | Only independently valid controls |
| `FAULT` | Required source stale, output error, or invariant failure | Neutral; explicit recovery |
| `EMERGENCY_STOP` | Emergency control activated | Neutral everything; explicit reset and re-arm |

Arming must require a user action. Recovery from a fault must not resume a previously held movement
automatically. The player returns to a neutral physical state, clears the fault, and arms again.

The output loop publishes complete snapshots, not only changes, and tries to write a final neutral
snapshot during normal shutdown. The watchdog is still necessary because a process can crash
before cleanup runs.

### 5.7 Game profiles

A profile describes capabilities and mappings; it contains no executable automation. Keep profiles
as validated YAML or JSON with a versioned schema:

```yaml
schema_version: 1
id: d2r_controller
display_name: Diablo II Resurrected - Controller
output:
  kind: virtual_gamepad
  layout: xbox
movement:
  source: left_stick
  mode: step_gated_heading
  magnitude: 0.85
  deadzone: 0.12
actions:
  primary: x
  secondary: y
  action_3: b
  action_4: right_trigger
  interact: a
controls:
  clutch: left_bumper
safety:
  allow_actions_while_stationary: true
  pass_actions_while_paused: false
  require_body: true
  require_head_for_movement: true
```

The exact Diablo II mapping above is illustrative and must be selected during hands-on testing.
Character build and player preference can change action mappings without changing the base game
profile.

Each new game profile needs a capability review:

1. Does the game support a controller and analog movement?
2. Can controller input coexist with the menus and UI the player needs?
3. Does the game switch awkwardly between controller and keyboard/mouse modes?
4. Can the player stop, interact, navigate inventory, and recover from death without unsafe motion?
5. Are there game or platform rules affecting custom input or online use?
6. Does the profile preserve one physical human action per game action, without macro chains?

Classify profiles as `experimental`, `validated-offline`, or `validated`. Never imply universal game
compatibility from the existence of a mapping file.

### 5.8 Output adapters

Use one output adapter at a time:

```text
OutputPort
  open()
  write(VirtualDeviceState)
  neutralize()
  health()
  close()
```

Initial adapters:

- `diagnostic`: dashboard only; no OS input.
- `virtual_gamepad`: standard controller state for controller-native games.
- `keyboard_mouse`: optional later for games without controller support.

The virtual-gamepad driver/library is an implementation detail and replaceable dependency. Test it
early on the actual Windows game computer. Do not let driver-specific button names enter the
normalized intent layer.

Avoid sending both a real controller and the merged virtual controller to the game at the same time.
The application should be the one owner of the final device state, or the design must explicitly
prove that duplicate devices do not cause double input.

## 6. State and data contracts

Keep four state types separate:

1. `ObservationState`: camera/model facts such as landmarks and head pose.
2. `DeviceState`: ESP-01S buttons, camera health, output health.
3. `PlayerIntent`: game-independent movement and semantic actions.
4. `VirtualDeviceState`: final axes/buttons/keys for the selected output adapter.

Every live snapshot should include:

- Schema version.
- Monotonic production time.
- Source sequence or revision.
- Validity/freshness status.
- Confidence where meaningful.
- Reason when neutralized or degraded.

Do not use wall-clock time for watchdogs or latency calculations. Wall time is useful only for
human-readable session records.

Prefer immutable snapshots between stages. A single owner updates each subsystem state; readers
receive a copy. This avoids output code observing half-updated axes and buttons.

## 7. Proposed repository evolution

Keep the existing modules working and migrate incrementally:

```text
src/gesture_game/
  app.py                    FastAPI composition and lifecycle
  config.py                 environment and local paths
  state.py                  current diagnostic state during migration
  capture/
    camera.py               camera port and platform adapters
  perception/
    pose.py
    face.py
    remote_worker.py
  recognition/
    walking.py
    heading.py
  calibration/
    player_profile.py
  handle/
    protocol.py
    receiver.py
  control/
    contracts.py            Observation, Intent, VirtualDevice snapshots
    fusion.py
    safety.py
    loop.py                  fixed-rate authoritative output loop
  games/
    profiles.py             schema, loading, validation
  output/
    base.py
    diagnostic.py
    virtual_gamepad.py
    keyboard_mouse.py
  sessions/
    metrics.py
    recording.py
  static/                    Control Center UI

config/
  game_profiles/
    d2r.yaml
  players/                   local calibration, ignored by source control

tests/
  unit/                      pure recognition, fusion, safety, profile tests
  replay/                    landmark and packet fixtures
  integration/               app lifecycle and simulated devices
  hardware/                  opt-in camera/ESP/output checks
```

Do not perform a large directory rewrite before the next working vertical slice. Add the contracts,
handle receiver, and safety/output loop first; extract the current tracker afterward when tests make
the boundaries safe to change.

## 8. Deployment architecture

### Recommended production-like setup

- Windows game PC: GestureGame service, camera capture/inference, ESP receiver, UI, profiles,
  safety supervisor, and virtual input adapter.
- USB camera connected directly to that PC.
- ESP-01S and PC on the same trusted private 2.4 GHz network.
- Projector connected as the game display.
- No cloud dependency.

### Development setup

- macOS can run the dashboard, camera work, simulated ESP input, recognition, and replay tests.
- Diagnostics output is the safe default.
- The optional Linux inference worker may be reached only over the existing loopback/SSH tunnel.
- Final output and game behavior must be tested on the target Windows PC.

### Optional split inference

Use a second machine only if measurement proves local inference cannot meet the latency budget.
The remote contract returns timestamped observations. On timeout, the game PC neutralizes movement;
the remote worker never directly emits controller input.

## 9. Configuration ownership

Separate configuration by lifetime and sensitivity:

| Configuration | Examples | Storage |
| --- | --- | --- |
| Application defaults | Ports, timeouts, feature flags | Versioned defaults/environment |
| Game profile | Mappings, output kind, movement policy | Versioned profile files |
| Player calibration | Neutral pose, head range, step thresholds | Local per-player file |
| Device pairing | ESP device ID and authentication key | Local protected file |
| Session state | Armed state, counters, current health | Memory only |

Never persist armed state or held buttons across restarts. Do not commit player calibration, pairing
keys, recordings, or raw session data.

## 10. Reliability, privacy, and game boundaries

- Local processing and no raw video retention remain the defaults.
- Logs record transitions, quality, latency, and semantic button masks; no secrets.
- Network packets are authenticated before affecting freshness or state.
- Every source has a freshness deadline and an explicit neutral fallback.
- The game process is a black box: no memory reads, DLL injection, screen-driven decision making,
  anti-cheat bypass, or automatic action selection.
- A profile maps a current human action; it does not encode combos, farming, navigation, or timed
  sequences.
- Start validation with the OS controller tester and offline/single-player gameplay. Review each
  game's current rules before online use or compatibility claims.
- Provide a keyboard emergency stop in addition to any handle control, because the handle itself can
  disconnect.

## 11. Testing strategy

### Pure unit tests

- Walking and heading state machines using timestamped fixtures.
- Fusion of every movement/quality combination.
- Safety transition table and neutralization reasons.
- Profile schema, invalid mappings, and capability checks.
- ESP packet parsing, session changes, sequence wraparound, and timeout.

### Replay tests

- Camera landmark sessions without requiring a live camera.
- ESP packet captures with loss, jitter, duplication, and reconnect.
- Golden `PlayerIntent` and `VirtualDeviceState` sequences.

### Integration tests

- FastAPI lifecycle starts/stops receiver and output cleanly.
- UI/API reflects the same authoritative state used by output.
- Camera or handle loss affects only the allowed subsystem, while global faults neutralize all.
- Application shutdown and output failure produce neutral state.

### Hardware/game acceptance

- Camera framing, lighting, latency, and tracking-loss tests.
- ESP power cycle, range, battery, and simultaneous-button tests.
- Virtual device tested in the operating system before the game.
- Per-game checklist: movement, stationary combat, interaction, menus, focus loss, controller loss,
  player death/restart, and a supervised 20-minute session.

## 12. Delivery sequence

### Milestone A - authoritative diagnostic state

Create versioned contracts for observations, devices, intent, and proposed output. Show them in the
dashboard with no operating-system input.

### Milestone B - ESP-01S vertical slice

Add the simulated UDP sender, receiver, button display, device pairing, and 250 ms stale release.
Then connect breadboard hardware.

### Milestone C - movement intent

Implement walking recognition, calibrated heading, fusion, and the safety state machine. Validate
with replay and live diagnostics.

### Milestone D - diagnostic game profiles

Load a D2R profile and at least one deliberately different sample profile. Display the exact virtual
controller state each would produce. This proves game separation before installing a driver.

### Milestone E - Windows output adapter

Implement the replaceable virtual-gamepad port, verify neutralization in the OS controller tester,
and test process/focus/device failure.

### Milestone F - D2R offline profile validation

Tune mappings and movement policy through supervised offline play. Record profile version, game
version, device versions, latency, faults, and usability findings.

### Milestone G - second-game proof

Add a second controller-native game with meaningfully different mappings. If this requires changes
to perception or ESP firmware, revisit the abstraction: normally only the profile and its acceptance
tests should change.

## 13. Decisions to make next

1. Confirm the target Windows PC for driver and game testing.
2. Choose whether walking is binary magnitude first or cadence-scaled; binary is recommended for
   the first reliable profile.
3. Choose the default steering mode: continuous heading or direction lock. Implement both behind
   one intent interface, but validate one first.
4. Decide which handle action is the clutch/pause and how emergency stop is triggered independently.
5. Select the first second game for the portability test; prefer another game with native controller
   and analog movement support.

The next implementation step should be Milestone A plus the simulated part of Milestone B. It
creates the contracts and safety foundation needed by every game while avoiding early dependence
on ESP hardware or a Windows virtual-device driver.

