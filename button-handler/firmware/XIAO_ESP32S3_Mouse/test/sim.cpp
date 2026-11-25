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
#include "USBHIDKeyboard.h"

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
    for (int i = 0; i < 3; ++i) put16((int16_t)lroundf((simRate[i] + gyroBias[i]) * 65.5f));
  }
  return rx.size() == count ? count : 0;
}
int TwoWire::read() { int v = rx.front(); rx.pop_front(); return v; }
TwoWire Wire;

// Settings storage.
std::vector<std::pair<std::string, std::string>> nvs;
bool Preferences::begin(const char *, bool) { return true; }
void Preferences::end() {}
bool Preferences::isKey(const char *k) { for (auto &e : nvs) if (e.first == k) return true; return false; }
String Preferences::getString(const char *k) { for (auto &e : nvs) if (e.first == k) return String(e.second.c_str()); return String(); }
size_t Preferences::putString(const char *k, const String &v) { for (auto &e : nvs) if (e.first == k) { e.second = v.s; return v.length() + 1; } nvs.push_back({k, v.s}); return v.length() + 1; }

// Serial.
std::string serialIn, serialOut;
void HWCDC::begin(int) {}
int HWCDC::available() { return (int)serialIn.size(); }
int HWCDC::read() { int c = serialIn[0]; serialIn.erase(0, 1); return c; }
int HWCDC::availableForWrite() { return 4096; }
void HWCDC::print(const char *s) { serialOut += s; }
void HWCDC::print(const String &s) { serialOut += s.s; }
void HWCDC::print(char c) { serialOut += c; }
void HWCDC::println(const char *s) { serialOut += s; serialOut += "\n"; }
void HWCDC::println(const String &s) { serialOut += s.s; serialOut += "\n"; }
int HWCDC::printf(const char *f, ...) { char b[256]; va_list a; va_start(a, f); int n = vsnprintf(b, sizeof b, f, a); va_end(a); serialOut += b; return n; }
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
void USBHIDKeyboard::begin() {}
size_t USBHIDKeyboard::press(uint8_t k) { events.push_back("key " + std::to_string(k)); return 1; }
size_t USBHIDKeyboard::release(uint8_t) { return 1; }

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
const int TOP = 9, THUMB = 8, INDEX = 1, MIDDLE = 7, RING = 44;
void press(int pin, float hold) { pinLow[pin] = true; run(hold); pinLow[pin] = false; run(0.05f); }
void turn(float x, float y, float z) { simRate[0] = x; simRate[1] = y; simRate[2] = z; }
void level() {  // Put the controller back upright and let its gravity estimate settle.
  simGravity[0] = 0; simGravity[1] = 0; simGravity[2] = 1; turn(0, 0, 0); run(3.0f);
}
void reset() { moveX = moveY = wheel = pan = moves = 0; events.clear(); }
int fails = 0;
#define CHECK(cond, ...) do { bool ok_ = (cond); printf("%s  ", ok_ ? "ok  " : "FAIL"); printf(__VA_ARGS__); printf("\n"); if (!ok_) ++fails; } while (0)

int main() {
  // The computer connects before setup() runs (USB CDC On Boot starts USB early), so no event
  // reaches the sketch: it must still notice it is plugged in.
  simUsbMounted = true;
  setup();
  run(1.5f);  // Held still: gyro calibrates.
  CHECK(imuReady, "gyro calibrated after 1.5 s still (bias %.2f %.2f %.2f)", bias[0], bias[1], bias[2]);
  serialIn = "set axis_yaw off\n"; run(0.02f);  // Like the user's setup: twist is not an extra left/right.

  reset(); turn(60, 0, 0); run(0.3f); turn(0, 0, 0);
  CHECK(moves == 0, "movement starts off: rolling sends nothing (%d moves)", moves);

  press(THUMB, 0.05f);
  CHECK(moving, "thumb press turns movement on");
  reset(); turn(40, 0, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  long right = moveX;
  CHECK(right > 30 && moveY == 0, "roll right moves right: dx=%ld dy=%ld", moveX, moveY);
  level();
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(moveY > 30 && labs(moveX) <= 1, "pitch down moves down: dx=%ld dy=%ld", moveX, moveY);
  long down = moveY;

  reset(); pinLow[RING] = false;
  pinLow[MIDDLE] = false;
  // Pause (set the ring to pause_move from the settings protocol).
  serialIn = "set btn_SCROLL pause_move\n"; run(0.02f);
  CHECK(serialOut.find("ok btn_SCROLL") != std::string::npos, "settings protocol: set a button action");
  reset(); pinLow[RING] = true; run(0.05f); turn(40, 40, 0); run(0.2f); turn(0, 0, 0); pinLow[RING] = false; run(0.05f);
  CHECK(moveX == 0 && moveY == 0, "pause button held: nothing moves (%ld, %ld)", moveX, moveY);
  serialIn = "set btn_SCROLL scroll\n"; run(0.02f);

  // Scroll: ring held + pitch up scrolls up (wheel +), pointer still.
  reset(); pinLow[RING] = true; run(0.05f); turn(0, -40, 0); run(0.4f); turn(0, 0, 0); run(0.3f); pinLow[RING] = false; run(0.05f);
  CHECK(wheel > 0 && moveX == 0 && moveY == 0, "ring + turn up scrolls up, pointer still: wheel=%ld", wheel);
  bool middle = false; for (auto &e : events) if (e == "down 4") middle = true;
  CHECK(!middle, "scrolling release is not a middle click");

  reset(); press(RING, 0.1f);
  middle = false; for (auto &e : events) if (e == "down 4") middle = true;
  bool middleUp = false; for (auto &e : events) if (e == "up 4") middleUp = true;
  CHECK(middle && middleUp, "quick still ring tap = middle click");

  reset(); press(INDEX, 0.1f);
  CHECK(usbMounted, "plugged in before setup(): the firmware knows it is on USB");
  CHECK(events.size() == 2 && events[0] == "down 1" && events[1] == "up 1", "index = left click (%zu events)", events.size());
  reset(); pinLow[INDEX] = true; run(0.05f); turn(40, 0, 0); run(0.2f); turn(0, 0, 0); pinLow[INDEX] = false; run(0.05f);
  CHECK(moveX > 30 && mouseButtons == 0, "hold index and turn = drag, then released");

  reset(); press(TOP, 0.2f);
  CHECK(events.size() == 1 && events[0] == "key 177", "top tap = Escape key (%s)", events.empty() ? "-" : events[0].c_str());
  reset(); press(TOP, 1.2f);
  bool back = false; for (auto &e : events) if (e == "down 8") back = true;
  CHECK(back, "top held 1.2 s = Back (mouse button 4)");
  reset(); press(TOP, 3.0f);
  CHECK(events.empty(), "top held 3 s = nothing");

  // Follow gravity: rolled 90 degrees right, twist moves up/down.
  press(THUMB, 0.05f); CHECK(!moving, "thumb again turns movement off");
  level();
  turn(180, 0, 0); run(0.5f); turn(0, 0, 0); run(0.5f);  // Roll 90 deg with movement off.
  press(THUMB, 0.05f);
  reset(); turn(0, 0, -40); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveY - down) <= 3 && labs(moveX) <= 3, "rolled 90: twist moves up/down like pitch did: dy=%ld (pitch gave %ld), dx=%ld", moveY, down, moveX);
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveY) <= 3 && labs(moveX) <= 3, "rolled 90: pitch no longer moves up/down (or sideways, extra twist off): dy=%ld dx=%ld", moveY, moveX);
  serialIn = "set axis_yaw -z\n"; run(0.02f);
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(labs(moveX) > 30 && labs(moveY) <= 3, "rolled 90 with twist as extra left/right: pitch now moves sideways: dx=%ld", moveX);
  serialIn = "set axis_yaw off\n"; run(0.02f);
  level();

  // Settings: save, reload after power cycle, protocol output.
  serialOut.clear(); serialIn = "set pointer_speed 2\nset axis_y -y\nset scroll_axis_x off\nsave\nget\n"; run(0.02f);
  CHECK(serialOut.find("saved") != std::string::npos && serialOut.find("cfg pointer_speed 2.00") != std::string::npos, "set + save + get");
  serialOut.clear(); serialIn = "set axis_x sideways\nset pointer_speed 50\n"; run(0.02f);
  CHECK(serialOut.find("err invalid axis_x") != std::string::npos && serialOut.find("err invalid pointer_speed") != std::string::npos, "bad values are refused");
  settings = Settings(); loadSettings();
  CHECK(settings.pointerSpeed == 2 && settings.axisY.sign < 0 && settings.scrollX.index < 0, "saved settings load at the next power-up");
  reset(); turn(0, 40, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  CHECK(moveY < -30, "reversed up/down axis applies: dy=%ld", moveY);
  serialOut.clear(); serialIn = "live on\n"; run(0.2f);
  CHECK(serialOut.find("live ") != std::string::npos, "live stream for the settings page: %s", serialOut.substr(0, serialOut.find('\n')).c_str());

  // Unplugged and no Bluetooth connection: nothing is queued up.
  simUsbMounted = false;
  reset(); turn(40, 0, 0); run(0.2f); turn(0, 0, 0);
  CHECK(moves == 0 && pendingX == 0, "no computer connected: nothing sent or stored up");
  // Bluetooth (on battery): reports at most every 10 ms, movement summed, clicks press + release.
  bleConnected = true; bleReports.clear(); level(); bleReports.clear();
  turn(40, 0, 0); run(0.2f); turn(0, 0, 0); run(0.05f);
  long bleX = 0; size_t mouseReports = 0;
  for (auto &r : bleReports) if (r.size() == 5) { bleX += (int8_t)r[1]; ++mouseReports; }
  CHECK(bleX > 30 && mouseReports <= 26, "Bluetooth: roll right moves right: dx=%ld in %zu reports (<= 100/s)", bleX, mouseReports);
  bleReports.clear(); press(INDEX, 0.1f);
  bool bleDown = false, bleUp = false;
  for (auto &r : bleReports) if (r.size() == 5) { if (r[0] & 1) bleDown = true; else if (bleDown) bleUp = true; }
  CHECK(bleDown && bleUp, "Bluetooth: index click = left down then up");
  bleReports.clear(); press(TOP, 0.2f);
  bool esc = false, escUp = false;
  for (auto &r : bleReports) if (r.size() == 8) { if (r[2] == 0x29) esc = true; else if (esc) escUp = true; }
  CHECK(esc && escUp, "Bluetooth: top tap = Escape key down then up");
  printf("\n%s (%d failed)\n", fails ? "FAILED" : "ALL PASSED", fails);
  return fails ? 1 : 0;
}
