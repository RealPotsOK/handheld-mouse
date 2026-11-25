// GestureGame controller as a real mouse: USB HID and Bluetooth LE HID, no computer program.
//
// The controller does everything itself and appears to the computer as an ordinary mouse (plus a
// keyboard for Escape), so it works on any Mac or PC with nothing installed and no Accessibility
// permission. Settings live on the controller; change them from the GestureGame settings page in
// Chrome (Web Serial over the USB cable). They are kept when the power is off.
//
// Arduino IDE, Tools menu (board: XIAO_ESP32S3):
//   USB Mode:        USB-OTG (TinyUSB)     <- required: makes the USB port a mouse
//   USB CDC On Boot: Enabled               <- required: the settings page talks over it
// Upload as usual. If the upload cannot find the port, hold BOOT while plugging in, then upload.
//
// Wiring is the same as XIAO_ESP32S3_Controller (GG_LAYOUT 3):
//   GY-521 SDA -> D4, SCL -> D5, AD0 -> GND. Buttons to GND: top D10, thumb D9, index D0,
//   middle D8, ring D7.
//
// Transport: USB when the controller is plugged into a computer, otherwise Bluetooth (pair
// "GestureGame Mouse XXXX" in the computer's Bluetooth settings). Never both at once.
//
// Default controls (each button's action can be changed on the settings page):
//   thumb   toggle pointer movement (starts off at power-up, so nothing moves until you press it)
//   index   left button (hold to drag; the computer handles double-clicks)
//   middle  right button
//   ring    hold and rotate to scroll; a quick still tap is a middle click
//   top     tap: Escape; hold 0.7-2.5 s and release: Back (mouse button 4)
//
// Serial protocol (115200, lines): get | set <key> <value> | save | defaults | recal |
// live on|off | info. Replies: "cfg <key> <value>" ... "end", "ok <key>", "err <message>",
// "saved", "live ..." (20 per second while on).

#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEHIDDevice.h>
#include <BLESecurity.h>
#include <BLEServer.h>
#include <Preferences.h>
#include <Wire.h>

#include "USB.h"
#include "USBHIDKeyboard.h"
#include "USBHIDMouse.h"

#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 1
#error "Set Tools > USB Mode to 'USB-OTG (TinyUSB)': the controller has to be a USB mouse."
#endif
#if !defined(ARDUINO_USB_CDC_ON_BOOT) || !ARDUINO_USB_CDC_ON_BOOT
#error "Set Tools > USB CDC On Boot to 'Enabled': the settings page talks to the controller over it."
#endif

namespace {

constexpr const char *kFirmware = "gesturegame-mouse 1";

// Hardware ---------------------------------------------------------------------------------------
constexpr int kSda = 5;
constexpr int kScl = 6;
constexpr int kButtonPins[] = {9, 8, 1, 7, 44};  // D10 top, D9 thumb, D0 index, D8 middle, D7 ring
constexpr unsigned kButtonCount = 5;
const char *const kButtonNames[kButtonCount] = {"GAZE", "MOVE", "LEFT", "RIGHT", "SCROLL"};
constexpr int kLedPin = 21;  // Active low.
constexpr uint8_t kImuAddress = 0x68;
constexpr uint32_t kSampleIntervalUs = 5000;  // 200 Hz
constexpr uint32_t kDebounceMs = 15;
constexpr float kGyroScale = 65.5f;     // LSB per deg/s at +/-500 deg/s
constexpr float kAccelScale = 8192.0f;  // LSB per g at +/-4 g
constexpr unsigned kCalibrationSamples = 200;
constexpr float kStillRate = 2.5f;
constexpr unsigned kStillSamplesForTracking = 300;
constexpr float kBiasTrackingRate = 0.002f;

// Motion (same curve as the GestureGame Mac app) --------------------------------------------------
constexpr float kGainSlow = 6.0f;    // Counts per degree, slow movement ...
constexpr float kGainFast = 22.0f;   // ... and fast flicks (at 100 % acceleration).
constexpr float kGainFlat = 12.0f;   // Every speed at 0 % acceleration.
constexpr float kFastDps = 150.0f;   // Speed at which the gain reaches kGainFast.
constexpr float kScrollBase = 0.02f; // Scroll distance 1x: wheel notches per pointer count.
constexpr float kGravityTauS = 0.5f;
constexpr float kTapStillDeg = 2.0f;   // A scroll press rotated more than this is not a middle click.
constexpr uint32_t kScrollTapMs = 300;
constexpr uint32_t kBackMs = 700;      // Escape/Back button held this long: Back ...
constexpr uint32_t kBackCancelMs = 2500;  // ... longer than this: nothing.
constexpr uint32_t kBleReportMs = 10;  // Bluetooth reports at most every 10 ms (movement is summed).

enum Role : uint8_t {
  kToggleMove, kLeftClick, kRightClick, kScroll, kEscapeBack, kPauseMove,
  kMiddleClick, kEscape, kBack, kNone, kRoleCount
};
const char *const kRoleNames[kRoleCount] = {
  "toggle_move", "left_click", "right_click", "scroll", "escape_back", "pause_move",
  "middle_click", "escape", "back", "none"};

struct Axis {
  int8_t index;  // 0 X (roll), 1 Y (pitch), 2 Z (twist), -1 off
  float sign;
};

struct Settings {
  Axis axisX{0, 1}, axisY{1, 1}, axisYaw{2, -1};
  float pointerSpeed = 1, xSpeed = 1, ySpeed = 1, zSpeed = 1, acceleration = 1;
  bool followGravity = true;
  Axis scrollY{1, 1}, scrollX{0, 1};
  float scrollDistance = 1, scrollSmoothing = 0.08f;
  uint8_t roles[kButtonCount] = {kEscapeBack, kToggleMove, kLeftClick, kRightClick, kScroll};
};
Settings settings;

// State --------------------------------------------------------------------------------------------
struct Button {
  bool raw = false, pressed = false;
  uint32_t changedAt = 0, pressedAt = 0;
  double angleAtPress[3]{};
  bool rotated = false;  // Turned more than kTapStillDeg since the press (scroll button).
};
Button button[kButtonCount];

bool imuConfigured = false, imuReady = false;
uint32_t retryAt = 0, lastSampleUs = 0;
unsigned calibrationCount = 0, stillSamples = 0;
float calibrationSum[3]{}, calibrationFirst[3]{}, bias[3]{};
double angle[3]{};       // Degrees turned since power-up, per sensor axis.
float rate[3]{};         // Bias-corrected deg/s, this sample.
float accelG[3]{};
float gravity[3]{0, 0, 1};  // Up, in sensor axes (Z up when held normally).
bool gravityValid = false;
float sampleDt = 0;      // Seconds since the previous sample, 0 when unknown.

bool moving = false;
float pointerRemainder[2]{}, scrollRemainder[2]{}, scrollVelocity[2]{};
int32_t pendingX = 0, pendingY = 0, pendingWheel = 0, pendingPan = 0;
uint8_t heldButtons = 0;   // HID buttons held down by the user.
uint8_t pulseButtons = 0;  // HID buttons to click once (press in one report, release in the next).
uint8_t pendingKey = 0;    // Keyboard usage to tap (0x29 Escape).

// Outputs ------------------------------------------------------------------------------------------
USBHIDMouse usbMouse;
USBHIDKeyboard usbKeyboard;
volatile bool usbMounted = false;

BLEHIDDevice *hid = nullptr;
BLECharacteristic *bleMouseInput = nullptr;
BLECharacteristic *bleKeyboardInput = nullptr;
volatile bool bleConnected = false;
volatile bool bleRestartAdvertising = false;
uint32_t bleLastReport = 0;
uint8_t bleSentButtons = 0;

Preferences prefs;
bool liveOn = false;
uint32_t liveAt = 0;
String line;

// Bluetooth HID report map: report 1 mouse (5 buttons, X, Y, wheel, AC pan), report 2 keyboard.
const uint8_t kReportMap[] = {
  0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, 0x01, 0x09, 0x01, 0xA1, 0x00,
  0x05, 0x09, 0x19, 0x01, 0x29, 0x05, 0x15, 0x00, 0x25, 0x01, 0x95, 0x05, 0x75, 0x01, 0x81, 0x02,
  0x95, 0x01, 0x75, 0x03, 0x81, 0x03,
  0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03,
  0x81, 0x06,
  0x05, 0x0C, 0x0A, 0x38, 0x02, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,
  0xC0, 0xC0,
  0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, 0x02,
  0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
  0x95, 0x01, 0x75, 0x08, 0x81, 0x01,
  0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,
  0xC0};
constexpr uint8_t kHidEscape = 0x29;

// IMU ----------------------------------------------------------------------------------------------
bool readRegisters(uint8_t reg, uint8_t *data, size_t count) {
  Wire.beginTransmission(kImuAddress);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(kImuAddress, count) != count) return false;
  for (size_t i = 0; i < count; ++i) data[i] = Wire.read();
  return true;
}

bool writeRegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(kImuAddress);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool configureImu() {
  uint8_t identity = 0;
  return readRegisters(0x75, &identity, 1) && identity == 0x68 &&
         writeRegister(0x6B, 0x01) && writeRegister(0x1A, 0x03) && writeRegister(0x19, 4) &&
         writeRegister(0x1B, 0x08) && writeRegister(0x1C, 0x08);
}

void restartCalibration() {
  imuReady = false;
  calibrationCount = 0;
  stillSamples = 0;
}

int16_t be16(const uint8_t *bytes) { return static_cast<int16_t>((bytes[0] << 8) | bytes[1]); }

void calibrate(const float *raw) {
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (fabsf(raw[axis]) > 25.0f ||
        (calibrationCount && fabsf(raw[axis] - calibrationFirst[axis]) > 2.0f)) {
      calibrationCount = 0;
      return;
    }
  }
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (!calibrationCount) {
      calibrationFirst[axis] = raw[axis];
      calibrationSum[axis] = 0;
    }
    calibrationSum[axis] += raw[axis];
  }
  if (++calibrationCount == kCalibrationSamples) {
    for (unsigned axis = 0; axis < 3; ++axis) bias[axis] = calibrationSum[axis] / kCalibrationSamples;
    imuReady = true;
  }
}

void updateGravity() {
  const float norm = sqrtf(accelG[0] * accelG[0] + accelG[1] * accelG[1] + accelG[2] * accelG[2]);
  if (norm < 0.3f) return;
  float a[3] = {accelG[0] / norm, accelG[1] / norm, accelG[2] / norm};
  if (!gravityValid || sampleDt <= 0) {
    memcpy(gravity, a, sizeof(gravity));
    gravityValid = true;
    return;
  }
  // A direction fixed in the world, seen from the turning controller, turns by -omega x g.
  const float wx = radians(rate[0]), wy = radians(rate[1]), wz = radians(rate[2]);
  float g[3] = {gravity[0] - (wy * gravity[2] - wz * gravity[1]) * sampleDt,
                gravity[1] - (wz * gravity[0] - wx * gravity[2]) * sampleDt,
                gravity[2] - (wx * gravity[1] - wy * gravity[0]) * sampleDt};
  const float blend = min(1.0f, sampleDt / kGravityTauS);
  for (int i = 0; i < 3; ++i) g[i] += (a[i] - g[i]) * blend;
  const float size = sqrtf(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]);
  for (int i = 0; i < 3; ++i) gravity[i] = size > 0 ? g[i] / size : g[i];
}

// Returns true when a new, usable sample is in rate[] / accelG[].
bool updateImu(uint32_t nowMs, uint32_t nowUs) {
  if (!imuConfigured) {
    if (static_cast<int32_t>(nowMs - retryAt) < 0) return false;
    if (!configureImu()) {
      retryAt = nowMs + 1000;
      return false;
    }
    imuConfigured = true;
    restartCalibration();
    lastSampleUs = nowUs;
    return false;
  }
  uint8_t raw[14];
  if (!readRegisters(0x3B, raw, sizeof(raw))) {
    imuConfigured = false;
    restartCalibration();
    retryAt = nowMs + 1000;
    return false;
  }
  const uint32_t elapsedUs = nowUs - lastSampleUs;
  lastSampleUs = nowUs;
  float gyro[3];
  for (unsigned axis = 0; axis < 3; ++axis) {
    accelG[axis] = be16(raw + 2 * axis) / kAccelScale;
    gyro[axis] = be16(raw + 8 + 2 * axis) / kGyroScale;
  }
  if (!imuReady) {
    calibrate(gyro);
    return false;
  }
  bool still = true;
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (fabsf(gyro[axis] - bias[axis]) > kStillRate) still = false;
  }
  stillSamples = still ? min(stillSamples + 1, 100000u) : 0;
  if (stillSamples >= kStillSamplesForTracking) {
    for (unsigned axis = 0; axis < 3; ++axis) bias[axis] += (gyro[axis] - bias[axis]) * kBiasTrackingRate;
  }
  sampleDt = elapsedUs <= 50000 ? elapsedUs / 1e6f : 0;
  for (unsigned axis = 0; axis < 3; ++axis) {
    rate[axis] = gyro[axis] - bias[axis];
    angle[axis] += rate[axis] * sampleDt;
  }
  updateGravity();
  return sampleDt > 0;
}

// Motion -------------------------------------------------------------------------------------------
float worldRate(const Axis &axis, const float *r) {
  if (axis.index < 0) return 0;
  if (!settings.followGravity || axis.index == 0 || !gravityValid) return axis.sign * r[axis.index];
  const float size = hypotf(gravity[1], gravity[2]);
  if (size < 0.2f) return axis.sign * r[axis.index];  // Pointing straight up or down.
  const float c = gravity[2] / size, s = gravity[1] / size;
  // Rolled: pitch is pitch*cos + twist*sin of the roll angle and twist the opposite, so up / down
  // stays world up / down however the controller is rolled.
  if (axis.index == 1) return axis.sign * (r[1] * c - r[2] * s);
  return axis.sign * (r[2] * c + r[1] * s);
}

void wristMotion(float horizontal, float vertical, float dt, float &dx, float &dy) {
  dx = dy = 0;
  const float speed = hypotf(horizontal, vertical);
  if (speed <= 0) return;
  const float blend = min(1.0f, speed / kFastDps);
  const float acc = constrain(settings.acceleration, 0.0f, 1.0f);
  const float slow = (kGainFlat + (kGainSlow - kGainFlat) * acc) * settings.pointerSpeed;
  const float fast = (kGainFlat + (kGainFast - kGainFlat) * acc) * settings.pointerSpeed;
  const float scale = (slow + (fast - slow) * blend) * dt;
  dx = horizontal * scale;
  dy = vertical * scale;
}

void scaledRates(float *out) {
  out[0] = rate[0] * settings.xSpeed;
  out[1] = rate[1] * settings.ySpeed;
  out[2] = rate[2] * settings.zSpeed;
}

bool anyPressedWithRole(uint8_t role) {
  for (unsigned i = 0; i < kButtonCount; ++i) {
    if (button[i].pressed && settings.roles[i] == role) return true;
  }
  return false;
}

void processMotion() {
  float r[3];
  scaledRates(r);
  const float dt = sampleDt;
  if (anyPressedWithRole(kScroll)) {
    // Scroll exactly as the pointer would move, on the scroll axes, smoothed, in wheel notches.
    float dx, dy;
    wristMotion(worldRate(settings.scrollX, r), worldRate(settings.scrollY, r), dt, dx, dy);
    const float scale = settings.scrollDistance * kScrollBase;
    const float wanted[2] = {-dy * scale / dt, dx * scale / dt};  // Wheel + is up, pan + is right.
    const float tau = settings.scrollSmoothing;
    const float blend = tau <= 0 ? 1.0f : min(1.0f, dt / tau);
    for (int i = 0; i < 2; ++i) {
      scrollVelocity[i] += (wanted[i] - scrollVelocity[i]) * blend;
      scrollRemainder[i] += scrollVelocity[i] * dt;
    }
    const int wheel = static_cast<int>(scrollRemainder[0]), pan = static_cast<int>(scrollRemainder[1]);
    scrollRemainder[0] -= wheel;
    scrollRemainder[1] -= pan;
    pendingWheel += wheel;
    pendingPan += pan;
    pointerRemainder[0] = pointerRemainder[1] = 0;
    return;
  }
  scrollVelocity[0] = scrollVelocity[1] = 0;
  scrollRemainder[0] = scrollRemainder[1] = 0;
  if (!moving || anyPressedWithRole(kPauseMove)) {
    pointerRemainder[0] = pointerRemainder[1] = 0;
    return;
  }
  float dx, dy;
  wristMotion(worldRate(settings.axisX, r) + worldRate(settings.axisYaw, r),
              worldRate(settings.axisY, r), dt, dx, dy);
  pointerRemainder[0] += dx;
  pointerRemainder[1] += dy;
  const int stepX = static_cast<int>(pointerRemainder[0]), stepY = static_cast<int>(pointerRemainder[1]);
  pointerRemainder[0] -= stepX;
  pointerRemainder[1] -= stepY;
  pendingX += stepX;
  pendingY += stepY;
}

// Buttons ------------------------------------------------------------------------------------------
float turnedSince(const double *start) {
  float most = 0;
  for (int i = 0; i < 3; ++i) most = max(most, static_cast<float>(fabs(angle[i] - start[i])));
  return most;
}

void onPress(unsigned index, uint32_t nowMs) {
  Button &b = button[index];
  b.pressedAt = nowMs;
  memcpy(b.angleAtPress, angle, sizeof(angle));
  b.rotated = false;
  switch (settings.roles[index]) {
    case kToggleMove:
      moving = !moving;
      pointerRemainder[0] = pointerRemainder[1] = 0;
      break;
    case kEscape: pendingKey = kHidEscape; break;
    case kBack: pulseButtons |= MOUSE_BACKWARD; break;
    case kScroll:
      scrollVelocity[0] = scrollVelocity[1] = 0;
      scrollRemainder[0] = scrollRemainder[1] = 0;
      break;
    default: break;
  }
}

void onRelease(unsigned index, uint32_t nowMs) {
  const Button &b = button[index];
  const uint32_t held = nowMs - b.pressedAt;
  switch (settings.roles[index]) {
    case kScroll:
      if (!b.rotated && held <= kScrollTapMs) pulseButtons |= MOUSE_MIDDLE;
      break;
    case kEscapeBack:
      if (held < kBackMs) pendingKey = kHidEscape;
      else if (held <= kBackCancelMs) pulseButtons |= MOUSE_BACKWARD;
      break;
    default: break;
  }
}

void updateButtons(uint32_t nowMs) {
  for (unsigned index = 0; index < kButtonCount; ++index) {
    Button &b = button[index];
    const bool raw = digitalRead(kButtonPins[index]) == LOW;
    if (raw != b.raw) {
      b.raw = raw;
      b.changedAt = nowMs;
    }
    if (b.pressed && !b.rotated && turnedSince(b.angleAtPress) > kTapStillDeg) b.rotated = true;
    if (nowMs - b.changedAt < kDebounceMs || b.pressed == raw) continue;
    b.pressed = raw;
    if (raw) onPress(index, nowMs);
    else onRelease(index, nowMs);
  }
  heldButtons = 0;
  if (anyPressedWithRole(kLeftClick)) heldButtons |= MOUSE_LEFT;
  if (anyPressedWithRole(kRightClick)) heldButtons |= MOUSE_RIGHT;
  if (anyPressedWithRole(kMiddleClick)) heldButtons |= MOUSE_MIDDLE;
}

// Output -------------------------------------------------------------------------------------------
int8_t takeChunk(int32_t &pending) {
  const int32_t chunk = constrain(pending, -127, 127);
  pending -= chunk;
  return static_cast<int8_t>(chunk);
}

void clearPending() {
  pendingX = pendingY = pendingWheel = pendingPan = 0;
  pulseButtons = 0;
  pendingKey = 0;
}

void sendUsb() {
  static uint8_t sentButtons = 0;
  static uint8_t keyDown = 0;
  if (keyDown) {  // Release the key tapped last sample.
    usbKeyboard.release(keyDown);
    keyDown = 0;
  }
  if (pendingKey == kHidEscape) {
    usbKeyboard.press(KEY_ESC);
    keyDown = KEY_ESC;
    pendingKey = 0;
  }
  const uint8_t wanted = heldButtons | pulseButtons;
  if (wanted != sentButtons) {
    if (wanted & ~sentButtons) usbMouse.press(wanted & ~sentButtons);
    if (sentButtons & ~wanted) usbMouse.release(sentButtons & ~wanted);
    sentButtons = wanted;
  }
  if (pulseButtons) {  // Clicked once: the next sample releases them.
    pulseButtons = 0;
    return;
  }
  while (pendingX || pendingY || pendingWheel || pendingPan) {
    usbMouse.move(takeChunk(pendingX), takeChunk(pendingY), takeChunk(pendingWheel), takeChunk(pendingPan));
  }
}

void sendBle(uint32_t nowMs) {
  static uint8_t keyDown = 0;
  uint8_t keyboard[8] = {};
  if (keyDown) {
    bleKeyboardInput->setValue(keyboard, sizeof(keyboard));
    bleKeyboardInput->notify();
    keyDown = 0;
  } else if (pendingKey) {
    keyboard[2] = pendingKey;
    bleKeyboardInput->setValue(keyboard, sizeof(keyboard));
    bleKeyboardInput->notify();
    keyDown = pendingKey;
    pendingKey = 0;
  }
  const uint8_t wanted = heldButtons | pulseButtons;
  const bool moved = pendingX || pendingY || pendingWheel || pendingPan;
  if (wanted == bleSentButtons && (!moved || nowMs - bleLastReport < kBleReportMs)) return;
  uint8_t report[5] = {wanted, static_cast<uint8_t>(takeChunk(pendingX)), static_cast<uint8_t>(takeChunk(pendingY)),
                       static_cast<uint8_t>(takeChunk(pendingWheel)), static_cast<uint8_t>(takeChunk(pendingPan))};
  bleMouseInput->setValue(report, sizeof(report));
  bleMouseInput->notify();
  bleSentButtons = wanted;
  bleLastReport = nowMs;
  pulseButtons = 0;  // Sent pressed once; the next report releases them.
}

void sendOutput(uint32_t nowMs) {
  if (usbMounted) sendUsb();
  else if (bleConnected) sendBle(nowMs);
  else clearPending();
}

// Bluetooth ----------------------------------------------------------------------------------------
class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) override { bleConnected = true; }
  void onDisconnect(BLEServer *) override {
    bleConnected = false;
    bleRestartAdvertising = true;
  }
};

void startBle() {
  char name[32];
  const uint64_t mac = ESP.getEfuseMac();
  snprintf(name, sizeof(name), "GestureGame Mouse %02X%02X", static_cast<unsigned>((mac >> 32) & 0xFF),
           static_cast<unsigned>((mac >> 40) & 0xFF));
  BLEDevice::init(name);
  BLEServer *server = BLEDevice::createServer();
  server->setCallbacks(new ServerCallbacks());
  hid = new BLEHIDDevice(server);
  bleMouseInput = hid->inputReport(1);
  bleKeyboardInput = hid->inputReport(2);
  hid->manufacturer()->setValue(String("GestureGame"));
  hid->pnp(0x02, 0x303A, 0x8001, 0x0100);
  hid->hidInfo(0x00, 0x02);
  BLESecurity *security = new BLESecurity();
  security->setAuthenticationMode(ESP_LE_AUTH_REQ_SC_BOND);
  hid->reportMap(const_cast<uint8_t *>(kReportMap), sizeof(kReportMap));
  hid->startServices();
  hid->setBatteryLevel(100);
  BLEAdvertising *advertising = server->getAdvertising();
  advertising->setAppearance(0x03C2);  // HID mouse
  advertising->addServiceUUID(hid->hidService()->getUUID());
  advertising->setScanResponse(true);
  advertising->start();
}

// USB ----------------------------------------------------------------------------------------------
void usbEvent(void *, esp_event_base_t base, int32_t id, void *) {
  if (base != ARDUINO_USB_EVENTS) return;
  if (id == ARDUINO_USB_STARTED_EVENT || id == ARDUINO_USB_RESUME_EVENT) usbMounted = true;
  if (id == ARDUINO_USB_STOPPED_EVENT || id == ARDUINO_USB_SUSPEND_EVENT) usbMounted = false;
}

// Settings -----------------------------------------------------------------------------------------
String axisText(const Axis &axis) {
  if (axis.index < 0) return "off";
  return String(axis.sign < 0 ? "-" : "+") + "xyz"[axis.index];
}

bool parseAxis(const String &text, Axis &out, bool allowOff) {
  if (text == "off") {
    if (!allowOff) return false;
    out = {-1, 1};
    return true;
  }
  if (text.length() != 2 || (text[0] != '+' && text[0] != '-')) return false;
  const int index = String("xyz").indexOf(text[1]);
  if (index < 0) return false;
  out = {static_cast<int8_t>(index), text[0] == '-' ? -1.0f : 1.0f};
  return true;
}

bool parseNumber(const String &text, float low, float high, float &out) {
  char *end = nullptr;
  const float value = strtof(text.c_str(), &end);
  if (end == text.c_str() || *end || !(value >= low && value <= high)) return false;
  out = value;
  return true;
}

struct Key {
  const char *name;  // As on the settings page.
  const char *nvs;   // Stored under this (NVS keys are at most 15 characters).
};
const Key kKeys[] = {
  {"axis_x", "ax"}, {"axis_y", "ay"}, {"axis_yaw", "ayaw"}, {"pointer_speed", "ps"},
  {"x_speed", "xs"}, {"y_speed", "ys"}, {"z_speed", "zs"}, {"acceleration", "acc"},
  {"follow_gravity", "fg"}, {"scroll_axis_y", "sy"}, {"scroll_axis_x", "sx"},
  {"scroll_distance", "sd"}, {"scroll_smoothing", "ss"},
  {"btn_GAZE", "b0"}, {"btn_MOVE", "b1"}, {"btn_LEFT", "b2"}, {"btn_RIGHT", "b3"}, {"btn_SCROLL", "b4"}};

String valueOf(const String &key) {
  if (key == "axis_x") return axisText(settings.axisX);
  if (key == "axis_y") return axisText(settings.axisY);
  if (key == "axis_yaw") return axisText(settings.axisYaw);
  if (key == "pointer_speed") return String(settings.pointerSpeed, 2);
  if (key == "x_speed") return String(settings.xSpeed, 2);
  if (key == "y_speed") return String(settings.ySpeed, 2);
  if (key == "z_speed") return String(settings.zSpeed, 2);
  if (key == "acceleration") return String(settings.acceleration, 2);
  if (key == "follow_gravity") return settings.followGravity ? "1" : "0";
  if (key == "scroll_axis_y") return axisText(settings.scrollY);
  if (key == "scroll_axis_x") return axisText(settings.scrollX);
  if (key == "scroll_distance") return String(settings.scrollDistance, 2);
  if (key == "scroll_smoothing") return String(settings.scrollSmoothing, 3);
  for (unsigned i = 0; i < kButtonCount; ++i) {
    if (key == String("btn_") + kButtonNames[i]) return kRoleNames[settings.roles[i]];
  }
  return "";
}

// Applies one setting; false (and nothing changed) when the key or value is not valid.
bool applySetting(const String &key, const String &value) {
  if (key == "axis_x") return parseAxis(value, settings.axisX, false);
  if (key == "axis_y") return parseAxis(value, settings.axisY, false);
  if (key == "axis_yaw") return parseAxis(value, settings.axisYaw, true);
  if (key == "scroll_axis_y") return parseAxis(value, settings.scrollY, true);
  if (key == "scroll_axis_x") return parseAxis(value, settings.scrollX, true);
  if (key == "pointer_speed") return parseNumber(value, 0.1f, 5, settings.pointerSpeed);
  if (key == "x_speed") return parseNumber(value, 0.1f, 5, settings.xSpeed);
  if (key == "y_speed") return parseNumber(value, 0.1f, 5, settings.ySpeed);
  if (key == "z_speed") return parseNumber(value, 0.1f, 5, settings.zSpeed);
  if (key == "acceleration") return parseNumber(value, 0, 1, settings.acceleration);
  if (key == "scroll_distance") return parseNumber(value, 0.1f, 5, settings.scrollDistance);
  if (key == "scroll_smoothing") return parseNumber(value, 0, 0.3f, settings.scrollSmoothing);
  if (key == "follow_gravity") {
    if (value != "0" && value != "1") return false;
    settings.followGravity = value == "1";
    return true;
  }
  for (unsigned i = 0; i < kButtonCount; ++i) {
    if (key != String("btn_") + kButtonNames[i]) continue;
    for (uint8_t role = 0; role < kRoleCount; ++role) {
      if (value == kRoleNames[role]) {
        settings.roles[i] = role;
        return true;
      }
    }
    return false;
  }
  return false;
}

void loadSettings() {
  prefs.begin("ggmouse", true);
  for (const Key &key : kKeys) {
    if (prefs.isKey(key.nvs)) applySetting(key.name, prefs.getString(key.nvs));
  }
  prefs.end();
}

bool saveSettings() {
  if (!prefs.begin("ggmouse", false)) return false;
  bool ok = true;
  for (const Key &key : kKeys) ok = prefs.putString(key.nvs, valueOf(key.name)) > 0 && ok;
  prefs.end();
  return ok;
}

// Serial commands ----------------------------------------------------------------------------------
void printSettings() {
  for (const Key &key : kKeys) {
    Serial.print("cfg ");
    Serial.print(key.name);
    Serial.print(' ');
    Serial.println(valueOf(key.name));
  }
  Serial.println("end");
}

void printInfo() {
  Serial.printf("info %s usb=%d ble=%d imu=%d\n", kFirmware, usbMounted ? 1 : 0, bleConnected ? 1 : 0,
                imuReady ? 1 : 0);
}

void handleCommand(String command) {
  command.trim();
  if (command == "get") {
    printInfo();
    printSettings();
  } else if (command.startsWith("set ")) {
    const String rest = command.substring(4);
    const int space = rest.indexOf(' ');
    const String key = space < 0 ? rest : rest.substring(0, space);
    const String value = space < 0 ? "" : rest.substring(space + 1);
    if (applySetting(key, value)) {
      Serial.print("ok ");
      Serial.println(key);
    } else {
      Serial.print("err invalid ");
      Serial.print(key);
      Serial.print(' ');
      Serial.println(value);
    }
  } else if (command == "save") {
    Serial.println(saveSettings() ? "saved" : "err could not save");
  } else if (command == "defaults") {
    settings = Settings();
    printSettings();
  } else if (command == "recal") {
    restartCalibration();
    Serial.println("ok recal");
  } else if (command == "live on") {
    liveOn = true;
  } else if (command == "live off") {
    liveOn = false;
  } else if (command == "info") {
    printInfo();
  } else if (command.length()) {
    Serial.println("err unknown command");
  }
}

void readCommands() {
  while (Serial.available()) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\n' || c == '\r') {
      if (line.length()) handleCommand(line);
      line = "";
    } else if (line.length() < 120) {
      line += c;
    }
  }
}

void sendLive(uint32_t nowMs) {
  if (!liveOn || nowMs - liveAt < 50 || Serial.availableForWrite() < 96) return;
  liveAt = nowMs;
  uint8_t pressed = 0;
  for (unsigned i = 0; i < kButtonCount; ++i) pressed |= button[i].pressed ? 1 << i : 0;
  // Roll from upright in degrees (999 when pointing straight up or down: no roll).
  const float roll = gravityValid && hypotf(gravity[1], gravity[2]) >= 0.2f
                         ? degrees(atan2f(gravity[1], gravity[2])) : 999.0f;
  Serial.printf("live %u %.1f %.1f %.1f %.0f %d %d %d %d %d\n", pressed, rate[0], rate[1], rate[2],
                roll, moving ? 1 : 0, anyPressedWithRole(kPauseMove) ? 1 : 0,
                imuReady ? 1 : 0, usbMounted ? 1 : 0, bleConnected ? 1 : 0);
}

// LED ----------------------------------------------------------------------------------------------
void updateLed(uint32_t nowMs) {
  bool on;
  if (!imuConfigured) on = (nowMs / 100) % 2;           // Fast blink: no IMU.
  else if (!imuReady) on = (nowMs / 400) % 2;           // Slow blink: hold still, calibrating.
  else if (moving) on = !anyPressedWithRole(kPauseMove);  // Lit while the pointer follows the wrist.
  else on = !usbMounted && !bleConnected && (nowMs % 1000) < 120;  // Waiting for a computer.
  digitalWrite(kLedPin, on ? LOW : HIGH);
}

}  // namespace

void setup() {
  pinMode(kLedPin, OUTPUT);
  for (int blink = 0; blink < 3; ++blink) {
    digitalWrite(kLedPin, LOW);
    delay(80);
    digitalWrite(kLedPin, HIGH);
    delay(120);
  }
  for (int pin : kButtonPins) pinMode(pin, INPUT_PULLUP);
  loadSettings();

  USB.onEvent(usbEvent);
  USB.productName("GestureGame Mouse");
  USB.manufacturerName("GestureGame");
  usbMouse.begin();
  usbKeyboard.begin();
  Serial.begin(115200);
  USB.begin();

  Wire.begin(kSda, kScl, 400000);
  Wire.setTimeOut(5);
  startBle();
}

void loop() {
  static uint32_t nextTickUs = 0;
  const uint32_t nowUs = micros();
  const int32_t early = static_cast<int32_t>(nextTickUs - nowUs);
  if (early > 0) {
    delayMicroseconds(min<int32_t>(early, 500));
    return;
  }
  nextTickUs = (-early > static_cast<int32_t>(4 * kSampleIntervalUs)) ? nowUs + kSampleIntervalUs
                                                                       : nextTickUs + kSampleIntervalUs;
  const uint32_t nowMs = millis();
  readCommands();
  if (bleRestartAdvertising) {
    bleRestartAdvertising = false;
    BLEDevice::startAdvertising();
  }
  const bool sample = updateImu(nowMs, nowUs);
  updateButtons(nowMs);
  if (sample) processMotion();
  sendOutput(nowMs);
  sendLive(nowMs);
  updateLed(nowMs);
}
