import {fixed, send, useAction, useLive, usePoll} from "../api";
import type {GazeModelSummary, HeldOut, MouseSnapshot, ShadowPredictor, ShadowStats} from "../api";
import {Badge, Card, Message, PageHead} from "../components/ui";

const CONTROLS: [string, string][] = [
  ["Press the thumb button (MOVE)", "For the first 0.2 s the pointer jumps to where you look; the wrist is ignored."],
  ["Press the thumb while looking near the pointer", "No jump: the wrist nudges the parked pointer from the start."],
  ["Keep holding the thumb, twist (yaw) or move the whole handle", "Twisting or moving the handle left moves the pointer left; moving it up moves the pointer up."],
  ["Keep holding the thumb, roll or pitch the wrist", "Only the wrist moves the pointer now; gaze is ignored until you release and press again. Slow motion is precise, fast flicks travel further."],
  ["Thumb released", "The pointer stays where it is."],
  ["Index finger (LEFT)", "Left button. Hold and steer with the thumb to drag (no gaze jumps while dragging). Press twice quickly to double-click."],
  ["Middle finger (RIGHT)", "Right button: opens the context menu. Hold to right-drag."],
  ["Quick, still ring tap (SCROLL)", "Middle-click. On a browser link it opens a new tab."],
  ["Hold the ring finger, then tilt", "Scroll: the tilt angle sets the speed; level or release to stop. In an open context menu, each tilt steps the highlight (left/right for submenus)."],
  ["Index after stepping a menu", "On the menu: activates the highlighted item. Off the menu: a normal click, which closes it."],
  ["Tap the top button", "Escape"],
  ["Hold the top button 0.7–2.5 s, then release", "Back (once). Held longer: nothing."],
  ["Hold ring, double-tap top while looking at the pointer", "Teaches gaze that you are looking there (hold still for half a second). The pointer does not move."],
  ["Hold ring + top for 1 s", "Opens this console. To stop control, use Disarm here or turn off the handle."],
];

/** Scaled drawing of the display arrangement with the current gaze target. */
function heldOut(value: HeldOut): string {
  const screens = value.wrong === undefined ? "" : ` · right screen ${value.points - value.wrong} of ${value.points}`;
  return `${Math.round(value.error)} points off (calibration alone ${Math.round(value.calibration)}; median of ${value.points})${screens}`;
}

function shadowStats(value: ShadowStats | null): string {
  if (!value) return "no events yet";
  return `${value.wrong} wrong screen${value.wrong === 1 ? "" : "s"} in ${value.events} · median ${Math.round(value.distance)} points`;
}

function shadowLine(name: string, value: ShadowPredictor): string {
  return `${name}: ${shadowStats(value.all)}${value.new ? ` (new seats: ${shadowStats(value.new)})` : ""}`;
}

function DisplayMap({mouse}: {mouse: MouseSnapshot}) {
  const displays = mouse.displays ?? [];
  if (!displays.length) return null;
  const left = Math.min(...displays.map(d => d[0]));
  const top = Math.min(...displays.map(d => d[1]));
  const right = Math.max(...displays.map(d => d[0] + d[2]));
  const bottom = Math.max(...displays.map(d => d[1] + d[3]));
  // Drawing sizes scale with the arrangement so any layout renders cleanly.
  const span = Math.max(right - left, bottom - top);
  const pad = span * 0.02;
  const inset = span * 0.005;
  const main = mouse.main_display;
  return (
    <svg viewBox={`${left - pad} ${top - pad} ${right - left + 2 * pad} ${bottom - top + 2 * pad}`} style={{width: "100%", maxHeight: 260}}>
      {displays.map((d, index) => {
        const isMain = main && d.every((value, i) => value === main[i]);
        const active = mouse.head_display === index;
        return (
          <g key={index}>
            <rect
              x={d[0] + inset} y={d[1] + inset} width={Math.max(0, d[2] - 2 * inset)} height={Math.max(0, d[3] - 2 * inset)}
              rx={span * 0.008} fill={active ? "#16365c" : "#0d1a2e"} stroke={active ? "#67a8ff" : "#2b3d58"} strokeWidth={span * 0.003}
            />
            <text x={d[0] + d[2] / 2} y={d[1] + d[3] / 2} fill="#91a3be" fontSize={Math.min(d[2], d[3]) / 7} textAnchor="middle" dominantBaseline="middle">
              {index + 1}{isMain ? " · main" : ""}
            </text>
          </g>
        );
      })}
      {mouse.head_target && <circle cx={mouse.head_target[0]} cy={mouse.head_target[1]} r={span * 0.01} fill="#ffd166" opacity={0.9} />}
    </svg>
  );
}

export default function Mouse() {
  const {input} = useLive();
  const gaze = usePoll<GazeModelSummary>("/api/gaze/model", 3000).data;
  const {run, busy, error} = useAction();
  const mouse = input?.mouse;
  const controller = input?.controller;
  if (!mouse) return <PageHead title="Mouse & gaze" />;

  const accuracy = gaze?.validation_error ?? gaze?.training_error;
  return (
    <>
      <PageHead title="Mouse & gaze">
        Arm mouse control to move the macOS pointer with the controller. Press the thumb button to jump to your gaze, then keep holding it to steer with the wrist. Gaze needs face tracking and works best after calibration.
      </PageHead>
      <div className="grid two">
        <Card
          title="Mouse control"
          status={<Badge tone={mouse.armed ? "good" : mouse.state === "FAULT" ? "bad" : "off"}>{mouse.state}</Badge>}
          actions={
            <>
              <button disabled={busy || mouse.armed || !mouse.available || controller?.link !== "ACTIVE"} onClick={() => run(() => send("/api/mouse/arm"))}>
                Arm mouse
              </button>
              <button className="danger" disabled={busy || !mouse.armed} onClick={() => run(() => send("/api/mouse/disarm"))}>
                Disarm
              </button>
              <button className="secondary" disabled={busy} onClick={() => run(() => send("/api/mouse/recenter"))}>
                Recenter head
              </button>
            </>
          }
        >
          <dl className="kv">
            <dt>Status</dt>
            <dd>{mouse.reason}</dd>
            <dt>Output</dt>
            <dd>{mouse.available ? mouse.adapter : "Unavailable"}</dd>
            <dt>Clutch</dt>
            <dd>{mouse.clutch.length ? (mouse.aiming ? "Thumb · aiming with gaze" : "Wrist") : mouse.menu ? "Context menu · ring steps the highlight" : mouse.scrolling ? "Scrolling" : "Released · pointer holds still"}</dd>
            {mouse.cue && (
              <>
                <dt>Handle</dt>
                <dd>
                  <Badge tone="info">{mouse.cue.message}</Badge>
                  {mouse.cue.progress !== undefined && ` ${Math.round(mouse.cue.progress * 100)}%`}
                </dd>
              </>
            )}
            <dt>Buttons held</dt>
            <dd>{mouse.held.length ? mouse.held.join(", ") : "None"}</dd>
            <dt>Controller</dt>
            <dd>{controller?.link === "ACTIVE" ? (controller.imu_ready ? "Ready" : "Calibrating gyro…") : controller?.link ?? "—"}</dd>
          </dl>
          <Message tone="bad">{error ?? mouse.last_error}</Message>
          {!mouse.available && <Message tone="warn">{mouse.unavailable_reason}</Message>}
        </Card>

        <Card
          title="Gaze"
          status={<Badge tone={gaze?.matches_displays ? "good" : "warn"}>{gaze?.matches_displays ? "Calibrated" : "Not calibrated"}</Badge>}
          actions={
            <>
              <a className="button" href="/calibrate" target="_blank" rel="noopener" aria-disabled={mouse.armed}>
                Calibrate gaze
              </a>
              <a className="button secondary" href="/calibrate?add=posture" target="_blank" rel="noopener" aria-disabled={mouse.armed}>
                Add this posture
              </a>
            </>
          }
        >
          <DisplayMap mouse={mouse} />
          <dl className="kv" style={{marginTop: 10}}>
            <dt>Looking at</dt>
            <dd>
              {mouse.head_mode === "off"
                ? "Gaze pointing is off"
                : mouse.head_target
                  ? mouse.head_display === null ? "Between displays" : `Display ${mouse.head_display + 1}`
                  : "No face (arm mouse control and face the camera)"}
            </dd>
            <dt>Calibration</dt>
            <dd>
              {gaze?.matches_displays
                ? `${gaze.calibrated_displays} display(s) · ${gaze.kind === "geometric" ? "3D gaze ray · " : ""}${gaze.uses_eyes ? "eyes + head" : "head only"}${gaze.uses_lids ? " + eyelids" : ""}${gaze.uses_position ? " + head position" : ""} · accuracy ±${Math.round(accuracy ?? 0)} points`
                : gaze?.saved
                  ? "Saved for a different display arrangement. Calibrate again."
                  : "None yet. Uses a default head-only estimate."}
            </dd>
            {gaze?.matches_displays && Object.keys(gaze.per_display_error).length > 0 && (
              <>
                <dt>Per display</dt>
                <dd>
                  {Object.entries(gaze.per_display_error).map(([screen, value], index) => (
                    <span key={screen}>
                      {index > 0 && " · "}
                      Screen {Number(screen) + 1}: ±{Math.round(value)}{" "}
                      <a href={`/calibrate?screen=${Number(screen) + 1}`} target="_blank" rel="noopener">
                        redo
                      </a>
                    </span>
                  ))}
                </dd>
              </>
            )}
            <dt>Gaze jumps this session</dt>
            <dd>{mouse.gaze_jumps}</dd>
            {mouse.teach && (
              <>
                <dt>Teach</dt>
                <dd>
                  <Badge tone={mouse.teach.state === "saved" ? "good" : mouse.teach.state === "failed" ? "warn" : "info"}>
                    {mouse.teach.state === "capturing" ? "Recording" : mouse.teach.state === "saved" ? "Saved" : "Not saved"}
                  </Badge>{" "}
                  {mouse.teach.message}
                </dd>
              </>
            )}
            {mouse.posture && (
              <>
                <dt>Posture</dt>
                <dd>
                  {mouse.posture.label ? mouse.posture.label[0].toUpperCase() + mouse.posture.label.slice(1) : "—"}
                  {mouse.posture.novel_cm !== null && ` · ${Math.round(mouse.posture.novel_cm)} cm from the nearest calibrated position`}
                </dd>
              </>
            )}
            <dt>Learning</dt>
            <dd>
              {mouse.gaze_learning.clicks_learned || mouse.gaze_learning.taught
                ? `${mouse.gaze_learning.taught} taught · ${mouse.gaze_learning.counts.thumb} thumb clicks · ${mouse.gaze_learning.counts.pause ?? 0} steer-and-rest · ${mouse.gaze_learning.counts.click} other clicks · ${mouse.gaze_learning.refits} refit(s)${mouse.gaze_learning.refitting ? " · refitting…" : ""}${mouse.gaze_learning.refined ? " · refined model in use" : ""}`
                : "Clicks teach gaze where you really looked. Hold the ring finger and double-tap the top button while looking at the pointer to teach a spot directly."}
            </dd>
            {(mouse.gaze_learning.clicks_learned > 0 || mouse.gaze_learning.rejected_clicks.too_far + mouse.gaze_learning.rejected_clicks.no_gaze > 0) && (
              <>
                <dt>Click data</dt>
                <dd>
                  {mouse.gaze_learning.clicks_learned} used
                  {mouse.gaze_learning.faded > 0 && ` (${mouse.gaze_learning.faded} faded: they disagree with the others)`}
                  {` · ${mouse.gaze_learning.rejected_clicks.too_far} too far off (over ${Math.round(mouse.gaze_learning.plausible_limit)} points)`}
                  {` · ${mouse.gaze_learning.rejected_clicks.no_gaze} without gaze`}
                  {` · typical error ${Math.round(mouse.gaze_learning.typical_error)} points`}
                </dd>
              </>
            )}
            {Object.keys(mouse.gaze_learning.corrections).length > 0 && (
              <>
                <dt>Corrections</dt>
                <dd>
                  {Object.entries(mouse.gaze_learning.corrections)
                    .map(([display, c]) => `Display ${Number(display) + 1}: ${c.samples} sample(s)`)
                    .join(" · ")}
                </dd>
              </>
            )}
            {mouse.gaze_learning.generalization && (
              <>
                {mouse.gaze_learning.generalization.spot && (
                  <>
                    <dt>Unseen spot</dt>
                    <dd>{heldOut(mouse.gaze_learning.generalization.spot)} · each taught point predicted from the others</dd>
                  </>
                )}
                {mouse.gaze_learning.generalization.seat && (
                  <>
                    <dt>Unseen seat</dt>
                    <dd>{heldOut(mouse.gaze_learning.generalization.seat)} · predicted from other head positions only</dd>
                  </>
                )}
              </>
            )}
            {mouse.gaze_learning.shadow && (
              <>
                <dt>Using</dt>
                <dd>
                  {mouse.gaze_learning.shadow.using === "refit" ? "Refitted geometry + local corrections" : "Calibration + local corrections"}
                  {" · "}
                  {mouse.gaze_learning.shadow.decided_by === "real use"
                    ? "chosen by real use"
                    : mouse.gaze_learning.shadow.decided_by === "held-out"
                      ? `chosen by the held-out check until ${mouse.gaze_learning.shadow.needed} scored events`
                      : "no choice made yet"}
                </dd>
                {(mouse.gaze_learning.shadow.calibration.all || mouse.gaze_learning.shadow.refit.all) && (
                  <>
                    <dt>Before learning</dt>
                    <dd>
                      {shadowLine("Calibration", mouse.gaze_learning.shadow.calibration)}
                      <br />
                      {shadowLine("Refit", mouse.gaze_learning.shadow.refit)}
                    </dd>
                  </>
                )}
              </>
            )}
            {mouse.gaze_learning.recent_error !== null && (
              <>
                <dt>Gaze error</dt>
                <dd>
                  ±{Math.round(mouse.gaze_learning.recent_error)} points (last {mouse.gaze_learning.recent_clicks} clicks)
                </dd>
                {Object.keys(mouse.gaze_learning.per_display).length > 0 && (
                  <>
                    <dt>Error by display</dt>
                    <dd>
                      {Object.entries(mouse.gaze_learning.per_display)
                        .map(([index, value]) => `Display ${Number(index) + 1}: ±${Math.round(value)}`)
                        .join(" · ")}
                    </dd>
                  </>
                )}
                {Object.keys(mouse.gaze_learning.per_posture).length > 0 && (
                  <>
                    <dt>Error by posture</dt>
                    <dd>
                      {Object.entries(mouse.gaze_learning.per_posture)
                        .map(([posture, value]) => `${posture[0].toUpperCase()}${posture.slice(1)}: ±${Math.round(value)}`)
                        .join(" · ")}
                    </dd>
                  </>
                )}
              </>
            )}
          </dl>
          {(mouse.gaze_learning.clicks_learned > 0 || mouse.gaze_learning.refined) && (
            <div className="row" style={{marginTop: 10}}>
              <button className="secondary" disabled={busy} onClick={() => run(() => send("/api/gaze/learning/reset"))}>
                Reset click learning
              </button>
            </div>
          )}
          {mouse.armed && <Message tone="warn">Disarm mouse control before calibrating.</Message>}
        </Card>

        <Card title="Controls">
          <table className="control-table">
            <tbody>
              {CONTROLS.map(([input, action]) => (
                <tr key={input}>
                  <td>{input}</td>
                  <td>{action}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Tuning">
          <p className="muted small">Pointer settings come from the environment when GestureGame starts.</p>
          <table className="control-table">
            <tbody>
              <tr><td>Reverse horizontal or vertical</td><td><code>GESTURE_MOUSE_AXIS_X=-x</code> or <code>GESTURE_MOUSE_AXIS_Y=-y</code></td></tr>
              <tr><td>Pointer speed</td><td><code>GESTURE_MOUSE_GAIN=0.7</code> (slower) to <code>1.5</code> (faster)</td></tr>
              <tr><td>Wrist only, the top button does nothing</td><td><code>GESTURE_MOUSE_HEAD_MODE=off</code></td></tr>
            </tbody>
          </table>
          <p className="muted small" style={{marginTop: 10}}>Displays detected: {mouse.display_count} · head target {mouse.head_target ? mouse.head_target.map(v => fixed(v, 0)).join(", ") : "—"}</p>
        </Card>
      </div>
    </>
  );
}
