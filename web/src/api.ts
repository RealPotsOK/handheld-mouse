import {createContext, createElement, useCallback, useContext, useEffect, useRef, useState} from "react";
import type {ReactNode} from "react";

// Snapshot shapes returned by the Python service. Only fields the UI uses are typed.

export type Nullable<T> = T | null;

export interface HandleSnapshot {
  enabled: boolean;
  link: string;
  device: string;
  button_states: Record<"F1" | "F2" | "F3" | "F4" | "T", boolean>;
  packet_age_ms: Nullable<number>;
  rssi: Nullable<number>;
  valid_packets: number;
  invalid_packets: number;
  bind_host: Nullable<string>;
  port: Nullable<number>;
  last_error: Nullable<string>;
}

export interface ControllerSnapshot {
  enabled: boolean;
  link: string;
  port: Nullable<string>;
  button_states: Record<"GAZE" | "MOVE" | "LEFT" | "RIGHT" | "SCROLL", boolean>;
  imu_ready: boolean;
  still: boolean;
  gyro_dps: Nullable<number[]>;
  accel_g: Nullable<number[]>;
  frame_age_ms: Nullable<number>;
  frame_rate_hz: Nullable<number>;
  frames: number;
  sequence_gaps: number;
  last_error: Nullable<string>;
}

export interface MouseSnapshot {
  state: string;
  armed: boolean;
  reason: string;
  available: boolean;
  adapter: string;
  unavailable_reason: Nullable<string>;
  last_error: Nullable<string>;
  held: string[];
  head_mode: "clutch" | "off";
  head_calibrated: boolean;
  head_calibrated_displays: number;
  gaze_uses_eyes: boolean;
  head_target: Nullable<number[]>;
  head_display: Nullable<number>;
  gaze_jumps: number;
  clutch: "move"[];
  aiming: boolean;
  scrolling: boolean;
  menu: boolean;
  cue: Nullable<{kind: "console" | "back"; message: string; progress?: number}>;
  console_opens: number;
  teach: Nullable<{state: "capturing" | "saved" | "failed"; message: string}>;
  posture: Nullable<{label: Nullable<string>; novel_cm: Nullable<number>; novel: boolean}>;
  gaze_learning: {
    clicks_learned: number;
    recent_error: Nullable<number>;
    recent_clicks: number;
    refits: number;
    rejected_refits: number;
    refined: boolean;
    refitting: boolean;
    taught: number;
    counts: {taught: number; thumb: number; click: number; pause?: number};
    rejected_clicks: {no_gaze: number; too_far: number};
    faded: number;
    typical_error: number;
    plausible_limit: number;
    corrections: Record<string, {samples: number}>;
    last_teach: Nullable<{point: [number, number]; error: number; after?: number; new_position?: boolean}>;
    per_display: Record<string, number>;
    per_posture: Record<string, number>;
    generalization: Nullable<Generalization>;
    shadow: Shadow;
  };
  display_count: number;
  displays: number[][];
  main_display: number[];
}

export interface KeyboardSnapshot {
  state: string;
  armed: boolean;
  paused: boolean;
  adapter: string;
  available: boolean;
  unavailable_reason: Nullable<string>;
  mapping: Record<"F1" | "F2" | "F3", string>;
  pressed_keys: string[];
  last_error: Nullable<string>;
  reason: string;
}

export interface InputSnapshot {
  handle: HandleSnapshot;
  controller: ControllerSnapshot;
  mouse: MouseSnapshot;
  keyboard: KeyboardSnapshot;
}

export interface TrackingSnapshot extends InputSnapshot {
  service: string;
  backend: Nullable<string>;
  tracking: string;
  message: string;
  camera_open: boolean;
  camera_index: number;
  resolution: number[];
  capture_fps: number;
  inference_fps: number;
  frame_age_ms: Nullable<number>;
  inference_ms: Nullable<number>;
  frames_captured: number;
  frames_inferred: number;
  frames_skipped: number;
  pose_detected: boolean;
  faces_detected: number;
  landmarks: Record<string, Nullable<number>>;
  head: {yaw: Nullable<number>; pitch: Nullable<number>; roll: Nullable<number>};
  eyes: {x: Nullable<number>; y: Nullable<number>; open: Nullable<number>};
  recording: boolean;
  recording_name: Nullable<string>;
  face_tracking: boolean;
}

export interface GazeModelSummary {
  saved: boolean;
  matches_displays: boolean;
  uses_eyes: boolean;
  uses_position: boolean;
  uses_lids: boolean;
  kind: Nullable<"linear" | "geometric">;
  calibrated_displays: number;
  training_error: Nullable<number>;
  validation_error: Nullable<number>;
  per_display_error: Record<string, number>;
}

// HTTP helpers ------------------------------------------------------------------------------

export class ApiError extends Error {}

export async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path, {cache: "no-store"});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(data.detail ?? `Request failed (${response.status})`);
  return data as T;
}

export async function send<T = unknown>(path: string, body?: unknown, method = "POST"): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: body === undefined ? undefined : {"Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(data.detail ?? `Request failed (${response.status})`);
  return data as T;
}

// Live data ---------------------------------------------------------------------------------

export function usePoll<T>(path: string, intervalMs: number, enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pending = useRef(false);
  const refresh = useCallback(async () => {
    if (pending.current) return;
    pending.current = true;
    try {
      setData(await getJson<T>(path));
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      pending.current = false;
    }
  }, [path]);
  useEffect(() => {
    if (!enabled) return;
    refresh();
    const timer = window.setInterval(refresh, intervalMs);
    return () => window.clearInterval(timer);
  }, [refresh, intervalMs, enabled]);
  return {data, error, refresh};
}

interface Live {
  tracking: TrackingSnapshot | null;
  input: InputSnapshot | null;
  online: boolean;
  refresh: () => void;
}

const LiveContext = createContext<Live>({tracking: null, input: null, online: false, refresh: () => {}});

/** Polls tracking state slowly and controller/mouse/keyboard input quickly for the whole app. */
export function LiveProvider({children}: {children: ReactNode}) {
  const tracking = usePoll<TrackingSnapshot>("/api/state", 750);
  const input = usePoll<InputSnapshot>("/api/input", 100);
  const refresh = useCallback(() => {
    tracking.refresh();
    input.refresh();
  }, [tracking.refresh, input.refresh]);
  const value: Live = {
    tracking: tracking.data,
    input: input.data ?? tracking.data,
    online: tracking.error === null && tracking.data !== null,
    refresh,
  };
  return createElement(LiveContext.Provider, {value}, children);
}

export const useLive = () => useContext(LiveContext);

/** Runs a server action, tracking busy state and the last error message. */
export function useAction() {
  const {refresh} = useLive();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(
    async (action: () => Promise<unknown>) => {
      setBusy(true);
      setError(null);
      try {
        await action();
        return true;
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : String(caught));
        return false;
      } finally {
        setBusy(false);
        refresh();
      }
    },
    [refresh],
  );
  return {busy, error, setError, run};
}

export const fixed = (value: Nullable<number> | undefined, digits = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(digits);

export interface HeldOut {
  error: number;
  mean?: number;
  calibration: number;
  points: number;
  wrong?: number;
}

export interface ShadowStats {
  events: number;
  wrong: number;
  distance: number;
}

export interface ShadowPredictor {
  all: Nullable<ShadowStats>;
  known: Nullable<ShadowStats>;
  new: Nullable<ShadowStats>;
}

export interface Shadow {
  calibration: ShadowPredictor;
  refit: ShadowPredictor;
  using: "calibration" | "refit";
  decided_by: "calibration" | "held-out" | "real use";
  needed: number;
}

export interface Generalization {
  spot: Nullable<HeldOut>;
  seat: Nullable<HeldOut>;
  refit: boolean;
  other: {spot: Nullable<HeldOut>; seat: Nullable<HeldOut>};
}
