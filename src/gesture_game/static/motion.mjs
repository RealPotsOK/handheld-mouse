export class BinaryMotionGate {
  constructor({
    calibrationFrames = 30,
    movingFrames = 2,
    stillFrames = 5,
    alpha = 0.3,
    minimumOn = 0.3,
    minimumOff = 0.12,
  } = {}) {
    this.calibrationFrames = calibrationFrames;
    this.movingFrames = movingFrames;
    this.stillFrames = stillFrames;
    this.alpha = alpha;
    this.minimumOn = minimumOn;
    this.minimumOff = minimumOff;
    this.samples = [];
    this.score = 0;
    this.onThreshold = minimumOn;
    this.offThreshold = minimumOff;
    this.moving = false;
    this.highFrames = 0;
    this.lowFrames = 0;
  }

  get calibrated() {
    return this.samples.length >= this.calibrationFrames;
  }

  calibrate() {
    const ordered = [...this.samples].sort((a, b) => a - b);
    const baseline = ordered[Math.floor((ordered.length - 1) * 0.9)] ?? 0;
    // Caps keep an accidentally moving calibration from making the detector unusable.
    this.onThreshold = Math.min(0.9, Math.max(this.minimumOn, baseline * 2.8));
    this.offThreshold = Math.min(
      this.onThreshold * 0.65,
      Math.max(this.minimumOff, baseline * 1.5),
    );
  }

  update(speed) {
    if (!Number.isFinite(speed) || speed < 0) return this.missing();
    this.score = this.samples.length ?
      this.score * (1 - this.alpha) + speed * this.alpha : speed;

    if (!this.calibrated) {
      this.samples.push(speed);
      if (this.calibrated) this.calibrate();
      return this.snapshot();
    }

    if (this.moving) {
      this.lowFrames = this.score <= this.offThreshold ? this.lowFrames + 1 : 0;
      if (this.lowFrames >= this.stillFrames) this.forceStop();
    } else {
      this.highFrames = this.score >= this.onThreshold ? this.highFrames + 1 : 0;
      if (this.highFrames >= this.movingFrames) {
        this.moving = true;
        this.highFrames = 0;
        this.lowFrames = 0;
      }
    }
    return this.snapshot();
  }

  forceStop() {
    this.moving = false;
    this.highFrames = 0;
    this.lowFrames = 0;
  }

  missing() {
    this.forceStop();
    this.score = 0;
    return this.snapshot();
  }

  snapshot() {
    return {
      calibrated: this.calibrated,
      calibrationProgress: Math.min(1, this.samples.length / this.calibrationFrames),
      moving: this.moving,
      score: this.score,
      onThreshold: this.onThreshold,
      offThreshold: this.offThreshold,
    };
  }
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)];
}

export class AlternatingStepGate {
  baseline = null;
  samples = [];
  lastTime = null;
  moving = false;
  lastStep = null;
  lifted = [false, false];
  deadline = null;

  forceStop() {
    this.lastStep = null;
    this.lifted = [false, false];
    this.deadline = null;
    this.moving = false;
    this.lastTime = null;
    this.samples = [];
  }

  update(legs, time) {
    if (!legs || !Number.isFinite(time)) {
      this.forceStop();
      return this.snapshot();
    }
    if (this.lastTime !== null && (time <= this.lastTime || time - this.lastTime > 0.25)) {
      this.forceStop();
    }
    this.lastTime = time;
    if (!this.baseline) {
      this.samples.push({legs, time});
      if (this.samples.length < 8 || time - this.samples[0].time < 1) return this.snapshot();
      const ankleValues = [0, 1].map(side => this.samples.map(sample => sample.legs[side].ankle));
      if (ankleValues.some(values => Math.max(...values) - Math.min(...values) > 0.08)) {
        this.samples.shift();
        return this.snapshot();
      }
      this.baseline = ankleValues.map((values, side) => ({
        ankle: median(values),
        knee: median(this.samples.map(sample => sample.legs[side].knee)),
      }));
      this.samples = [];
      return this.snapshot();
    }

    if (this.deadline !== null && time >= this.deadline) {
      this.moving = false;
      this.lastStep = null;
      this.deadline = null;
    }
    const heights = legs.map((leg, side) => this.baseline[side].ankle - leg.ankle);
    for (let side = 0; side < 2; side++) {
      if (heights[side] <= 0.04) this.lifted[side] = false;
    }
    for (let side = 0; side < 2; side++) {
      const kneeLift = this.baseline[side].knee - legs[side].knee;
      const lifted = heights[side] >= (kneeLift >= 0.04 ? 0.09 : 0.14)
        && heights[side] - heights[1 - side] >= 0.06;
      if (!lifted || this.lifted[side]) continue;
      if (this.lastStep && this.lifted[this.lastStep.side]) continue;
      this.lifted[side] = true;
      if (this.lastStep?.side === side) continue;
      const interval = this.lastStep ? time - this.lastStep.time : null;
      if (interval !== null && interval < 0.16) continue;
      this.lastStep = {side, time};
      this.moving = interval !== null;
      this.deadline = time + (this.moving ? Math.min(1.2, Math.max(0.45, interval * 1.6)) : 1.2);
    }
    return this.snapshot(heights);
  }

  snapshot(heights = null) {
    return {
      calibrated: this.baseline !== null,
      moving: this.moving,
      pending: this.lastStep !== null && !this.moving,
      heights,
    };
  }
}

export class HeadSteering {
  center = null;
  samples = [];
  direction = "CENTER";
  candidate = null;
  since = null;
  yaw = null;
  lastTime = null;

  missing() {
    this.direction = "CENTER";
    this.candidate = null;
    this.samples = [];
    this.yaw = null;
    this.lastTime = null;
  }

  update(yaw, time, calibrate) {
    if (!Number.isFinite(yaw) || !Number.isFinite(time)) {
      this.missing();
      return null;
    }
    if (this.lastTime !== null && (time <= this.lastTime || time - this.lastTime > 0.25)) {
      this.missing();
    }
    const prior = this.lastTime;
    this.lastTime = time;
    if (this.center === null) {
      if (!calibrate) {
        this.samples = [];
        return null;
      }
      this.samples.push({yaw, time});
      if (this.samples.length >= 8 && time - this.samples[0].time >= 0.8) {
        const angles = this.samples.map(sample => sample.yaw);
        if (Math.max(...angles) - Math.min(...angles) <= 6) this.center = median(angles);
        else this.samples.shift();
      }
      return null;
    }
    const relative = yaw - this.center;
    const weight = prior === null ? 1 : 1 - Math.exp(-(time - prior) / 0.08);
    this.yaw = this.yaw === null ? relative : this.yaw + weight * (relative - this.yaw);
    const next = this.yaw >= (this.direction === "RIGHT" ? 7 : 13) ? "RIGHT"
      : this.yaw <= -(this.direction === "LEFT" ? 7 : 13) ? "LEFT" : "CENTER";
    if (next !== this.candidate) {
      this.candidate = next;
      this.since = time;
    }
    if (time - this.since >= 0.12) this.direction = next;
    return this.direction;
  }
}
