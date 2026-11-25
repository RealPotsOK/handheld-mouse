#pragma once
#include <Arduino.h>
struct Preferences { bool begin(const char*, bool); void end(); bool isKey(const char*); String getString(const char*); size_t putString(const char*, const String&); };
