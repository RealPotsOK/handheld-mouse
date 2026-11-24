#include <Arduino.h>
#include <ESP8266WebServer.h>
#include <ESP8266WiFi.h>
#include <Wire.h>

namespace {

constexpr char kApName[] = "GestureGame-ESP01-Test";
constexpr char kApPassword[] = "gesture-test";
constexpr uint8_t kSdaPin = 0;
constexpr uint8_t kSclPin = 2;
constexpr uint8_t kButtonCount = 3;
constexpr uint32_t kPollIntervalMs = 5;
constexpr uint32_t kDebounceIntervalMs = 25;
constexpr uint32_t kScanRetryIntervalMs = 1000;

ESP8266WebServer server(80);
uint8_t pcfAddress = 0;
bool rawPressed[kButtonCount] = {};
bool stablePressed[kButtonCount] = {};
uint32_t rawChangedAt[kButtonCount] = {};
uint32_t pressCount[kButtonCount] = {};
uint32_t releaseCount[kButtonCount] = {};
uint32_t lastPollAt = 0;
uint32_t lastScanAt = 0;
uint32_t eventSequence = 0;
char lastEvent[40] = "Waiting for PCF8574";

const char kPage[] PROGMEM = R"HTML(
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>GestureGame Button Test</title>
  <style>
    :root { color-scheme: dark; font-family: system-ui, sans-serif; }
    body { margin: 0; background: #0c1821; color: #e8f1f5; }
    main { max-width: 720px; margin: auto; padding: 24px; }
    h1 { margin: 0 0 8px; font-size: 1.7rem; }
    #status { color: #72d6de; margin-bottom: 20px; }
    .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
    .button { padding: 18px 12px; border-radius: 14px; background: #193241;
      border: 2px solid #31596a; text-align: center; transition: .08s; }
    .button.pressed { background: #087f5b; border-color: #63e6be; transform: scale(.98); }
    .state { margin: 8px 0; font-size: 1.15rem; font-weight: 700; }
    .counts { color: #b9ccd5; font-size: .88rem; }
    section { margin-top: 18px; padding: 14px; border-radius: 12px; background: #122733; }
    code { color: #f6c177; }
  </style>
</head>
<body><main>
  <h1>ESP-01S three-button test</h1>
  <div id="status">Connecting...</div>
  <div class="grid" id="buttons"></div>
  <section>Last event: <code id="event">None</code></section>
  <section>Uptime: <span id="uptime">0</span> s · Event sequence: <span id="seq">0</span></section>
  <script>
    const box = document.querySelector('#buttons');
    for (let i=0; i<3; i++) box.insertAdjacentHTML('beforeend',
      `<div class="button" id="b${i}"><strong>Button ${i+1}</strong><div class="state">RELEASED</div><div class="counts"></div></div>`);
    async function update() {
      try {
        const r = await fetch('/api/status', {cache:'no-store'});
        const s = await r.json();
        document.querySelector('#status').textContent = s.pcfFound ?
          `PCF8574 detected at ${s.address}` : 'PCF8574 not detected';
        s.buttons.forEach((b,i) => {
          const el=document.querySelector(`#b${i}`);
          el.classList.toggle('pressed', b.pressed);
          el.querySelector('.state').textContent=b.pressed?'PRESSED':'RELEASED';
          el.querySelector('.counts').textContent=`${b.presses} presses · ${b.releases} releases`;
        });
        document.querySelector('#event').textContent=s.lastEvent;
        document.querySelector('#uptime').textContent=Math.floor(s.uptimeMs/1000);
        document.querySelector('#seq').textContent=s.eventSequence;
      } catch (_) { document.querySelector('#status').textContent='Connection lost'; }
    }
    setInterval(update, 100); update();
  </script>
</main></body></html>
)HTML";

bool addressResponds(uint8_t address) {
  Wire.beginTransmission(address);
  return Wire.endTransmission() == 0;
}

uint8_t findPcf8574() {
  for (uint8_t address = 0x20; address <= 0x27; ++address) {
    if (addressResponds(address)) return address;
  }
  for (uint8_t address = 0x38; address <= 0x3F; ++address) {
    if (addressResponds(address)) return address;
  }
  return 0;
}

bool releaseAllPorts() {
  Wire.beginTransmission(pcfAddress);
  Wire.write(0xFF);
  return Wire.endTransmission() == 0;
}

bool readPorts(uint8_t &ports) {
  if (Wire.requestFrom(pcfAddress, static_cast<uint8_t>(1)) != 1) return false;
  ports = Wire.read();
  return true;
}

void setLastEvent(uint8_t index, bool pressed) {
  snprintf(lastEvent, sizeof(lastEvent), "Button %u %s", index + 1,
           pressed ? "PRESSED" : "RELEASED");
  ++eventSequence;
  Serial.println(lastEvent);
}

void initializeButtonStates(uint8_t ports, uint32_t now) {
  for (uint8_t i = 0; i < kButtonCount; ++i) {
    const bool pressed = (ports & (1U << i)) == 0;
    rawPressed[i] = pressed;
    stablePressed[i] = pressed;
    rawChangedAt[i] = now;
  }
}

void scanForExpander(uint32_t now) {
  lastScanAt = now;
  pcfAddress = findPcf8574();
  if (pcfAddress == 0 || !releaseAllPorts()) {
    pcfAddress = 0;
    snprintf(lastEvent, sizeof(lastEvent), "PCF8574 not detected");
    return;
  }

  uint8_t ports = 0xFF;
  if (!readPorts(ports)) {
    pcfAddress = 0;
    snprintf(lastEvent, sizeof(lastEvent), "PCF8574 read failed");
    return;
  }

  initializeButtonStates(ports, now);
  snprintf(lastEvent, sizeof(lastEvent), "PCF8574 detected at 0x%02X", pcfAddress);
  Serial.println(lastEvent);
}

void pollButtons(uint32_t now) {
  uint8_t ports = 0xFF;
  if (!readPorts(ports)) {
    pcfAddress = 0;
    lastScanAt = now;
    snprintf(lastEvent, sizeof(lastEvent), "PCF8574 communication lost");
    return;
  }

  for (uint8_t i = 0; i < kButtonCount; ++i) {
    const bool samplePressed = (ports & (1U << i)) == 0;
    if (samplePressed != rawPressed[i]) {
      rawPressed[i] = samplePressed;
      rawChangedAt[i] = now;
    }
    if (rawPressed[i] != stablePressed[i] && now - rawChangedAt[i] >= kDebounceIntervalMs) {
      stablePressed[i] = rawPressed[i];
      if (stablePressed[i]) ++pressCount[i];
      else ++releaseCount[i];
      setLastEvent(i, stablePressed[i]);
    }
  }
}

void sendStatus() {
  String json;
  json.reserve(420);
  json += F("{\"pcfFound\":");
  json += pcfAddress ? F("true") : F("false");
  json += F(",\"address\":\"");
  if (pcfAddress) {
    char addressText[5];
    snprintf(addressText, sizeof(addressText), "0x%02X", pcfAddress);
    json += addressText;
  } else {
    json += F("--");
  }
  json += F("\",\"uptimeMs\":");
  json += millis();
  json += F(",\"eventSequence\":");
  json += eventSequence;
  json += F(",\"lastEvent\":\"");
  json += lastEvent;
  json += F("\",\"buttons\":[");
  for (uint8_t i = 0; i < kButtonCount; ++i) {
    if (i) json += ',';
    json += F("{\"pressed\":");
    json += stablePressed[i] ? F("true") : F("false");
    json += F(",\"presses\":");
    json += pressCount[i];
    json += F(",\"releases\":");
    json += releaseCount[i];
    json += '}';
  }
  json += F("]}");
  server.send(200, F("application/json"), json);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println();
  Serial.println(F("ESP-01S WiFi three-button test booted"));

  Wire.begin(kSdaPin, kSclPin);
  Wire.setClock(100000);
  scanForExpander(millis());

  WiFi.persistent(false);
  WiFi.mode(WIFI_AP);
  WiFi.softAP(kApName, kApPassword);
  Serial.print(F("WiFi AP: "));
  Serial.println(kApName);
  Serial.print(F("Open http://"));
  Serial.println(WiFi.softAPIP());

  server.on("/", [] { server.send_P(200, PSTR("text/html"), kPage); });
  server.on("/api/status", sendStatus);
  server.onNotFound([] { server.send(404, F("text/plain"), F("Not found")); });
  server.begin();
}

void loop() {
  server.handleClient();
  const uint32_t now = millis();
  if (pcfAddress == 0) {
    if (now - lastScanAt >= kScanRetryIntervalMs) scanForExpander(now);
    return;
  }
  if (now - lastPollAt >= kPollIntervalMs) {
    lastPollAt = now;
    pollButtons(now);
  }
}
