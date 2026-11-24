import {useEffect, useState} from "react";

import {fixed, getJson, send, useAction, useLive} from "../api";
import {Badge, Card, Message, Metric, PageHead, linkTone} from "../components/ui";

const LANDMARKS = [
  "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle",
  "right_ankle", "left_heel", "right_heel", "left_foot", "right_foot",
];

interface CameraList {
  cameras: {index: number; name: string}[];
  active: number;
}

function CameraPicker() {
  const [list, setList] = useState<CameraList | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const {run, busy, error, setError} = useAction();
  const [note, setNote] = useState("");
  const load = async () => {
    setNote("Looking for cameras…");
    try {
      const result = await getJson<CameraList>("/api/cameras");
      setList(result);
      setChoice(result.active);
      setNote(result.cameras.length ? "" : "No cameras found. Connect a camera and refresh.");
    } catch (caught) {
      setNote("");
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  };
  useEffect(() => {
    load();
  }, []);
  const switchCamera = () => {
    const camera = list?.cameras.find(item => item.index === choice);
    if (!camera) return;
    run(async () => {
      await send("/api/camera", {index: camera.index, name: camera.name});
      setNote(`Requested ${camera.name}. Check the preview.`);
    });
  };
  return (
    <div className="card-actions" style={{alignItems: "center"}}>
      <label htmlFor="camera">Camera</label>
      <select id="camera" value={choice ?? ""} disabled={!list?.cameras.length} onChange={event => setChoice(Number(event.target.value))}>
        {list?.cameras.map(camera => (
          <option key={camera.index} value={camera.index}>{camera.name}</option>
        ))}
      </select>
      <button className="secondary" disabled={busy || choice === null || choice === list?.active} onClick={switchCamera}>Switch</button>
      <button className="secondary" onClick={load}>Refresh</button>
      <span className="muted small">{error ?? note}</span>
    </div>
  );
}

export default function Camera() {
  const {tracking} = useLive();
  const {run, busy, error} = useAction();
  const t = tracking;
  return (
    <>
      <PageHead title="Camera & tracking">
        The camera sees your face for gaze and your body for movement gestures. Everything is processed on this computer.
      </PageHead>
      <div className="grid wide-left">
        <Card
          title="Annotated camera"
          status={<span className="muted small">{t?.resolution?.[0] ? `${t.resolution[0]} × ${t.resolution[1]}` : "No frames"}</span>}
          flush
        >
          <img className="video" src="/video.mjpg" alt="Live annotated camera preview" />
          <CameraPicker />
          <div className="card-actions" style={{alignItems: "center"}}>
            <button disabled={busy || t?.recording || !t?.camera_open} onClick={() => run(() => send("/api/recording/start", {include_video: false}))}>
              Record landmarks
            </button>
            <button className="secondary" disabled={busy || !t?.recording} onClick={() => run(() => send("/api/recording/stop"))}>
              Stop
            </button>
            <span className="muted small">{t?.recording ? `Recording ${t.recording_name}` : "Saves landmark data under data/ for diagnostics"}</span>
          </div>
          {error && <div className="card-body"><Message tone="bad">{error}</Message></div>}
        </Card>

        <div className="grid">
          <Card title="Pipeline" status={<Badge tone={linkTone(t?.service)}>{t?.service ?? "—"}</Badge>} flush>
            <div className="metrics">
              <Metric label="Capture" value={fixed(t?.capture_fps)} unit="fps" />
              <Metric label="Inference" value={fixed(t?.inference_fps)} unit="fps" />
              <Metric label="Frame age" value={fixed(t?.frame_age_ms, 0)} unit="ms" />
              <Metric label="Inference time" value={fixed(t?.inference_ms, 0)} unit="ms" />
            </div>
            <div className="card-body">
              <p className="small">{t?.message}</p>
              <p className="muted small">
                Camera {t?.camera_index} · {t?.camera_open ? "open" : "closed"} · {t?.backend ?? "no backend"} · {t?.frames_inferred ?? 0} frames inferred
              </p>
            </div>
          </Card>

          <Card
            title="Head & eyes"
            status={<Badge tone={t?.faces_detected === 1 ? "good" : "off"}>{t?.face_tracking ? (t.faces_detected === 1 ? "One face" : `${t.faces_detected} faces`) : "Face tracking off"}</Badge>}
            flush
          >
            <div className="metrics">
              <Metric label="Yaw" value={`${fixed(t?.head.yaw)}°`} />
              <Metric label="Pitch" value={`${fixed(t?.head.pitch)}°`} />
              <Metric label="Roll" value={`${fixed(t?.head.roll)}°`} />
            </div>
            <div className="metrics" style={{borderTop: "1px solid var(--line)"}}>
              <Metric label="Eyes ↔" value={fixed(t?.eyes.x, 3)} />
              <Metric label="Eyes ↕" value={fixed(t?.eyes.y, 3)} />
              <Metric label="Eye opening" value={fixed(t?.eyes.open, 2)} />
            </div>
            {!t?.face_tracking && (
              <div className="card-body">
                <Message tone="warn">Start GestureGame with <code>GESTURE_FACE_TRACKING=true</code> to track head and eyes.</Message>
              </div>
            )}
          </Card>

          <Card title="Lower body visibility" status={<Badge tone={t?.pose_detected ? "good" : "off"}>{t?.pose_detected ? "Pose found" : "No pose"}</Badge>}>
            <div className="stack">
              {LANDMARKS.map(id => {
                const value = t?.landmarks?.[id];
                return (
                  <div className="bar-row" key={id}>
                    <span>{id.replace("_", " ")}</span>
                    <div className="bar"><i style={{width: `${Math.max(0, Math.min(100, (value ?? 0) * 100))}%`}} /></div>
                    <b>{value === undefined || value === null ? "—" : Math.round(value * 100)}</b>
                  </div>
                );
              })}
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
