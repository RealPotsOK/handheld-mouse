import {features, normalize} from "/static/gestures.mjs?v=studio-video-1";
import {AlternatingStepGate, HeadSteering} from "/static/motion.mjs?v=step-heading-1";
import {HybridAim, toDisplayPosition} from "/static/aim.mjs?v=mouse-test-1";
import {connectBleHandle} from "/static/ble_handle.mjs";

const HEARTBEAT_MS = 100;
const session = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
const element = id => document.querySelector(`#${id}`);
const aiming = new HybridAim();
const actionKeys = ["1", "2", "3"];
const bluetooth = navigator.bluetooth;
const pointerButton = element("togglePointer");
const pointerStatus = element("pointerStatus");

let focusSequence = 0;
let intentSequence = 0;
let bodySequence;
let forwardActive = false;
let lastBodyAt = 0;
let cameraRevision;
let motionGate = new AlternatingStepGate();
let headSteering = new HeadSteering();
let heading = null;
let runnerPosition = 50;
let diagnosticKeys = new Set();
const eventKeys = new Set();
let realOutputActive = false;
let distance = 0;
let lastAnimation = performance.now();
let bleHandle = null;
let headTrackingEnabled = false;
let pointerRun = null;
const logged = [];

function setPill(id, label, kind = "") {
  const pill = element(id);
  pill.textContent = label;
  pill.className = `pill ${kind}`;
}

function setText(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

function log(message) {
  logged.unshift(`${new Date().toLocaleTimeString()} · ${message}`);
  logged.splice(6);
  element("eventLog").replaceChildren(...logged.map(value => {
    const row = document.createElement("div");
    row.textContent = value;
    return row;
  }));
}

async function post(path, payload, keepalive = false, timeout) {
  try {
    return await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
      keepalive,
      signal: timeout ? AbortSignal.timeout(timeout) : undefined,
    });
  } catch {
    return null;
  }
}

function pageFocused() {
  return document.visibilityState === "visible" && document.hasFocus();
}

function sendFocus(focused = pageFocused(), keepalive = false) {
  return post("/api/game/focus", {session, sequence: focusSequence++, focused}, keepalive);
}

function sendIntent(keepalive = false) {
  const freshBody = performance.now() - lastBodyAt < 250;
  return post("/api/game/intent", {
    session,
    sequence: intentSequence++,
    forward: Boolean(forwardActive && freshBody && pageFocused()),
  }, keepalive);
}

function stopPointer(message = "Off") {
  const run = pointerRun;
  if (!run) return;
  pointerRun = null;
  pointerButton.textContent = "Start head mouse";
  pointerStatus.textContent = message;
  post("/api/game/pointer/stop", {session, trial: run.trial}, true);
}

async function pointerError(run, response) {
  const error = await response?.json().catch(() => null);
  if (pointerRun === run) stopPointer(error?.detail ?? "Mouse test lost connection");
}

pointerButton.onclick = async () => {
  if (pointerRun) {
    stopPointer();
    return;
  }
  if (!pageFocused() || !aiming.headPosition(performance.now())) {
    pointerStatus.textContent = headTrackingEnabled ? "Face the screen to calibrate first"
      : "Enable face tracking first";
    return;
  }
  const run = {trial: crypto.randomUUID(), started: false, sending: false, frame: null};
  pointerRun = run;
  pointerButton.textContent = "Stop head mouse";
  pointerStatus.textContent = "Starting…";
  await sendFocus();
  if (pointerRun !== run) return;
  const response = await post("/api/game/pointer/start", {session, trial: run.trial}, false, 800);
  if (pointerRun !== run) {
    if (response?.ok) post("/api/game/pointer/stop", {session, trial: run.trial}, true);
  } else if (response?.ok) {
    run.started = true;
    pointerStatus.textContent = "Active · Esc to stop";
  } else {
    await pointerError(run, response);
  }
};

async function updatePointer(now) {
  const run = pointerRun;
  if (!run) return;
  const head = aiming.headPosition(now);
  if (!head || !pageFocused()) {
    stopPointer(head ? "Stopped · page lost focus" : "Stopped · head tracking lost");
    return;
  }
  if (!run.started || run.sending || run.frame === aiming.headTime) return;
  run.sending = true;
  run.frame = aiming.headTime;
  const response = await post("/api/game/pointer/move", {
    session, trial: run.trial, ...toDisplayPosition(head),
  }, false, 350);
  run.sending = false;
  if (!response?.ok) await pointerError(run, response);
}

function releaseForward(reason) {
  if (forwardActive) log(`Forward released · ${reason}`);
  forwardActive = false;
  motionGate.forceStop();
  element("gestureCue").classList.remove("active");
}

function recalibrate() {
  stopPointer("Stopped · recalibrating");
  releaseForward("Recalibrating");
  motionGate = new AlternatingStepGate();
  headSteering = new HeadSteering();
  heading = null;
  aiming.resetHead();
}

function updateRecognition(body) {
  if (body && body.camera_revision !== cameraRevision) {
    cameraRevision = body.camera_revision;
    recalibrate();
  }
  if (body) headTrackingEnabled = body.head_enabled;
  const fresh = body && Number.isFinite(body.age_ms) && body.age_ms < 250;
  if (fresh && body.head_enabled) {
    aiming.updateHead(body.head, body.time, performance.now() - body.age_ms);
  } else {
    aiming.missingHead();
  }
  const frame = fresh ? features(body.points, body.aspect) : null;
  const pose = frame && normalize(frame, frame);
  const legs = pose && [0, 1].map(side => ({
    knee: pose[4 + side]?.[1],
    ankle: pose[6 + side]?.[1],
  }));
  if (!legs || legs.some(leg => !Number.isFinite(leg.knee) || !Number.isFinite(leg.ankle))) {
    releaseForward("Tracking lost");
    headSteering.missing();
    heading = null;
    element("heading").textContent = body?.head_enabled ? "Tracking lost" : "Off";
    element("gestureState").textContent = "Tracking lost";
    element("gestureCue").textContent = "Tracking lost · W released";
    element("movement").textContent = "—";
    return;
  }

  lastBodyAt = performance.now() - body.age_ms;
  const before = forwardActive;
  const result = motionGate.update(legs, body.time);
  heading = body.head_enabled
    ? headSteering.update(body.head?.yaw, body.time, !result.pending && !result.moving) : "CENTER";
  if (body.head_enabled && !heading && headSteering.center !== null) motionGate.forceStop();
  forwardActive = result.moving && heading !== null;
  element("heading").textContent = !body.head_enabled ? "Off" : heading
    ? `${heading} · ${headSteering.yaw.toFixed(1)}°`
    : Number.isFinite(body.head?.yaw) ? "Calibrating" : "Tracking lost";
  element("movement").textContent = result.heights?.map(value => value.toFixed(2)).join(" / ") ?? "—";
  element("gestureCue").classList.toggle("active", forwardActive);

  if (!result.calibrated) {
    element("profileState").textContent = "Calibrating";
    element("gestureState").textContent = "CALIBRATING";
    element("gestureCue").textContent = "Stand still briefly for motion calibration";
    return;
  }

  element("profileState").textContent = heading === null ? "Waiting for heading" : "Ready";
  if (forwardActive) {
    element("gestureState").textContent = "MOVING";
    element("gestureCue").textContent = `MOVING · ${heading}`;
    if (!before) log("Movement started · requesting W");
  } else {
    element("gestureState").textContent = result.pending ? "STEP DETECTED" : "STILL";
    element("gestureCue").textContent = heading === null ? "Face the screen to establish heading"
      : result.pending ? "Lift the opposite leg to start" : "STILL · W released";
    if (before) log("Movement stopped · releasing W");
  }
}

async function pollBody() {
  try {
    const response = await fetch("/api/body", {cache: "no-store", signal: AbortSignal.timeout(700)});
    if (!response.ok) throw new Error();
    const body = await response.json();
    if (!body.points.length || body.age_ms >= 250 || body.seq !== bodySequence) {
      bodySequence = body.seq;
      updateRecognition(body);
    }
  } catch {
    updateRecognition(null);
  }
  setTimeout(pollBody, 30);
}

function activateAction(key) {
  const action = element(`action-${key}`);
  if (!action) return;
  action.classList.add("active");
  setTimeout(() => action.classList.remove("active"), 180);
}

function updateDiagnosticKeys(keys) {
  const next = new Set(keys);
  for (const key of next) if (!diagnosticKeys.has(key) && actionKeys.includes(key)) activateAction(key);
  diagnosticKeys = next;
}

async function pollState() {
  try {
    const response = await fetch("/api/game/state", {cache: "no-store"});
    const state = await response.json();
    const {game, handle, keyboard} = state;
    realOutputActive = Boolean(keyboard.available && keyboard.armed);
    updateDiagnosticKeys(keyboard.proposed_keys ?? []);
    setPill("focusPill", game.focus_active ? "Focus live" : "Focus stale", game.focus_active ? "good" : "bad");
    setPill("handlePill", `Handle ${handle.link}`, handle.link === "ACTIVE" ? "good" : "bad");
    setPill("outputPill", keyboard.armed ? "Real keys armed" : keyboard.available ? "Output disarmed" : "Diagnostic only", keyboard.armed ? "good" : "warn");
    element("inputMode").textContent = realOutputActive ? "Real OS keyboard events" : "Diagnostic simulation";
    element("focusAge").textContent = game.focus_age_ms == null ? "—" : `${Math.round(game.focus_age_ms)} ms`;
    element("intentAge").textContent = game.intent_age_ms == null ? "—" : `${Math.round(game.intent_age_ms)} ms`;
    element("arm").disabled = !keyboard.available || keyboard.armed || handle.link !== "ACTIVE";
    element("pause").disabled = !keyboard.armed;
    pointerButton.disabled = !pointerRun && !state.pointer_available;
    element("message").textContent = keyboard.last_error || keyboard.unavailable_reason || keyboard.reason;
  } catch {
    setPill("outputPill", "Service offline", "bad");
  }
  setTimeout(pollState, 50);
}

function effectiveKeys() {
  if (realOutputActive) return eventKeys;
  return new Set([...diagnosticKeys, ...eventKeys]);
}

function renderKeys(buttons) {
  const keys = effectiveKeys();
  element("key-w").classList.toggle("active", keys.has("w"));
  actionKeys.forEach((key, index) => {
    element(`key-${key}`).classList.toggle("active", keys.has(key) || Boolean(buttons & (2 << index)));
  });
  element("runner").classList.toggle("running", keys.has("w"));
}

function renderAim({position, source, imuReady, handleLive, calibratingHead}) {
  const reticle = element("reticle");
  reticle.hidden = !position;
  if (position) {
    reticle.style.left = `${position.x * 100}%`;
    reticle.style.top = `${position.y * 100}%`;
    reticle.dataset.source = source;
  }
  setText(element("aimSource"), source ?? (headTrackingEnabled
    ? calibratingHead ? "Calibrating head" : "Waiting for head"
    : "Face tracking off"));
  if (bleHandle) {
    setText(bleStatus, !handleLive ? "Waiting for input"
      : imuReady ? "Connected · IMU ready" : "Connected · IMU not ready");
  }
}

function animate(now) {
  const seconds = Math.min(0.1, (now - lastAnimation) / 1000);
  lastAnimation = now;
  const running = effectiveKeys().has("w");
  if (running) distance += seconds * 5.2;
  if (running && forwardActive && heading && performance.now() - lastBodyAt < 250) {
    const direction = heading === "LEFT" ? -1 : heading === "RIGHT" ? 1 : 0;
    runnerPosition = Math.max(25, Math.min(75, runnerPosition + direction * seconds * 25));
    element("runner").style.left = `${runnerPosition}%`;
  }
  element("distance").textContent = distance.toFixed(1);
  element("speed").textContent = running ? "Running · 5.2 m/s" : "Stopped";
  element("track").style.backgroundPositionY = `${distance * 28}px`;
  const aim = aiming.snapshot(now);
  renderAim(aim);
  renderKeys(aim.buttons);
  updatePointer(now);
  requestAnimationFrame(animate);
}

window.addEventListener("keydown", event => {
  const key = event.key.toLowerCase();
  if (!["w", "1", "2", "3", "escape"].includes(key)) return;
  if (key === "escape") {
    stopPointer();
    post("/api/control/disarm", {});
    return;
  }
  if (!eventKeys.has(key)) {
    eventKeys.add(key);
    if (actionKeys.includes(key)) activateAction(key);
    log(`keydown ${key.toUpperCase()} · trusted=${event.isTrusted}`);
  }
  event.preventDefault();
});

window.addEventListener("keyup", event => {
  const key = event.key.toLowerCase();
  if (!eventKeys.delete(key)) return;
  log(`keyup ${key.toUpperCase()} · trusted=${event.isTrusted}`);
  event.preventDefault();
});

element("arm").onclick = async () => {
  await sendFocus(true);
  releaseForward("Arming requires neutral");
  await sendIntent();
  const response = await post("/api/control/arm", {});
  if (!response?.ok) {
    const problem = await response?.json().catch(() => null);
    element("message").textContent = problem?.detail ?? "Could not arm output";
  } else log("Real keyboard output armed");
  element("stage").focus();
};
element("pause").onclick = () => post("/api/control/pause", {});
element("recalibrate").onclick = recalibrate;
element("disarm").onclick = () => {
  stopPointer();
  post("/api/control/disarm", {}).then(() => log("Emergency disarm"));
};

const bleButton = element("connectBle");
const bleStatus = element("bleStatus");
if (!bluetooth) {
  bleButton.disabled = true;
  bleStatus.textContent = "Use Chrome on localhost for Bluetooth";
}
bleButton.onclick = async () => {
  if (bleHandle) {
    bleHandle.disconnect();
    return;
  }
  bleButton.disabled = true;
  bleStatus.textContent = "Connecting…";
  try {
    bleHandle = await connectBleHandle(bluetooth, {
      onFrame(frame) {
        if (!pageFocused()) return;
        const pressed = aiming.updateHandle(frame, performance.now());
        actionKeys.forEach((key, index) => {
          if (pressed & (2 << index)) activateAction(key);
        });
      },
      onDisconnect() {
        bleHandle = null;
        aiming.clearHandle();
        bleButton.textContent = "Connect Bluetooth handle";
        bleStatus.textContent = "Disconnected";
      },
    });
    bleButton.textContent = "Disconnect Bluetooth handle";
    bleStatus.textContent = "Waiting for input";
  } catch (error) {
    bleStatus.textContent = error.name === "NotFoundError" ? "No handle selected" : "Could not connect";
  } finally {
    bleButton.disabled = false;
  }
};

window.addEventListener("blur", () => {
  stopPointer("Stopped · page lost focus");
  aiming.clearHandle();
  releaseForward("Page lost focus");
  sendIntent(true);
  sendFocus(false, true);
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") {
    stopPointer("Stopped · page hidden");
    aiming.clearHandle();
    releaseForward("Page hidden");
  }
  sendIntent(true);
  sendFocus(pageFocused(), true);
});
window.addEventListener("beforeunload", () => {
  stopPointer();
  releaseForward("Page closed");
  sendIntent(true);
  sendFocus(false, true);
});

setInterval(() => sendFocus(), HEARTBEAT_MS);
setInterval(() => sendIntent(), HEARTBEAT_MS);
sendFocus();
sendIntent();
pollBody();
pollState();
requestAnimationFrame(animate);
