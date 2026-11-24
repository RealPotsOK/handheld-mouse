import assert from "node:assert/strict";
import {HybridAim, toDisplayPosition} from "../src/gesture_game/static/aim.mjs";
import {connectBleHandle, decodeHandleFrame} from "../src/gesture_game/static/ble_handle.mjs";

const aim = new HybridAim();
for (let now = 0; now <= 850; now += 50) {
  aim.updateHead({yaw: 5, pitch: -4}, now / 1000, now);
}
const center = {x: 0.5, y: 0.5};
assert.deepEqual(aim.snapshot(850).position, center);
assert.deepEqual(toDisplayPosition(center), center);
const corner = toDisplayPosition({x: 0.04, y: 0.96});
assert.equal(corner.x, 0);
assert.ok(Math.abs(corner.y - 1) < Number.EPSILON);

const frame = (sequence, buttons, x = 0, y = 0, hold = 1, imuReady = true) =>
  ({sequence, buttons, x, y, hold, imuReady});

aim.updateHandle(frame(65534, 0), 850);
assert.equal(aim.updateHandle(frame(65535, 1), 860), 0);
assert.equal(aim.snapshot(860).source, "IMU");
assert.deepEqual(aim.snapshot(860).position, center, "press preserves position");
aim.updateHead({yaw: 18, pitch: 5}, 0.9, 900);
assert.deepEqual(aim.snapshot(900).position, center, "head cannot move the reticle while held");
assert.equal(aim.updateHandle(frame(1, 3, 400, -300), 905), 2);
assert.deepEqual(aim.snapshot(905).position, {x: 0.536, y: 0.473});
assert.equal(aim.updateHandle(frame(0, 0), 906), 0);
assert.equal(aim.snapshot(906).source, "IMU", "older packets cannot release aim");
assert.equal(aim.updateHandle(frame(2, 2), 910), 0);
const released = aim.snapshot(910);
assert.equal(released.source, "Head", "release restores head aim immediately");
assert.ok(released.position.x > 0.5 && released.position.y > 0.5);

aim.updateHandle(frame(3, 1, 0, 0, 2), 920);
aim.updateHandle(frame(5, 1, 300, 300, 3), 940);
assert.deepEqual(aim.snapshot(940).position, released.position, "a missed release cannot carry movement into a new hold");
aim.updateHandle(frame(6, 1, 400, 300, 3, false), 950);
assert.equal(aim.snapshot(950).source, "Head", "IMU fault falls back to head");
aim.updateHandle(frame(7, 3, 0, 0, 3), 960);
assert.equal(aim.snapshot(1120).source, "Head", "stale BLE input falls back to head");
assert.equal(aim.snapshot(1120).buttons, 0);
assert.equal(aim.snapshot(1150).position, null, "stale head input hides the reticle");

const value = new DataView(new ArrayBuffer(14));
value.setUint8(0, 1);
value.setUint8(1, 0x8b);
value.setUint16(2, 4, true);
value.setUint16(4, 2, true);
value.setInt32(6, -350, true);
value.setInt32(10, 400, true);
assert.deepEqual(decodeHandleFrame(value), frame(4, 11, -350, 400, 2));
assert.equal(decodeHandleFrame(new DataView(value.buffer, 0, 13)), null);

const device = new EventTarget();
const characteristic = new EventTarget();
characteristic.value = value;
characteristic.startNotifications = async () => characteristic;
device.gatt = {
  connected: false,
  async connect() {
    this.connected = true;
    return this;
  },
  async getPrimaryService() {
    return {getCharacteristic: async () => characteristic};
  },
  disconnect() {
    this.connected = false;
    device.dispatchEvent(new Event("gattserverdisconnected"));
  },
};
const frames = [];
let disconnected = 0;
const callbacks = {
  onFrame: received => frames.push(received),
  onDisconnect: () => disconnected++,
};
const bluetooth = {requestDevice: async () => device};
await connectBleHandle(bluetooth, callbacks);
characteristic.dispatchEvent(new Event("characteristicvaluechanged"));
device.gatt.disconnect();
characteristic.dispatchEvent(new Event("characteristicvaluechanged"));
assert.deepEqual(frames, [frame(4, 11, -350, 400, 2)]);
assert.equal(disconnected, 1);
const manual = await connectBleHandle(bluetooth, callbacks);
manual.disconnect();
manual.disconnect();
assert.equal(disconnected, 2);
characteristic.startNotifications = async () => { throw new Error("subscription failed"); };
await assert.rejects(connectBleHandle(bluetooth, callbacks), /subscription failed/);
assert.equal(device.gatt.connected, false);
assert.equal(disconnected, 3);

console.log("Hybrid aim handoff, BLE packets, action edges, and disconnect passed.");
