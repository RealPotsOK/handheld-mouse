import {BrowserRouter, NavLink, Navigate, Route, Routes} from "react-router-dom";

import {LiveProvider, send, useAction, useLive} from "./api";
import {Badge, linkTone} from "./components/ui";
import type {Tone} from "./components/ui";
import Calibrate from "./pages/Calibrate";
import Camera from "./pages/Camera";
import Controller from "./pages/Controller";
import Gestures from "./pages/Gestures";
import Keyboard from "./pages/Keyboard";
import Mouse from "./pages/Mouse";
import Overview from "./pages/Overview";

const NAV: {to: string; label: string; icon: string}[] = [
  {to: "/", label: "Overview", icon: "◎"},
  {to: "/camera", label: "Camera & tracking", icon: "◉"},
  {to: "/controller", label: "Controller", icon: "⌁"},
  {to: "/mouse", label: "Mouse & gaze", icon: "➚"},
  {to: "/keyboard", label: "Keyboard output", icon: "⌨"},
  {to: "/gestures", label: "Body gestures", icon: "☍"},
];

function useNavTones(): Record<string, Tone> {
  const {tracking, input} = useLive();
  return {
    "/camera": tracking ? linkTone(tracking.tracking) : "off",
    "/controller": input?.controller.enabled ? linkTone(input.controller.link) : "off",
    "/mouse": input?.mouse.armed ? "good" : input?.mouse.available ? "info" : "off",
    "/keyboard": input?.keyboard.armed ? "good" : "off",
  };
}

function StatusBar() {
  const {tracking, input, online} = useLive();
  const {run, busy, error} = useAction();
  const armed = Boolean(input?.mouse.armed || input?.keyboard.armed || input?.keyboard.paused);
  const disarmAll = () =>
    run(async () => {
      await Promise.allSettled([send("/api/mouse/disarm"), send("/api/control/disarm")]);
    });
  if (!online) {
    return (
      <div className="topbar">
        <Badge tone="bad">Service offline</Badge>
        <span className="muted small">Start GestureGame from Terminal, then this page reconnects automatically.</span>
      </div>
    );
  }
  return (
    <div className="topbar">
      <Badge tone={linkTone(tracking?.tracking)}>Camera {tracking?.tracking ?? "—"}</Badge>
      <Badge tone={tracking?.faces_detected === 1 ? "good" : "off"}>
        {tracking?.faces_detected === 1 ? (tracking.eyes.x !== null ? "Face + eyes" : "Face") : "No face"}
      </Badge>
      <Badge tone={input?.controller.enabled ? linkTone(input.controller.link) : "off"}>
        Controller {input?.controller.enabled ? input.controller.link : "off"}
      </Badge>
      <Badge tone={input?.mouse.armed ? "good" : "off"}>Mouse {input?.mouse.state ?? "—"}</Badge>
      {input?.keyboard.state !== "DISARMED" && (
        <Badge tone={linkTone(input?.keyboard.state)}>Keys {input?.keyboard.state}</Badge>
      )}
      <span className="spacer" />
      {error && <span className="tone-bad small">{error}</span>}
      <button className="danger" disabled={!armed || busy} onClick={disarmAll} title="Disarm mouse and keyboard output">
        Disarm all
      </button>
    </div>
  );
}

function Layout() {
  const tones = useNavTones();
  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Sections">
        <div className="brand">
          <strong>GestureGame</strong>
          <span>Control Center</span>
        </div>
        {NAV.map(item => (
          <NavLink key={item.to} to={item.to} end={item.to === "/"} className="nav-link">
            <span className="icon">{item.icon}</span>
            {item.label}
            {tones[item.to] && tones[item.to] !== "off" && <span className={`nav-dot tone-${tones[item.to]}`} style={{background: "currentColor"}} />}
          </NavLink>
        ))}
        <a className="nav-link" href="/game">
          <span className="icon">▶</span>Forward Run Lab
        </a>
        <div className="sidebar-foot">Local service · nothing leaves this computer</div>
      </nav>
      <div className="main">
        <StatusBar />
        <main className="content">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/camera" element={<Camera />} />
            <Route path="/controller" element={<Controller />} />
            <Route path="/mouse" element={<Mouse />} />
            <Route path="/keyboard" element={<Keyboard />} />
            <Route path="/gestures" element={<Gestures />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <LiveProvider>
        <Routes>
          <Route path="/calibrate" element={<Calibrate />} />
          <Route path="*" element={<Layout />} />
        </Routes>
      </LiveProvider>
    </BrowserRouter>
  );
}
