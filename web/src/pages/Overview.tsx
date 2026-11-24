import type {ReactNode} from "react";
import {Link} from "react-router-dom";

import {fixed, send, useAction, useLive, usePoll} from "../api";
import type {GazeModelSummary} from "../api";
import {Badge, Card, Message, PageHead, linkTone} from "../components/ui";

interface Step {
  done: boolean;
  label: string;
  hint: ReactNode;
}

function Checklist({steps}: {steps: Step[]}) {
  return (
    <ul className="checklist">
      {steps.map(step => (
        <li key={step.label}>
          <span className={`mark ${step.done ? "tone-good" : "tone-warn"}`}>{step.done ? "✓" : "!"}</span>
          <div>
            <strong>{step.label}</strong>
            {!step.done && <div className="muted small">{step.hint}</div>}
          </div>
        </li>
      ))}
    </ul>
  );
}

export default function Overview() {
  const {tracking, input} = useLive();
  const gaze = usePoll<GazeModelSummary>("/api/gaze/model", 3000).data;
  const {run, busy, error} = useAction();
  const controller = input?.controller;
  const mouse = input?.mouse;

  const steps: Step[] = [
    {
      done: Boolean(tracking?.camera_open),
      label: "Camera is running",
      hint: "Connect the USB camera and allow camera access for Terminal in System Settings → Privacy & Security → Camera.",
    },
    {
      done: Boolean(tracking?.face_tracking),
      label: "Face tracking is on",
      hint: <>Start GestureGame with <code>GESTURE_FACE_TRACKING=true</code>.</>,
    },
    {
      done: tracking?.faces_detected === 1 && tracking.eyes.x !== null,
      label: "Your face and eyes are visible",
      hint: "Sit in front of the camera with your face well lit. Only one face may be in view.",
    },
    {
      done: controller?.link === "ACTIVE" && controller.imu_ready,
      label: "Controller connected and calibrated",
      hint: controller?.enabled
        ? controller.last_error ?? "Plug in the controller and keep it still for a second."
        : <>Start GestureGame with <code>GESTURE_CONTROLLER_ENABLED=true</code>.</>,
    },
    {
      done: Boolean(mouse?.available),
      label: "Mouse output allowed",
      hint: mouse?.unavailable_reason ?? "Start with GESTURE_MOUSE_ENABLED=true.",
    },
    {
      done: Boolean(gaze?.matches_displays),
      label: "Gaze calibrated for these displays",
      hint: (
        <>
          {gaze?.saved ? "The display arrangement changed since the last calibration. " : ""}
          <a href="/calibrate" target="_blank" rel="noopener">Calibrate gaze</a> with all monitors connected.
        </>
      ),
    },
  ];
  const ready = steps.every(step => step.done);

  return (
    <>
      <PageHead title="Overview">
        Control the Mac pointer with your wrist and your gaze. Work through the checklist once, then arm mouse control.
      </PageHead>
      <div className="grid wide-left">
        <Card
          title="Setup"
          status={<Badge tone={ready ? "good" : "warn"}>{steps.filter(s => s.done).length} of {steps.length} ready</Badge>}
        >
          <Checklist steps={steps} />
        </Card>
        <Card
          title="Mouse control"
          status={<Badge tone={mouse?.armed ? "good" : "off"}>{mouse?.state ?? "—"}</Badge>}
          actions={
            <>
              {mouse?.armed ? (
                <button className="danger" disabled={busy} onClick={() => run(() => send("/api/mouse/disarm"))}>
                  Disarm
                </button>
              ) : (
                <button
                  disabled={busy || !mouse?.available || controller?.link !== "ACTIVE"}
                  onClick={() => run(() => send("/api/mouse/arm"))}
                >
                  Arm mouse
                </button>
              )}
              <a className="button secondary" href="/calibrate" target="_blank" rel="noopener">
                Calibrate gaze
              </a>
              <Link className="button secondary" to="/mouse">
                Details
              </Link>
            </>
          }
        >
          <p className="muted small">{mouse?.reason}</p>
          <Message tone="bad">{error}</Message>
        </Card>
      </div>

      <h2 style={{margin: "26px 0 12px"}}>At a glance</h2>
      <div className="grid three">
        <Link to="/camera" className="card summary-card">
          <h2>Camera</h2>
          <span className="value">{tracking?.camera_open ? `${fixed(tracking.inference_fps, 0)} fps` : "Closed"}</span>
          <Badge tone={linkTone(tracking?.tracking)}>{tracking?.tracking ?? "—"}</Badge>
        </Link>
        <Link to="/camera" className="card summary-card">
          <h2>Head & eyes</h2>
          <span className="value">
            {tracking?.head.yaw !== null && tracking?.head.yaw !== undefined
              ? `yaw ${fixed(tracking.head.yaw)}° · pitch ${fixed(tracking.head.pitch)}°`
              : "No face"}
          </span>
          <span className="muted small">{tracking?.eyes.x !== null && tracking?.eyes.x !== undefined ? "Eyes tracked" : "Eyes not tracked"}</span>
        </Link>
        <Link to="/controller" className="card summary-card">
          <h2>Controller</h2>
          <span className="value">{controller?.frame_rate_hz ? `${fixed(controller.frame_rate_hz, 0)} Hz` : controller?.enabled ? "Not connected" : "Off"}</span>
          <Badge tone={controller?.enabled ? linkTone(controller.link) : "off"}>{controller?.link ?? "—"}</Badge>
        </Link>
        <Link to="/mouse" className="card summary-card">
          <h2>Gaze calibration</h2>
          <span className="value">
            {gaze?.matches_displays
              ? `±${Math.round(gaze.validation_error ?? gaze.training_error ?? 0)} points`
              : gaze?.saved
                ? "Out of date"
                : "Not calibrated"}
          </span>
          <span className="muted small">
            {gaze?.matches_displays ? `${gaze.calibrated_displays} display(s) · ${gaze.uses_eyes ? "eyes + head" : "head only"}` : "Needed for accurate gaze pointing"}
          </span>
        </Link>
      </div>
    </>
  );
}
