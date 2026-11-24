// Wiring bench test for the Seeed XIAO ESP32S3 controller.
// Prints the I2C scan, IMU identity, gyro/accel readings, and button states
// over USB serial (115200) ten times per second. Safe to run with nothing wired.
//
// Wiring (XIAO pin label -> GPIO):
//   IMU SDA -> D4 (GPIO5)    IMU SCL -> D5 (GPIO6)
//   IMU VCC -> 3V3           IMU GND -> GND        IMU AD0 -> GND (address 0x68)
//   Button 1 (aim / precision) -> D2 (GPIO3)
//   Button 2 (left click)      -> D1 (GPIO2)
//   Button 3 (right click)     -> D7 (GPIO44, UART RX; unused because serial runs over USB)
//   Button 4 (scroll / extra)  -> D3 (GPIO4)
//   The other leg of every button -> GND (internal pull-ups, active low).

#include <Arduino.h>
#include <Wire.h>

namespace {

constexpr int kSda = 5;
constexpr int kScl = 6;
constexpr int kButtonPins[] = {3, 2, 44, 4};  // D2, D1, D7, D3
constexpr const char *kButtonNames[] = {"AIM", "LEFT", "RIGHT", "SCROLL"};
constexpr uint32_t kPrintIntervalMs = 100;
constexpr uint32_t kScanIntervalMs = 3000;

uint8_t imuAddress = 0;
uint32_t lastPrint = 0;
uint32_t lastScan = 0;
uint32_t pressCount[4]{};
bool lastPressed[4]{};

bool readRegisters(uint8_t address, uint8_t reg, uint8_t *data, size_t count) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(address, count) != count) return false;
  for (size_t i = 0; i < count; ++i) data[i] = Wire.read();
  return true;
}

bool writeRegister(uint8_t address, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

const char *imuName(uint8_t whoAmI) {
  switch (whoAmI) {
    case 0x68: return "MPU-6050";
    case 0x70: return "MPU-6500";
    case 0x71: return "MPU-9250";
    case 0x73: return "MPU-9255";
    case 0x12: return "ICM-20602";
    case 0x98: return "ICM-20689";
    default: return "unknown";
  }
}

void scanBus() {
  Serial.print("I2C scan:");
  int found = 0;
  imuAddress = 0;
  for (uint8_t address = 1; address < 127; ++address) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf(" 0x%02X", address);
      ++found;
      if (address == 0x68 || address == 0x69) imuAddress = address;
    }
  }
  if (!found) Serial.print(" nothing found (check SDA=D4, SCL=D5, 3V3, GND)");
  Serial.println();
  if (!imuAddress) return;
  uint8_t whoAmI = 0;
  if (readRegisters(imuAddress, 0x75, &whoAmI, 1)) {
    Serial.printf("IMU at 0x%02X, WHO_AM_I=0x%02X (%s)\n", imuAddress, whoAmI, imuName(whoAmI));
  }
  // Wake, gyro PLL clock, 44 Hz low-pass, +/-500 deg/s, +/-4 g.
  if (!(writeRegister(imuAddress, 0x6B, 0x01) && writeRegister(imuAddress, 0x1A, 0x03) &&
        writeRegister(imuAddress, 0x1B, 0x08) && writeRegister(imuAddress, 0x1C, 0x08))) {
    Serial.println("IMU configuration failed");
    imuAddress = 0;
  }
}

int16_t be16(const uint8_t *bytes) { return static_cast<int16_t>((bytes[0] << 8) | bytes[1]); }

}  // namespace

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  for (int pin : kButtonPins) pinMode(pin, INPUT_PULLUP);
  Wire.begin(kSda, kScl, 400000);
  Wire.setTimeOut(5);
  delay(1500);  // Give the Mac time to open the USB serial port.
  Serial.println("\nGestureGame XIAO ESP32S3 wiring test");
  scanBus();
  lastScan = millis();
}

void loop() {
  const uint32_t now = millis();
  bool anyPressed = false;
  for (unsigned i = 0; i < 4; ++i) {
    const bool pressed = digitalRead(kButtonPins[i]) == LOW;
    if (pressed && !lastPressed[i]) ++pressCount[i];
    lastPressed[i] = pressed;
    anyPressed |= pressed;
  }
  digitalWrite(LED_BUILTIN, anyPressed ? LOW : HIGH);  // XIAO user LED is active low.

  if (!imuAddress && now - lastScan >= kScanIntervalMs) {
    scanBus();
    lastScan = now;
  }
  if (now - lastPrint < kPrintIntervalMs) return;
  lastPrint = now;

  for (unsigned i = 0; i < 4; ++i) {
    Serial.printf("%s:%c(%lu) ", kButtonNames[i], lastPressed[i] ? '#' : '.',
                  static_cast<unsigned long>(pressCount[i]));
  }
  uint8_t raw[14];
  if (imuAddress && readRegisters(imuAddress, 0x3B, raw, sizeof(raw))) {
    Serial.printf("| acc g %+.2f %+.2f %+.2f | gyro dps %+7.1f %+7.1f %+7.1f\n",
                  be16(raw) / 8192.0f, be16(raw + 2) / 8192.0f, be16(raw + 4) / 8192.0f,
                  be16(raw + 8) / 65.5f, be16(raw + 10) / 65.5f, be16(raw + 12) / 65.5f);
  } else {
    if (imuAddress) {
      Serial.print("| IMU read failed, rescanning");
      imuAddress = 0;
    } else {
      Serial.print("| no IMU");
    }
    Serial.println();
  }
}
