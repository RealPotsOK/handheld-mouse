#include <Arduino.h>
#include <EEPROM.h>
#include <ESP8266WebServer.h>
#include <ESP8266WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>

namespace {

// The setup access point stays available for provisioning from a phone. Once
// configured, the ESP also joins the game computer's LAN and sends UDP there.
constexpr char kApName[] = "GestureGame-ESP01-Test";
constexpr char kApPassword[] = "gesture-test";
constexpr char kDeviceId[] = "handle-01";
constexpr uint16_t kHostPort = 4210;
constexpr uint16_t kLocalPort = 4211;
constexpr uint32_t kWiFiRetryIntervalMs = 10000;
constexpr size_t kEepromBytes = 256;

constexpr uint8_t kSdaPin = 0;
constexpr uint8_t kSclPin = 2;
constexpr uint8_t kButtonCount = 3;
constexpr uint8_t kButtonMask = 0x07;
constexpr uint32_t kPollIntervalMs = 5;
constexpr uint32_t kDebounceIntervalMs = 20;
constexpr uint32_t kHeartbeatIntervalMs = 50;
constexpr uint32_t kScanRetryIntervalMs = 1000;

WiFiUDP udp;
ESP8266WebServer server(80);
IPAddress hostAddress;

struct StoredConfig {
  char magic[4];
  char ssid[33];
  char password[65];
  uint8_t host[4];
};

StoredConfig config = {};
bool hasConfig = false;
uint32_t lastWiFiAttemptAt = 0;
bool stationWasConnected = false;

uint8_t pcfAddress = 0;
bool rawPressed[kButtonCount] = {};
bool stablePressed[kButtonCount] = {};
uint32_t rawChangedAt[kButtonCount] = {};

uint32_t sessionId = 0;
uint32_t sequence = 0;
uint32_t lastPollAt = 0;
uint32_t lastHeartbeatAt = 0;
uint32_t lastScanAt = 0;
uint32_t packetsSent = 0;
uint8_t lastSentButtons = 0;
bool sendImmediately = false;

uint8_t currentButtonMask();

const char kSetupPage[] PROGMEM = R"HTML(
<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GestureGame handle setup</title><style>
body{font:16px system-ui;max-width:34rem;margin:2rem auto;padding:0 1rem;background:#101820;color:#eef}
label{display:block;margin:1rem 0}.hint{color:#aab}input,button{box-sizing:border-box;width:100%;padding:.75rem;font:inherit}
button{background:#37b878;border:0;font-weight:700}</style></head><body>
<h1>GestureGame handle</h1><p class="hint">Connect the handle to the same Wi-Fi as the game computer.</p>
<form method="post" action="/save">
<label>Wi-Fi name<input name="ssid" maxlength="32" required value="BELL343-2.4"></label>
<label>Wi-Fi password<input name="password" type="password" maxlength="64" required></label>
<label>GestureGame computer IP<input name="host" inputmode="decimal" required value="192.168.2.26"></label>
<button type="submit">Save and connect</button></form>
<p class="hint">Status: <a href="/status">/status</a>. The password is stored only in ESP flash.</p>
</body></html>)HTML";

bool loadConfig() {
  EEPROM.begin(kEepromBytes);
  EEPROM.get(0, config);
  config.ssid[sizeof(config.ssid) - 1] = '\0';
  config.password[sizeof(config.password) - 1] = '\0';
  if (memcmp(config.magic, "GGH1", 4) != 0 || config.ssid[0] == '\0') return false;
  hostAddress = IPAddress(config.host[0], config.host[1], config.host[2], config.host[3]);
  return hostAddress != IPAddress(0, 0, 0, 0);
}

void beginStationConnection() {
  if (!hasConfig) return;
  lastWiFiAttemptAt = millis();
  Serial.printf("Connecting to Wi-Fi %s...\n", config.ssid);
  WiFi.begin(config.ssid, config.password);
}

void serveStatus() {
  String json;
  json.reserve(240);
  json += F("{\"configured\":");
  json += hasConfig ? F("true") : F("false");
  json += F(",\"wifiConnected\":");
  json += WiFi.status() == WL_CONNECTED ? F("true") : F("false");
  json += F(",\"stationIp\":\"");
  json += WiFi.localIP().toString();
  json += F("\",\"host\":\"");
  json += hostAddress.toString();
  json += F("\",\"pcfFound\":");
  json += pcfAddress ? F("true") : F("false");
  json += F(",\"buttons\":");
  json += currentButtonMask();
  json += F(",\"packetsSent\":");
  json += packetsSent;
  json += '}';
  server.send(200, F("application/json"), json);
}

void saveConfig() {
  const String ssid = server.arg("ssid");
  const String password = server.arg("password");
  IPAddress parsedHost;
  if (ssid.length() == 0 || ssid.length() > 32 || password.length() > 64 ||
      !parsedHost.fromString(server.arg("host"))) {
    server.send(400, F("text/plain"), F("Invalid Wi-Fi name, password, or host IP"));
    return;
  }

  memset(&config, 0, sizeof(config));
  memcpy(config.magic, "GGH1", 4);
  strlcpy(config.ssid, ssid.c_str(), sizeof(config.ssid));
  strlcpy(config.password, password.c_str(), sizeof(config.password));
  for (uint8_t index = 0; index < 4; ++index) config.host[index] = parsedHost[index];
  EEPROM.put(0, config);
  if (!EEPROM.commit()) {
    server.send(500, F("text/plain"), F("Could not save configuration"));
    return;
  }

  hostAddress = parsedHost;
  hasConfig = true;
  stationWasConnected = false;
  beginStationConnection();
  server.send(200, F("text/html"),
              F("<h1>Saved</h1><p>The handle is connecting. Return to your normal Wi-Fi, then check GestureGame.</p>"));
}

void maintainStationConnection(uint32_t now) {
  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected && !stationWasConnected) {
    stationWasConnected = true;
    sendImmediately = true;
    Serial.printf("Wi-Fi connected: %s, sending to %s:%u\n",
                  WiFi.localIP().toString().c_str(), hostAddress.toString().c_str(), kHostPort);
  } else if (!connected && stationWasConnected) {
    stationWasConnected = false;
    Serial.println(F("Wi-Fi connection lost"));
  }
  if (!connected && hasConfig && now - lastWiFiAttemptAt >= kWiFiRetryIntervalMs) {
    beginStationConnection();
  }
}

uint32_t makeSessionId() {
  // A boot-specific identifier is sufficient for this isolated prototype.
  // It prevents a restarted controller from continuing an earlier sequence.
  randomSeed(ESP.getChipId() ^ micros() ^ ESP.getCycleCount());
  return (static_cast<uint32_t>(random(0x7FFFFFFF)) << 1) ^
         static_cast<uint32_t>(random(0x7FFFFFFF)) ^ micros();
}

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

uint8_t currentButtonMask() {
  uint8_t buttons = 0;
  for (uint8_t index = 0; index < kButtonCount; ++index) {
    if (stablePressed[index]) buttons |= static_cast<uint8_t>(1U << index);
  }
  return buttons & kButtonMask;
}

void initializeButtonStates(uint8_t ports, uint32_t now) {
  for (uint8_t index = 0; index < kButtonCount; ++index) {
    const bool pressed = (ports & (1U << index)) == 0;
    rawPressed[index] = pressed;
    stablePressed[index] = pressed;
    rawChangedAt[index] = now;
  }
  sendImmediately = true;
}

void scanForExpander(uint32_t now) {
  lastScanAt = now;
  pcfAddress = findPcf8574();
  if (pcfAddress == 0 || !releaseAllPorts()) {
    pcfAddress = 0;
    Serial.println(F("PCF8574 not detected"));
    return;
  }

  uint8_t ports = 0xFF;
  if (!readPorts(ports)) {
    pcfAddress = 0;
    Serial.println(F("PCF8574 initial read failed"));
    return;
  }

  // Treat recovery as a fresh controller session. The host will require three
  // valid packets before exposing a held button again.
  sessionId = makeSessionId();
  sequence = 0;
  initializeButtonStates(ports, now);
  Serial.printf("PCF8574 detected at 0x%02X, session=%lu\n", pcfAddress,
                static_cast<unsigned long>(sessionId));
}

void pollButtons(uint32_t now) {
  uint8_t ports = 0xFF;
  if (!readPorts(ports)) {
    pcfAddress = 0;
    lastScanAt = now;
    sendImmediately = false;
    Serial.println(F("PCF8574 communication lost; UDP reports stopped"));
    return;
  }

  for (uint8_t index = 0; index < kButtonCount; ++index) {
    const bool sampledPressed = (ports & (1U << index)) == 0;
    if (sampledPressed != rawPressed[index]) {
      rawPressed[index] = sampledPressed;
      rawChangedAt[index] = now;
    }
    if (rawPressed[index] != stablePressed[index] &&
        now - rawChangedAt[index] >= kDebounceIntervalMs) {
      stablePressed[index] = rawPressed[index];
      sendImmediately = true;
      Serial.printf("Button %u %s\n", index + 1,
                    stablePressed[index] ? "PRESSED" : "RELEASED");
    }
  }
}

void sendButtonReport(uint32_t now) {
  if (pcfAddress == 0 || WiFi.status() != WL_CONNECTED || !hasConfig) return;

  const uint8_t buttons = currentButtonMask();
  char packet[196];
  const int length = snprintf(
      packet, sizeof(packet),
      "{\"v\":1,\"device\":\"%s\",\"session\":%lu,\"seq\":%lu,"
      "\"uptime_ms\":%lu,\"buttons\":%u,\"rssi\":%d}",
      kDeviceId, static_cast<unsigned long>(sessionId),
      static_cast<unsigned long>(sequence), static_cast<unsigned long>(now), buttons,
      WiFi.RSSI());

  if (length <= 0 || static_cast<size_t>(length) >= sizeof(packet)) {
    Serial.println(F("UDP packet formatting failed"));
    return;
  }

  if (udp.beginPacket(hostAddress, kHostPort) != 1 ||
      udp.write(reinterpret_cast<const uint8_t *>(packet), length) !=
          static_cast<size_t>(length) ||
      udp.endPacket() != 1) {
    Serial.println(F("UDP send failed"));
    return;
  }

  ++sequence;
  ++packetsSent;
  lastHeartbeatAt = now;
  lastSentButtons = buttons;
  sendImmediately = false;

  if (buttons != 0 || packetsSent % 20 == 1) {
    Serial.printf("UDP seq=%lu buttons=0x%02X\n",
                  static_cast<unsigned long>(sequence - 1), buttons);
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println();
  Serial.println(F("GestureGame ESP-01S three-button UDP firmware"));

  Wire.begin(kSdaPin, kSclPin);
  Wire.setClock(100000);

  WiFi.persistent(false);
  WiFi.mode(WIFI_AP_STA);
  if (!WiFi.softAP(kApName, kApPassword)) {
    Serial.println(F("Failed to start Wi-Fi access point"));
  }
  udp.begin(kLocalPort);

  hasConfig = loadConfig();
  server.on("/", [] { server.send_P(200, PSTR("text/html"), kSetupPage); });
  server.on("/save", HTTP_POST, saveConfig);
  server.on("/status", serveStatus);
  server.onNotFound([] { server.send(404, F("text/plain"), F("Not found")); });
  server.begin();

  Serial.printf("Wi-Fi: %s\n", kApName);
  Serial.printf("ESP address: %s\n", WiFi.softAPIP().toString().c_str());
  Serial.println(F("Open http://192.168.4.1 to configure the LAN connection"));
  if (hasConfig) beginStationConnection();

  scanForExpander(millis());
}

void loop() {
  const uint32_t now = millis();
  server.handleClient();
  maintainStationConnection(now);

  if (pcfAddress == 0) {
    if (now - lastScanAt >= kScanRetryIntervalMs) scanForExpander(now);
    yield();
    return;
  }

  if (now - lastPollAt >= kPollIntervalMs) {
    lastPollAt = now;
    pollButtons(now);
  }

  if (sendImmediately || now - lastHeartbeatAt >= kHeartbeatIntervalMs) {
    sendButtonReport(now);
  }

  yield();
}
