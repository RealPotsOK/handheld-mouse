#include <Arduino.h>
#include <BLEDevice.h>
#include <Wire.h>
#include <atomic>

#if defined(CONFIG_BLUEDROID_ENABLED)
#include <BLE2902.h>
#endif

namespace {

// Defaults for the generic Espressif DevKitC boards. Adjust for your board and mount.
#if defined(CONFIG_IDF_TARGET_ESP32C6)
constexpr int kSda = 6;
constexpr int kScl = 7;
constexpr int kButtonPins[] = {0, 1, 2, 3};
#elif defined(CONFIG_IDF_TARGET_ESP32S3)
constexpr int kSda = 8;
constexpr int kScl = 9;
constexpr int kButtonPins[] = {4, 5, 6, 7};
#else
#error "Select an ESP32-C6 or ESP32-S3 board"
#endif

constexpr char kDeviceName[] = "GestureGame Aim";
constexpr char kServiceId[] = "3554a7d0-12a4-45a6-a1fc-a0e643ca9030";
constexpr char kInputId[] = "3554a7d1-12a4-45a6-a1fc-a0e643ca9030";
constexpr uint8_t kImuAddress = 0x68;  // AD0 grounded.
constexpr uint8_t kAimButton = 1;
constexpr uint32_t kSampleIntervalUs = 10000;
constexpr uint32_t kNotifyIntervalMs = 20;
constexpr uint32_t kDebounceMs = 12;
constexpr unsigned kBiasSamples = 100;
// With sensor +X forward and +Z up, positive screen X is right and Y is down.
constexpr unsigned kHorizontalAxis = 2;
constexpr unsigned kVerticalAxis = 1;
constexpr float kHorizontalSign = -1.0f;
constexpr float kVerticalSign = 1.0f;

struct Button {
  bool rawPressed = false;
  bool pressed = false;
  uint32_t changedAt = 0;
};

Button buttonState[4];
uint8_t buttons = 0;
uint16_t sequence = 0;
uint16_t hold = 0;
uint32_t lastNotification = 0;
std::atomic<bool> connected(false);
BLECharacteristic *input = nullptr;

bool imuConfigured = false;
bool imuReady = false;
uint32_t retryAt = 0;
uint32_t lastSampleAt = 0;
uint32_t lastAimSampleAt = 0;
unsigned biasSamples = 0;
float firstRate[3]{};
float gyroBias[3]{};
float aimX = 0;
float aimY = 0;

class HandleCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) override { connected = true; }
  void onDisconnect(BLEServer *) override { connected = false; }
};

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
  uint8_t identity;
  return readRegisters(0x75, &identity, 1) && identity == 0x68 &&
         writeRegister(0x6B, 0x01) &&  // Wake and use the X gyro PLL clock.
         writeRegister(0x1A, 0x03) &&  // Gyro low-pass filter, 1 kHz base rate.
         writeRegister(0x19, 9) &&     // Output rate of 100 Hz.
         writeRegister(0x1B, 0x08);    // Gyro range of +/-500 degrees per second.
}

bool readGyro(float *rate) {
  uint8_t bytes[6];
  if (!readRegisters(0x43, bytes, sizeof(bytes))) return false;
  for (unsigned axis = 0; axis < 3; ++axis) {
    const auto raw = static_cast<int16_t>((bytes[2 * axis] << 8) | bytes[2 * axis + 1]);
    rate[axis] = raw / 65.5f;
  }
  return true;
}

void calibrateGyro(const float *rate) {
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (fabsf(rate[axis]) > 25 || (biasSamples && fabsf(rate[axis] - firstRate[axis]) > 2)) {
      biasSamples = 0;
      return;
    }
  }
  for (unsigned axis = 0; axis < 3; ++axis) {
    if (!biasSamples) {
      firstRate[axis] = rate[axis];
      gyroBias[axis] = 0;
    }
    gyroBias[axis] += rate[axis];
  }
  if (++biasSamples == kBiasSamples) {
    for (float &bias : gyroBias) bias /= kBiasSamples;
    imuReady = true;
    Serial.println("MPU-6050 ready");
  }
}

float correctedRate(float rate, unsigned axis) {
  const float corrected = rate - gyroBias[axis];
  return fabsf(corrected) < 0.8f ? 0.0f : corrected;
}

void updateImu(uint32_t now, uint32_t sampleAt) {
  if (!imuConfigured) {
    if (static_cast<int32_t>(now - retryAt) < 0) return;
    if (!configureImu()) {
      retryAt = now + 1000;
      return;
    }
    imuConfigured = true;
    lastSampleAt = sampleAt;
    return;
  }
  if (sampleAt - lastSampleAt < kSampleIntervalUs) return;
  lastSampleAt = sampleAt;
  float rate[3];
  if (!readGyro(rate)) {
    imuConfigured = imuReady = false;
    biasSamples = 0;
    lastAimSampleAt = 0;
    retryAt = now + 1000;
    return;
  }
  if (!imuReady) {
    calibrateGyro(rate);
    return;
  }
  if (!(buttons & kAimButton)) return;
  const uint32_t elapsed = sampleAt - lastAimSampleAt;
  if (lastAimSampleAt && elapsed <= 50000) {
    const float seconds = elapsed / 1000000.0f;
    aimX += kHorizontalSign * correctedRate(rate[kHorizontalAxis], kHorizontalAxis) * seconds;
    aimY += kVerticalSign * correctedRate(rate[kVerticalAxis], kVerticalAxis) * seconds;
  }
  lastAimSampleAt = sampleAt;
}

bool updateButtons(uint32_t now) {
  const uint8_t previous = buttons;
  for (unsigned index = 0; index < 4; ++index) {
    Button &button = buttonState[index];
    const bool raw = digitalRead(kButtonPins[index]) == LOW;
    if (raw != button.rawPressed) {
      button.rawPressed = raw;
      button.changedAt = now;
    }
    if (now - button.changedAt < kDebounceMs || button.pressed == raw) continue;
    button.pressed = raw;
    if (raw) buttons |= 1 << index;
    else buttons &= ~(1 << index);
  }
  if ((buttons & kAimButton) && !(previous & kAimButton)) {
    ++hold;
    aimX = aimY = 0;
    lastAimSampleAt = 0;
  }
  return buttons != previous;
}

void writeLittleEndian(uint8_t *out, uint32_t value, size_t bytes) {
  for (size_t i = 0; i < bytes; ++i) {
    out[i] = value & 0xFF;
    value >>= 8;
  }
}

void notifyInput(uint32_t now) {
  // Version, button/ready bits, sequence, hold ID, cumulative X/Y centidegrees.
  uint8_t frame[14]{};
  frame[0] = 1;
  frame[1] = buttons | (imuReady ? 0x80 : 0);
  writeLittleEndian(frame + 2, sequence++, 2);
  writeLittleEndian(frame + 4, hold, 2);
  writeLittleEndian(frame + 6, static_cast<int32_t>(lroundf(aimX * 100)), 4);
  writeLittleEndian(frame + 10, static_cast<int32_t>(lroundf(aimY * 100)), 4);
  input->setValue(frame, sizeof(frame));
  input->notify();
  lastNotification = now;
}

}  // namespace

void setup() {
  Serial.begin(115200);
  for (int pin : kButtonPins) pinMode(pin, INPUT_PULLUP);
  Wire.begin(kSda, kScl, 100000);
  Wire.setTimeOut(5);

  BLEDevice::init(kDeviceName);
  auto *server = BLEDevice::createServer();
  server->setCallbacks(new HandleCallbacks());
  server->advertiseOnDisconnect(true);
  auto *service = server->createService(kServiceId);
  input = service->createCharacteristic(kInputId, BLECharacteristic::PROPERTY_NOTIFY);
#if defined(CONFIG_BLUEDROID_ENABLED)
  input->addDescriptor(new BLE2902());  // NimBLE provides its own CCCD.
#endif
  service->start();

  BLEAdvertisementData advertisement;
  advertisement.setFlags(0x06); // General discoverable, LE only.
  advertisement.setCompleteServices(BLEUUID(kServiceId));
  BLEAdvertisementData scanResponse;
  scanResponse.setName(kDeviceName);
  auto *advertising = BLEDevice::getAdvertising();
  advertising->setAdvertisementData(advertisement);
  advertising->setScanResponseData(scanResponse);
  advertising->setScanResponse(true);
  BLEDevice::startAdvertising();
  Serial.println("GestureGame Aim advertising. Keep the handle still for gyro calibration.");
}

void loop() {
  const uint32_t now = millis();
  const bool buttonsChanged = updateButtons(now);
  updateImu(now, micros());
  if (connected && (buttonsChanged || now - lastNotification >= kNotifyIntervalMs)) {
    notifyInput(now);
  }
  delay(1);
}
