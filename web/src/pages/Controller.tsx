import {fixed, send, useAction, useLive} from "../api";
import {Badge, Card, Keys, Message, Metric, PageHead, linkTone} from "../components/ui";

const vector = (values: number[] | null | undefined, digits: number) =>
  values ? values.map(value => `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`).join("  ") : "—";

const WIRING: [string, string][] = [
  ["GY-521 VCC / GND / AD0", "3V3 / GND / GND"],
  ["GY-521 SDA / SCL", "D4 / D5"],
  ["Top button · teach (double-click)", "D10"],
  ["Thumb button · MOVE", "D9"],
  ["Index finger · LEFT", "D0"],
  ["Middle finger · RIGHT", "D8"],
  ["Ring finger · SCROLL", "D7"],
  ["Antenna", "U.FL socket (required for Bluetooth)"],
  ["3.7 V LiPo battery", "BAT+ / BAT− pads underneath"],
];

export default function Controller() {
  const {input} = useLive();
  const {run, busy, error} = useAction();
  const controller = input?.controller;
  const handle = input?.handle;
  return (
    <>
      <PageHead title="Controller">
        The handheld controller sends buttons and wrist rotation 200 times a second over USB or Bluetooth.
      </PageHead>
      <div className="grid two">
        <Card
          title={controller?.port?.startsWith("Bluetooth") ? "Bluetooth controller" : "Controller"}
          status={<Badge tone={controller?.enabled ? linkTone(controller.link) : "off"}>{controller?.enabled ? controller.link : "Disabled"}</Badge>}
          actions={
            <button className="secondary" disabled={busy || controller?.link !== "ACTIVE"} onClick={() => run(() => send("/api/controller/recalibrate"))}>
              Recalibrate gyro
            </button>
          }
        >
          <Keys states={controller?.button_states} />
          <div className="metrics" style={{margin: "14px -18px", borderTop: "1px solid var(--line)", borderBottom: "1px solid var(--line)"}}>
            <Metric label="Rate" value={fixed(controller?.frame_rate_hz, 0)} unit="Hz" />
            <Metric label="Frame age" value={fixed(controller?.frame_age_ms, 0)} unit="ms" />
            <Metric label="Gaps" value={controller?.sequence_gaps ?? "—"} />
          </div>
          <dl className="kv">
            <dt>Gyro (°/s)</dt>
            <dd><code>{vector(controller?.gyro_dps, 1)}</code></dd>
            <dt>Acceleration (g)</dt>
            <dd><code>{vector(controller?.accel_g, 2)}</code></dd>
            <dt>IMU</dt>
            <dd>{controller?.link !== "ACTIVE" ? "—" : controller.imu_ready ? (controller.still ? "Ready · still" : "Ready") : "Calibrating · hold the controller still"}</dd>
            <dt>Port</dt>
            <dd>{controller?.port ?? "Searching"}</dd>
          </dl>
          <Message tone="bad">{error ?? controller?.last_error}</Message>
          {!controller?.enabled && (
            <Message tone="warn">Start GestureGame with <code>GESTURE_CONTROLLER_ENABLED=true</code>, and add <code>GESTURE_CONTROLLER_TRANSPORT=ble</code> for Bluetooth. Close any serial monitor first; only one program can use the USB port.</Message>
          )}
        </Card>

        <Card title="Wiring · XIAO ESP32S3">
          <table className="control-table">
            <tbody>
              {WIRING.map(([part, pin]) => (
                <tr key={part}><td>{part}</td><td>{pin}</td></tr>
              ))}
            </tbody>
          </table>
          <p className="muted small" style={{marginTop: 10}}>
            Each button connects its pin to GND. Older four-button boards use firmware GG_LAYOUT 1 (D2, D1, D7, D3) or 2 (D0–D3) and have no SCROLL button. After power-up, keep the controller still for one second while the gyro calibrates. The LED blinks slowly while calibrating and lights while a button is held.
          </p>
        </Card>

        <Card title="ESP-01S handle (Wi-Fi)" status={<Badge tone={handle?.enabled ? linkTone(handle.link) : "off"}>{handle?.enabled ? handle.link : "Disabled"}</Badge>}>
          <Keys states={handle ? {F1: handle.button_states.F1, F2: handle.button_states.F2, F3: handle.button_states.F3} : undefined} />
          <p className="muted small" style={{marginTop: 12}}>
            {handle?.enabled
              ? `${handle.packet_age_ms === null ? "No packets" : `${fixed(handle.packet_age_ms, 0)} ms old`} · ${handle.valid_packets} valid · ${handle.invalid_packets} invalid · UDP ${handle.bind_host ?? "—"}:${handle.port ?? "—"}`
              : "The earlier three-button Wi-Fi handle. Set GESTURE_HANDLE_ENABLED=true to listen for it."}
          </p>
          <Message tone="bad">{handle?.last_error}</Message>
        </Card>
      </div>
    </>
  );
}
