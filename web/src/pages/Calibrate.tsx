import {useCallback, useEffect, useRef, useState} from "react";
import {Link} from "react-router-dom";

import {getJson, send, useLive} from "../api";
import {Badge, Card, Message} from "../components/ui";

// Chrome Window Management API (not yet in the TypeScript DOM library).
interface ScreenDetailed extends Screen {
  left: number;
  top: number;
  isPrimary: boolean;
}
interface ScreenDetails {
  screens: ScreenDetailed[];
}
declare global {
  interface Window {
    getScreenDetails?: () => Promise<ScreenDetails>;
  }
  interface FullscreenOptions {
    screen?: ScreenDetailed;
  }
}

interface Rect {
  left: number;
  top: number;
  width: number;
  height: number;
}

interface Target {
  index: number;
  screen: number;
  point: [number, number];
  kind: "calibration" | "validation";
  status: "pending" | "settling" | "collecting" | "captured" | "skipped";
  error: number | null;
  prompt: string | null;
}

interface CalibrationStatus {
  state: "IDLE" | "RUNNING" | "VALIDATING" | "DONE" | "FAILED";
  message: string;
  face: boolean;
  eyes: boolean;
  targets: Target[];
  gaze: [number, number] | null;
  os_displays: number[][];
  posture: {distance: number | null; upright: number | null; farther: number | null; leaning: boolean | null; lean_cm: number};
  result: null | {
    uses_eyes: boolean;
    uses_position: boolean;
    displays: number;
    training_error: number | null;
    validation_error: number | null;
    per_display_error: Record<string, number>;
  };
}

type Phase = "intro" | "running" | "result" | "error";
interface Prompt {
  title: string;
  body: string[];
}
interface Coach {
  title: string;
  detail: string;
  tone: "good" | "warn" | "info";
  seconds: number | null;
}
const READY_SECONDS = 3;
const LEAN_SECONDS = 4;
const LEAN_GIVE_UP_MS = 25000;
const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));

export default function Calibrate() {
  const {input, tracking} = useLive();
  const [phase, setPhase] = useState<Phase>("intro");
  const [status, setStatus] = useState<CalibrationStatus | null>(null);
  const [dot, setDot] = useState<{x: number; y: number; status: Target["status"]} | null>(null);
  const [hud, setHud] = useState("");
  const [prompt, setPrompt] = useState<Prompt | null>(null);
  const [coach, setCoach] = useState<Coach | null>(null);
  const skipCoach = useRef(false);
  const [tryMode, setTryMode] = useState(false);
  const [failure, setFailure] = useState("");
  const [osDisplays, setOsDisplays] = useState<number[][]>([]);

  const screens = useRef<ScreenDetailed[]>([]);
  const rects = useRef<Rect[]>([]);
  const current = useRef(-1);
  const detailed = useRef(false);
  const resume = useRef<(() => void) | null>(null);

  const multiScreen = typeof window.getScreenDetails === "function";
  // ?screen=N (1-based) redoes only that screen and keeps the others' saved dots.
  const redoParam = Number(new URLSearchParams(window.location.search).get("screen"));
  const onlyScreen = Number.isInteger(redoParam) && redoParam >= 1 ? redoParam - 1 : null;
  // ?add=posture adds two dots per screen in the current posture to the saved calibration.
  const addPosture = new URLSearchParams(window.location.search).get("add") === "posture";

  useEffect(() => {
    getJson<CalibrationStatus>("/api/gaze/calibration").then(s => setOsDisplays(s.os_displays)).catch(() => {});
    const cancel = () => navigator.sendBeacon("/api/gaze/calibration/cancel", new Blob(["{}"], {type: "application/json"}));
    window.addEventListener("pagehide", cancel);
    return () => window.removeEventListener("pagehide", cancel);
  }, []);

  // Space or Continue resumes the flow; the key press also lets the browser go full screen.
  useEffect(() => {
    if (prompt === null && coach === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.code !== "Space") return;
      event.preventDefault();
      if (prompt !== null) resume.current?.();
      else skipCoach.current = true;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [prompt, coach]);

  const waitForContinue = (message: Prompt) =>
    new Promise<void>(resolve => {
      setDot(null);
      setPrompt(message);
      resume.current = () => {
        resume.current = null;
        setPrompt(null);
        resolve();
      };
    });

  const enterScreen = async (index: number) => {
    const options = detailed.current ? {screen: screens.current[index]} : undefined;
    await document.documentElement.requestFullscreen(options);
    current.current = index;
    await sleep(350);
  };

  const ensureScreen = async (index: number, message: Prompt) => {
    if (index === current.current && document.fullscreenElement) return false;
    await waitForContinue(message);
    await enterScreen(index);
    return true;
  };

  // A short countdown before dots start. With needLean it first waits until the head is clearly
  // farther from the camera than in the upright dots (or the user presses Space).
  const countdown = async (title: string, seconds: number, needLean: boolean) => {
    skipCoach.current = false;
    const started = Date.now();
    let readySince: number | null = needLean ? null : Date.now();
    for (;;) {
      const next = await getJson<CalibrationStatus>("/api/gaze/calibration");
      setStatus(next);
      let detail = "Get comfortable and look at the screen.";
      let tone: Coach["tone"] = "info";
      if (needLean) {
        const posture = next.posture;
        if (!next.face) {
          detail = "Face not detected. Keep facing the camera while you lean back.";
          tone = "warn";
          readySince = null;
        } else if (posture.farther === null || posture.leaning === null) {
          detail = "Lean back now.";
          readySince = readySince ?? Date.now();
        } else if (posture.leaning) {
          detail = `Leaning back ✓ · your head is ${Math.round(posture.farther)} cm farther than when upright. Stay like this.`;
          tone = "good";
          readySince = readySince ?? Date.now();
        } else {
          detail = `Lean back farther · ${Math.max(0, Math.round(posture.farther))} cm now, about ${posture.lean_cm} cm needed.`;
          tone = "warn";
          readySince = null;
        }
        if (readySince === null && Date.now() - started > LEAN_GIVE_UP_MS) {
          detail = "Could not confirm you are leaning back. Starting anyway; lean back as far as is comfortable.";
          readySince = Date.now() - (seconds - 2) * 1000;
        }
      }
      const left = readySince === null ? null : Math.max(0, seconds - (Date.now() - readySince) / 1000);
      setCoach({title, detail, tone, seconds: left === null ? null : Math.ceil(left)});
      if (skipCoach.current || (left !== null && left <= 0)) break;
      await sleep(150);
    }
    setCoach(null);
  };

  const runTarget = async (target: Target, label: string) => {
    const rect = rects.current[target.screen];
    setDot({x: target.point[0] - rect.left, y: target.point[1] - rect.top, status: "settling"});
    await send("/api/gaze/calibration/target", {index: target.index});
    for (;;) {
      await sleep(50);
      const next = await getJson<CalibrationStatus>("/api/gaze/calibration");
      setStatus(next);
      const live = next.targets[target.index];
      setDot(dot => (dot ? {...dot, status: live.status} : dot));
      const face = next.face ? (next.eyes ? "" : " · eyes not detected") : " · face not detected, look toward the camera";
      const lean = target.prompt
        ? next.posture.leaning === false
          ? " · lean back farther"
          : " · stay leaning back"
        : "";
      setHud(`${label} · look at the dot${lean}${face}`);
      if (live.status === "captured" || live.status === "skipped") {
        await sleep(live.status === "captured" ? 250 : 400);
        return;
      }
      if (next.state === "IDLE" || next.state === "FAILED") throw new Error(next.message);
    }
  };

  const loadScreens = async () => {
    if (window.getScreenDetails) {
      const details = await window.getScreenDetails();
      const list = [...details.screens].sort(
        (a, b) => Number(b.isPrimary) - Number(a.isPrimary) || a.left - b.left || a.top - b.top,
      );
      detailed.current = true;
      screens.current = list;
      rects.current = list.map(s => ({left: s.left, top: s.top, width: s.width, height: s.height}));
    } else {
      detailed.current = false;
      screens.current = [];
      rects.current = [{left: 0, top: 0, width: window.screen.width, height: window.screen.height}];
    }
  };

  const start = async () => {
    try {
      await loadScreens();
      setPhase("running");
      if (onlyScreen !== null && onlyScreen >= rects.current.length) throw new Error(`There is no screen ${onlyScreen + 1}`);
      let next = await send<CalibrationStatus>("/api/gaze/calibration/start", {
        screens: rects.current,
        only_screen: addPosture ? null : onlyScreen,
        add_posture: addPosture,
      });
      setStatus(next);
      if (addPosture) {
        await waitForContinue({
          title: "Add this posture",
          body: [
            "Stay exactly the way you are sitting now.",
            `Look at ${next.targets.length / new Set(next.targets.map(t => t.screen)).size} dots on each screen. They are added to your calibration; nothing is replaced.`,
          ],
        });
        for (const [index, target] of next.targets.entries()) {
          const moved =
            index === 0
              ? (await enterScreen(target.screen), true)
              : await ensureScreen(target.screen, {
                  title: `Add this posture · Screen ${target.screen + 1}`,
                  body: ["Keep the same posture. The dots move to the next screen."],
                });
          if (moved) await countdown(`Add this posture · screen ${target.screen + 1}`, READY_SECONDS, false);
          await runTarget(target, `Adding this posture · dot ${index + 1} of ${next.targets.length}`);
        }
        await sleep(400);
        setStatus(await getJson<CalibrationStatus>("/api/gaze/calibration"));
        setDot(null);
        setHud("");
        setPhase("result");
        return;
      }
      const count = new Set(next.targets.map(t => t.screen)).size;
      const calibration = next.targets.filter(t => t.kind === "calibration");
      const upright = calibration.filter(t => !t.prompt);
      const leaning = calibration.filter(t => t.prompt);

      // Part 1: sitting normally.
      await waitForContinue({
        title: "Part 1 of 3 · Sit normally",
        body: [
          "Sit the way you usually work, facing the camera.",
          onlyScreen !== null
            ? `Redoing screen ${onlyScreen + 1} only. The other screens keep their calibration.`
            : `Dots appear at ${upright.length / count} places on each of ${count} screen(s).`,
          "Look straight at each dot until it turns green.",
        ],
      });
      for (const [index, target] of upright.entries()) {
        const moved =
          index === 0
            ? (await enterScreen(target.screen), true)
            : await ensureScreen(target.screen, {
                title: `Part 1 of 3 · Screen ${target.screen + 1} of ${count}`,
                body: ["Keep sitting normally. The dots move to the next screen."],
              });
        if (moved) await countdown(`Part 1 · screen ${target.screen + 1}`, READY_SECONDS, false);
        await runTarget(target, `Part 1 of 3 · sitting normally · dot ${index + 1} of ${upright.length}`);
      }

      // Part 2: leaning back, with a live check that the posture really changed.
      if (leaning.length) {
        await waitForContinue({
          title: "Part 2 of 3 · Lean back",
          body: [
            "Lean back in your chair the way you usually relax, and keep looking at the screens.",
            `Stay leaning back for all ${leaning.length} dots in this part (${leaning.length / count} per screen).`,
            "After you continue, the page waits until it sees you leaning back, then counts down.",
          ],
        });
        for (const [index, target] of leaning.entries()) {
          const first = index === 0;
          const moved = first
            ? (await enterScreen(target.screen), true)
            : await ensureScreen(target.screen, {
                title: `Part 2 of 3 · Screen ${target.screen + 1} of ${count}`,
                body: ["Stay leaning back. The dots move to the next screen."],
              });
          if (moved) await countdown(`Part 2 · lean back · screen ${target.screen + 1}`, LEAN_SECONDS, true);
          await runTarget(target, `Part 2 of 3 · leaning back · dot ${index + 1} of ${leaning.length}`);
        }
      }

      next = await getJson<CalibrationStatus>("/api/gaze/calibration");
      if (next.state !== "VALIDATING") throw new Error(next.message);

      // Part 3: check dots, sitting normally again.
      await waitForContinue({
        title: "Part 3 of 3 · Sit normally again",
        body: ["Sit up the way you usually work. A few check dots measure the accuracy."],
      });
      const here = current.current;
      const checks = next.targets
        .filter(t => t.kind === "validation")
        .sort((a, b) => Number(b.screen === here) - Number(a.screen === here) || a.screen - b.screen);
      for (const [index, target] of checks.entries()) {
        let moved = false;
        if (index === 0) {
          if (target.screen !== current.current || !document.fullscreenElement) await enterScreen(target.screen);
        } else {
          moved = await ensureScreen(target.screen, {
            title: `Part 3 of 3 · Screen ${target.screen + 1}`,
            body: ["Keep sitting normally for the check dots."],
          });
        }
        if (index === 0 || moved) await countdown(`Part 3 · check dots`, READY_SECONDS, false);
        await runTarget(target, `Part 3 of 3 · check dot ${index + 1} of ${checks.length}`);
      }
      setStatus(await getJson<CalibrationStatus>("/api/gaze/calibration"));
      setDot(null);
      setHud("");
      setPhase("result");
    } catch (error) {
      setDot(null);
      setPrompt(null);
      setFailure(error instanceof Error ? error.message : String(error));
      setPhase("error");
    }
  };

  // Live gaze ring while trying the result.
  useEffect(() => {
    if (!tryMode) return;
    let alive = true;
    (async () => {
      while (alive) {
        const next = await getJson<CalibrationStatus>("/api/gaze/calibration").catch(() => null);
        if (next && alive) setStatus(next);
        await sleep(50);
      }
    })();
    return () => {
      alive = false;
    };
  }, [tryMode]);

  useEffect(() => {
    const onChange = () => {
      if (document.fullscreenElement) return;
      current.current = -1;
      setTryMode(false);
    };
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  const close = useCallback(async () => {
    setTryMode(false);
    await send("/api/gaze/calibration/cancel", {}).catch(() => {});
    if (document.fullscreenElement) await document.exitFullscreen().catch(() => {});
    window.close();
    window.location.assign("/mouse");
  }, []);

  const tryIt = async () => {
    if (!document.fullscreenElement || current.current < 0) {
      await enterScreen(current.current >= 0 ? current.current : 0).catch(() => {});
    }
    setTryMode(true);
  };

  // Which calibrated screen the live gaze is on, for the Try it hint.
  const gazeScreen = () => {
    const point = status?.gaze;
    if (!point) return null;
    const index = rects.current.findIndex(
      r => point[0] >= r.left && point[0] < r.left + r.width && point[1] >= r.top && point[1] < r.top + r.height,
    );
    return index < 0 ? null : index;
  };

  const gazeOnScreen = () => {
    const point = status?.gaze;
    const index = current.current;
    if (!point || index < 0 || (!tryMode && status?.state !== "VALIDATING")) return null;
    const rect = rects.current[index];
    const x = point[0] - rect.left;
    const y = point[1] - rect.top;
    return x < 0 || y < 0 || x > rect.width || y > rect.height ? null : {x, y};
  };

  if (phase === "intro") {
    const armed = input?.mouse.armed;
    const faceOff = tracking && !tracking.face_tracking;
    return (
      <div className="intro">
        <h1>{addPosture ? "Add this posture" : onlyScreen === null ? "Gaze calibration" : `Recalibrate screen ${onlyScreen + 1}`}</h1>
        {addPosture && (
          <Message tone="info">Sit the way you are now and look at two dots on each screen (about 20 seconds). They are added to your calibration, so gaze also works well in this position.</Message>
        )}
        {onlyScreen !== null && !addPosture && (
          <Message tone="info">Only screen {onlyScreen + 1} is calibrated again, sitting normally and leaning back. The other screens keep their saved dots. It takes about 30 seconds.</Message>
        )}
        <p className="muted">Teach GestureGame where you are looking on every display, using your head direction and your eyes. It takes about a minute.</p>
        <ol>
          <li>Sit where you normally use the computer, facing the camera. Keep your glasses on if you usually wear them.</li>
          <li>Select <b>Start</b> and allow Chrome to <b>manage windows on all your displays</b>.</li>
          <li>A dot appears at five places on each screen. <b>Look straight at it</b> and turn your head naturally. It turns green when captured.</li>
          <li>When a screen is finished, press <b>Space</b> to move to the next one.</li>
          <li>Then <b>lean back in your chair</b> the way you usually do and look at three more dots on each screen, so gaze stays accurate in both postures.</li>
          <li>A few check dots then measure the accuracy.</li>
        </ol>
        <div className="stack" style={{margin: "18px 0"}}>
          <div>
            <Badge tone={tracking?.faces_detected === 1 ? "good" : "warn"}>
              {tracking?.faces_detected === 1 ? (tracking.eyes.x !== null ? "Face and eyes visible" : "Face visible, eyes not detected") : "Face not detected"}
            </Badge>{" "}
            <Badge tone="info">{osDisplays.length} display(s)</Badge>
          </div>
          {armed && <Message tone="bad">Disarm mouse control before calibrating.</Message>}
          {faceOff && <Message tone="bad">Start GestureGame with <code>GESTURE_FACE_TRACKING=true</code>.</Message>}
          {!multiScreen && <Message tone="warn">This browser cannot place windows on other displays. Use desktop Chrome to calibrate every monitor; only this screen will be calibrated.</Message>}
        </div>
        <div className="row" style={{display: "flex", gap: 10}}>
          <button disabled={Boolean(armed || faceOff)} onClick={start}>Start</button>
          <Link className="button secondary" to="/mouse">Back</Link>
        </div>
      </div>
    );
  }

  const gaze = gazeOnScreen();
  const result = status?.result;
  const error = result?.validation_error ?? result?.training_error;
  const quality = error == null ? "" : error < 150 ? "Good" : error < 300 ? "Usable" : "Poor. Try again with a steadier gaze.";

  return (
    <div className={`calibration ${phase === "running" && !prompt && !coach ? "hide-cursor" : ""}`}>
      {dot && (
        <div className={`target ${dot.status}`} style={{left: dot.x, top: dot.y}}>
          <div className="ring" />
          <div className="core" />
        </div>
      )}
      {gaze && <div className="gaze-ring" style={{left: gaze.x, top: gaze.y}} />}
      <div className="calibration-hud">
        {tryMode
          ? !status?.gaze
            ? status?.face === false
              ? "Face not detected. Look toward the camera."
              : "Waiting for the camera…"
            : !gaze
              ? `You are looking at ${gazeScreen() === null ? "a spot off the screens" : `screen ${gazeScreen()! + 1}`}. The ring shows on screen ${current.current + 1}. Press Esc when done.`
              : "Look around. The dashed ring shows where GestureGame thinks you are looking. Press Esc when done."
          : hud}
      </div>

      {prompt !== null && (
        <div className="calibration-panel">
          <Card title={prompt.title}>
            {prompt.body.map(line => (
              <p key={line}>{line}</p>
            ))}
            <p className="muted small">Press <b>Space</b> or select Continue when you are ready.</p>
            <div className="row"><button onClick={() => resume.current?.()}>Continue</button></div>
          </Card>
        </div>
      )}

      {coach !== null && (
        <div className="calibration-panel">
          <Card title={coach.title}>
            <Message tone={coach.tone}>{coach.detail}</Message>
            <p className="countdown">{coach.seconds === null ? "…" : coach.seconds > 0 ? coach.seconds : "Go"}</p>
            <p className="muted small">Dots start when the countdown ends. Press <b>Space</b> to start now.</p>
          </Card>
        </div>
      )}

      {phase === "result" && !tryMode && (
        <div className="calibration-panel">
          <Card title={status?.state === "DONE" ? "Calibration saved" : "Calibration did not finish"}>
            <p>{status?.message}</p>
            {quality && <p><b>{quality}</b></p>}
            {result && Object.keys(result.per_display_error).length > 0 && (
              <p className="muted">
                {Object.entries(result.per_display_error)
                  .map(([screen, value]) => `Screen ${Number(screen) + 1}: ±${Math.round(value)} points`)
                  .join(" · ")}
              </p>
            )}
            {status?.state === "DONE" && result && Object.keys(result.per_display_error).length > 1 && (
              <div className="row">
                {Object.entries(result.per_display_error)
                  .sort((a, b) => b[1] - a[1])
                  .map(([screen, value]) => (
                    <button
                      key={screen}
                      className={value >= 150 ? "" : "secondary"}
                      onClick={() => window.location.assign(`/calibrate?screen=${Number(screen) + 1}`)}
                    >
                      Redo screen {Number(screen) + 1}
                    </button>
                  ))}
              </div>
            )}
            <div className="row">
              <button onClick={tryIt}>Try it</button>
              <button className="secondary" onClick={() => window.location.assign("/calibrate")}>Calibrate all again</button>
              <button className="secondary" onClick={close}>Close</button>
            </div>
          </Card>
        </div>
      )}

      {phase === "error" && (
        <div className="calibration-panel">
          <Card title="Calibration stopped">
            <Message tone="bad">{failure}</Message>
            <div className="row">
              <button onClick={() => window.location.reload()}>Start again</button>
              <button className="secondary" onClick={close}>Close</button>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
