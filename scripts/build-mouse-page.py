"""Builds button-handler/web/mouse-settings.html, the settings page for the mouse firmware.

It is the GestureGame app's own page (src/gesture_game/static/index.html) with a small Web Serial
layer in front: the page's requests to the app (/api/state, /api/settings, ...) are answered by the
controller over the USB cable instead, so both pages stay the same. Run it after changing
index.html:

    uv run python scripts/build-mouse-page.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gesture_game.user_settings import AXIS_LABELS, BUTTON_LABELS, PIN_LABELS, ROLE_LABELS  # noqa: E402

PAGE = ROOT / "src" / "gesture_game" / "static" / "index.html"
OUT = ROOT / "button-handler" / "web" / "mouse-settings.html"

# The button actions the mouse firmware has (no keyboard: no Escape; Back is mouse button 4).
ROLES = {
    **{key: ROLE_LABELS[key] for key in ("toggle_move", "left_click", "right_click", "scroll", "pause_move", "middle_click")},
    "back": "Back (mouse button 4: browsers and most apps, not Safari or Finder)",
    "none": ROLE_LABELS["none"],
}
LABELS = {"buttons": BUTTON_LABELS, "roles": ROLES, "axes": AXIS_LABELS, "pins": PIN_LABELS}

CSS = """
  /* Mouse firmware page: no arming (the controller is always a mouse). */
  #arm, #disarm, #auto-badge, details[data-key="arming"], #app-record-card { display: none !important; }
  #connect-card .row { justify-content: space-between; }
"""

CONNECT = """
  <section class="card" id="connect-card">
    <h2>Controller over USB</h2>
    <div class="row">
      <span id="connect-status">Plug the controller in with USB, then select Connect and pick it from the list.</span>
      <button class="primary" id="connect">Connect</button>
    </div>
    <div class="row small muted" style="margin-top:8px">
      <span>Already set up the GestureGame app? Load its settings here (data/controller-settings.json in the
        GestureGame folder), then Save.</span>
      <label class="link" style="cursor:pointer;text-decoration:underline">Load app settings<input type="file" id="import" accept=".json,application/json" hidden></label>
    </div>
    <div class="msg err" id="connect-error" hidden></div>
  </section>
"""

RECORD = """
  <section class="card" id="record-card">
    <h2>Record a movement</h2>
    <p class="muted small" style="margin:0 0 8px">Records every motion reading (200 a second) and what the
      controller sent, then saves it as a file, for looking at exactly how a movement comes out.</p>
    <div class="row">
      <select id="record-seconds"><option value="5">5 s</option><option value="10" selected>10 s</option>
        <option value="20">20 s</option><option value="30">30 s</option></select>
      <button id="record">Record</button>
      <span class="small" id="record-status"></span>
    </div>
  </section>
"""

SHIM = r"""
<script>
// Web Serial in place of the GestureGame app: the page below asks /api/... as it does in the app,
// and this answers from the controller itself (mouse firmware, USB cable).
(() => {
  const LABELS = __LABELS__;
  const BUTTONS = ["GAZE", "MOVE", "LEFT", "RIGHT", "SCROLL"];
  const encoder = new TextEncoder();
  const GG = { writer: null, live: null, liveAt: 0, settings: null, defaults: null, connected: false, waiters: [] };
  let markConnected;
  const connected = new Promise((resolve) => { markConnected = resolve; });
  const $ = (id) => document.getElementById(id);

  function status(text, error) {
    $("connect-status").textContent = text;
    $("connect-error").hidden = !error;
    $("connect-error").textContent = error || "";
  }

  function handle(line) {
    if (line.startsWith("r ")) {
      if (GG.recording) GG.recording.push(line.slice(2));
      return;
    }
    if (line.startsWith("live ")) {
      try { GG.live = JSON.parse(line.slice(5)); GG.liveAt = Date.now(); } catch { /* A torn line. */ }
      return;
    }
    const waiter = GG.waiters[0];
    if (waiter && waiter.test(line)) {
      GG.waiters.shift();
      clearTimeout(waiter.timer);
      waiter.resolve(line);
    }
  }

  // Sends one command and waits for the reply line that `test` accepts.
  function command(text, test) {
    if (!GG.writer) return Promise.reject(new Error("The controller is not connected"));
    const reply = new Promise((resolve, reject) => {
      const waiter = { test, resolve };
      waiter.timer = setTimeout(() => {
        GG.waiters.splice(GG.waiters.indexOf(waiter), 1);
        reject(new Error("The controller did not answer"));
      }, 3000);
      GG.waiters.push(waiter);
    });
    return GG.writer.write(encoder.encode(text + "\n")).then(() => reply);
  }

  async function readSettings(name) {
    const line = await command(name === "defaults" ? "getdefaults" : "get", (l) => l.startsWith(name + " "));
    return JSON.parse(line.slice(name.length + 1));
  }

  async function readLoop(port) {
    const decoder = new TextDecoderStream();
    port.readable.pipeTo(decoder.writable).catch(() => {});
    const reader = decoder.readable.getReader();
    let buffer = "";
    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        let end;
        while ((end = buffer.indexOf("\n")) >= 0) {
          handle(buffer.slice(0, end).trim());
          buffer = buffer.slice(end + 1);
        }
      }
    } catch { /* Unplugged. */ }
    GG.connected = false;
    GG.writer = null;
    $("connect").hidden = false;
    status("Disconnected. Plug the controller in again and select Connect.");
  }

  async function connect() {
    if (!("serial" in navigator)) {
      status("", "This page needs Chrome or Edge on a computer: Safari and Firefox can't talk to the controller.");
      return;
    }
    try {
      const port = await navigator.serial.requestPort();
      await port.open({ baudRate: 115200 });
      GG.writer = port.writable.getWriter();
      readLoop(port);
      await GG.writer.write(encoder.encode("live off\n"));
      const info = await command("info", (l) => l.startsWith("info "));
      if (!info.includes("gesturegame-mouse 3")) throw new Error("This controller has other firmware: flash XIAO_ESP32S3_Mouse first.");
      GG.settings = await readSettings("settings");
      GG.defaults = await readSettings("defaults");
      await GG.writer.write(encoder.encode("live on\n"));
      GG.connected = true;
      $("connect").hidden = true;
      status("Connected. Changes are saved on the controller and work on any computer, USB or Bluetooth.");
      markConnected();
      if (typeof window.loadSettings === "function" && window.ggLoadedOnce) window.loadSettings();
      window.ggLoadedOnce = true;
    } catch (error) {
      status("", "Could not connect: " + (error.message || error));
    }
  }

  function reply() {
    return { settings: GG.settings, defaults: GG.defaults, file: "the controller", load_error: null, labels: LABELS };
  }

  async function save(form) {
    const lines = [`set orient ${form.orient_forward} ${form.orient_up}`];
    for (const [key, value] of Object.entries(form)) {
      if (["orient_forward", "orient_up", "settings_version", "auto_arm"].includes(key)) continue;
      if (key === "pins" || key === "buttons") {
        for (const [name, item] of Object.entries(value)) lines.push(`set ${key}.${name} ${item}`);
      } else {
        lines.push(`set ${key} ${value}`);
      }
    }
    try {
      for (const line of lines) {
        const answer = await command(line, (l) => l.startsWith("ok ") || l.startsWith("err "));
        if (answer.startsWith("err ")) throw new Error("the controller refused " + line.slice(4));
      }
      const saved = await command("save", (l) => l === "saved" || l.startsWith("err "));
      if (saved !== "saved") throw new Error("the controller could not store them");
    } finally {
      GG.settings = await readSettings("settings");
    }
    return reply();
  }

  function state() {
    const live = GG.live;
    const ok = GG.connected && live && Date.now() - GG.liveAt < 2000;
    if (!ok) {
      return {
        controller: { link: GG.connected ? "CONNECTING" : "SEARCHING", port: "", last_error: GG.connected ? null : "Not connected: select Connect above", pins_down: [] },
        mouse: { armed: false, state: "DISARMED", moving: false, available: true, reason: "", rates: null, buttons_down: [], auto_arm: false },
        page: null,
      };
    }
    const pins = [];
    for (let d = 0; d <= 10; d++) if (live.pins & (1 << d)) pins.push("D" + d);
    const reason = !live.found ? "Motion sensor not found: check its wiring (SDA D4, SCL D5)."
      : !live.imu ? "Hold the controller still: calibrating the gyro."
      : (live.usb ? "Working as a USB mouse." : live.ble ? "Working as a Bluetooth mouse." : "Not connected to a computer as a mouse.")
        + " The button set to Toggle pointer movement turns movement on and off.";
    return {
      controller: { link: "ACTIVE", port: live.usb ? "USB" : "", last_error: null, pins_down: pins, accel_g: live.accel,
                    imu_ready: !!live.imu, frame_rate_hz: live.hz, angle_deg: live.angle },
      mouse: { armed: true, state: "ARMED", moving: !!live.moving, paused: !!live.paused, available: true, reason,
               last_error: null, roll_deg: live.roll, rates: live.rates, edge_deg: live.edge, auto_arm: false,
               buttons_down: BUTTONS.filter((_, i) => live.buttons & (1 << i)) },
      page: null,
    };
  }

  const json = (body, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const path = new URL(typeof input === "string" ? input : input.url, location.href).pathname;
    if (!path.startsWith("/api/")) return realFetch(input, init);
    const method = (init.method || "GET").toUpperCase();
    try {
      if (path === "/api/state") return json(state());
      if (path === "/api/settings" && method === "GET") { await connected; return json(reply()); }
      if (path === "/api/settings" && method === "PUT") return json(await save(JSON.parse(init.body)));
      if (path === "/api/controller/recalibrate") {
        await command("recal", (l) => l.startsWith("ok recal") || l.startsWith("err "));
        return json({ ok: true });
      }
      if (path === "/api/mouse/arm" || path === "/api/mouse/disarm") return json(state().mouse);
      if (path === "/api/straighten/start") {
        const answer = await command("straighten start", (l) => l.startsWith("ok straighten") || l.startsWith("err "));
        if (answer.startsWith("err ")) throw new Error(answer.slice(4));
        return json({ ok: true });
      }
      if (path === "/api/straighten/finish") {
        const answer = await command("straighten end", (l) => l.startsWith("straighten ") || l.startsWith("err "));
        if (answer.startsWith("err ")) throw new Error(answer.slice(4));
        return json({ degrees: Number(answer.split(" ")[1]) });
      }
    } catch (error) {
      return json({ detail: error.message || String(error) }, 422);
    }
    return json({ detail: "Not found" }, 404);
  };
  // The GestureGame app's settings file has the same names: fill the form from it (Save stores it).
  async function importFile(file) {
    try {
      if (!window.ggLoadedOnce) throw new Error("connect the controller first");
      const loaded = JSON.parse(await file.text());
      if (typeof loaded.scroll_acceleration === "boolean") loaded.scroll_acceleration = loaded.scroll_acceleration ? 0.5 : 0;
      const roles = Object.keys(LABELS.roles);
      const merged = { ...GG.settings, ...loaded, pins: { ...GG.settings.pins, ...(loaded.pins || {}) },
                       buttons: { ...GG.settings.buttons, ...(loaded.buttons || {}) } };
      for (const name of BUTTONS) {
        const role = merged.buttons[name];
        if (!roles.includes(role)) merged.buttons[name] = role === "escape_back" ? "back" : "none";
      }
      window.fillForm(merged);
      window.changed();
      status("Loaded " + file.name + ": check the settings, then select Save.");
    } catch (error) {
      status("", "Could not load that file: " + (error.message || error));
    }
  }

  // Records every sample for a few seconds and downloads it as a CSV file.
  async function record() {
    const seconds = Number($("record-seconds").value);
    $("record").disabled = true;
    try {
      GG.recording = [];
      await command(`rec ${seconds}`, (l) => l.startsWith("ok rec") || l.startsWith("err "));
      for (let left = seconds; left > 0; left--) {
        $("record-status").textContent = `Recording… ${left} s`;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      await new Promise((resolve) => setTimeout(resolve, 300));
      const rows = GG.recording;
      GG.recording = null;
      const csv = "t_ms,gyro_x,gyro_y,gyro_z,accel_x,accel_y,accel_z,counts_x,counts_y,buttons\n"
        + rows.map((row) => row.trim().split(/\s+/).join(",")).join("\n") + "\n";
      const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, "").replace("T", "-");
      const link = Object.assign(document.createElement("a"), {
        href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: `gesture-recording-${stamp}.csv`,
      });
      link.click();
      $("record-status").textContent = `Saved ${rows.length} samples as ${link.download} (in Downloads).`;
    } catch (error) {
      GG.recording = null;
      $("record-status").textContent = "Could not record: " + (error.message || error);
    }
    $("record").disabled = false;
  }

  window.ggConnect = connect;
  window.ggImport = importFile;
  document.addEventListener("DOMContentLoaded", () => {
    $("connect").onclick = connect;
    $("record").onclick = record;
    $("import").onchange = (event) => { if (event.target.files[0]) importFile(event.target.files[0]); event.target.value = ""; };
  });
})();
</script>
"""

# (old, new) replacements in the app's page; each must match exactly once.
REPLACEMENTS = [
    ("<title>GestureGame controller</title>", "<title>GestureGame Mouse settings</title>"),
    ("<h1>GestureGame controller</h1>", "<h1>GestureGame Mouse</h1>"),
    (
        '<p class="sub">Arm the controller to let it drive the pointer. Then use the button set to toggle movement (the thumb by default).</p>',
        '<p class="sub">Settings for the controller with the mouse firmware: it works as a USB or Bluetooth mouse on '
        "its own, with no app running. Changes are stored on the controller.</p>\n" + CONNECT + RECORD,
    ),
    ("</style>", CSS + "</style>"),
    ("<script>", SHIM + "<script>"),
    ('armed ? "Armed"', 'armed ? "Ready"'),
    ('$("recalibrate").disabled = armed || !live;', '$("recalibrate").disabled = !live;  // Always a mouse: recalibrate any time.'),
    ("Saved · loads again next time you start GestureGame", "Saved on the controller"),
    (
        "Hold the scroll button and rotate. The pointer stays still while you scroll.",
        "Hold the scroll button and rotate. The pointer stays still while you scroll. As a mouse, the controller "
        "scrolls in mouse-wheel notches, so very slow scrolling steps.",
    ),
]


def build() -> str:
    page = PAGE.read_text(encoding="utf-8")
    for old, new in REPLACEMENTS:
        count = page.count(old)
        if count != 1:
            raise SystemExit(f"index.html changed: expected one {old[:60]!r}, found {count}")
        page = page.replace(old, new.replace("__LABELS__", json.dumps(LABELS, ensure_ascii=False)))
    banner = "<!-- Built by scripts/build-mouse-page.py from src/gesture_game/static/index.html: edit those, not this. -->\n"
    doctype, rest = page.split("\n", 1)
    return doctype + "\n" + banner + rest


def main() -> None:
    OUT.write_text(build(), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
