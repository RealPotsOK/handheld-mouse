// GestureGame handheld controller for the Seeed XIAO ESP32S3 + MPU-6050 (GY-521).
//
// Samples at 200 Hz and sends the same 28-byte payload over two transports at once:
//   USB serial  framed as below, every sample.
//   Bluetooth LE notifications on the GestureGame service, four payloads per notification
//                (every 20 ms), while a host is connected. Works on battery power.
// The host (Python) decodes both in src/gesture_game/controller.py.
//
// Boards: XIAO ESP32S3 or XIAO ESP32C6 (the pin table below follows the board picked in the IDE).
// Arduino IDE, Tools menu:
//   XIAO_ESP32S3: USB Mode "Hardware CDC and JTAG", USB CDC On Boot "Enabled". (USB-OTG / TinyUSB
//                 is for the XIAO_ESP32S3_Mouse firmware instead.)
//   XIAO_ESP32C6: USB CDC On Boot "Enabled" (the C6 has only this USB mode).
//
// Wiring (XIAO pin label; the same labels on either board, the GPIOs behind them differ):
//   GY-521 VCC -> 3V3   GND -> GND   AD0 -> GND   SDA -> D4   SCL -> D5
//   Buttons: any of D0, D1, D2, D3, D6, D7, D8, D9, D10, other leg to GND (internal pull-ups,
//   active low). The firmware reports every one of these pins; the GestureGame page shows which
//   pin each button is on and which button does what (Setup > Buttons), so any grip's wiring works.
//   Battery: 3.7 V LiPo on the BAT+ / BAT- pads under the board (charges from USB).
//   Antenna (S3): the included U.FL antenna must be plugged in for reliable Bluetooth.
// Flags bits 0-4 still carry the original five-button grip's layout (top D10, thumb D9, index D0,
// middle D8, ring D7) for older hosts.
//
// BLE (bytes as listed, payloads exactly as in the serial frame, no CRC: BLE has its own):
//   Service  aa790001-3603-46dd-97fa-1a24bf51fa5d, advertised name "GestureGame-XXXX"
//   Input    aa790002-...  notify: 1 to 4 concatenated 28-byte payloads
//   Command  aa790003-...  write: 'R' restarts gyro calibration
//   Status   aa790004-...  read: text such as "boot 3 · last reset brownout" (restart diagnostics)
//
// Serial frame: 0xA5 0x5A, length (28), payload, CRC-8 (poly 0x07, init 0) over length+payload.
// Payload (little endian):
//   0      version = 3
//   1      flags: bits 0-4 buttons (GAZE, MOVE, LEFT, RIGHT, SCROLL), bit 6 still, bit 7 IMU ready
//   2..3   sequence (u16, wraps)
//   4..7   device time in microseconds (u32, wraps)
//   8..19  cumulative bias-corrected rotation about sensor X, Y, Z in millidegrees (i32, wraps)
//   20..25 acceleration along sensor X, Y, Z in milli-g (i16)
//   26..27 pins held down (u16): bit n is pin Dn (D4 / D5 are the IMU bus and always 0)
// Host commands (single ASCII byte): 'R' restarts gyro calibration.

#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <Wire.h>
#include <esp_system.h>

#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 0
#error "This is the GestureGame Mac app firmware: set Tools > USB Mode to 'Hardware CDC and JTAG'. (USB-OTG (TinyUSB) is for XIAO_ESP32S3_Mouse.)"
#endif

namespace {

#if defined(CONFIG_IDF_TARGET_ESP32C6)
// XIAO ESP32C6: D4 = GPIO22, D5 = GPIO23; user LED on GPIO15.
constexpr int kSda = 22;
constexpr int kScl = 23;
// GPIO of each XIAO pin D0..D10; -1 for D4 / D5, the IMU's I2C bus.
constexpr int kPinGpio[] = {0, 1, 2, 21, -1, -1, 16, 17, 19, 20, 18};
constexpr int kLedPin = 15;                    // XIAO user LED, active low.
#else
// XIAO ESP32S3: D4 = GPIO5, D5 = GPIO6; user LED on GPIO21.
constexpr int kSda = 5;
constexpr int kScl = 6;
// GPIO of each XIAO pin D0..D10; -1 for D4 / D5, the IMU's I2C bus.
constexpr int kPinGpio[] = {1, 2, 3, 4, -1, -1, 43, 44, 7, 8, 9};
constexpr int kLedPin = 21;                    // XIAO user LED, active low.
#endif
constexpr unsigned kPinCount = sizeof(kPinGpio) / sizeof(kPinGpio[0]);
// The original five-button grip, for flags bits 0-4: D10 GAZE, D9 MOVE, D0 LEFT, D8 RIGHT, D7 SCROLL.
constexpr unsigned kLegacyPins[] = {10, 9, 0, 8, 7};
constexpr uint8_t kImuAddress = 0x68;

constexpr uint8_t kVersion = 3;
constexpr uint8_t kPayloadSize = 28;
constexpr uint8_t kSync0 = 0xA5;
constexpr uint8_t kSync1 = 0x5A;
constexpr uint32_t kSampleIntervalUs = 5000;  // 200 Hz
constexpr uint32_t kDebounceMs = 15;
constexpr float kGyroScale = 32.8f;           // LSB per deg/s at +/-1000 deg/s (fast flicks don't clip)
constexpr float kAccelScale = 8192.0f;        // LSB per g at +/-4 g

// Startup calibration: this many consecutive still samples (1 s).
constexpr unsigned kCalibrationSamples = 200;
// Stillness: every axis within this many deg/s of the bias estimate.
constexpr float kStillRate = 2.5f;
// After this many still samples, keep refining the bias slowly (drift tracking).
// Drift tracking: the gyro's bias is re-measured only when the controller is truly at rest (set
// down): for a whole second the gyro wobbles less than kStillGyroSpread and the smoothed
// accelerometer less than kStillAccelSpread on every axis. A hand turning slowly is not at rest,
// so slow movement is never mistaken for drift and eaten (it was, below 2.5 deg/s, and the bias
// could creep along with it). The bias also stays within kBiasLimit of the power-up one.
constexpr unsigned kStillWindow = 200;      // 1 s of samples.
constexpr float kStillGyroSpread = 0.8f;    // deg/s, max - min per axis over the window.
constexpr float kStillAccelSpread = 0.012f; // g, max - min per axis (about 0.7 degrees of tilt).
constexpr float kBiasLimit = 1.5f;          // deg/s from the power-up bias.

constexpr const char *kServiceUuid = "aa790001-3603-46dd-97fa-1a24bf51fa5d";
constexpr const char *kInputUuid = "aa790002-3603-46dd-97fa-1a24bf51fa5d";
constexpr const char *kCommandUuid = "aa790003-3603-46dd-97fa-1a24bf51fa5d";
constexpr const char *kStatusUuid = "aa790004-3603-46dd-97fa-1a24bf51fa5d";
constexpr unsigned kBlePayloadsPerNotify = 4;  // 50 notifications per second (macOS uses a 15 ms interval).
constexpr unsigned kBleMaxPayloads = 4;

struct Button {
  bool raw = false;
  bool pressed = false;
  uint32_t changedAt = 0;
};

Button pinState[kPinCount];
uint16_t pins = 0;    // Bit n: pin Dn held down (debounced).
uint8_t buttons = 0;  // The same in the original grip's layout (flags bits 0-4).
uint16_t sequence = 0;

bool imuConfigured = false;
bool imuReady = false;
uint32_t retryAt = 0;
uint32_t lastSampleUs = 0;

unsigned calibrationCount = 0;
float calibrationSum[3]{};
float calibrationFirst[3]{};
float bias[3]{};
unsigned stillSamples = 0;  // Samples in a row within kStillRate of the bias (the frame's still flag).
float calibratedBias[3]{};
struct StillWindow {
  unsigned count = 0;
  float gyroLow[3], gyroHigh[3], accelLow[3], accelHigh[3];
  double gyroSum[3];
};
StillWindow stillWindow;
double angle[3]{};  // degrees, cumulative
int16_t accelMilliG[3]{};

// Survive resets but not power loss: counts restarts since the battery or USB was connected.
RTC_NOINIT_ATTR uint32_t bootMagic;
RTC_NOINIT_ATTR uint32_t bootCount;
char statusText[48];

BLEServer *bleServer = nullptr;
BLECharacteristic *bleInput = nullptr;
volatile bool bleConnected = false;
volatile bool bleRestartAdvertising = false;
volatile bool calibrationRequested = false;
uint8_t blePending[kBleMaxPayloads * kPayloadSize];
unsigned blePendingCount = 0;

bool readRegisters(uint8_t reg, uint8_t *data, size_t count) {
  Wire.beginTransmission(kImuAddress);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(kImuAddress, count) != count) {
    return false;
  }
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
         writeRegister(0x6B, 0x01) &&  // Wake, X gyro PLL clock.
         writeRegister(0x1A, 0x03) &&  // 44 Hz low-pass, 1 kHz internal rate.
         writeRegister(0x19, 4) &&     // 1 kHz / (1 + 4) = 200 Hz output.
         writeRegister(0x1B, 0x10) &&  // Gyro +/-1000 deg/s.
         writeRegister(0x1C, 0x08);    // Accel +/-4 g.
}

void restartCalibration() {
  imuReady = false;
  calibrationCount = 0;
  stillSamples = 0;
  stillWindow.count = 0;
}

int16_t be16(const uint8_t *bytes) { return static_cast<int16_t>((bytes[0] << 8) | bytes[1]); }

void calibrate(const float *rate) {
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (fabsf(rate[axis]) > 25.0f ||
        (calibrationCount && fabsf(rate[axis] - calibrationFirst[axis]) > 2.0f)) {
      calibrationCount = 0;  // Moved: start over.
      return;
    }
  }
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (!calibrationCount) {
      calibrationFirst[axis] = rate[axis];
      calibrationSum[axis] = 0;
    }
    calibrationSum[axis] += rate[axis];
  }
  if (++calibrationCount == kCalibrationSamples) {
    for (unsigned axis = 0; axis < 3; ++axis) bias[axis] = calibratedBias[axis] = calibrationSum[axis] / kCalibrationSamples;
    imuReady = true;
  }
}


// Re-measures the gyro bias over each second the controller is truly at rest (see kStillWindow).
void trackDrift(const float *gyro) {
  // The accelerometer smoothed over about 50 ms: its noise stays well inside the spread allowed,
  // while tilting by a degree (about 17 mg) does not.
  static float smooth[3];
  for (unsigned axis = 0; axis < 3; ++axis) {
    const float g = accelMilliG[axis] / 1000.0f;
    smooth[axis] = stillWindow.count ? smooth[axis] + (g - smooth[axis]) * 0.1f : g;
  }
  StillWindow &w = stillWindow;
  bool steady = w.count > 0;
  for (unsigned axis = 0; steady && axis < 3; ++axis) {
    const float gyroLow = min(w.gyroLow[axis], gyro[axis]), gyroHigh = max(w.gyroHigh[axis], gyro[axis]);
    const float accelLow = min(w.accelLow[axis], smooth[axis]), accelHigh = max(w.accelHigh[axis], smooth[axis]);
    steady = gyroHigh - gyroLow <= kStillGyroSpread && accelHigh - accelLow <= kStillAccelSpread;
  }
  if (!steady) w.count = 0;  // Moved: start a new window from this sample.
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (!w.count) {
      w.gyroLow[axis] = w.gyroHigh[axis] = gyro[axis];
      w.accelLow[axis] = w.accelHigh[axis] = smooth[axis];
      w.gyroSum[axis] = 0;
    }
    w.gyroLow[axis] = min(w.gyroLow[axis], gyro[axis]);
    w.gyroHigh[axis] = max(w.gyroHigh[axis], gyro[axis]);
    w.accelLow[axis] = min(w.accelLow[axis], smooth[axis]);
    w.accelHigh[axis] = max(w.accelHigh[axis], smooth[axis]);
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

void updateImu(uint32_t nowMs, uint32_t nowUs) {
  if (!imuConfigured) {
    if (static_cast<int32_t>(nowMs - retryAt) < 0) return;
    if (!configureImu()) {
      retryAt = nowMs + 1000;
      return;
    }
    imuConfigured = true;
    restartCalibration();
    lastSampleUs = nowUs;
    return;
  }

  uint8_t raw[14];
  if (!readRegisters(0x3B, raw, sizeof(raw))) {
    imuConfigured = false;
    restartCalibration();
    retryAt = nowMs + 1000;
    return;
  }
  const uint32_t elapsedUs = nowUs - lastSampleUs;
  lastSampleUs = nowUs;

  float rate[3];
  for (unsigned axis = 0; axis < 3; ++axis) {
    accelMilliG[axis] = static_cast<int16_t>(lroundf(be16(raw + 2 * axis) * 1000.0f / kAccelScale));
    rate[axis] = be16(raw + 8 + 2 * axis) / kGyroScale;
  }

  if (!imuReady) {
    calibrate(rate);
    return;
  }

  bool still = true;
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (fabsf(rate[axis] - bias[axis]) > kStillRate) still = false;
  }
  stillSamples = still ? min(stillSamples + 1, 100000u) : 0;
  trackDrift(rate);

  if (elapsedUs > 50000) return;  // Skip integration across stalls.
  const double seconds = elapsedUs / 1000000.0;
  for (unsigned axis = 0; axis < 3; ++axis) angle[axis] += (rate[axis] - bias[axis]) * seconds;
}

void updateButtons(uint32_t nowMs) {
  for (unsigned pin = 0; pin < kPinCount; ++pin) {
    if (kPinGpio[pin] < 0) continue;
    Button &button = pinState[pin];
    const bool raw = digitalRead(kPinGpio[pin]) == LOW;
    if (raw != button.raw) {
      button.raw = raw;
      button.changedAt = nowMs;
    }
    if (nowMs - button.changedAt < kDebounceMs || button.pressed == raw) continue;
    button.pressed = raw;
    if (raw) pins |= 1u << pin;
    else pins &= ~(1u << pin);
  }
  buttons = 0;
  for (unsigned bit = 0; bit < 5; ++bit) {
    if (pins & (1u << kLegacyPins[bit])) buttons |= 1 << bit;
  }
}

uint8_t crc8(const uint8_t *data, size_t length) {
  uint8_t crc = 0;
  for (size_t i = 0; i < length; ++i) {
    crc ^= data[i];
    for (int bit = 0; bit < 8; ++bit) crc = (crc & 0x80) ? (crc << 1) ^ 0x07 : crc << 1;
  }
  return crc;
}

void put(uint8_t *out, uint32_t value, size_t bytes) {
  for (size_t i = 0; i < bytes; ++i) {
    out[i] = value & 0xFF;
    value >>= 8;
  }
}

int32_t wrappedMillidegrees(double degrees) {
  // Wrap into int32 so the host can difference consecutive frames modulo 2^32.
  const double millideg = fmod(degrees * 1000.0, 4294967296.0);
  return static_cast<int32_t>(static_cast<uint32_t>(static_cast<int64_t>(llround(millideg))));
}

void buildPayload(uint8_t *payload, uint32_t nowUs) {
  payload[0] = kVersion;
  payload[1] = buttons | (stillSamples >= 20 ? 0x40 : 0) | (imuReady ? 0x80 : 0);
  put(payload + 2, sequence++, 2);
  put(payload + 4, nowUs, 4);
  for (unsigned axis = 0; axis < 3; ++axis) {
    put(payload + 8 + 4 * axis, static_cast<uint32_t>(wrappedMillidegrees(angle[axis])), 4);
    put(payload + 20 + 2 * axis, static_cast<uint16_t>(accelMilliG[axis]), 2);
  }
  put(payload + 26, pins, 2);
}

class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) override { bleConnected = true; }
  void onDisconnect(BLEServer *) override {
    bleConnected = false;
    bleRestartAdvertising = true;
  }
};

class CommandCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic *characteristic) override {
    String value = characteristic->getValue();
    if (value.indexOf('R') >= 0) calibrationRequested = true;
  }
};

const char *resetName(esp_reset_reason_t reason) {
  switch (reason) {
    case ESP_RST_POWERON: return "power on";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "watchdog";
    case ESP_RST_USB: return "usb";
    case ESP_RST_EXT: return "reset pin";
    case ESP_RST_DEEPSLEEP: return "deep sleep";
    default: return "other";
  }
}

void recordBoot() {
  const esp_reset_reason_t reason = esp_reset_reason();
  if (bootMagic != 0x47474231 || reason == ESP_RST_POWERON) {
    bootMagic = 0x47474231;
    bootCount = 0;
  }
  ++bootCount;
  snprintf(statusText, sizeof(statusText), "boot %lu, last reset %s",
           static_cast<unsigned long>(bootCount), resetName(reason));
}

void startBle() {
  char name[24];
  const uint64_t mac = ESP.getEfuseMac();
  snprintf(name, sizeof(name), "GestureGame-%02X%02X", static_cast<unsigned>((mac >> 32) & 0xFF),
           static_cast<unsigned>((mac >> 40) & 0xFF));
  BLEDevice::init(name);
  BLEDevice::setMTU(247);
  bleServer = BLEDevice::createServer();
  bleServer->setCallbacks(new ServerCallbacks());
  BLEService *service = bleServer->createService(kServiceUuid);
  bleInput = service->createCharacteristic(kInputUuid, BLECharacteristic::PROPERTY_NOTIFY);
  BLECharacteristic *command = service->createCharacteristic(
      kCommandUuid, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  command->setCallbacks(new CommandCallbacks());
  BLECharacteristic *status = service->createCharacteristic(kStatusUuid, BLECharacteristic::PROPERTY_READ);
  status->setValue(statusText);
  service->start();
  BLEAdvertising *advertising = BLEDevice::getAdvertising();
  advertising->addServiceUUID(kServiceUuid);
  advertising->setScanResponse(true);
  BLEDevice::startAdvertising();
}

void queueBlePayload(const uint8_t *payload) {
  if (!bleConnected) {
    blePendingCount = 0;
    return;
  }
  memcpy(blePending + blePendingCount * kPayloadSize, payload, kPayloadSize);
  if (++blePendingCount < kBlePayloadsPerNotify) return;
  bleInput->setValue(blePending, blePendingCount * kPayloadSize);
  bleInput->notify();
  blePendingCount = 0;
}

void sendFrame(uint32_t nowUs) {
  uint8_t frame[2 + 1 + kPayloadSize + 1];
  frame[0] = kSync0;
  frame[1] = kSync1;
  frame[2] = kPayloadSize;
  buildPayload(frame + 3, nowUs);
  queueBlePayload(frame + 3);
  frame[sizeof(frame) - 1] = crc8(frame + 2, 1 + kPayloadSize);
  // Drop the frame rather than block or send half of it when the host is not reading.
  if (Serial.availableForWrite() >= static_cast<int>(sizeof(frame))) {
    Serial.write(frame, sizeof(frame));
  }
}

void updateLed(uint32_t nowMs) {
  bool on;
  if (!imuConfigured) on = (nowMs / 100) % 2;          // Fast blink: no IMU.
  else if (!imuReady) on = (nowMs / 400) % 2;          // Slow blink: hold still, calibrating.
  else if (pins) on = true;                            // Lit while any button is held.
  else on = !bleConnected && (nowMs % 1000) < 120;     // Flash once a second: waiting for Bluetooth.
  digitalWrite(kLedPin, on ? LOW : HIGH);
}

}  // namespace

void setup() {
  recordBoot();
#if defined(ARDUINO_USB_MODE) && ARDUINO_USB_MODE == 1
  Serial.setTxBufferSize(1024);  // Hardware CDC only.
#endif
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);
  pinMode(kLedPin, OUTPUT);
  // Three quick blinks on every start, so repeated restarts (for example a battery brownout)
  // are visible without a computer.
  for (int blink = 0; blink < 3; ++blink) {
    digitalWrite(kLedPin, LOW);
    delay(80);
    digitalWrite(kLedPin, HIGH);
    delay(120);
  }
  for (int gpio : kPinGpio) {
    if (gpio >= 0) pinMode(gpio, INPUT_PULLUP);
  }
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
  while (Serial.available()) {
    if (Serial.read() == 'R') restartCalibration();
  }
  if (calibrationRequested) {
    calibrationRequested = false;
    restartCalibration();
  }
  if (bleRestartAdvertising) {
    bleRestartAdvertising = false;
    BLEDevice::startAdvertising();
  }
  updateButtons(nowMs);
  updateImu(nowMs, nowUs);
  updateLed(nowMs);
  sendFrame(nowUs);
}
