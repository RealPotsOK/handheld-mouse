#pragma once
#include <BLEDevice.h>
struct BLEHIDDevice { BLEHIDDevice(BLEServer*); void reportMap(uint8_t*, uint16_t); void startServices(); BLEService *hidService();
  BLECharacteristic *manufacturer(); void manufacturer(String); void pnp(uint8_t, uint16_t, uint16_t, uint16_t); void hidInfo(uint8_t, uint8_t);
  void setBatteryLevel(uint8_t); BLECharacteristic *inputReport(uint8_t); };
