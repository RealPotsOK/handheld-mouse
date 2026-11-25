#pragma once
#include <Arduino.h>
struct TwoWire { void begin(int,int,uint32_t); void setTimeOut(int); void beginTransmission(uint8_t); void write(uint8_t);
  uint8_t endTransmission(bool stop = true); size_t requestFrom(uint8_t, size_t); int read(); };
extern TwoWire Wire;
