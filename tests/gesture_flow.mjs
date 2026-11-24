import assert from "node:assert/strict";
import {VoiceCues, GestureGate, identify, features, analyzeExamples, extractExamples} from "../src/gesture_game/static/gestures.mjs";

const body = Array.from({length:33}, () => [0.5, 0.7, 0, 1]);
body[11][1] = body[12][1] = 0.3;
const swinging = structuredClone(body);
for (const i of [13,14,15,16,17,18,19,20,21,22]) swinging[i] = [0.9,0.1,0,0];
assert.deepEqual(features(body, 16/9), features(swinging, 16/9));

const gate = new GestureGate();
for (let i = 0; i < 3; i++) assert.equal(gate.update(true, 0, 0.1), false);
// Gradual movement through the gap between Still and action must keep readiness.
assert.equal(gate.update(false, 0.04, 0.1), false);
assert.equal(gate.update(false, 0.08, 0.1), false);
assert.equal(gate.update(false, 0.12, 0.1), true);
assert.equal(gate.update(false, 0.2, 0.1), false);

// Exercise delayed and failed speech without allowing concurrent utterances.
const spoken = [];
const voice = new VoiceCues({speak: cue => spoken.push(cue), cancel() {}}, class {});
const first = voice.say("Forward. Go.");
const duplicate = voice.say("Get ready.");
assert.equal(spoken.length, 1);
assert.equal(first, duplicate);
spoken[0].onend();
await first;
const second = voice.say("Backward.");
assert.equal(spoken.length, 2);
voice.stop();
await second;
assert.equal(voice.active, null);

// Run the actual browser flow with synthetic camera frames and a minimal DOM.
let now = 0;
Object.defineProperty(globalThis, "performance", {value: {now: () => now}});
const timers = [];
globalThis.setTimeout = callback => { timers.push(callback); return timers.length; };
globalThis.clearTimeout = () => {};
class Element {
  textContent = "";
  checked = false;
  open = false;
  value = "FORWARD";
  classList = {toggle() {}};
  handlers = {};
  children = [];
  append(child) { this.children.push(child); }
  prepend() {}
  replaceChildren() {}
  querySelector() { return new Element(); }
  showModal() { this.open = true; }
  addEventListener(name, callback) { this.handlers[name] = callback; }
}
const elements = new Map();
globalThis.document = {
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  },
  createElement: () => new Element(),
};
globalThis.window = {};
let saved;
globalThis.localStorage = {getItem: () => null, setItem: (_, value) => { saved = JSON.parse(value); }};
let gestureStart = null;
let activeLabel;
let dropped = false;
const forceValidationMiss = process.argv.includes("--validation-miss");
const videos = new Map();
globalThis.fetch = async (url, options) => {
  if (url === "/api/gesture-recording/start") {
    const recording = JSON.parse(options.body);
    videos.set(recording.id, recording);
    return {ok: true, json: async () => ({directory: `gesture-${recording.id}`})};
  }
  if (url === "/api/gesture-recording/stop") {
    const result = JSON.parse(options.body);
    Object.assign(videos.get(result.id), result);
    return {ok: true};
  }
  const prompt = elements.get("gesturePrompt")?.textContent ?? "";
  const label = ["FORWARD", "BACKWARD", "LEFT", "RIGHT"].find(label =>
    prompt.startsWith("Go · " + label) || prompt.startsWith("Recording " + label));
  if (label && (activeLabel !== label || gestureStart === null)) {
    gestureStart = now;
    activeLabel = label;
  }
  if (!label) gestureStart = null;
  const points = Array.from({length: 33}, () => [0.5, 0.5, 0, 1]);
  for (const i of [11,12]) points[i][1] = 0.3;
  for (const i of [23,24]) points[i][1] = 0.6;
  for (const i of [25,26]) points[i][1] = 0.75;
  for (const i of [27,28]) points[i][1] = 0.9;
  if (label) {
    const action = forceValidationMiss && prompt.startsWith("Go · LEFT. Show") ? "RIGHT" : label;
    const joint = {FORWARD:25, BACKWARD:26, LEFT:27, RIGHT:28}[action];
    points[joint][0] += 0.2 * Math.sin(Math.min(1, ((now - gestureStart) % 2400) / 1500) * Math.PI);
  }
  // A brief missing wrist must not reset the training attempt.
  if (label && !dropped) { points[15][3] = 0; dropped = true; }
  return {ok:true, json: async () => ({seq:now, time:now / 1000, points, aspect:16 / 9})};
};
await import("../src/gesture_game/static/gestures.mjs?flow-test");
document.getElementById("gestureVideo").checked = true;
elements.get("gestureTeach").onclick();
for (let frame = 0; frame < 12000 && !saved; frame++) {
  now += 50;
  await Promise.resolve();
  await Promise.resolve();
  const callback = timers.shift();
  if (callback) await callback();
  if (elements.get("gestureContinue")?.hidden === false &&
      !elements.get("gestureContinue").disabled) elements.get("gestureContinue").onclick();
  if (elements.get("gesturePrompt").textContent.startsWith("Validation clips collected")) break;
}
if (forceValidationMiss) {
  const validationClips = [...videos.values()].filter(video => video.phase === "validation");
  assert.equal(validationClips.length, 5, elements.get("gesturePrompt").textContent);
  assert.equal(validationClips.find(video => video.label === "LEFT").outcome, "rejected");
  assert.equal(saved, undefined, "Failed validation must leave the practice profile unsaved");
  console.log("A failed validation gesture keeps its video and the rest of the session proceeds.");
  process.exit(0);
}
assert.ok(saved, elements.get("gesturePrompt").textContent + "\n" +
  elements.get("gestureAnalysis").children.map(child => child.textContent).join("\n"));
for (const label of ["FORWARD", "BACKWARD", "LEFT", "RIGHT"]) {
  assert.ok(saved.examples[label].length >= 3);
  assert.equal(saved.recordings[label].durationSeconds, 12);
}
assert.ok(saved.neutral);
assert.equal(saved.videoClips.length, 10);
assert.equal(new Set(saved.videoClips.map(clip => clip.session_id)).size, 1);
for (const clip of saved.videoClips) {
  const video = videos.get(clip.id);
  assert.equal(video.outcome, "accepted");
  assert.equal(video.label, clip.label);
  assert.equal(video.phase, clip.phase);
  assert.ok(video.sample_end_s > video.sample_start_s);
}
assert.equal(saved.analysis.passed, true);
assert.equal(saved.analysis.rows.length, Object.values(saved.examples).flat().length);
assert.deepEqual(extractExamples([], saved), []);
const stillOnly = Array.from({length:100}, (_, i) => ({time:i / 30, pose:saved.neutral}));
assert.deepEqual(extractExamples(stillOnly, saved), []);
const heldPose = saved.neutral.map(point => point ? [point[0], point[1]] : null);
heldPose[4][0] += 0.5;
const sustained = Array.from({length:360}, (_, i) => ({time:i / 30, pose:heldPose}));
assert.ok(extractExamples(sustained, saved).length >= 3,
  "A sustained posture must be learnable without repeated returns to Still");
const conflicting = structuredClone(saved);
conflicting.examples.RIGHT = structuredClone(conflicting.examples.LEFT);
const report = analyzeExamples(conflicting);
assert.equal(report.passed, false);
assert.ok(report.rows.some(row => row.label === "RIGHT" &&
  row.issues.includes("Overlaps LEFT")));
const inconsistent = structuredClone(saved);
inconsistent.examples.LEFT[2] = inconsistent.examples.LEFT[2].map(pose =>
  pose.map(point => point ? [point[0] + 3, point[1] + 3] : null));
assert.ok(analyzeExamples(inconsistent).rows.some(row =>
  row.label === "LEFT" && row.sample === 3 &&
  row.issues.includes("Inconsistent with the other repetitions")));
for (const label of ["FORWARD", "BACKWARD", "LEFT", "RIGHT"]) {
  const sample = saved.examples[label][0];
  // Repeat poses to simulate the same action performed more slowly.
  const slower = sample.flatMap(pose => [pose, pose]);
  assert.equal(identify(saved, slower).label, label);
}
const unknown = saved.examples.FORWARD[0].map(pose => pose.map(
  point => point ? [point[0] + 3, point[1] + 3] : null));
assert.equal(identify(saved, unknown).label, null);
assert.ok(identify(saved, saved.examples.FORWARD[0]).confidence > identify(saved, unknown).confidence);
console.log("Speech serialization and full enrollment/validation flow passed.");
