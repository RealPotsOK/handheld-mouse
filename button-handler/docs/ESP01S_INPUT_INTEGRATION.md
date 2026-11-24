# ESP-01S input integration

## Recommendation

The ESP-01S should be treated as a small network input device. It reads and debounces the
physical buttons, then sends complete button-state snapshots over Wi-Fi. A local host process
receives those snapshots, checks that they are fresh and valid, and merges them with camera and
head-tracking state.

For the first prototype, **do not build a separate desktop application**. Extend the existing
`gesture-game` Python service with an ESP-01S receiver. It already runs locally, owns the tracking
state, and exposes the control-center UI. A separate tray app would add another process, another
IPC boundary, and another failure mode without helping the prototype.

The local receiver is necessary unless the target game can directly understand this custom
network protocol. An ESP-01S cannot present itself as a USB or Bluetooth gamepad: it has Wi-Fi,
but no native USB device interface or Bluetooth LE. Something on the game computer must therefore
translate Wi-Fi packets into application state and, eventually, game input.

## Recommended data flow

```text
5 switches -> PCF8574 -> ESP-01S -> Wi-Fi/UDP -> gesture-game host service
                                                      |-> diagnostics UI
camera/head tracking -------------------------------->|-> unified control state
                                                      `-> virtual gamepad adapter (later phase)
```

Keep one owner for the final control state. The ESP-01S owns only its five physical button
readings. The host owns freshness, device authorization, mappings, arming/disarming, and all
virtual gamepad output.

Run the receiver on the computer that runs the game. The current project is developed on macOS,
but the detailed controller plan targets a Windows game PC. Relaying button input through the Mac
to Windows is possible, but is not recommended for normal play because it adds latency and a
second network/process failure path. The Python receiver should remain portable; only the eventual
virtual-gamepad adapter needs to be platform-specific.

## Responsibilities

### ESP-01S firmware

- Initialize the PCF8574 with P0-P4 as released/high inputs.
- Read all button bits every 5-10 ms.
- Debounce press and release for roughly 10-20 ms, then tune using the real switches.
- Send immediately whenever the debounced state changes.
- Send a full-state heartbeat every 50 ms, even when nothing changes.
- Increment a 32-bit sequence number for every report.
- Start and recover with every button reported as released until a valid scan is available.
- Reconnect to Wi-Fi with bounded retries; never replay a queue of old button events.
- Keep game mappings and macros out of firmware.

### Local `gesture-game` service

- Listen for UDP reports on a configurable interface and port.
- Decode and validate the protocol version, device ID, session ID, sequence, and button mask.
- Accept only the configured/paired controller.
- Store button state, packet age, link status, sequence gaps, and optional RSSI/battery telemetry.
- Release all five buttons when no valid fresh report is received for 250 ms.
- Ignore duplicate or older packets without extending the freshness deadline.
- Expose controller state in `/api/state` and the control-center UI.
- Provide a master **DISARM** state that forces every output neutral.
- Merge buttons with movement only in a single output layer.
- On shutdown, focus loss, or output-adapter failure, neutralize virtual controls.

## Transport choice

Use **UDP unicast** for the first real-time implementation. Each packet is a replaceable snapshot,
so losing one is harmless when the next heartbeat arrives. UDP also keeps the ESP firmware and
host receiver small.

Do not use HTTP requests for every button scan: request setup, retries, and connection behavior add
unnecessary delay and complexity. MQTT can be useful for general IoT telemetry, but a broker is
an unnecessary dependency for one local controller. A WebSocket is reasonable later if reliable
two-way configuration becomes important, but it should not replace the host watchdog.

Configure the host address in the device during provisioning for the prototype. Add discovery
only after the direct connection is reliable. UDP broadcast is convenient for discovery but should
not be used for gameplay reports on a shared LAN.

## Wire protocol

JSON is useful during breadboard development because it is easy to inspect:

```json
{
  "v": 1,
  "device": "handle-01",
  "session": 3918271,
  "seq": 1041,
  "uptime_ms": 12455,
  "buttons": 19,
  "rssi": -57
}
```

Button bits are complete state, not edge events:

| Bit | Mask | Input |
| ---: | ---: | --- |
| 0 | `0x01` | F1 / little finger |
| 1 | `0x02` | F2 / ring finger |
| 2 | `0x04` | F3 / middle finger |
| 3 | `0x08` | F4 / index finger |
| 4 | `0x10` | T / thumb |

`1` means pressed. Bits 5-7 must be zero in protocol version 1. Limit the datagram size and reject
unknown fields or invalid types at the host boundary. JSON can later be replaced by a compact fixed
binary packet if measurement shows a real latency, bandwidth, or battery benefit; keep the same
logical fields.

`session` is a random boot identifier. It lets the receiver distinguish a newly restarted device
from a delayed packet belonging to the previous boot. Sequence comparison must handle 32-bit
wraparound. `uptime_ms` is diagnostic and must not be used as the host freshness clock; freshness
is measured from the host's monotonic receive time.

## Link and safety state machine

The host should expose these states:

| State | Meaning | Output behavior |
| --- | --- | --- |
| `DISCONNECTED` | No valid device report | All handle buttons released |
| `CONNECTING` | Valid device seen, not yet accepted/stable | All handle buttons released |
| `ACTIVE` | Paired device is sending valid fresh reports | Use received button mask |
| `STALE` | Last valid report is older than 250 ms | Immediately release all handle buttons |
| `DISARMED` | User or application disabled output | All controls neutral |

Require two or three consecutive valid packets from the configured device before moving from
`CONNECTING` to `ACTIVE`. This prevents one stray datagram from asserting a control. Do not add a
matching delay when entering `STALE`; fail safe immediately at the deadline.

Camera failure and handle failure must be independent:

- Camera stale/lost: neutralize movement, but the UI may still show a healthy handle.
- Handle stale/lost: release the five buttons, but keep camera diagnostics running.
- Global disarm/app exit: neutralize both.

## Pairing and security

For an isolated breadboard test, bind the receiver to the LAN interface and allow one configured
device ID and source address. Before using it on a shared network, add provisioning and packet
authentication:

1. Generate a unique random key per handle; do not hard-code one project-wide key.
2. Store the key in the handle and the local host configuration.
3. Add an authentication tag covering protocol version, device, session, sequence, and buttons.
4. Reject invalid tags before they can update state or reset the watchdog.
5. Do not log secrets or authentication tags.

The implemented version 1 authentication tag is lowercase hexadecimal HMAC-SHA256. Compute it
over UTF-8 JSON containing all packet fields except `auth`, with keys sorted and no whitespace
(`,` and `:` separators). The host simulator in `scripts/simulate-handle.py` is the reference packet
encoder. Keep authentication disabled only for isolated breadboard work.

Wi-Fi WPA protection does not prove which LAN device sent a UDP packet. Authentication avoids an
unrelated local device spoofing button input. Encryption is optional for button bits, but message
authentication is important. Provisioning should occur only while the user deliberately holds a
pairing control or connects a service adapter.

The receiver should bind to a specific private-network interface by default, not every interface.
Its UDP port must not be exposed through the router. If a firewall prompt is required, document
that access is for the private LAN only.

## Configuration to add

Suggested environment-backed settings:

```text
GESTURE_HANDLE_ENABLED=false
GESTURE_HANDLE_BIND_HOST=0.0.0.0
GESTURE_HANDLE_PORT=4210
GESTURE_HANDLE_DEVICE_ID=handle-01
GESTURE_HANDLE_TIMEOUT_MS=250
GESTURE_HANDLE_ACTIVATION_PACKETS=3
GESTURE_HANDLE_KEY_FILE=data/handle-01.key
```

Keep the feature disabled by default until the receiver and watchdog tests exist. Do not put the
secret itself in an environment example committed to source control; reference a local key file.

## Suggested code shape

Add the integration as a small input subsystem rather than mixing socket code into the tracking
pipeline:

```text
src/gesture_game/
  handle_protocol.py   packet model, validation, authentication, sequence ordering
  handle_receiver.py   asyncio UDP endpoint, pairing filter, watchdog
  control_state.py     camera + head + handle state merged under DISARM policy
  gamepad/             platform adapters, added only after diagnostics are reliable
```

The FastAPI application lifespan should start and stop the UDP endpoint next to the existing
tracking pipeline. `TrackingState` may initially gain a nested `handle` object for UI/API
visibility; the eventual final output state should live in a separate `ControlState`, so camera
diagnostics are not confused with game-output decisions.

Do not create the virtual gamepad output in the UDP callback. The callback should only validate
and publish state. A separate output loop can consume the latest complete control snapshot, apply
arming and mapping rules, and guarantee a final neutral report during shutdown.

## Implementation phases

### Phase 1 - receiver simulator and diagnostics

- Define the JSON packet model and sequence/session rules.
- Build the async UDP receiver and 250 ms watchdog.
- Add `/api/state` handle diagnostics and UI indicators.
- Write a small development sender that can simulate presses, loss, reorder, duplicates, and a
  device restart.
- Unit-test invalid packets and integration-test stale release before connecting hardware.

Exit criterion: simulated held buttons always release within 250 ms of stopped traffic, and old or
unauthorized packets cannot revive them.

### Phase 2 - ESP-01S bench hardware

- Wire the ESP-01S, PCF8574, and five pushbuttons on the bench.
- Verify GPIO0/GPIO2 boot behavior through at least 50 normal and held-button power cycles.
- Measure scan-to-host latency, packet loss, reconnect behavior, and Wi-Fi current spikes.
- Keep JSON and manual host configuration while debugging.

Exit criterion: all simultaneous button combinations arrive correctly, device restart is detected,
and power removal produces a host-side stale release.

### Phase 3 - authenticated input and provisioning

- Add per-device key provisioning and authenticated packets.
- Add explicit pairing/re-pairing and a visible device identity in the UI.
- Store configuration with restrictive local file permissions.
- Decide whether measured battery/runtime results justify a compact binary protocol.

### Phase 4 - game output

- Introduce one platform-specific virtual-gamepad adapter on the actual game PC.
- Add user-editable button mapping and a visible armed/disarmed control.
- Test app exit, crash recovery, game focus changes, Wi-Fi loss, camera loss, and controller power
  loss.
- Start with offline/single-player testing and no macros or automatic repeated actions.

## Tests that should block release

- Every one of the 32 possible five-button combinations is decoded correctly.
- Duplicate, reordered, malformed, oversized, wrong-device, and wrong-session packets are ignored.
- Sequence wraparound does not disconnect a healthy device or accept old packets.
- A held button releases no later than 250 ms after traffic stops.
- A new device boot cannot inherit held state from its previous session.
- Receiver/app shutdown produces a neutral output report.
- Camera loss affects movement only; handle loss affects handle buttons only.
- Reconnect never generates synthetic taps or replays prior states.
- Network input cannot activate output while globally disarmed.

## Decisions to make before implementation

1. Which computer runs the game and receiver in the first end-to-end test: macOS or Windows?
2. Is the first milestone diagnostics-only, or must it emit a virtual gamepad immediately?
3. How will the handle learn Wi-Fi credentials, host address, device ID, and key: compile-time setup,
   serial provisioning, or a temporary setup access point?
4. Is one controller sufficient, or should the protocol and UI support multiple handles later?

The recommended first milestone is diagnostics-only on the current host service. Prove packet
validation, state display, and fail-safe release before selecting or installing a virtual-gamepad
driver. This separates network/hardware faults from OS input-driver faults and makes the bench
prototype much easier to debug.

## Current implementation status

The repository now contains the host-side version 1 receiver, lifecycle integration, dashboard
diagnostics, watchdog, optional HMAC authentication, tests, and a UDP simulator. The receiver is
disabled by default. Enable it with `GESTURE_HANDLE_ENABLED=true`, then run:

```bash
uv run python scripts/simulate-handle.py --buttons 0x11 --duration 5
```

Firmware and virtual-gamepad output are not yet implemented. The simulator's encoded datagrams and
the tests in `tests/test_handle.py` define the packet behavior the ESP-01S firmware should match.
