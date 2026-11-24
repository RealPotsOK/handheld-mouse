import assert from "node:assert/strict";
import {AlternatingStepGate, BinaryMotionGate, HeadSteering} from "../src/gesture_game/static/motion.mjs";

const gate = new BinaryMotionGate({calibrationFrames: 5, movingFrames: 2, stillFrames: 4});
for (const speed of [0.02, 0.03, 0.02, 0.04, 0.03]) gate.update(speed);
assert.equal(gate.snapshot().calibrated, true);
assert.equal(gate.snapshot().moving, false);

gate.update(0.9);
gate.update(0.9);
gate.update(0.9);
assert.equal(gate.snapshot().moving, true);

for (let index = 0; index < 8; index++) gate.update(0.01);
assert.equal(gate.snapshot().moving, false);

gate.update(0.8);
gate.update(0.8);
gate.update(0.8);
assert.equal(gate.snapshot().moving, true);
gate.missing();
assert.equal(gate.snapshot().moving, false);

const noisy = new BinaryMotionGate({calibrationFrames: 4, movingFrames: 2});
for (const speed of [0.1, 0.12, 0.11, 0.13]) noisy.update(speed);
assert.ok(noisy.snapshot().onThreshold >= 0.3);
noisy.update(0.2);
noisy.update(0.2);
assert.equal(noisy.snapshot().moving, false);

console.log("Binary motion calibration, hysteresis, activation, stop, and loss passed.");

const legs = (left = 0, right = 0) =>
  [left, right].map(lift => ({ankle: 1.5 - lift, knee: 0.7 - lift / 2}));

function steppingAt(fps) {
  const steps = new AlternatingStepGate();
  let result;
  const through = (from, to, pose) => {
    for (let i = Math.round(from * fps); i < Math.round(to * fps); i++) {
      result = steps.update(pose, i / fps);
    }
  };
  through(0, 1.2, legs());
  assert.ok(result.calibrated);
  through(1.2, 1.4, legs(0.2, 0.2));
  assert.equal(result.pending, false, "simultaneous bounce should be ignored");
  through(1.4, 1.6, legs(0.2));
  assert.ok(result.pending);
  through(1.6, 1.8, legs());
  through(1.8, 2, legs(0.2));
  assert.equal(result.moving, false, "same-leg lifts must not start movement");
  through(2, 2.2, legs());
  through(2.2, 2.4, legs(0, 0.2));
  assert.ok(result.moving);
  through(2.4, 3.3, legs());
  assert.ok(result.moving, "the stop deadline gives the next step time to arrive");
  through(3.3, 3.6, legs());
  assert.equal(result.moving, false);
  steps.update(legs(0.2), 3.7);
  assert.equal(steps.update(null, 3.75).pending, false);
  assert.equal(steps.update(legs(0, 0.2), 3.8).moving, false);
}
steppingAt(15);
steppingAt(30);

const steering = new HeadSteering();
let heading;
for (let i = 0; i < 30; i++) heading = steering.update(5, i / 30, true);
assert.equal(heading, "CENTER");
assert.equal(steering.update(25, 1, false), "CENTER", "a single outlier must not steer");
for (let i = 31; i < 45; i++) heading = steering.update(25, i / 30, false);
assert.equal(heading, "RIGHT");
for (let i = 45; i < 62; i++) heading = steering.update(-15, i / 30, false);
assert.equal(heading, "LEFT");
for (let i = 62; i < 80; i++) heading = steering.update(5, i / 30, false);
assert.equal(heading, "CENTER");
assert.equal(steering.update(null, 80 / 30, false), null);
console.log("Alternating steps and calibrated heading passed.");
