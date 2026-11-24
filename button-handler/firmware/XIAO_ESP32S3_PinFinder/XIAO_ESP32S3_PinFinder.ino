// Pin finder for a freshly wired XIAO ESP32S3.
// Probes I2C for an MPU-6050 on D4/D5, then watches every XIAO header pin with a pull-up and
// prints which one changes when a button (pin to GND) is pressed. 115200 baud over USB.
#include <Wire.h>

struct Pin { const char *label; int gpio; };
const Pin kPins[] = {
  {"D0", 1}, {"D1", 2}, {"D2", 3}, {"D3", 4}, {"D4", 5}, {"D5", 6},
  {"D6", 43}, {"D7", 44}, {"D8", 7}, {"D9", 8}, {"D10", 9},
};
constexpr int kCount = sizeof(kPins) / sizeof(kPins[0]);
bool lastLow[kCount];
uint32_t changedAt[kCount];

void setup() {
  Serial.begin(115200);
  uint32_t start = millis();
  while (!Serial && millis() - start < 3000) delay(10);
  delay(500);

  Wire.begin(5, 6, 100000);
  int found = 0;
  for (uint8_t address = 1; address < 127; ++address) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf("I2C device at 0x%02X\n", address);
      ++found;
    }
  }
  if (!found) Serial.println("I2C: no devices on D4/D5");
  Wire.end();

  for (int i = 0; i < kCount; ++i) {
    pinMode(kPins[i].gpio, INPUT_PULLUP);
  }
  delay(20);
  Serial.print("Idle LOW pins (held or shorted):");
  for (int i = 0; i < kCount; ++i) {
    lastLow[i] = digitalRead(kPins[i].gpio) == LOW;
    changedAt[i] = 0;
    if (lastLow[i]) Serial.printf(" %s/GPIO%d", kPins[i].label, kPins[i].gpio);
  }
  Serial.println();
  Serial.println("READY: press each button");
}

void loop() {
  uint32_t now = millis();
  for (int i = 0; i < kCount; ++i) {
    bool low = digitalRead(kPins[i].gpio) == LOW;
    if (low != lastLow[i] && now - changedAt[i] > 20) {
      lastLow[i] = low;
      changedAt[i] = now;
      Serial.printf("%lu %s %s/GPIO%d\n", (unsigned long)now, low ? "PRESS" : "release",
                    kPins[i].label, kPins[i].gpio);
    }
  }
  static uint32_t heartbeat = 0;
  if (now - heartbeat > 5000) {
    heartbeat = now;
    Serial.println("alive");
  }
  delay(2);
}
