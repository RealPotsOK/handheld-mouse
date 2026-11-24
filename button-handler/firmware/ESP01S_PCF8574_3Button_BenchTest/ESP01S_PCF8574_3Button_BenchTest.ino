#include <Arduino.h>
#include <Wire.h>

namespace {

constexpr uint8_t kSdaPin = 0;
constexpr uint8_t kSclPin = 2;
constexpr uint8_t kButtonCount = 3;
constexpr uint32_t kPollIntervalMs = 5;
constexpr uint32_t kDebounceIntervalMs = 25;
constexpr uint32_t kScanRetryIntervalMs = 1000;

uint8_t pcfAddress = 0;
bool rawPressed[kButtonCount] = {};
bool stablePressed[kButtonCount] = {};
uint32_t rawChangedAt[kButtonCount] = {};
uint32_t lastPollAt = 0;
uint32_t lastScanAt = 0;

bool addressResponds(uint8_t address) {
  Wire.beginTransmission(address);
  return Wire.endTransmission() == 0;
}

uint8_t findPcf8574() {
  for (uint8_t address = 0x20; address <= 0x27; ++address) {
    if (addressResponds(address)) {
      return address;
    }
  }

  for (uint8_t address = 0x38; address <= 0x3F; ++address) {
    if (addressResponds(address)) {
      return address;
    }
  }

  return 0;
}

bool releaseAllPorts() {
  Wire.beginTransmission(pcfAddress);
  Wire.write(0xFF);
  return Wire.endTransmission() == 0;
}

bool readPorts(uint8_t &ports) {
  if (Wire.requestFrom(pcfAddress, static_cast<uint8_t>(1)) != 1) {
    return false;
  }

  ports = Wire.read();
  return true;
}

void printButtonEvent(uint8_t index, bool pressed) {
  Serial.print(F("Button "));
  Serial.print(index + 1);
  Serial.println(pressed ? F(" PRESSED") : F(" RELEASED"));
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

  if (pcfAddress == 0) {
    Serial.println(F("PCF8574 not found; retrying"));
    return;
  }

  if (!releaseAllPorts()) {
    Serial.println(F("PCF8574 initialization failed; retrying"));
    pcfAddress = 0;
    return;
  }

  uint8_t ports = 0xFF;
  if (!readPorts(ports)) {
    Serial.println(F("PCF8574 initial read failed; retrying"));
    pcfAddress = 0;
    return;
  }

  initializeButtonStates(ports, now);
  Serial.print(F("PCF8574 detected at 0x"));
  if (pcfAddress < 0x10) {
    Serial.print('0');
  }
  Serial.println(pcfAddress, HEX);
  Serial.println(F("Ready: press any button"));
}

void pollButtons(uint32_t now) {
  uint8_t ports = 0xFF;
  if (!readPorts(ports)) {
    Serial.println(F("PCF8574 communication lost; rescanning"));
    pcfAddress = 0;
    lastScanAt = now;
    return;
  }

  for (uint8_t i = 0; i < kButtonCount; ++i) {
    const bool samplePressed = (ports & (1U << i)) == 0;

    if (samplePressed != rawPressed[i]) {
      rawPressed[i] = samplePressed;
      rawChangedAt[i] = now;
    }

    if (rawPressed[i] != stablePressed[i] &&
        now - rawChangedAt[i] >= kDebounceIntervalMs) {
      stablePressed[i] = rawPressed[i];
      printButtonEvent(i, stablePressed[i]);
    }
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println();
  Serial.println(F("ESP-01S 3-button bench test booted"));
  Serial.println(F("I2C: GPIO0=SDA, GPIO2=SCL, 100 kHz"));

  Wire.begin(kSdaPin, kSclPin);
  Wire.setClock(100000);
  scanForExpander(millis());
}

void loop() {
  const uint32_t now = millis();

  if (pcfAddress == 0) {
    if (now - lastScanAt >= kScanRetryIntervalMs) {
      scanForExpander(now);
    }
    return;
  }

  if (now - lastPollAt >= kPollIntervalMs) {
    lastPollAt = now;
    pollButtons(now);
  }
}
