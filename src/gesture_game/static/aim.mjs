const HEAD_STALE_MS = 250;
const HANDLE_STALE_MS = 160;
const IMU_GAIN = 0.009; // Fraction of the reticle area per degree of wrist rotation.
const AIM_BUTTON = 1;
const RETICLE_INSET = 0.04;

const limit = value => Math.min(1 - RETICLE_INSET, Math.max(RETICLE_INSET, value));
const deadZone = value => Math.sign(value) * Math.max(0, Math.abs(value) - 1.5);

export function toDisplayPosition({x, y}) {
  const span = 1 - 2 * RETICLE_INSET;
  const expand = value => (value - RETICLE_INSET) / span;
  return {x: expand(x), y: expand(y)};
}

export class HybridAim {
  neutral = null;
  calibration = [];
  head = null;
  headAt = -Infinity;
  headTime = null;
  handle = null;
  handleAt = -Infinity;
  fine = null;

  resetHead() {
    this.neutral = null;
    this.missingHead();
  }

  missingHead() {
    this.calibration = [];
    this.head = null;
    this.headTime = null;
  }

  updateHead(pose, time, capturedAt) {
    const yaw = pose?.yaw;
    const pitch = pose?.pitch;
    if (![yaw, pitch, time, capturedAt].every(Number.isFinite)) {
      this.missingHead();
      return;
    }
    if (time === this.headTime) return;
    if (this.headTime !== null && (time < this.headTime || time - this.headTime > 0.25)) {
      this.missingHead();
    }
    const previous = this.headTime;
    this.headTime = time;
    this.headAt = capturedAt;
    if (!this.neutral) {
      const first = this.calibration[0];
      if (first && (Math.abs(first.yaw - yaw) > 3 || Math.abs(first.pitch - pitch) > 3)) {
        this.calibration = [];
      }
      this.calibration.push({yaw, pitch, time});
      if (this.calibration.length < 8 || time - this.calibration[0].time < 0.8) return;
      this.neutral = Object.fromEntries(["yaw", "pitch"].map(axis => [axis,
        this.calibration.reduce((sum, sample) => sum + sample[axis], 0) / this.calibration.length,
      ]));
      this.calibration = [];
    }

    const weight = this.head && previous !== null ? 1 - Math.exp(-(time - previous) / 0.07) : 1;
    const x = limit(0.5 + deadZone(yaw - this.neutral.yaw) * 0.46 / 24);
    const y = limit(0.5 + deadZone(pitch - this.neutral.pitch) * 0.46 / 17);
    this.head = {
      x: this.head ? this.head.x + (x - this.head.x) * weight : x,
      y: this.head ? this.head.y + (y - this.head.y) * weight : y,
    };
  }

  headPosition(now) {
    return now - this.headAt < HEAD_STALE_MS ? this.head : null;
  }

  clearHandle() {
    this.handle = null;
    this.handleAt = -Infinity;
    this.fine = null;
  }

  updateHandle(frame, now) {
    if (now - this.handleAt >= HANDLE_STALE_MS) this.clearHandle();
    const previous = this.handle;
    if (previous) {
      const advance = (frame.sequence - previous.sequence) & 0xffff;
      if (advance === 0 || advance >= 0x8000) return 0;
    }
    this.handle = frame;
    this.handleAt = now;
    if (frame.imuReady && (frame.buttons & AIM_BUTTON)) {
      if (this.fine && previous?.hold === frame.hold) {
        this.fine = {
          x: limit(this.fine.x + (frame.x - previous.x) * IMU_GAIN / 100),
          y: limit(this.fine.y + (frame.y - previous.y) * IMU_GAIN / 100),
        };
      } else {
        this.fine = this.headPosition(now) ?? {x: 0.5, y: 0.5};
      }
    } else {
      this.fine = null;
    }
    return previous ? (frame.buttons & ~previous.buttons) & 0x0e : 0;
  }

  snapshot(now) {
    if (now - this.handleAt >= HANDLE_STALE_MS) this.clearHandle();
    const head = this.headPosition(now);
    return {
      position: this.fine ?? head,
      source: this.fine ? "IMU" : head ? "Head" : null,
      buttons: this.handle?.buttons ?? 0,
      imuReady: this.handle?.imuReady ?? false,
      handleLive: this.handle !== null,
      calibratingHead: this.neutral === null && this.calibration.length > 0,
    };
  }
}
