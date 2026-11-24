const SERVICE = "3554a7d0-12a4-45a6-a1fc-a0e643ca9030";
const INPUT = "3554a7d1-12a4-45a6-a1fc-a0e643ca9030";

export function decodeHandleFrame(value) {
  if (value?.byteLength !== 14 || value.getUint8(0) !== 1) return null;
  const flags = value.getUint8(1);
  if (flags & 0x70) return null;
  return {
    buttons: flags & 0x0f,
    imuReady: Boolean(flags & 0x80),
    sequence: value.getUint16(2, true),
    hold: value.getUint16(4, true),
    x: value.getInt32(6, true),
    y: value.getInt32(10, true),
  };
}

export async function connectBleHandle(bluetooth, {onFrame, onDisconnect}) {
  const device = await bluetooth.requestDevice({filters: [{services: [SERVICE]}]});
  let input;
  let closed = false;
  function receive(event) {
    const frame = decodeHandleFrame(event.target.value);
    if (frame) onFrame(frame);
  }
  function disconnect() {
    if (closed) return;
    closed = true;
    device.removeEventListener("gattserverdisconnected", disconnect);
    input?.removeEventListener("characteristicvaluechanged", receive);
    if (device.gatt.connected) device.gatt.disconnect();
    onDisconnect();
  }

  device.addEventListener("gattserverdisconnected", disconnect);
  try {
    const server = await device.gatt.connect();
    const service = await server.getPrimaryService(SERVICE);
    input = await service.getCharacteristic(INPUT);
    if (closed) throw new Error("Bluetooth handle disconnected");
    input.addEventListener("characteristicvaluechanged", receive);
    await input.startNotifications();
    if (closed) throw new Error("Bluetooth handle disconnected");
    return {disconnect};
  } catch (error) {
    disconnect();
    throw error;
  }
}
