// GestureGame controller as a real mouse: USB HID and Bluetooth LE HID, no program on the computer.
//
// Everything the GestureGame Mac app does now runs here on the controller, and it appears to the
// computer as an ordinary mouse, so it works on any Mac or PC with nothing installed, no terminal
// and no Accessibility permission: wiring (any button on any pin), sensor orientation, raw sensor
// axes, follow gravity per roll / pitch / twist, pointer and per-axis speed, acceleration, edge
// turning, scrolling (follow the motion, or speed like a joystick) and each button's action.
//
// Settings live on the controller (kept when the power is off). Change them on the settings page,
// button-handler/web/mouse-settings.html, opened in Chrome or Edge with the controller plugged in
// over USB (Web Serial).
//
// Arduino IDE, Tools menu (board: XIAO_ESP32S3):
//   USB Mode:        USB-OTG (TinyUSB)     <- required: makes the USB port a mouse
//   USB CDC On Boot: Enabled               <- required: the settings page talks over it
// Upload as usual. If the upload cannot find the port, hold BOOT while plugging in, then upload.
//
// Motion sensor: GY-521 (MPU-6050) SDA -> D4, SCL -> D5, AD0 -> GND. Buttons: any of D0-D3, D6-D10
// to GND (set which is which on the settings page; defaults: top D10, thumb D9, index D0,
// middle D8, ring D7).
//
// Transport: USB when plugged into a computer, otherwise Bluetooth (pair "GestureGame Mouse XXXX"
// in the computer's Bluetooth settings). Never both at once.
//
// Serial protocol (115200, one command per line):
//   info | get | getdefaults | set <key> <value> | set orient <forward> <up> | save | defaults |
//   recal | live on | live off | rec <seconds> (every sample as "r ..." lines; rec 0 stops)
// Replies: "info {json}", "settings {json}", "defaults {json}", "ok <key>", "err <message>",
// "saved", and "live {json}" 20 times a second while live is on.

#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEHIDDevice.h>
#include <BLESecurity.h>
#include <BLEServer.h>
#include <Preferences.h>
#include <Wire.h>

#include "USB.h"
#include "USBHIDMouse.h"

#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 1
#error "Set Tools > USB Mode to 'USB-OTG (TinyUSB)': the controller has to be a USB mouse."
#endif
#if !defined(ARDUINO_USB_CDC_ON_BOOT) || !ARDUINO_USB_CDC_ON_BOOT
#error "Set Tools > USB CDC On Boot to 'Enabled': the settings page talks to the controller over it."
#endif

namespace {

constexpr const char *kFirmware = "gesturegame-mouse 3";

// Hardware ---------------------------------------------------------------------------------------
constexpr int kSda = 5;  // D4
constexpr int kScl = 6;  // D5
constexpr int kPinGpio[11] = {1, 2, 3, 4, 5, 6, 43, 44, 7, 8, 9};  // D0..D10 (D4 / D5 are I2C).
constexpr int kPinCount = 11;
constexpr int kLedPin = 21;  // Active low.
constexpr uint8_t kImuAddress = 0x68;
constexpr uint32_t kSampleIntervalUs = 5000;  // 200 Hz
constexpr uint32_t kDebounceMs = 15;
constexpr float kGyroScale = 32.8f;     // LSB per deg/s at +/-1000 deg/s (fast flicks don't clip).
constexpr float kAccelScale = 8192.0f;  // LSB per g at +/-4 g
constexpr unsigned kCalibrationSamples = 200;
// Drift tracking: the gyro's bias is re-measured only when the controller is truly at rest (set
// down): for a whole second the gyro wobbles less than kStillGyroSpread and the accelerometer less
// than kStillAccelSpread on every axis. A hand turning slowly is not at rest: the accelerometer sees
// it tilt (and a turn about straight up keeps changing the gyro reading or is caught by the limit),
// so slow movement is never mistaken for drift and eaten. The bias also stays within kBiasLimit of
// the one measured at power-up.
constexpr unsigned kStillWindow = 200;      // 1 s of samples.
constexpr float kStillGyroSpread = 0.8f;    // deg/s, max - min per axis over the window.
constexpr float kStillAccelSpread = 0.012f; // g, max - min per axis (about 0.7 degrees of tilt).
constexpr float kBiasLimit = 1.5f;          // deg/s from the power-up bias.

bool usablePin(int d) { return d >= 0 && d < kPinCount && d != 4 && d != 5; }

// Motion (the same numbers as the GestureGame Mac app) -------------------------------------------
constexpr float kGainSlow = 6.0f;    // Counts per degree, slow movement ...
constexpr float kGainFast = 22.0f;   // ... and fast flicks (at 100 % acceleration).
constexpr float kGainFlat = 12.0f;   // Every speed at 0 % acceleration.
constexpr float kFastDps = 150.0f;   // Speed at which the gain reaches kGainFast.
constexpr float kEdgeSpeedBase = 40.0f;   // Edge speed 1x: counts/s per degree past the edge.
constexpr float kScrollBase = 0.02f;      // Scroll distance 1x: wheel notches per pointer count.
constexpr float kScrollSpeedBase = 30.0f; // Scroll speed 1x: px/s per degree past the dead zone ...
constexpr float kPxPerNotch = 120.0f;     // ... sent as wheel notches of about this many pixels.
constexpr float kAccelRefDeg = 5.0f;      // Scroll / edge acceleration keeps the speed this far past.
constexpr float kGravityTauS = 0.5f;
constexpr float kPostureSettleS = 0.5f;   // Follow gravity takes up a new way of holding it only after
constexpr float kPostureStillDps = 30.0f; // it has been held steady (slower than this) this long ...
constexpr float kPostureTauS = 0.1f;      // ... then over about this long.
constexpr float kTapStillDeg = 2.0f;      // A scroll press turned more than this is not a middle click.
constexpr uint32_t kScrollTapMs = 300;
constexpr uint32_t kBleReportMs = 10;     // Bluetooth reports at most every 10 ms (movement is summed).

constexpr int kButtonCount = 5;
const char *const kButtonNames[kButtonCount] = {"GAZE", "MOVE", "LEFT", "RIGHT", "SCROLL"};

enum Role : uint8_t {
  kToggleMove, kLeftClick, kRightClick, kScroll, kPauseMove, kMiddleClick, kBack, kNone, kRoleCount
};
const char *const kRoleNames[kRoleCount] = {
  "toggle_move", "left_click", "right_click", "scroll", "pause_move", "middle_click", "back", "none"};

struct Axis {
  int8_t index;  // 0 X, 1 Y, 2 Z (sensor axes), -1 off
  int8_t sign;
};

constexpr uint16_t kSettingsVersion = 5;
struct Settings {
  uint16_t version = kSettingsVersion;
  int8_t pins[kButtonCount] = {10, 9, 0, 8, 7};  // D number of each button, -1 not connected.
  Axis forward{0, 1}, up{2, 1};                   // Sensor orientation (for follow gravity).
  Axis axisX{0, 1}, axisY{1, 1}, axisYaw{2, -1};  // Raw sensor axes that move the pointer.
  float pointerSpeed = 1, xSpeed = 1, ySpeed = 1, zSpeed = 1, acceleration = 1;
  bool followRoll = false, followPitch = true, followTwist = true;
  bool followSteady = true;  // Follow how it is held, not a quick movement's own roll.
  float straighten = 0;      // Degrees moving straight up drifts right (corrected).
  bool edgeTurn = false;
  float edgeAngle = 35, edgeAngleY = 0, edgeSpeed = 1, edgeAcceleration = 0;
  Axis scrollY{1, 1}, scrollX{0, 1};
  uint8_t scrollSpeedMode = 0;  // 0 follow the motion, 1 speed (tilt sets a speed).
  float scrollDistance = 1, scrollSmoothing = 0.08f, scrollSpeed = 1, scrollDeadzone = 2,
        scrollAcceleration = 0;
  uint8_t roles[kButtonCount] = {kBack, kToggleMove, kLeftClick, kRightClick, kScroll};
};
Settings settings;

// State ------------------------------------------------------------------------------------------
struct Pin {
  bool raw = false, down = false;
  uint32_t changedAt = 0;
};
Pin pinState[kPinCount];

struct Button {
  bool pressed = false;
  uint32_t pressedAt = 0;
  double angleAtPress[3]{};
  bool rotated = false;  // Turned more than kTapStillDeg since the press.
};
Button button[kButtonCount];

bool imuConfigured = false, imuReady = false;
uint32_t retryAt = 0, lastSampleUs = 0;
unsigned calibrationCount = 0;
float calibratedBias[3]{};
struct StillWindow {
  unsigned count = 0;
  float gyroLow[3], gyroHigh[3], accelLow[3], accelHigh[3];
  double gyroSum[3];
};
StillWindow stillWindow;
float calibrationSum[3]{}, calibrationFirst[3]{}, bias[3]{};
double angle[3]{};          // Degrees turned since power-up, per sensor axis.
float rate[3]{};            // Bias-corrected deg/s, this sample.
float accelG[3]{};
float gravity[3]{0, 0, 1};  // Up, in sensor axes.
bool gravityValid = false;
float posture[3]{0, 0, 1};  // How it is held (up, sensor axes) for follow gravity; see updatePosture.
float steadyS = 0;          // How long it has been held steady.
float sampleDt = 0;         // Seconds since the previous sample, 0 when unknown.
uint32_t sampleCount = 0, rateWindowMs = 0, rateWindowCount = 0;
float sampleHz = 0;

bool moving = false;
bool straightening = false;        // Measuring straighten: sums of h*v, v*v and |v| (degrees).
double straightenSums[3]{};
float pointerRemainder[2]{}, scrollRemainder[2]{}, scrollVelocity[2]{};
bool edgeValid = false;            // Edge turning: the centre is set ...
double edgeAngles[3]{};            // ... at these angles ...
float edgeUp[3]{};                 // ... with up here.
float edgeNow[2]{};                // (right, down) degrees from the centre, for the settings page.
double scrollAngles[3]{};          // Scroll press: angles and up then (speed mode).
float scrollUp[3]{};
int32_t pendingX = 0, pendingY = 0, pendingWheel = 0, pendingPan = 0;
uint8_t heldButtons = 0;   // HID buttons held down by the user.
uint8_t pulseButtons = 0;  // HID buttons to click once (press in one report, release in the next).

// Outputs ----------------------------------------------------------------------------------------
USBHIDMouse usbMouse;
volatile bool usbMounted = false;

BLEHIDDevice *hid = nullptr;
BLECharacteristic *bleMouseInput = nullptr;
volatile bool bleConnected = false;
volatile bool bleRestartAdvertising = false;
uint32_t bleLastReport = 0;
uint8_t bleSentButtons = 0;

Preferences prefs;
bool liveOn = false;
uint32_t liveAt = 0;
uint32_t recordUntil = 0;           // Recording every sample for the settings page until then (ms).
int sampleStep[2]{};                // Pointer counts this sample added, for the recording.
char line[160];
size_t lineLength = 0;

// Bluetooth HID report map: report 1, a mouse with 5 buttons, X, Y, wheel and AC pan.
const uint8_t kReportMap[] = {
  0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, 0x01, 0x09, 0x01, 0xA1, 0x00,
  0x05, 0x09, 0x19, 0x01, 0x29, 0x05, 0x15, 0x00, 0x25, 0x01, 0x95, 0x05, 0x75, 0x01, 0x81, 0x02,
  0x95, 0x01, 0x75, 0x03, 0x81, 0x03,
  0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03,
  0x81, 0x06,
  0x05, 0x0C, 0x0A, 0x38, 0x02, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,
  0xC0, 0xC0};

// Vectors ----------------------------------------------------------------------------------------
float dot3(const float *a, const float *b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
void cross3(const float *a, const float *b, float *out) {
  const float x = a[1] * b[2] - a[2] * b[1], y = a[2] * b[0] - a[0] * b[2], z = a[0] * b[1] - a[1] * b[0];
  out[0] = x;
  out[1] = y;
  out[2] = z;
}

// Which sensor axis (with sign) is forward / left / up: roll / pitch / twist. Left = up x forward.
void orientation(Axis *roles) {
  float f[3] = {}, u[3] = {}, l[3];
  f[settings.forward.index] = settings.forward.sign;
  u[settings.up.index] = settings.up.sign;
  cross3(u, f, l);
  roles[0] = settings.forward;
  roles[2] = settings.up;
  for (int8_t i = 0; i < 3; ++i) {
    if (l[i] != 0) roles[1] = {i, static_cast<int8_t>(l[i] > 0 ? 1 : -1)};
  }
}

void toRoles(const Axis *roles, const float *sensor, float *out) {
  for (int r = 0; r < 3; ++r) out[r] = roles[r].sign * sensor[roles[r].index];
}

void toSensor(const Axis *roles, const float *role, float *out) {
  for (int r = 0; r < 3; ++r) out[roles[r].index] = roles[r].sign * role[r];
}

bool anyFollow() { return settings.followRoll || settings.followPitch || settings.followTwist; }

// Rates or turns (sensor axes) with the chosen roll / pitch / twist following gravity: measured
// about a level, world-fixed direction (forward made level, left made level, straight up) instead
// of the controller's own axis, so up / down stays world up / down however it is rolled.
void followed(const float *in, float *out) {
  memcpy(out, in, 3 * sizeof(float));
  if (!anyFollow() || !gravityValid) return;
  Axis roles[3];
  orientation(roles);
  float own[3], up[3];
  toRoles(roles, in, own);
  toRoles(roles, posture, up);
  const float size = hypotf(up[1], up[2]);
  if (size < 0.2f) return;  // Pointing straight up or down: level forward is undefined.
  const float forward[3] = {(1 - up[0] * up[0]) / size, -up[0] * up[1] / size, -up[0] * up[2] / size};
  float left[3];
  cross3(up, forward, left);
  const float *directions[3] = {forward, left, up};
  const bool chosen[3] = {settings.followRoll, settings.followPitch, settings.followTwist};
  float role[3];
  for (int r = 0; r < 3; ++r) role[r] = chosen[r] ? dot3(own, directions[r]) : own[r];
  toSensor(roles, role, out);
}

float pick(const Axis &axis, const float *v) { return axis.index < 0 ? 0 : axis.sign * v[axis.index]; }

float rollDegrees(bool &valid) {
  Axis roles[3];
  orientation(roles);
  float g[3];
  toRoles(roles, gravity, g);
  valid = gravityValid && hypotf(g[1], g[2]) >= 0.2f;
  return valid ? degrees(atan2f(g[1], g[2])) : 0;
}

// The turn since a reference (degrees, sensor axes), without gyro drift where possible: the tilt
// part comes from how far up (pinned by the accelerometer) has moved since then; only the turn
// about straight up, which gravity can't see, comes from the gyro.
void driftFree(const double *since, const float *up0, float *out) {
  float turned[3];
  for (int i = 0; i < 3; ++i) turned[i] = static_cast<float>(angle[i] - since[i]);
  float axis[3];
  cross3(gravity, up0, axis);
  const float size = sqrtf(dot3(axis, axis));
  const float tilt = degrees(atan2f(size, dot3(gravity, up0)));
  const float aboutUp = dot3(turned, gravity);
  for (int i = 0; i < 3; ++i) out[i] = (size < 1e-9f ? 0 : axis[i] / size * tilt) + aboutUp * gravity[i];
}

// IMU --------------------------------------------------------------------------------------------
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
         writeRegister(0x1B, 0x10) && writeRegister(0x1C, 0x08);
}

void restartCalibration() {
  imuReady = false;
  calibrationCount = 0;
  stillWindow.count = 0;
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
    for (unsigned axis = 0; axis < 3; ++axis) bias[axis] = calibratedBias[axis] = calibrationSum[axis] / kCalibrationSamples;
    imuReady = true;
  }
}

void updateGravity() {
  const float norm = sqrtf(dot3(accelG, accelG));
  if (norm < 0.3f) return;
  const float a[3] = {accelG[0] / norm, accelG[1] / norm, accelG[2] / norm};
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
  const float size = sqrtf(dot3(g, g));
  for (int i = 0; i < 3; ++i) gravity[i] = size > 0 ? g[i] / size : g[i];
}

// How it is held, for follow gravity: taken from the gravity estimate only once it has been held
// steady for kPostureSettleS. A quick flick that rolls the controller keeps the mapping it started
// with (its own roll would otherwise turn its pitch and twist sideways half way), and the flick back
// after a short pause uses that same mapping, so it undoes the way out. Holding it a new way (on its
// side) is taken up once you settle there.
bool anyPressedWithRole(uint8_t role);

void updatePosture() {
  // Movement off or paused: nothing moves, so follow how it is held at once; turning movement on
  // (or letting go of pause) starts from exactly how it is held then.
  if (!settings.followSteady || sampleDt <= 0 || !moving || anyPressedWithRole(kPauseMove)) {
    memcpy(posture, gravity, sizeof(posture));
    steadyS = 0;
    return;
  }
  steadyS = sqrtf(dot3(rate, rate)) < kPostureStillDps ? steadyS + sampleDt : 0;
  if (steadyS < kPostureSettleS) return;
  const float blend = min(1.0f, sampleDt / kPostureTauS);
  for (int i = 0; i < 3; ++i) posture[i] += (gravity[i] - posture[i]) * blend;
  const float size = sqrtf(dot3(posture, posture));
  for (int i = 0; i < 3; ++i) posture[i] = size > 0 ? posture[i] / size : gravity[i];
}

// Re-measures the gyro bias over each second the controller is truly at rest (see kStillWindow).
void trackDrift(const float *gyro) {
  // The accelerometer smoothed over about 50 ms: its noise (a few mg) stays well inside the
  // spread allowed, while tilting by a degree (about 17 mg) does not.
  static float smooth[3];
  for (unsigned axis = 0; axis < 3; ++axis) {
    smooth[axis] = stillWindow.count ? smooth[axis] + (accelG[axis] - smooth[axis]) * 0.1f : accelG[axis];
  }
  const float *accel = smooth;
  StillWindow &w = stillWindow;
  bool steady = w.count > 0;
  for (unsigned axis = 0; steady && axis < 3; ++axis) {
    const float gyroLow = min(w.gyroLow[axis], gyro[axis]), gyroHigh = max(w.gyroHigh[axis], gyro[axis]);
    const float accelLow = min(w.accelLow[axis], accel[axis]), accelHigh = max(w.accelHigh[axis], accel[axis]);
    steady = gyroHigh - gyroLow <= kStillGyroSpread && accelHigh - accelLow <= kStillAccelSpread;
  }
  if (!steady) w.count = 0;  // Moved: start a new window from this sample.
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (!w.count) {
      w.gyroLow[axis] = w.gyroHigh[axis] = gyro[axis];
      w.accelLow[axis] = w.accelHigh[axis] = accel[axis];
      w.gyroSum[axis] = 0;
    }
    w.gyroLow[axis] = min(w.gyroLow[axis], gyro[axis]);
    w.gyroHigh[axis] = max(w.gyroHigh[axis], gyro[axis]);
    w.accelLow[axis] = min(w.accelLow[axis], accel[axis]);
    w.accelHigh[axis] = max(w.accelHigh[axis], accel[axis]);
    w.gyroSum[axis] += gyro[axis];
  }
  if (++w.count < kStillWindow) return;
  for (unsigned axis = 0; axis < 3; ++axis) {
    const float mean = static_cast<float>(w.gyroSum[axis] / w.count);
    const float wanted = constrain(mean, calibratedBias[axis] - kBiasLimit, calibratedBias[axis] + kBiasLimit);
    bias[axis] += (wanted - bias[axis]) * 0.5f;
  }
  w.count = 0;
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
  ++sampleCount;
  if (!imuReady) {
    calibrate(gyro);
    return false;
  }
  trackDrift(gyro);
  sampleDt = elapsedUs <= 50000 ? elapsedUs / 1e6f : 0;
  for (unsigned axis = 0; axis < 3; ++axis) {
    rate[axis] = gyro[axis] - bias[axis];
    angle[axis] += rate[axis] * sampleDt;
  }
  updateGravity();
  updatePosture();
  return sampleDt > 0;
}

// Motion -----------------------------------------------------------------------------------------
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

// Speed for a turn past a dead zone or edge, signed; acceleration bends it around kAccelRefDeg.
float pastSpeed(float degreesTurned, float edge, float perDegree, float accel) {
  float past = fabsf(degreesTurned) - edge;
  if (past <= 0) return 0;
  if (accel > 0) past = kAccelRefDeg * powf(past / kAccelRefDeg, 1 + 2 * accel);
  return copysignf(past * perDegree, degreesTurned);
}

bool anyPressedWithRole(uint8_t role) {
  for (int i = 0; i < kButtonCount; ++i) {
    if (button[i].pressed && settings.roles[i] == role) return true;
  }
  return false;
}

void addPending(float *remainder, float dx, float dy, int32_t &x, int32_t &y) {
  remainder[0] += dx;
  remainder[1] += dy;
  const int stepX = static_cast<int>(remainder[0]), stepY = static_cast<int>(remainder[1]);
  remainder[0] -= stepX;
  remainder[1] -= stepY;
  x += stepX;
  y += stepY;
  sampleStep[0] = stepX;
  sampleStep[1] = stepY;
}

void scrollMotion(const float *scaled, float dt) {
  float wanted[2];  // Notches per second: wheel (+ up), pan (+ right).
  if (settings.scrollSpeedMode) {
    // Like a joystick: how far it has turned since the button went down sets a steady speed.
    float turned[3], world[3];
    driftFree(scrollAngles, scrollUp, turned);
    followed(turned, world);
    const float perDegree = settings.scrollSpeed * kScrollSpeedBase / kPxPerNotch;
    const float right = pastSpeed(pick(settings.scrollX, world), settings.scrollDeadzone, perDegree,
                                  settings.scrollAcceleration);
    const float down = pastSpeed(pick(settings.scrollY, world), settings.scrollDeadzone, perDegree,
                                 settings.scrollAcceleration);
    scrollVelocity[0] = -down;  // Straight from the tilt: it is an angle, already smooth.
    scrollVelocity[1] = right;
  } else {
    // Exactly the pointer's motion, on the scroll axes, smoothed.
    float world[3], dx, dy;
    followed(scaled, world);
    wristMotion(pick(settings.scrollX, world), pick(settings.scrollY, world), dt, dx, dy);
    const float scale = settings.scrollDistance * kScrollBase;
    wanted[0] = -dy * scale / dt;
    wanted[1] = dx * scale / dt;
    const float tau = settings.scrollSmoothing;
    const float blend = tau <= 0 ? 1.0f : min(1.0f, dt / tau);
    for (int i = 0; i < 2; ++i) scrollVelocity[i] += (wanted[i] - scrollVelocity[i]) * blend;
  }
  addPending(scrollRemainder, scrollVelocity[0] * dt, scrollVelocity[1] * dt, pendingWheel, pendingPan);
  sampleStep[0] = sampleStep[1] = 0;  // The recording's counts are the pointer's only.
}

void processMotion() {
  const float dt = sampleDt;
  const float scaled[3] = {rate[0] * settings.xSpeed, rate[1] * settings.ySpeed, rate[2] * settings.zSpeed};
  if (anyPressedWithRole(kScroll)) {
    pointerRemainder[0] = pointerRemainder[1] = 0;
    scrollMotion(scaled, dt);
    return;
  }
  if (!moving || anyPressedWithRole(kPauseMove)) {
    pointerRemainder[0] = pointerRemainder[1] = 0;
    edgeValid = false;  // The centre is set again when it resumes.
    return;
  }
  float world[3], dx, dy;
  followed(scaled, world);
  float horizontal = pick(settings.axisX, world) + pick(settings.axisYaw, world);
  const float vertical = pick(settings.axisY, world);
  if (straightening) {  // Measuring: how much left / right comes with up / down.
    straightenSums[0] += horizontal * vertical * dt;
    straightenSums[1] += vertical * vertical * dt;
    straightenSums[2] += fabsf(vertical) * dt;
  }
  horizontal += tanf(radians(settings.straighten)) * vertical;  // Straighten up / down.
  wristMotion(horizontal, vertical, dt, dx, dy);
  if (settings.edgeTurn) {
    // Past an edge from the centre the pointer keeps moving, like a joystick.
    if (!edgeValid) {
      memcpy(edgeAngles, angle, sizeof(angle));
      memcpy(edgeUp, gravity, sizeof(gravity));
      edgeValid = true;
    }
    float turned[3], turnedWorld[3];
    driftFree(edgeAngles, edgeUp, turned);
    followed(turned, turnedWorld);
    edgeNow[0] = pick(settings.axisX, turnedWorld);
    edgeNow[1] = pick(settings.axisY, turnedWorld);
    const float perDegree = settings.edgeSpeed * kEdgeSpeedBase;
    dx += pastSpeed(edgeNow[0], settings.edgeAngle, perDegree, settings.edgeAcceleration) * dt;
    if (settings.edgeAngleY > 0) {
      dy += pastSpeed(edgeNow[1], settings.edgeAngleY, perDegree, settings.edgeAcceleration) * dt;
    }
  } else {
    edgeValid = false;
  }
  addPending(pointerRemainder, dx, dy, pendingX, pendingY);
}

// Buttons ----------------------------------------------------------------------------------------
float turnedSince(const double *start) {
  float most = 0;
  for (int i = 0; i < 3; ++i) most = max(most, static_cast<float>(fabs(angle[i] - start[i])));
  return most;
}

void onPress(int index, uint32_t nowMs) {
  Button &b = button[index];
  b.pressedAt = nowMs;
  memcpy(b.angleAtPress, angle, sizeof(angle));
  b.rotated = false;
  switch (settings.roles[index]) {
    case kToggleMove:
      moving = !moving;
      pointerRemainder[0] = pointerRemainder[1] = 0;
      edgeValid = false;
      break;
    case kBack: pulseButtons |= MOUSE_BACKWARD; break;
    case kScroll:
      scrollVelocity[0] = scrollVelocity[1] = 0;
      scrollRemainder[0] = scrollRemainder[1] = 0;
      memcpy(scrollAngles, angle, sizeof(angle));
      memcpy(scrollUp, gravity, sizeof(gravity));
      break;
    default: break;
  }
}

void onRelease(int index, uint32_t nowMs) {
  const Button &b = button[index];
  if (settings.roles[index] == kScroll && !b.rotated && nowMs - b.pressedAt <= kScrollTapMs) {
    pulseButtons |= MOUSE_MIDDLE;  // A quick, still tap: middle click.
  }
}

uint16_t pinsDown() {
  uint16_t mask = 0;
  for (int d = 0; d < kPinCount; ++d) mask |= pinState[d].down ? 1u << d : 0;
  return mask;
}

void updateButtons(uint32_t nowMs) {
  for (int d = 0; d < kPinCount; ++d) {
    if (!usablePin(d)) continue;
    Pin &p = pinState[d];
    const bool raw = digitalRead(kPinGpio[d]) == LOW;
    if (raw != p.raw) {
      p.raw = raw;
      p.changedAt = nowMs;
    }
    if (nowMs - p.changedAt >= kDebounceMs) p.down = p.raw;
  }
  for (int index = 0; index < kButtonCount; ++index) {
    Button &b = button[index];
    const int pin = settings.pins[index];
    const bool down = usablePin(pin) && pinState[pin].down;
    if (b.pressed && !b.rotated && turnedSince(b.angleAtPress) > kTapStillDeg) b.rotated = true;
    if (down == b.pressed) continue;
    b.pressed = down;
    if (down) onPress(index, nowMs);
    else onRelease(index, nowMs);
  }
  heldButtons = 0;
  if (anyPressedWithRole(kLeftClick)) heldButtons |= MOUSE_LEFT;
  if (anyPressedWithRole(kRightClick)) heldButtons |= MOUSE_RIGHT;
  if (anyPressedWithRole(kMiddleClick)) heldButtons |= MOUSE_MIDDLE;
}

// Output -----------------------------------------------------------------------------------------
int8_t takeChunk(int32_t &pending) {
  const int32_t chunk = constrain(pending, -127, 127);
  pending -= chunk;
  return static_cast<int8_t>(chunk);
}

void clearPending() {
  pendingX = pendingY = pendingWheel = pendingPan = 0;
  pulseButtons = 0;
}

void sendUsb() {
  static uint8_t sentButtons = 0;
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

// Bluetooth --------------------------------------------------------------------------------------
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

// Settings ---------------------------------------------------------------------------------------
void axisText(const Axis &axis, char *out) {
  if (axis.index < 0) {
    strcpy(out, "off");
    return;
  }
  out[0] = axis.sign < 0 ? '-' : '+';
  out[1] = "xyz"[axis.index];
  out[2] = 0;
}

bool parseAxis(const char *text, Axis &out, bool allowOff) {
  if (!strcmp(text, "off")) {
    if (!allowOff) return false;
    out = {-1, 1};
    return true;
  }
  if (strlen(text) != 2 || (text[0] != '+' && text[0] != '-') || !strchr("xyz", text[1]) || !text[1]) return false;
  out = {static_cast<int8_t>(text[1] - 'x'), static_cast<int8_t>(text[0] == '-' ? -1 : 1)};
  return true;
}

bool parseNumber(const char *text, float low, float high, float &out) {
  char *end = nullptr;
  const float value = strtof(text, &end);
  if (end == text || *end || !(value >= low && value <= high)) return false;
  out = value;
  return true;
}

bool parseBool(const char *text, bool &out) {
  if (!strcmp(text, "true") || !strcmp(text, "1")) out = true;
  else if (!strcmp(text, "false") || !strcmp(text, "0")) out = false;
  else return false;
  return true;
}

bool parsePin(const char *text, int8_t &out) {
  if (!strcmp(text, "none")) {
    out = -1;
    return true;
  }
  if (text[0] != 'D' || !text[1]) return false;
  char *end = nullptr;
  const long d = strtol(text + 1, &end, 10);
  if (*end || !usablePin(static_cast<int>(d))) return false;
  out = static_cast<int8_t>(d);
  return true;
}

int buttonIndex(const char *name) {
  for (int i = 0; i < kButtonCount; ++i) {
    if (!strcmp(name, kButtonNames[i])) return i;
  }
  return -1;
}

// Applies one setting; false (and nothing changed) when the key or value is not valid.
bool applySetting(const char *key, const char *value) {
  Settings &s = settings;
  if (!strncmp(key, "pins.", 5)) {
    const int i = buttonIndex(key + 5);
    return i >= 0 && parsePin(value, s.pins[i]);
  }
  if (!strncmp(key, "buttons.", 8)) {
    const int i = buttonIndex(key + 8);
    if (i < 0) return false;
    for (uint8_t role = 0; role < kRoleCount; ++role) {
      if (!strcmp(value, kRoleNames[role])) {
        s.roles[i] = role;
        return true;
      }
    }
    return false;
  }
  if (!strcmp(key, "orient")) {  // "<forward> <up>": both at once, so they never clash halfway.
    char forward[8] = {}, up[8] = {};
    Axis f, u;
    if (sscanf(value, "%7s %7s", forward, up) != 2 || !parseAxis(forward, f, false) ||
        !parseAxis(up, u, false) || f.index == u.index) {
      return false;
    }
    s.forward = f;
    s.up = u;
    return true;
  }
  if (!strcmp(key, "axis_x")) return parseAxis(value, s.axisX, false);
  if (!strcmp(key, "axis_y")) return parseAxis(value, s.axisY, false);
  if (!strcmp(key, "axis_yaw")) return parseAxis(value, s.axisYaw, true);
  if (!strcmp(key, "scroll_axis_y")) return parseAxis(value, s.scrollY, true);
  if (!strcmp(key, "scroll_axis_x")) return parseAxis(value, s.scrollX, true);
  if (!strcmp(key, "pointer_speed")) return parseNumber(value, 0.1f, 5, s.pointerSpeed);
  if (!strcmp(key, "x_speed")) return parseNumber(value, 0.1f, 5, s.xSpeed);
  if (!strcmp(key, "y_speed")) return parseNumber(value, 0.1f, 5, s.ySpeed);
  if (!strcmp(key, "z_speed")) return parseNumber(value, 0.1f, 5, s.zSpeed);
  if (!strcmp(key, "acceleration")) return parseNumber(value, 0, 1, s.acceleration);
  if (!strcmp(key, "follow_gravity_roll")) return parseBool(value, s.followRoll);
  if (!strcmp(key, "follow_gravity_pitch")) return parseBool(value, s.followPitch);
  if (!strcmp(key, "follow_gravity_twist")) return parseBool(value, s.followTwist);
  if (!strcmp(key, "follow_gravity_steady")) return parseBool(value, s.followSteady);
  if (!strcmp(key, "straighten")) return parseNumber(value, -30, 30, s.straighten);
  if (!strcmp(key, "edge_turn")) return parseBool(value, s.edgeTurn);
  if (!strcmp(key, "edge_angle")) return parseNumber(value, 5, 90, s.edgeAngle);
  if (!strcmp(key, "edge_angle_y")) return parseNumber(value, 0, 90, s.edgeAngleY);
  if (!strcmp(key, "edge_speed")) return parseNumber(value, 0.1f, 5, s.edgeSpeed);
  if (!strcmp(key, "edge_acceleration")) return parseNumber(value, 0, 1, s.edgeAcceleration);
  if (!strcmp(key, "scroll_distance")) return parseNumber(value, 0.1f, 5, s.scrollDistance);
  if (!strcmp(key, "scroll_smoothing")) return parseNumber(value, 0, 0.3f, s.scrollSmoothing);
  if (!strcmp(key, "scroll_speed")) return parseNumber(value, 0.1f, 5, s.scrollSpeed);
  if (!strcmp(key, "scroll_deadzone")) return parseNumber(value, 0, 15, s.scrollDeadzone);
  if (!strcmp(key, "scroll_acceleration")) return parseNumber(value, 0, 1, s.scrollAcceleration);
  if (!strcmp(key, "scroll_mode")) {
    if (strcmp(value, "move") && strcmp(value, "speed")) return false;
    s.scrollSpeedMode = !strcmp(value, "speed");
    return true;
  }
  return false;
}

bool validSettings(const Settings &s) {
  if (s.version != kSettingsVersion || s.forward.index == s.up.index) return false;
  for (int i = 0; i < kButtonCount; ++i) {
    if (s.roles[i] >= kRoleCount || (s.pins[i] != -1 && !usablePin(s.pins[i]))) return false;
  }
  const Axis axes[] = {s.forward, s.up, s.axisX, s.axisY};
  for (const Axis &a : axes) {
    if (a.index < 0 || a.index > 2) return false;
  }
  return true;
}

void loadSettings() {
  Settings stored;
  prefs.begin("ggmouse", true);
  const bool found = prefs.getBytesLength("s5") == sizeof(Settings) &&
                     prefs.getBytes("s5", &stored, sizeof(Settings)) == sizeof(Settings);
  prefs.end();
  if (found && validSettings(stored)) settings = stored;
}

bool saveSettings() {
  if (!prefs.begin("ggmouse", false)) return false;
  const bool ok = prefs.putBytes("s5", &settings, sizeof(Settings)) == sizeof(Settings);
  prefs.end();
  return ok;
}

// The settings as JSON, with the same names as the GestureGame Mac app's settings.
void printSettings(const char *tag, const Settings &s) {
  char a[8][4];
  axisText(s.forward, a[0]);
  axisText(s.up, a[1]);
  axisText(s.axisX, a[2]);
  axisText(s.axisY, a[3]);
  axisText(s.axisYaw, a[4]);
  axisText(s.scrollY, a[5]);
  axisText(s.scrollX, a[6]);
  Serial.printf("%s {\"settings_version\":3,\"pins\":{", tag);
  for (int i = 0; i < kButtonCount; ++i) {
    if (s.pins[i] < 0) Serial.printf("%s\"%s\":\"none\"", i ? "," : "", kButtonNames[i]);
    else Serial.printf("%s\"%s\":\"D%d\"", i ? "," : "", kButtonNames[i], s.pins[i]);
  }
  Serial.printf("},\"orient_forward\":\"%s\",\"orient_up\":\"%s\",\"axis_x\":\"%s\",\"axis_y\":\"%s\","
                "\"axis_yaw\":\"%s\",\"pointer_speed\":%g,\"x_speed\":%g,\"y_speed\":%g,\"z_speed\":%g,"
                "\"acceleration\":%g,",
                a[0], a[1], a[2], a[3], a[4], s.pointerSpeed, s.xSpeed, s.ySpeed, s.zSpeed, s.acceleration);
  Serial.printf("\"follow_gravity_roll\":%s,\"follow_gravity_pitch\":%s,\"follow_gravity_twist\":%s,"
                "\"follow_gravity_steady\":%s,\"straighten\":%g,\"edge_turn\":%s,\"edge_angle\":%g,\"edge_angle_y\":%g,\"edge_speed\":%g,"
                "\"edge_acceleration\":%g,",
                s.followRoll ? "true" : "false", s.followPitch ? "true" : "false",
                s.followTwist ? "true" : "false", s.followSteady ? "true" : "false", s.straighten, s.edgeTurn ? "true" : "false", s.edgeAngle, s.edgeAngleY,
                s.edgeSpeed, s.edgeAcceleration);
  Serial.printf("\"scroll_axis_y\":\"%s\",\"scroll_axis_x\":\"%s\",\"scroll_distance\":%g,"
                "\"scroll_smoothing\":%g,\"scroll_mode\":\"%s\",\"scroll_speed\":%g,\"scroll_deadzone\":%g,"
                "\"scroll_acceleration\":%g,\"buttons\":{",
                a[5], a[6], s.scrollDistance, s.scrollSmoothing, s.scrollSpeedMode ? "speed" : "move",
                s.scrollSpeed, s.scrollDeadzone, s.scrollAcceleration);
  for (int i = 0; i < kButtonCount; ++i) {
    Serial.printf("%s\"%s\":\"%s\"", i ? "," : "", kButtonNames[i], kRoleNames[s.roles[i]]);
  }
  Serial.printf("},\"auto_arm\":false}\n");
}

void printInfo() {
  Serial.printf("info {\"firmware\":\"%s\",\"usb\":%d,\"ble\":%d,\"imu\":%d}\n", kFirmware, usbMounted ? 1 : 0,
                bleConnected ? 1 : 0, imuReady ? 1 : 0);
}

// Serial commands --------------------------------------------------------------------------------
void handleCommand(char *command) {
  while (*command == ' ') ++command;
  if (!strcmp(command, "get")) {
    printSettings("settings", settings);
  } else if (!strcmp(command, "getdefaults")) {
    printSettings("defaults", Settings());
  } else if (!strncmp(command, "set ", 4)) {
    char *key = command + 4;
    char *space = strchr(key, ' ');
    const char *value = "";
    if (space) {
      *space = 0;
      value = space + 1;
    }
    if (applySetting(key, value)) Serial.printf("ok %s\n", key);
    else Serial.printf("err invalid %s %s\n", key, value);
  } else if (!strcmp(command, "save")) {
    Serial.println(saveSettings() ? "saved" : "err could not save");
  } else if (!strcmp(command, "defaults")) {
    settings = Settings();
    printSettings("settings", settings);
  } else if (!strcmp(command, "recal")) {
    restartCalibration();
    Serial.println("ok recal");
  } else if (!strncmp(command, "rec ", 4)) {
    const long seconds = strtol(command + 4, nullptr, 10);
    recordUntil = millis() + static_cast<uint32_t>(constrain(seconds, 0L, 60L)) * 1000;
    Serial.printf("ok rec %ld\n", constrain(seconds, 0L, 60L));
  } else if (!strcmp(command, "straighten start")) {
    straightenSums[0] = straightenSums[1] = straightenSums[2] = 0;
    straightening = true;
    Serial.println("ok straighten");
  } else if (!strcmp(command, "straighten end")) {
    const bool was = straightening;
    straightening = false;
    if (!was) Serial.println("err Not measuring: select Measure first.");
    else if (straightenSums[2] < 60) Serial.println("err Not enough up and down movement: with pointer movement on, move straight up and down a few times.");
    else Serial.printf("straighten %.1f\n", degrees(atanf(static_cast<float>(-straightenSums[0] / straightenSums[1]))));
  } else if (!strcmp(command, "live on")) {
    liveOn = true;
  } else if (!strcmp(command, "live off")) {
    liveOn = false;
  } else if (!strcmp(command, "info")) {
    printInfo();
  } else if (*command) {
    Serial.println("err unknown command");
  }
}

void readCommands() {
  while (Serial.available()) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\n' || c == '\r') {
      line[lineLength] = 0;
      if (lineLength) handleCommand(line);
      lineLength = 0;
    } else if (lineLength < sizeof(line) - 1) {
      line[lineLength++] = c;
    }
  }
}

void sendLive(uint32_t nowMs) {
  if (nowMs - rateWindowMs >= 1000) {
    sampleHz = (sampleCount - rateWindowCount) * 1000.0f / (nowMs - rateWindowMs);
    rateWindowMs = nowMs;
    rateWindowCount = sampleCount;
  }
  // Only while the computer is reading: its transmit buffer is small (64 bytes on the ESP32-S3) and
  // empties as the page reads it. If the page went away, the buffer stays full and this skips, so
  // the mouse never waits on a write nobody reads.
  static int roomiest = 0;
  const int room = Serial.availableForWrite();
  roomiest = max(roomiest, room);
  if (!liveOn || nowMs - liveAt < 50 || room == 0 || room < roomiest / 2) return;
  liveAt = nowMs;
  uint8_t pressed = 0;
  for (int i = 0; i < kButtonCount; ++i) pressed |= button[i].pressed ? 1 << i : 0;
  bool rollValid;
  const float roll = rollDegrees(rollValid);
  char rollText[12], edgeText[32];
  if (rollValid) snprintf(rollText, sizeof(rollText), "%.0f", roll);
  else strcpy(rollText, "null");
  if (edgeValid && settings.edgeTurn && moving) snprintf(edgeText, sizeof(edgeText), "[%.1f,%.1f]", edgeNow[0], edgeNow[1]);
  else strcpy(edgeText, "null");
  Serial.printf("live {\"pins\":%u,\"buttons\":%u,\"rates\":[%.1f,%.1f,%.1f],\"angle\":[%.2f,%.2f,%.2f],"
                "\"accel\":[%.3f,%.3f,%.3f],\"roll\":%s,\"edge\":%s,\"moving\":%d,\"paused\":%d,\"imu\":%d,"
                "\"found\":%d,\"usb\":%d,\"ble\":%d,\"hz\":%.0f}\n",
                pinsDown(), pressed, rate[0], rate[1], rate[2], angle[0], angle[1], angle[2], accelG[0],
                accelG[1], accelG[2], rollText, edgeText, moving ? 1 : 0, anyPressedWithRole(kPauseMove) ? 1 : 0,
                imuReady ? 1 : 0, imuConfigured ? 1 : 0, usbMounted ? 1 : 0, bleConnected ? 1 : 0, sampleHz);
}

// Recording: every sample while "rec <seconds>" runs (for looking at how a movement comes out):
// time ms, gyro deg/s X Y Z, accelerometer g X Y Z, pointer counts X Y, buttons held.
void recordSample(uint32_t nowMs) {
  uint8_t pressed = 0;
  for (int i = 0; i < kButtonCount; ++i) pressed |= button[i].pressed ? 1 << i : 0;
  Serial.printf("r %lu %.1f %.1f %.1f %.3f %.3f %.3f %d %d %u\n", static_cast<unsigned long>(nowMs), rate[0], rate[1],
                rate[2], accelG[0], accelG[1], accelG[2], sampleStep[0], sampleStep[1], pressed);
}

// LED --------------------------------------------------------------------------------------------
void updateLed(uint32_t nowMs) {
  bool on;
  if (!imuConfigured) on = (nowMs / 100) % 2;             // Fast blink: no motion sensor.
  else if (!imuReady) on = (nowMs / 400) % 2;             // Slow blink: hold still, calibrating.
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
  for (int d = 0; d < kPinCount; ++d) {
    if (usablePin(d)) pinMode(kPinGpio[d], INPUT_PULLUP);
  }
  loadSettings();

  USB.productName("GestureGame Mouse");
  USB.manufacturerName("GestureGame");
  usbMouse.begin();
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
  // Ask the USB stack every time instead of waiting for a "mounted" event: with USB CDC On Boot
  // the computer connects before setup() runs, so that event has already gone by.
  usbMounted = static_cast<bool>(USB);
  readCommands();
  if (bleRestartAdvertising) {
    bleRestartAdvertising = false;
    BLEDevice::startAdvertising();
  }
  const bool sample = updateImu(nowMs, nowUs);
  updateButtons(nowMs);
  sampleStep[0] = sampleStep[1] = 0;
  if (sample) processMotion();
  if (sample && static_cast<int32_t>(recordUntil - nowMs) > 0) recordSample(nowMs);
  sendOutput(nowMs);
  sendLive(nowMs);
  updateLed(nowMs);
}
