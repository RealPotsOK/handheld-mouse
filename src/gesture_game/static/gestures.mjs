const DIRECTIONS = ["FORWARD", "BACKWARD", "LEFT", "RIGHT"];
const ACTIONS = ["STILL", ...DIRECTIONS];
const ARROWS = {FORWARD: "↑", BACKWARD: "↓", LEFT: "←", RIGHT: "→"};
// Movement recognition uses torso and legs. Arms remain visible in the preview.
const JOINTS = [11, 12, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32];
const FRAMING = [
  [11, "left shoulder"], [12, "right shoulder"],
  [23, "left hip"], [24, "right hip"],
  [25, "left knee"], [26, "right knee"], [27, "left ankle"], [28, "right ankle"],
];
const KEY = "gesture-game.personal-gestures.body.v2";
const WINDOW = 1.3;
const EXAMPLES = 3;
const RECORDING_SECONDS = 12;

export function features(points, aspect) {
  const visible = i => points[i]?.[3] >= 0.5;
  if (![11, 12, 23, 24].every(visible) || JOINTS.filter(visible).length < 10) return null;
  const position = i => [points[i][0] * aspect, points[i][1]];
  const midpoint = (a, b) => a.map((v, i) => (v + b[i]) / 2);
  const hip = midpoint(position(23), position(24));
  const shoulder = midpoint(position(11), position(12));
  const scale = Math.hypot(shoulder[0] - hip[0], shoulder[1] - hip[1]);
  if (scale < 0.025) return null;
  return {hip, scale, joints: JOINTS.map(i => visible(i) ? position(i) : null)};
}

function distance(a, b) {
  let sum = 0, count = 0;
  for (let i = 0; i < a.length; i++) {
    if (!a[i] || !b[i]) continue;
    sum += (a[i][0] - b[i][0]) ** 2 + (a[i][1] - b[i][1]) ** 2;
    count++;
  }
  return count >= 10 ? Math.sqrt(sum / count) : Infinity;
}

// A movement of one limb should remain visible even when the torso stays still.
export function movementDistance(a, b) {
  const changes = a.flatMap((point, i) =>
    point && b[i] ? [Math.hypot(point[0] - b[i][0], point[1] - b[i][1])] : [])
    .sort((x, y) => y - x);
  return changes.length >= 10
    ? changes.slice(0, 3).reduce((sum, value) => sum + value, 0) / 3 : Infinity;
}

export function normalize(frame, origin) {
  return frame.joints.map(p => p?.map((v, i) => (v - origin.hip[i]) / origin.scale) ?? null);
}

export function signature(samples) {
  return Array.from({length: 8}, (_, i) => {
    const time = samples[0].time + i * (samples.at(-1).time - samples[0].time) / 7;
    return samples.reduce((a, b) => Math.abs(a.time - time) < Math.abs(b.time - time) ? a : b).pose;
  });
}

function gestureSignature(samples, profile) {
  const threshold = profile.movementOnset ?? profile.onset;
  const start = samples.findIndex(sample =>
    movementDistance(sample.pose, profile.neutral) >= threshold);
  const moving = samples.slice(Math.max(0, start));
  const window = moving.filter(sample => sample.time - moving[0].time <= WINDOW);
  return signature(window);
}

export function extractExamples(samples, profile) {
  const examples = [];
  const threshold = Math.max(0.04, (profile.movementOnset ?? profile.onset) * 0.6);
  for (let i = 0; i < samples.length; i++) {
    const start = i;
    while (i < samples.length && samples[i].time - samples[start].time < WINDOW) i++;
    if (i >= samples.length) break;
    const segment = samples.slice(start, i + 1);
    const active = segment.filter(sample => {
      const movement = movementDistance(sample.pose, profile.neutral);
      return Number.isFinite(movement) && movement >= threshold;
    });
    // Learn time windows from a continuous recording, including held postures.
    if (segment.length >= 7 && active.length >= segment.length / 2) {
      examples.push(signature(segment));
    }
  }
  return examples;
}

function sequenceDistance(a, b) {
  // Align short landmark sequences when the player changes gesture speed.
  const costs = Array.from({length: a.length + 1},
    () => Array(b.length + 1).fill(Infinity));
  costs[0][0] = 0;
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      costs[i][j] = distance(a[i - 1], b[j - 1]) + Math.min(
        costs[i - 1][j], costs[i][j - 1], costs[i - 1][j - 1]);
    }
  }
  return costs[a.length][b.length] / Math.max(a.length, b.length);
}

export function sequenceIdentify(profile, clip) {
  if (DIRECTIONS.some(label => (profile?.examples?.[label]?.length ?? 0) < 2)) {
    return {label: null, confidence: 0, reason: "Complete teaching all four directions first.", ranked: []};
  }
  const ranked = DIRECTIONS.map(label => {
    const distances = profile.examples[label].map(example => sequenceDistance(clip, example))
      .sort((a, b) => a - b);
    return {label, score: (distances[0] + distances[1]) / 2};
  }).sort((a, b) => a.score - b.score);
  const [best, next] = ranked;
  const examples = profile.examples[best.label];
  const spread = examples.map((a, i) => Math.min(...examples
    .filter((_, j) => i !== j).map(b => sequenceDistance(a, b)))).sort((a, b) => a - b);
  const limit = Math.min(0.36, Math.max(0.09, spread[Math.floor(spread.length / 2)] * 2));
  const label = best.score <= limit && best.score < next.score * 0.8 ? best.label : null;
  const confidence = Number.isFinite(best.score) && Number.isFinite(next.score)
    ? Math.max(0, Math.min(Math.exp(-best.score / limit),
      1 - best.score / Math.max(next.score, 0.000001))) : 0;
  return {
    label, ranked, limit, confidence,
    reason: label ? `Matched ${label}` : best.score > limit
      ? `Closest is ${best.label}, but this movement differs from its examples.`
      : `${best.label} and ${next.label} look too similar.`,
  };
}

function descriptor(clip) {
  const result = [];
  for (let joint = 0; joint < 12; joint++) {
    for (let axis = 0; axis < 2; axis++) {
      const values = clip.flatMap(pose => pose[joint] ? [pose[joint][axis]] : []);
      if (values.length < clip.length * 0.75) return null;
      const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
      const variance = values.reduce((sum, value) => sum + (value - mean) ** 2, 0) / values.length;
      result.push(mean, Math.sqrt(variance));
    }
  }
  return result;
}

const fittedModels = new WeakMap();
function fitModel(examples) {
  if (fittedModels.has(examples)) return fittedModels.get(examples);
  const groups = DIRECTIONS.map(label => (examples[label] ?? []).map(descriptor).filter(Boolean));
  if (groups.some(group => group.length < 2)) return null;
  const centers = groups.map(group => group[0].map((_, j) =>
    group.reduce((sum, vector) => sum + vector[j], 0) / group.length));
  const variance = centers[0].map((_, j) => groups.reduce((sum, group, k) =>
    sum + group.reduce((total, vector) => total + (vector[j] - centers[k][j]) ** 2, 0) / group.length, 0) / 4);
  const floor = Math.max(0.0004, variance.reduce((a, b) => a + b, 0) / variance.length * 0.25);
  const weights = variance.map(value => 1 / (value + floor));
  const score = (a, b) => a.reduce((sum, value, j) => sum + (value - b[j]) ** 2 * weights[j], 0) / a.length;
  const limits = groups.map((group, k) => {
    const scores = group.map(vector => {
      const leaveOneOut = centers[k].map((value, j) =>
        (value * group.length - vector[j]) / (group.length - 1));
      return score(vector, leaveOneOut);
    }).sort((a, b) => a - b);
    return Math.max(0.5, scores[Math.floor((scores.length - 1) * 0.9)] * 1.5);
  });
  const model = {centers, score, limits};
  fittedModels.set(examples, model);
  return model;
}

export function identify(profile, clip) {
  const model = fitModel(profile?.examples ?? {});
  const vector = descriptor(clip);
  if (!model || !vector) return {
    label: null, confidence: 0, ranked: [],
    reason: "Insufficient usable torso and leg data.",
  };
  const ranked = DIRECTIONS.map((label, k) => ({
    label, score: model.score(vector, model.centers[k]), limit: model.limits[k],
  })).sort((a, b) => a.score - b.score);
  const [best, next] = ranked;
  const label = best.score <= best.limit && best.score < next.score * 0.8 ? best.label : null;
  // A relative match score with a separate out-of-distribution check.
  const evidence = ranked.map(item => Math.exp(-(item.score - best.score)));
  const confidence = evidence[0] / evidence.reduce((a, b) => a + b, 0)
    * Math.min(1, best.limit / Math.max(best.score, 0.000001));
  return {
    label, ranked, confidence, limit: best.limit,
    reason: label ? `Matched ${label}` : best.score > best.limit
      ? "This movement differs from the recorded data."
      : `${best.label} and ${next.label} remain ambiguous.`,
  };
}

export function recognize(profile, clip) {
  return identify(profile, clip).label;
}

export function analyzeExamples(profile) {
  const rows = [];
  for (const label of DIRECTIONS) {
    const examples = profile.examples[label] ?? [];
    if (examples.length < EXAMPLES) {
      rows.push({label, sample: null, issues: ["Too little usable recording"]});
      continue;
    }
    examples.forEach((example, index) => {
      const own = examples.filter((_, i) => i !== index).map(other => sequenceDistance(example, other));
      const within = own.reduce((sum, value) => sum + value, 0) / own.length;
      const others = DIRECTIONS.filter(other => other !== label).flatMap(other =>
        (profile.examples[other] ?? []).map(clip => ({
          label: other, score: sequenceDistance(example, clip),
        }))).sort((a, b) => a.score - b.score);
      const closest = others[0];
      const motion = Math.max(...example.map(pose => movementDistance(pose, profile.neutral)));
      const issues = [];
      if (!Number.isFinite(within) || !Number.isFinite(motion)) issues.push("Too few visible joints");
      else {
        if (within > 0.36) issues.push("Inconsistent with the other repetitions");
        if (motion < 0.04) issues.push("Too similar to Still");
        const heldOut = identify({...profile, examples: {...profile.examples,
          [label]: examples.filter((_, i) => i !== index)}}, example);
        if (heldOut.label !== label) issues.push(
          heldOut.label ? `Overlaps ${heldOut.label}` : heldOut.reason);
      }
      rows.push({label, sample: index + 1, within, closest, motion, issues});
    });
  }
  const gestures = DIRECTIONS.map(label => {
    const examples = profile.examples[label] ?? [];
    const checks = examples.map((example, index) => identify({
      ...profile, examples: {...profile.examples,
        [label]: examples.filter((_, i) => i !== index)},
    }, example));
    return {
      label, examples: examples.length,
      consistency: checks.length ? checks.filter(check => check.label === label).length / checks.length : 0,
      confidence: checks.length ? checks.reduce((sum, check) => sum + check.confidence, 0) / checks.length : 0,
    };
  });
  return {
    passed: gestures.every(gesture => gesture.examples >= EXAMPLES && gesture.consistency >= 0.7),
    rows, gestures,
  };
}

export class GestureGate {
  neutralFrames = 0;
  armed = false;
  update(still, movement, threshold) {
    if (still) {
      this.neutralFrames++;
      if (this.neutralFrames >= 3) this.armed = true;
      return false;
    }
    this.neutralFrames = 0;
    if (this.armed && Number.isFinite(movement) && movement >= threshold) {
      this.armed = false;
      return true;
    }
    return false;
  }
}

function shuffle(values) {
  const result = [...values];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

export class VoiceCues {
  constructor(engine, Utterance = globalThis.SpeechSynthesisUtterance) {
    this.engine = engine;
    this.Utterance = Utterance;
    this.active = null;
  }
  stop() {
    const active = this.active;
    this.active = null;
    this.engine?.cancel();
    active?.finish();
  }
  say(text) {
    if (!this.engine || !this.Utterance) return Promise.resolve();
    // Only one application cue may own the speech engine at a time.
    if (this.active) return this.active.promise;
    let resolve;
    const promise = new Promise(done => { resolve = done; });
    const cue = new this.Utterance(text);
    cue.lang = "en-US";
    const active = {promise, finish: () => {
      clearTimeout(active.timer);
      if (this.active === active) this.active = null;
      resolve();
    }};
    cue.onend = cue.onerror = active.finish;
    active.timer = setTimeout(() => this.stop(), 6000);
    this.active = active;
    this.engine.speak(cue);
    return promise;
  }
}

if (typeof document !== "undefined" && document.getElementById("gestureScreen")) run();

function run() {
  const element = name => document.getElementById("gesture" + name);
  const prompt = text => {
    if (element("Prompt").textContent !== text) element("Prompt").textContent = text;
  };
  const screen = element("Screen");
  const preview = document.getElementById("cameraPreview");
  const video = preview.querySelector("img");
  const speech = window.speechSynthesis;
  const voice = new VoiceCues(speech);
  function speak(text) {
    if (!screen.open || !element("Audio").checked) return Promise.resolve();
    return voice.say(text);
  }
  function openScreen() {
    if (screen.open) return;
    screen.showModal();
    element("Stage").prepend(video);
    screen.requestFullscreen?.().catch(() => {});
  }
  let profile;
  try { profile = JSON.parse(localStorage.getItem(KEY)); } catch { profile = null; }
  let draft, queue = [], trial, capture, lastSeq, clip = [];
  let validationFailed = false;
  let videoSession = null;
  let gate = new GestureGate();

  function resetMotion() {
    gate = new GestureGate();
    clip = [];
  }

  function startExample() {
    capture = {ready: null, samples: [], neutral: 0, restUntil: performance.now() + 4000};
    element("Meter").hidden = true;
    prompt("Step into frame so your shoulders, hips, knees, and feet are visible.");
    controls();
  }

  async function startVideo(attempt) {
    attempt.videoStarting = true;
    const label = trial.label;
    const phase = trial.check ? "validation" : "training";
    element("VideoStatus").textContent = "Starting video…";
    try {
      const id = globalThis.crypto.randomUUID();
      videoSession ??= globalThis.crypto.randomUUID();
      const session_id = videoSession;
      const response = await fetch("/api/gesture-recording/start", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({id, session_id, label, phase}), signal: AbortSignal.timeout(4000),
      });
      if (!response.ok) throw new Error((await response.json()).detail ?? "Video unavailable.");
      const {directory} = await response.json();
      attempt.video = {id, session_id, label, phase, directory};
      if (capture !== attempt) {
        finishVideo(attempt, "interrupted");
        return;
      }
      element("VideoStatus").textContent = "Recording video";
    } catch (error) {
      if (capture === attempt) retry(`Could not start video. ${error.message}`);
    } finally {
      attempt.videoStarting = false;
    }
  }

  function finishVideo(attempt, outcome) {
    if (!attempt?.video) return;
    const video = attempt.video;
    attempt.video = null;
    if (capture === attempt) element("VideoStatus").textContent = "";
    fetch("/api/gesture-recording/stop", {
      method: "POST", headers: {"Content-Type": "application/json"}, keepalive: true,
      body: JSON.stringify({
        id: video.id, outcome,
        sample_start_s: attempt.samples[0]?.time,
        sample_end_s: attempt.samples.at(-1)?.time,
      }),
    }).then(response => {
      if (!response.ok) throw new Error();
    }).catch(() => {
      if (screen.open) element("VideoStatus").textContent = "Could not confirm video was saved";
    });
    return video;
  }

  function controls() {
    element("Teach").disabled = Boolean(draft);
    element("Retry").disabled = draft ? !trial?.check || Boolean(capture) : !profile;
    element("Sample").disabled = !trial || Boolean(capture);
    if (trial?.label === "ANALYZE" || trial?.label === "REVIEW") element("Sample").disabled = true;
    element("Continue").hidden = trial?.label !== "ANALYZE";
    const videoValidation = Boolean(draft && !draft.matcher && element("Video").checked);
    element("Continue").disabled = !draft?.analysis?.passed && !videoValidation;
    element("Continue").textContent = draft?.matcher
      ? "Use analyzed profile and practice"
      : draft?.analysis?.passed ? "Continue to validation" : "Record validation videos";
    element("Practice").disabled = !profile;
    element("Export").disabled = !profile && !draft;
    element("Profile").textContent = draft ? "Enrollment in progress"
      : profile ? "Saved on this browser" : "No saved gestures";
    const learning = draft ?? profile;
    element("Progress").replaceChildren(...ACTIONS.map(label => {
      const item = document.createElement("span");
      const count = learning?.examples[label]?.length ?? 0;
      const learned = label === "STILL" ? Boolean(learning?.neutral) : count >= EXAMPLES;
      item.textContent = `${label} · ${learned ? "Collected" : "Pending"}`;
      item.classList.toggle("current", trial?.label === label);
      item.classList.toggle("learned", learned);
      return item;
    }));
  }

  function appendVideoLinks(report, phase) {
    for (const video of (draft.videoClips ?? []).filter(video => video.phase === phase)) {
      const item = document.createElement("p");
      const link = document.createElement("a");
      link.href = `/api/gesture-recording/${video.id}/video`;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = `Review ${video.label.toLowerCase()} ${phase} video`;
      item.append(link);
      report.append(item);
    }
  }

  function advance() {
    trial = queue.shift();
    if (trial?.label === "ANALYZE") {
      capture = null;
      voice.stop();
      draft.analysis = analyzeExamples(draft);
      element("Meter").hidden = true;
      const report = element("Analysis");
      report.replaceChildren();
      report.hidden = false;
      for (const gesture of draft.analysis.gestures) {
        const summary = document.createElement("p");
        summary.textContent = `${gesture.label} · ${gesture.examples} usable time windows · ${Math.round(gesture.consistency * 100)}% within-recording consistency · ${Math.round(gesture.confidence * 100)}% match confidence`;
        report.append(summary);
      }
      for (const row of draft.analysis.rows) {
        const item = document.createElement("p");
        item.textContent = `${row.label} · Example ${row.sample ?? "—"} · ${row.issues.length ? row.issues.join(". ") : "Consistent and distinct"}`;
        report.append(item);
      }
      appendVideoLinks(report, "training");
      const bad = !draft.analysis.passed && draft.analysis.rows.find(row => row.issues.length);
      if (bad) element("Direction").value = bad.label;
      prompt(bad ? "Review the flagged examples. Re-teach a direction or record fresh validation videos."
        : draft.matcher ? "Recording analyzed. You can use this profile for practice."
        : "Examples analyzed. Select Continue to check fresh movements.");
      speak(bad ? "Some examples need re-teaching." : "Examples look consistent. Ready for validation.");
    } else if (trial) {
      element("Analysis").hidden = true;
      startExample();
    } else if (validationFailed || !draft.analysis.passed) {
      trial = {label: "REVIEW", check: true};
      element("Meter").hidden = true;
      const report = element("Analysis");
      report.replaceChildren();
      report.hidden = false;
      appendVideoLinks(report, "validation");
      prompt("Validation clips collected. Re-teach the flagged directions to save a practice profile.");
    } else {
      try {
        localStorage.setItem(KEY, JSON.stringify(draft));
        profile = draft;
        speak("Gestures saved. Practice any direction.");
        prompt("Gestures saved. Return to neutral between turns. Try everyday movements to check for accidental turns.");
        if (draft.videoClips?.length) {
          const report = element("Analysis");
          report.replaceChildren();
          report.hidden = false;
          appendVideoLinks(report, "training");
          appendVideoLinks(report, "validation");
        }
      } catch {
        prompt("This browser could not save the profile.");
      }
      draft = null;
      element("Meter").hidden = true;
      resetMotion();
    }
    controls();
  }

  function begin(labels) {
    openScreen();
    element("Feedback").textContent = "";
    validationFailed = false;
    videoSession = null;
    speak("Step into frame.");
    draft = labels.length === 1 ? structuredClone(profile) : {schema: 2, features: "torso-legs", examples: {}};
    for (const direction of labels) draft.examples[direction] = [];
    queue = labels.length === 1 ? [] : [{label: "STILL", title: "Teach your resting stance"}];
    queue.push(...labels.map(label => ({label, title: "Continuous recording"})));
    queue.push({label: "ANALYZE", check: true});
    queue.push(...shuffle(ACTIONS).map(label => ({label, title: "Validation", check: true})));
    element("Heading").textContent = "—";
    element("Action").textContent = "—";
    resetMotion();
    advance();
  }

  element("Teach").onclick = () => begin(DIRECTIONS);
  element("Recover").onclick = async () => {
    try {
      const response = await fetch("/api/gesture-profile/recovered", {cache: "no-store"});
      if (!response.ok) throw new Error("The recovered recording is unavailable.");
      const data = await response.json();
      if (data.profile?.features !== "torso-legs" ||
          DIRECTIONS.some(label => !data.profile.examples?.[label]?.length)) {
        throw new Error("The file does not contain all four body gestures.");
      }
      openScreen();
      draft = data.profile;
      validationFailed = false;
      draft.matcher = "posture-variation-v1";
      draft.validation = "Recorded-data analysis only; fresh-session validation pending";
      queue = [{label: "ANALYZE", check: true}];
      resetMotion();
      advance();
    } catch (error) {
      element("Profile").textContent = error.message;
    }
  };
  element("Continue").onclick = () => {
    if (trial?.label === "ANALYZE" && !element("Continue").disabled) advance();
  };
  element("Video").onchange = controls;
  element("Export").onclick = () => {
    const data = {profile: draft ?? profile, stage: trial ?? "practice",
      feedback: element("Feedback").textContent};
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)],
      {type: "application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = "gesture-profile-diagnostics.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  element("Practice").onclick = () => {
    openScreen();
    element("Feedback").textContent = "";
    prompt("Return to your resting stance, then try a direction.");
  };
  element("Retry").onclick = () => {
    const label = element("Direction").value;
    if (!draft) return begin([label]);
    validationFailed = false;
    draft.examples[label] = [];
    queue = [{label, title: "Continuous recording"}];
    queue.push({label: "ANALYZE", check: true});
    queue.push(...shuffle(ACTIONS).map(direction =>
      ({label: direction, title: "Validation", check: true})));
    advance();
  };
  element("Cancel").onclick = () => screen.close();
  screen.addEventListener("close", () => {
    finishVideo(capture, "interrupted");
    draft = trial = capture = null;
    preview.append(video);
    voice.stop();
    if (document.fullscreenElement === screen) document.exitFullscreen().catch(() => {});
    resetMotion();
    prompt(profile ? "Practice with your saved gestures." : "Stand where the camera can see your whole body.");
    controls();
  });
  window.addEventListener?.("pagehide", () => finishVideo(capture, "interrupted"));
  element("Audio").onchange = () => {
    if (!element("Audio").checked) voice.stop();
  };
  element("Sample").onclick = startExample;

  function retry(message) {
    finishVideo(capture, "rejected");
    capture = null;
    element("VideoStatus").textContent = "";
    element("Meter").hidden = true;
    element("Feedback").textContent = message;
    prompt(message + " Select Retry example to try again.");
    speak(message);
    controls();
  }

  function pauseExample(message) {
    if (!capture) return;
    // One announcement per interruption, even when landmarks flicker.
    voice.stop();
    finishVideo(capture, "interrupted");
    capture = {ready: null, samples: [], neutral: 0};
    capture.paused = true;
    element("Meter").hidden = true;
    prompt(message);
  }

  function completeExample(result, matched = true) {
    element("Feedback").textContent = trial.check
      ? `Asked: ${trial.label} · Recognized: ${result}`
      : `${trial.label} · Example saved`;
    const video = finishVideo(capture, matched ? "accepted" : "rejected");
    if (video) (draft.videoClips ??= []).push(video);
    capture = null;
    validationFailed ||= trial.check && !matched;
    speak("Recording complete. Rest and return to still.");
    advance();
  }

  function enroll(frame, time, points) {
    if (!capture) return;
    const rest = (capture.restUntil ?? 0) - performance.now();
    if (rest > 0) {
      prompt(`Rest · Return to still · Next: ${trial.label} in ${Math.ceil(rest / 1000)}`);
      return;
    }
    const missing = FRAMING.find(([index]) => {
      const [x, y, , visibility] = points[index] ?? [];
      return !(visibility >= 0.5 && x > 0 && x < 1 && y > 0 && y < 1);
    });
    if (!frame || missing) {
      capture.missingSince ??= performance.now();
      if (performance.now() - capture.missingSince < 500) return;
      return pauseExample(points.length && missing
        ? `Tracking paused. Bring your ${missing[1]} into view.`
        : "Tracking paused. Step back into frame to resume.");
    }
    capture.missingSince = null;
    const now = performance.now();
    if (capture.ready === null) {
      capture.stableSince ??= now;
      if (now - capture.stableSince < 800) {
        prompt("Hold your position while tracking settles.");
        return;
      }
      if (voice.active) return;
    }
    if (capture.ready === null) {
      capture.ready = now + 3500;
      const attempt = capture;
      speak(trial.label === "STILL" ? "Get ready to hold still." : `Get ready for ${trial.label.toLowerCase()}.`)
        .then(() => { if (capture === attempt) attempt.ready = performance.now() + 2000; });
    }
    if (now < capture.ready) {
      prompt(`${trial.label} · ${trial.title} · ${Math.ceil((capture.ready - now) / 1000)}`);
      return;
    }
    // Let the preparation instruction finish before issuing the action cue.
    if (!capture.cued && !capture.samples.length &&
        voice.active) return;
    if (capture.videoStarting) return;
    if (!capture.samples.length && element("Video").checked && !capture.video) {
      startVideo(capture);
      return;
    }
    const meter = element("Meter");
    if (trial.label === "STILL") {
      if (!capture.samples.length) speak("Hold still.");
      prompt("Stay still now. Breathe normally.");
      capture.samples.push({time, frame});
      meter.hidden = false;
      meter.value = Math.min(1, (time - capture.samples[0].time) / 2);
      if (time - capture.samples[0].time < 2) return;
      if (capture.samples.length < 10) return retry("Too few neutral samples.");
      const frames = capture.samples.map(s => s.frame);
      if (trial.check) {
        const matching = frames.filter(f =>
          distance(normalize(f, draft.origin), draft.neutral) < draft.onset * 0.75);
        if (matching.length < frames.length * 0.8) {
          if (capture.video) return completeExample("No match", false);
          return retry("Still did not match your resting stance. Return to the same spot.");
        }
        return completeExample("STILL");
      }
      const origin = frames[0];
      draft.origin = {hip: origin.hip, scale: origin.scale};
      draft.neutral = normalize(origin, draft.origin);
      const noise = frames.map(f => distance(normalize(f, draft.origin), draft.neutral))
        .filter(Number.isFinite).sort((a, b) => a - b);
      if (noise.length < 10) return retry("Too few joints stayed visible.");
      draft.onset = Math.max(0.075, noise[Math.floor(noise.length * 0.9)] * 1.4);
      const movementNoise = frames.map(f => movementDistance(normalize(f, draft.origin), draft.neutral))
        .filter(Number.isFinite).sort((a, b) => a - b);
      draft.movementOnset = Math.max(0.09, movementNoise[Math.floor(movementNoise.length * 0.9)] * 1.5);
    } else {
      const pose = normalize(frame, draft.origin);
      if (!capture.cued) {
        capture.cued = true;
        const attempt = capture;
        prompt(trial.check ? `Go · ${trial.label}. Show your gesture, then return to still.`
          : `Go · ${trial.label}. Keep doing your movement or hold your chosen posture.`);
        speak(trial.check ? `${trial.label.toLowerCase()}. Go.`
          : `${trial.label.toLowerCase()}. Keep moving, or hold your chosen posture.`).then(() => {
          if (capture === attempt) attempt.goAt = performance.now();
        });
      }
      // Capture a fixed window from the cue instead of requiring an unknown
      // custom action to cross a threshold before it can be learned.
      capture.samples.push({time, pose});
      meter.hidden = false;
      const duration = trial.check ? 2200 : RECORDING_SECONDS * 1000;
      meter.value = capture.goAt ? Math.min(1, (now - capture.goAt) / duration) : 0;
      if (!trial.check && capture.goAt) {
        prompt(`Recording ${trial.label} · ${Math.max(0, Math.ceil((duration - now + capture.goAt) / 1000))} seconds left. Continue your movement or hold your posture.`);
      }
      if (!capture.goAt || now - capture.goAt < duration) return;
      if (capture.samples.length < 7) return retry("Too few frames captured for this repetition.");
      const example = gestureSignature(capture.samples, draft);
      const motion = Math.max(...capture.samples.map(sample =>
        movementDistance(sample.pose, draft.neutral)).filter(Number.isFinite));
      if (motion < 0.04) return retry("This recording looks too similar to Still. Show a distinct movement or posture.");
      if (trial.check) {
        const result = recognize(draft, example);
        if (result !== trial.label) {
          element("Direction").value = trial.label;
          if (capture.video) return completeExample(result ?? "No match", false);
          retry(`Asked: ${trial.label} · Recognized: ${result ?? "No match"}.`);
          return;
        }
      } else {
        const extracted = extractExamples(capture.samples, draft);
        draft.recordings ??= {};
        draft.recordings[trial.label] = {durationSeconds: duration / 1000,
          frames: capture.samples, extracted: extracted.length};
        if (extracted.length < EXAMPLES) {
          return retry("Too little usable recording differed from Still. Keep your chosen movement or posture visible for more of the recording.");
        }
        draft.examples[trial.label] = extracted;
      }
    }
    completeExample(trial.label);
  }

  function practice(frame, time) {
    if (!frame) {
      resetMotion();
      element("Heading").textContent = "—";
      element("Action").textContent = "—";
      prompt("Waiting for reliable body tracking.");
      return;
    }
    const pose = normalize(frame, profile.origin);
    const offset = distance(pose, profile.neutral);
    const movement = movementDistance(pose, profile.neutral);
    if (!clip.length) {
      const still = offset < profile.onset * 0.75;
      if (gate.update(still, movement, profile.movementOnset ?? profile.onset)) {
        clip.push({time, pose});
        element("Action").textContent = "…";
        prompt("Recording your gesture…");
      }
      if (still && gate.armed) {
        element("Action").textContent = "STILL";
        prompt("Ready. Show one of your gestures.");
      }
      if (!still && !clip.length) {
        element("Action").textContent = gate.armed ? "Waiting for movement" : "Return to still";
      }
      return;
    }
    clip.push({time, pose});
    if (time - clip[0].time < WINDOW) return;
    const result = clip.length >= 7 ? identify(profile, signature(clip))
      : {label: null, confidence: 0, reason: "Too few tracked frames.", ranked: []};
    const match = result.label;
    element("Feedback").textContent = `${result.reason} · Match confidence ${Math.round(result.confidence * 100)}%. ` + result.ranked.map(
      item => `${item.label}: ${item.score.toFixed(3)}`).join(" · ");
    element("Action").textContent = match ?? "No match";
    if (match) element("Heading").textContent = `${ARROWS[match]} ${match}`;
    prompt(match ? "Heading selected. Return to neutral for the next gesture."
      : "No confident match. Return to neutral and try again.");
    resetMotion();
  }

  let lastTime;
  async function poll() {
    try {
      const response = await fetch("/api/body", {cache: "no-store", signal: AbortSignal.timeout(800)});
      if (!response.ok) throw new Error("Body sample unavailable");
      const {seq, time, points, aspect} = await response.json();
      const frame = features(points, aspect);
      if (!frame || seq !== lastSeq) {
        if (frame && lastTime != null && (time < lastTime || time - lastTime > 0.45)) {
          if (capture) pauseExample("Tracking paused. Waiting for fresh frames.");
          resetMotion();
        }
        lastSeq = seq;
        lastTime = frame ? time : null;
        if (draft) enroll(frame, time, points);
        else if (profile && screen.open) practice(frame, time);
      }
    } catch {
      lastTime = null;
      resetMotion();
      if (capture) pauseExample("Tracking paused. Waiting for the camera service.");
      if (!draft && profile && screen.open) practice(null);
    }
    setTimeout(poll, 30);
  }
  if (profile) prompt("Return to neutral, then try one of your saved gestures.");
  else prompt("Teach a body profile using your torso and legs. Arm swings are ignored.");
  controls();
  poll();
}
