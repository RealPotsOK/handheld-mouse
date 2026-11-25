#pragma once
#include <cstdint>
#define KEY_ESC 0xB1
struct USBHIDKeyboard { void begin(); size_t press(uint8_t); size_t release(uint8_t); };
