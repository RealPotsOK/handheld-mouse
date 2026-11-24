import {readFileSync} from "node:fs";
import {identify, sequenceIdentify, analyzeExamples} from "../src/gesture_game/static/gestures.mjs";

const input = JSON.parse(readFileSync(process.argv[2], "utf8"));
const profile = input.profile ?? input;
const labels = ["FORWARD", "BACKWARD", "LEFT", "RIGHT"];
const report = {recordings: {}, blockedEvaluation: {}};
for (const label of labels) {
  const frames = profile.recordings?.[label]?.frames ?? [];
  report.recordings[label] = {
    frames: frames.length,
    observedSeconds: frames.length ? frames.at(-1).time - frames[0].time : 0,
    windows: profile.examples[label].length,
  };
}
for (const [name, classify] of Object.entries({previous: sequenceIdentify, updated: identify})) {
  const results = [];
  for (let fold = 0; fold < 3; fold++) {
    const train = {};
    const tests = [];
    for (const label of labels) {
      const examples = profile.examples[label];
      const start = Math.floor(examples.length * fold / 3);
      const end = Math.floor(examples.length * (fold + 1) / 3);
      // Exclude neighboring windows too, to reduce temporal leakage.
      train[label] = examples.filter((_, i) => i < start - 1 || i > end);
      tests.push(...examples.slice(start, end).map(clip => ({label, clip})));
    }
    for (const test of tests) {
      const match = classify({...profile, examples: train}, test.clip);
      results.push({expected: test.label, predicted: match.label,
        closest: match.ranked[0]?.label, confidence: match.confidence});
    }
  }
  report.blockedEvaluation[name] = {
    total: results.length,
    correctlyAccepted: results.filter(row => row.predicted === row.expected).length,
    rejected: results.filter(row => !row.predicted).length,
    wronglyAccepted: results.filter(row => row.predicted && row.predicted !== row.expected).length,
    nearestCorrect: results.filter(row => row.closest === row.expected).length,
    directions: Object.fromEntries(labels.map(label => {
      const rows = results.filter(row => row.expected === label);
      return [label, {total: rows.length,
        correct: rows.filter(row => row.predicted === label).length,
        rejected: rows.filter(row => !row.predicted).length,
        meanConfidence: rows.reduce((sum, row) => sum + row.confidence, 0) / rows.length}];
    })),
    results,
  };
}
report.analysis = analyzeExamples(profile);
report.limitation = "Contiguous blocks from one recording per direction. Separate-session accuracy is unmeasured.";
console.log(JSON.stringify(report, null, 2));
