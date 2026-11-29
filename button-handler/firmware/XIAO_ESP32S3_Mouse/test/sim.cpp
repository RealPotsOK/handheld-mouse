// Runs the mouse firmware on the computer with a simulated IMU, buttons and USB / BLE outputs.
#include <cstdio>
#include <cstdarg>
#include <vector>
#include <deque>
#include "Arduino.h"
#include "Wire.h"
#include "Preferences.h"
#include "BLEHIDDevice.h"
#include "BLESecurity.h"
#include "USB.h"
#include "USBHIDMouse.h"

// Simulated world --------------------------------------------------------------------------------
uint64_t simUs = 0;
bool pinLow[64] = {};               // Button pins pulled low = pressed.
float simRate[3] = {0, 0, 0};       // deg/s about sensor X, Y, Z (true rotation)
float simGravity[3] = {0, 0, 1};    // accelerometer reading (up), in g
float gyroBias[3] = {0.7f, -0.4f, 0.2f};
uint32_t millis() { return simUs / 1000; }
uint32_t micros() { return (uint32_t)simUs; }
void delay(uint32_t ms) { simUs += ms * 1000ull; }
void delayMicroseconds(uint32_t us) { simUs += us; }
void pinMode(int, int) {}
void digitalWrite(int, int) {}
int digitalRead(int pin) { return pinLow[pin] ? LOW : HIGH; }
uint64_t EspClass::getEfuseMac() { return 0x1234567890ull; }
EspClass ESP;

// Rotate the simulated gravity like the world turning around the sensor.
void stepWorld(float dt) {
  float w[3] = {simRate[0] * 3.14159265f / 180, simRate[1] * 3.14159265f / 180, simRate[2] * 3.14159265f / 180};
  float *g = simGravity;
  float n[3] = {g[0] - (w[1] * g[2] - w[2] * g[1]) * dt, g[1] - (w[2] * g[0] - w[0] * g[2]) * dt, g[2] - (w[0] * g[1] - w[1] * g[0]) * dt};
  float size = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
  for (int i = 0; i < 3; ++i) g[i] = n[i] / size;
}

// I2C: the MPU-6050 registers the sketch reads.
uint8_t reg = 0; std::deque<uint8_t> rx;
void TwoWire::begin(int, int, uint32_t) {}
void TwoWire::setTimeOut(int) {}
void TwoWire::beginTransmission(uint8_t) { reg = 0xFF; }
void TwoWire::write(uint8_t v) { if (reg == 0xFF) reg = v; }
uint8_t TwoWire::endTransmission(bool) { return 0; }
static void put16(int16_t v) { rx.push_back((uint8_t)(v >> 8)); rx.push_back((uint8_t)v); }
size_t TwoWire::requestFrom(uint8_t, size_t count) {
  rx.clear();
  if (reg == 0x75) rx.push_back(0x68);
  else if (reg == 0x3B) {
    for (int i = 0; i < 3; ++i) put16((int16_t)lroundf(simGravity[i] * 8192));
    put16(0);
    for (int i = 0; i < 3; ++i) put16((int16_t)lroundf((simRate[i] + gyroBias[i]) * 32.8f));
  }
  return rx.size() == count ? count : 0;
}
int TwoWire::read() { int v = rx.front(); rx.pop_front(); return v; }
TwoWire Wire;

// Settings storage.
std::vector<std::pair<std::string, std::string>> nvs;
bool Preferences::begin(const char *, bool) { return true; }
void Preferences::end() {}
size_t Preferences::getBytesLength(const char *k) { for (auto &e : nvs) if (e.first == k) return e.second.size(); return 0; }
size_t Preferences::getBytes(const char *k, void *out, size_t n) { for (auto &e : nvs) if (e.first == k) { size_t m = std::min(n, e.second.size()); memcpy(out, e.second.data(), m); return m; } return 0; }
size_t Preferences::putBytes(const char *k, const void *d, size_t n) { std::string v((const char *)d, n); for (auto &e : nvs) if (e.first == k) { e.second = v; return n; } nvs.push_back({k, v}); return n; }

// Serial.
std::string serialIn, serialOut;
void HWCDC::begin(int) {}
int HWCDC::available() { return (int)serialIn.size(); }
int HWCDC::read() { int c = serialIn[0]; serialIn.erase(0, 1); return c; }
int simCdcFree = 64;  // Like the ESP32 USB CDC: a small transmit buffer (64 bytes), free when the computer reads.
int HWCDC::availableForWrite() { return simCdcFree; }
void HWCDC::print(const char *s) { serialOut += s; }
void HWCDC::print(const String &s) { serialOut += s.s; }
void HWCDC::print(char c) { serialOut += c; }
void HWCDC::println(const char *s) { serialOut += s; serialOut += "\n"; }
void HWCDC::println(const String &s) { serialOut += s.s; serialOut += "\n"; }
int HWCDC::printf(const char *f, ...) { char b[1024]; va_list a; va_start(a, f); int n = vsnprintf(b, sizeof b, f, a); va_end(a); serialOut += b; return n; }
HWCDC Serial;

// USB.
esp_event_base_t ARDUINO_USB_EVENTS = "usb";
esp_event_handler_t usbHandler = nullptr;
void ESPUSB::onEvent(esp_event_handler_t h) { usbHandler = h; }
void ESPUSB::productName(const char *) {}
void ESPUSB::manufacturerName(const char *) {}
bool ESPUSB::begin() { return true; }
bool simUsbMounted = false;
ESPUSB::operator bool() const { return simUsbMounted; }
ESPUSB USB;
long moveX = 0, moveY = 0, wheel = 0, pan = 0; int moves = 0; uint8_t mouseButtons = 0;
std::vector<std::string> events;
void USBHIDRelativeMouse::begin() {}
void USBHIDRelativeMouse::press(uint8_t b) { mouseButtons |= b; events.push_back("down " + std::to_string(b)); }
void USBHIDRelativeMouse::release(uint8_t b) { mouseButtons &= ~b; events.push_back("up " + std::to_string(b)); }
void USBHIDRelativeMouse::move(int8_t x, int8_t y, int8_t w, int8_t p) { moveX += x; moveY += y; wheel += w; pan += p; ++moves; }

// BLE (not used by the USB tests, but must link).
BLEUUID BLEService::getUUID() { return {}; }
std::vector<std::vector<uint8_t>> bleReports;
void BLECharacteristic::setValue(const uint8_t *d, size_t n) { bleReports.push_back(std::vector<uint8_t>(d, d + n)); }
void BLECharacteristic::setValue(const String &) {}
void BLECharacteristic::notify() {}
void BLEAdvertising::setAppearance(uint16_t) {}
void BLEAdvertising::addServiceUUID(BLEUUID) {}
void BLEAdvertising::setScanResponse(bool) {}
void BLEAdvertising::start() {}
BLEAdvertising adv; BLEServer server; BLEService svc; BLECharacteristic chr;
void BLEServer::setCallbacks(BLEServerCallbacks *) {}
BLEAdvertising *BLEServer::getAdvertising() { return &adv; }
void BLEDevice::init(const char *) {}
BLEServer *BLEDevice::createServer() { return &server; }
void BLEDevice::startAdvertising() {}
BLEHIDDevice::BLEHIDDevice(BLEServer *) {}
void BLEHIDDevice::reportMap(uint8_t *, uint16_t) {}
void BLEHIDDevice::startServices() {}
BLEService *BLEHIDDevice::hidService() { return &svc; }
BLECharacteristic *BLEHIDDevice::manufacturer() { return &chr; }
void BLEHIDDevice::manufacturer(String) {}
void BLEHIDDevice::pnp(uint8_t, uint16_t, uint16_t, uint16_t) {}
void BLEHIDDevice::hidInfo(uint8_t, uint8_t) {}
void BLEHIDDevice::setBatteryLevel(uint8_t) {}
BLECharacteristic *BLEHIDDevice::inputReport(uint8_t) { return &chr; }
void BLESecurity::setAuthenticationMode(uint8_t) {}
void BLESecurity::setAuthenticationMode(bool, bool, bool) {}

#include "sketch.cpp"  // The firmware, copied here by run.sh.

// Harness ----------------------------------------------------------------------------------------
void run(float seconds) {
  uint64_t end = simUs + (uint64_t)(seconds * 1e6);
  while (simUs < end) {
    uint64_t before = simUs;
    loop();
    if (simUs == before) simUs += 100;  // A loop pass takes a little time.
    stepWorld((simUs - before) / 1e6f);
  }
}
// GPIO of the default pins: top D10, thumb D9, index D0, middle D8, ring D7.
const int TOP = 9, THUMB = 8, INDEX = 1, MIDDLE = 7, RING = 44, D3 = 4;
void press(int pin, float hold) { pinLow[pin] = true; run(hold); pinLow[pin] = false; run(0.05f); }
void turn(float x, float y, float z) { simRate[0] = x; simRate[1] = y; simRate[2] = z; }
void level() {  // Put the controller back upright and let its gravity estimate settle.
  simGravity[0] = 0; simGravity[1] = 0; simGravity[2] = 1; turn(0, 0, 0); run(3.0f);
}
void reset() { moveX = moveY = wheel = pan = moves = 0; events.clear(); }
void send(const char *text) { serialOut.clear(); serialIn = text; run(0.02f); }
bool has(const std::string &text) { return serialOut.find(text) != std::string::npos; }
bool event(const char *name) { for (auto &e : events) if (e == name) return true; return false; }
int fails = 0;
#define CHECK(cond, ...) do { bool ok_ = (cond); printf("%s  ", ok_ ? "ok  " : "FAIL"); printf(__VA_ARGS__); printf("\n"); if (!ok_) ++fails; } while (0)

int main() {
  // The computer connects before setup() runs (USB CDC On Boot starts USB early), so no event
  // reaches the sketch: it must still notice it is plugged in.
  simUsbMounted = true;
  setup();
  run(1.5f);  // Held still: gyro calibrates.
  CHECK(imuReady, "gyro calibrated after 1.5 s still (bias %.2f %.2f %.2f)", bias[0], bias[1], bias[2]);
  send("set axis_yaw off\n");  // Twist is not an extra left / right for these checks.

  reset(); turn(60, 0, 0); run(0.3f); turn(0, 0, 0);
  CHECK(moves == 0, "movement starts off: rolling sends nothing (%d moves)", moves);
  level();

  press(THUMB, 0.05f);
  CHECK(moving, "thumb press turns movement on");
  reset(); turn(40, 0, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(moveX > 30 && moveY == 0, "roll right (sensor +X) moves right: dx=%ld dy=%ld", moveX, moveY);
  level();
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(moveY > 30 && labs(moveX) <= 1, "pitch down moves down: dx=%ld dy=%ld", moveX, moveY);
  long down = moveY;
  send("set axis_x +z\n");
  level();
  reset(); turn(0, 0, 40); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(moveX > 30, "axes are raw sensor axes: left / right on +Z, a turn about Z moves right: dx=%ld", moveX);
  send("set axis_x +x\n");

  // Wiring: any button on any pin.
  send("set pins.MOVE D3\n");
  CHECK(has("ok pins.MOVE"), "settings protocol: move a button to another pin");
  press(THUMB, 0.05f);
  CHECK(moving, "the old thumb pin does nothing now");
  press(D3, 0.05f);
  CHECK(!moving, "D3 toggles movement now");
  press(D3, 0.05f);
  send("set pins.MOVE D4\n");
  CHECK(has("err invalid pins.MOVE"), "D4 is the motion sensor's: refused");
  send("set pins.MOVE D9\n");
  serialOut.clear(); serialIn = "live on\n"; pinLow[MIDDLE] = true; run(0.2f); pinLow[MIDDLE] = false; run(0.05f);
  CHECK(has("\"pins\":256"), "live: pressed pins for Detect (D8 = 256)");
  send("live off\n");
  events.clear();

  // Pause while held.
  send("set buttons.SCROLL pause_move\n");
  reset(); pinLow[RING] = true; run(0.05f); turn(40, 40, 0); run(0.2f); turn(0, 0, 0); pinLow[RING] = false; run(0.05f);
  CHECK(moveX == 0 && moveY == 0, "pause button held: nothing moves (%ld, %ld)", moveX, moveY);
  send("set buttons.SCROLL scroll\n");
  level();

  // Scrolling, following the motion: ring held + turn up scrolls up, pointer still.
  reset(); pinLow[RING] = true; run(0.05f); turn(0, -40, 0); run(0.4f); turn(0, 0, 0); run(0.3f); pinLow[RING] = false; run(0.05f);
  CHECK(wheel > 0 && moveX == 0 && moveY == 0, "ring + turn up scrolls up, pointer still: wheel=%ld", wheel);
  CHECK(!event("down 4"), "scrolling release is not a middle click");
  level();
  reset(); press(RING, 0.1f);
  CHECK(event("down 4") && event("up 4"), "quick still ring tap = middle click");

  // Scrolling, speed (joystick): a held tilt keeps scrolling, back where pressed stops.
  send("set scroll_mode speed\nset scroll_deadzone 2\nset scroll_speed 4\n");
  reset(); pinLow[RING] = true; run(0.05f); turn(0, -50, 0); run(0.2f); turn(0, 0, 0); run(0.5f);
  long w0 = wheel; run(1.0f);
  // 10 deg up, 8 past the dead zone x 4 x 30 px/s per degree / 120 px per notch = 8 notches/s.
  CHECK(wheel - w0 >= 7 && wheel - w0 <= 9 && moveX == 0, "speed scroll: a held 10 deg tilt keeps scrolling up, %ld notches/s", wheel - w0);
  turn(0, 50, 0); run(0.2f); turn(0, 0, 0); run(0.5f);
  long w1 = wheel; run(1.0f);
  CHECK(wheel == w1, "speed scroll: back where it was pressed stops (%ld)", wheel - w1);
  pinLow[RING] = false; run(0.05f);
  send("set scroll_mode move\n");
  level();

  // Clicks and Back.
  reset(); press(INDEX, 0.1f);
  CHECK(usbMounted, "plugged in before setup(): the firmware knows it is on USB");
  CHECK(events.size() == 2 && events[0] == "down 1" && events[1] == "up 1", "index = left click (%zu events)", events.size());
  reset(); pinLow[INDEX] = true; run(0.05f); turn(40, 0, 0); run(0.2f); turn(0, 0, 0); pinLow[INDEX] = false; run(0.05f);
  CHECK(moveX > 30 && mouseButtons == 0, "hold index and turn = drag, then released");
  reset(); press(TOP, 0.2f);
  CHECK(event("down 8") && event("up 8"), "top = Back (mouse button 4) click");
  level();

  // Follow gravity: rolled 90 degrees right, twist moves up / down (pitch and twist follow).
  turn(180, 0, 0); run(0.5f); turn(0, 0, 0); run(1.5f);  // Roll 90 deg.
  reset(); turn(0, 0, -40); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveY - down) <= 3 && labs(moveX) <= 3, "rolled 90: twist moves up/down like pitch did: dy=%ld (pitch gave %ld), dx=%ld", moveY, down, moveX);
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveY) <= 3, "rolled 90: pitch no longer moves up/down: dy=%ld", moveY);
  send("set follow_gravity_pitch false\n");
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(moveY > 30, "pitch unchecked: pitch moves up/down whatever the roll: dy=%ld", moveY);
  send("set follow_gravity_pitch true\n");
  level();

  // A quick flick keeps the mapping it started with: rolling 60 deg while pitching 30 deg in 0.1 s,
  // all of the pitch still goes down (its own roll doesn't turn it sideways half way).
  send("set follow_gravity_roll true\nset follow_gravity_twist true\n");
  reset(); turn(0, 300, 0); run(0.1f); turn(0, 0, 0); run(0.05f);
  long pitchOnly = moveY;
  level();
  reset(); turn(600, 300, 0); run(0.1f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveY - pitchOnly) <= pitchOnly / 20, "quick flick rolling and pitching: all the pitch goes down: dy=%ld (pitch alone %ld)", moveY, pitchOnly);
  level();
  send("set follow_gravity_steady false\n");
  reset(); turn(600, 300, 0); run(0.1f); turn(0, 0, 0); run(0.05f);
  CHECK(moveY < pitchOnly * 8 / 10, "steady off: follows the flick's own roll at once, so less goes down: dy=%ld", moveY);
  send("set follow_gravity_steady true\n");
  level();
  // The flick back after a short pause undoes the flick out (one mapping for both).
  reset(); turn(600, 300, -200); run(0.1f); turn(10, -10, 5); run(0.2f); turn(-10, 10, -5); run(0.2f);
  turn(-600, -300, 200); run(0.1f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveX) <= 3 && labs(moveY) <= 3, "flick out, short pause, flick back: back where it started (%ld, %ld)", moveX, moveY);
  send("set follow_gravity_roll false\n");
  level();

  // Movement off, picked up on its side, movement on straight away: already mapped for its side.
  press(THUMB, 0.05f); CHECK(!moving, "movement off");
  turn(180, 0, 0); run(0.5f); turn(0, 0, 0); run(0.02f);  // Rolled 90 deg, no time to settle.
  press(THUMB, 0.05f);
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveY) <= 3, "movement on straight after rolling 90: pitch is already sideways (dy=%ld)", moveY);
  level();

  // Straighten: moving up with a little roll right drifts right; measured and corrected.
  {
    auto upAngle = [&]() { level(); reset(); turn(4.8f, -40, 0); run(0.3f); turn(0, 0, 0); run(0.05f);
                           return degrees(atan2f((float)moveX, (float)-moveY)); };
    const float drift = upAngle();
    send("straighten start\n");
    for (int i = 0; i < 3; ++i) { turn(4.8f, -40, 0); run(0.3f); turn(-4.8f, 40, 0); run(0.3f); }
    turn(0, 0, 0); run(0.05f);
    send("straighten end\n");
    float measured = 0; sscanf(serialOut.c_str(), "straighten %f", &measured);
    CHECK(drift > 5 && fabsf(measured - drift) < 0.8f, "straighten: up drifts %.1f deg right, measured %.1f", drift, measured);
    char line[64]; snprintf(line, sizeof line, "set straighten %.1f\n", measured); send(line);
    const float fixed = upAngle();
    CHECK(fabsf(fixed) < 1, "straightened: up goes straight up (%.1f deg)", fixed);
    send("set straighten 0\n");
  }
  level();

  // Edge turning: past the edge it keeps moving, like a joystick.
  send("set edge_turn true\nset edge_angle 20\n");
  press(THUMB, 0.05f); press(THUMB, 0.05f);  // Off and on again: the centre is here.
  CHECK(moving, "movement on");
  reset(); turn(100, 0, 0); run(0.3f); turn(0, 0, 0); run(0.3f);  // 30 deg right: 10 past.
  long x0 = moveX; run(1.0f);
  CHECK(labs(moveX - x0 - 400) <= 25, "edge turning: held 10 deg past the edge, keeps moving right %ld counts/s (400)", moveX - x0);
  turn(-100, 0, 0); run(0.3f); turn(0, 0, 0); run(0.3f);
  long x1 = moveX; run(1.0f);
  CHECK(moveX == x1, "edge turning: back at the centre it stops (%ld)", moveX - x1);
  serialOut.clear(); serialIn = "live on\n"; run(0.1f);
  CHECK(has("\"edge\":["), "live: how far from the centre, for the page");
  send("live off\nset edge_turn false\n");
  level();

  // Settings: JSON, refusals, save and load at the next power-up.
  send("get\n");
  CHECK(has("settings {\"settings_version\":3,\"pins\":{\"GAZE\":\"D10\",\"MOVE\":\"D9\"") && has("\"buttons\":{\"GAZE\":\"back\"")
        && has("\"scroll_mode\":\"move\"") && has("\"edge_angle\":20,") && has("\"pointer_speed\":1,"), "get: the settings as JSON (%.80s...)", serialOut.c_str());
  send("set axis_x sideways\nset pointer_speed 50\nset orient +x +x\n");
  CHECK(has("err invalid axis_x") && has("err invalid pointer_speed") && has("err invalid orient"), "bad values (and forward = up) are refused");
  send("set orient -z +x\nset pointer_speed 2.2\nset axis_y -y\nset scroll_axis_x off\nsave\n");
  CHECK(has("ok orient") && has("saved"), "set + save");
  settings = Settings(); loadSettings();
  CHECK(settings.pointerSpeed == 2.2f && settings.axisY.sign < 0 && settings.scrollX.index < 0 && settings.forward.index == 2 &&
        settings.forward.sign < 0 && settings.up.index == 0, "saved settings load at the next power-up");
  send("get\n");
  CHECK(has("\"pointer_speed\":2.2,") && has("\"orient_forward\":\"-z\""), "get shows them");
  send("getdefaults\n");
  CHECK(has("defaults {") && has("\"pointer_speed\":1,") && settings.pointerSpeed == 2.2f, "getdefaults: the defaults, without changing anything");
  send("set orient +x +z\nset pointer_speed 1\nset axis_y +y\n");
  level();
  serialOut.clear(); serialIn = "live on\n"; run(0.2f);
  CHECK(has("live {\"pins\":") && has("\"imu\":1") && has("\"roll\":0"), "live stream for the settings page: %.120s", serialOut.c_str());
  send("live off\n");

  // The page went away without "live off": the buffer stays full, so live waits instead of writing.
  serialIn = "live on\n"; run(0.05f); simCdcFree = 0; serialOut.clear(); run(0.3f);
  CHECK(!has("live {"), "live: nothing written while nobody reads (transmit buffer full)");
  simCdcFree = 64; run(0.2f);
  CHECK(has("live {"), "live: starts again once the buffer empties");
  send("live off\n");

  // Slow and fast turns move the same distance (acceleration 0): slow movement isn't taken for drift.
  send("set acceleration 0\n");
  if (!moving) press(THUMB, 0.05f);
  const float speeds[] = {1, 3, 10, 100, 300};
  long counts[5];
  for (int i = 0; i < 5; ++i) {
    level(); reset();
    turn(0, -speeds[i], 0); run(20.0f / speeds[i]); turn(0, 0, 0); run(0.1f);
    counts[i] = -moveY;
  }
  bool same = true;
  for (long c : counts) same = same && labs(c - 240) <= 8;
  CHECK(same, "20 deg up at 1, 3, 10, 100, 300 deg/s: %ld %ld %ld %ld %ld counts (240 each)", counts[0], counts[1], counts[2], counts[3], counts[4]);
  CHECK(fabsf(bias[1] - gyroBias[1]) < 0.1f, "and the drift tracking left the bias alone: %.2f (true %.2f)", bias[1], gyroBias[1]);
  // Set down: a real drift (the sensor warming up) is still tracked.
  gyroBias[1] += 0.6f; level(); run(4.0f);
  CHECK(fabsf(bias[1] - gyroBias[1]) < 0.1f, "set down still: a real 0.6 deg/s drift is tracked: bias %.2f (true %.2f)", bias[1], gyroBias[1]);
  send("set acceleration 1\n");

  // Recording every sample, with the counts sent.
  level(); reset(); serialOut.clear(); serialIn = "rec 2\n"; run(0.05f);
  turn(40, 0, 0); run(0.2f); turn(0, 0, 0); run(0.1f);
  long recorded = 0; int lines = 0;
  for (size_t at = 0; (at = serialOut.find("\nr ", at)) != std::string::npos; ++at) {
    unsigned long t; float g[6]; int cx, cy; unsigned b;
    if (sscanf(serialOut.c_str() + at + 1, "r %lu %f %f %f %f %f %f %d %d %u", &t, g, g + 1, g + 2, g + 3, g + 4, g + 5, &cx, &cy, &b) == 10) { recorded += cx; ++lines; }
  }
  CHECK(lines >= 60 && recorded == moveX && moveX > 30, "rec: every sample (%d lines in 0.35 s) with the counts sent (%ld of %ld)", lines, recorded, moveX);
  send("rec 0\n");

  // Unplugged and no Bluetooth connection: nothing is queued up.
  simUsbMounted = false;
  reset(); turn(40, 0, 0); run(0.2f); turn(0, 0, 0);
  CHECK(moves == 0 && pendingX == 0, "no computer connected: nothing sent or stored up");
  // Bluetooth (on battery): reports at most every 10 ms, movement summed, clicks press + release.
  bleConnected = true; bleReports.clear(); level(); bleReports.clear();
  turn(40, 0, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  long bleX = 0; size_t reports = 0;
  for (auto &r : bleReports) if (r.size() == 5) { bleX += (int8_t)r[1]; ++reports; }
  CHECK(bleX > 30 && reports <= 26, "Bluetooth: roll right moves right: dx=%ld in %zu reports (<= 100/s)", bleX, reports);
  bleReports.clear(); press(INDEX, 0.1f);
  bool bleDown = false, bleUp = false;
  for (auto &r : bleReports) if (r.size() == 5) { if (r[0] & 1) bleDown = true; else if (bleDown) bleUp = true; }
  CHECK(bleDown && bleUp, "Bluetooth: index click = left down then up");
  printf("\n%s (%d failed)\n", fails ? "FAILED" : "ALL PASSED", fails);
  return fails ? 1 : 0;
}
