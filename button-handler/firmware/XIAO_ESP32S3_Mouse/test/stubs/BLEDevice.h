#pragma once
#include <Arduino.h>
struct BLEUUID {};
struct BLEService { BLEUUID getUUID(); };
struct BLECharacteristic { void setValue(const uint8_t*, size_t); void setValue(const String&); void notify(); };
struct BLEServer;
struct BLEServerCallbacks { virtual ~BLEServerCallbacks() {} virtual void onConnect(BLEServer*) {} virtual void onDisconnect(BLEServer*) {} };
struct BLEAdvertising { void setAppearance(uint16_t); void addServiceUUID(BLEUUID); void setScanResponse(bool); void start(); };
struct BLEServer { void setCallbacks(BLEServerCallbacks*); BLEAdvertising *getAdvertising(); };
struct BLEDevice { static void init(const char*); static BLEServer *createServer(); static void startAdvertising(); };
