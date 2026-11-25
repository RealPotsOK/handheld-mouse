#pragma once
#include <cstdint>
#define MOUSE_LEFT 0x01
#define MOUSE_RIGHT 0x02
#define MOUSE_MIDDLE 0x04
#define MOUSE_BACKWARD 0x08
#define MOUSE_FORWARD 0x10
struct USBHIDRelativeMouse { void begin(); void press(uint8_t b = MOUSE_LEFT); void release(uint8_t b = MOUSE_LEFT); void move(int8_t, int8_t, int8_t = 0, int8_t = 0); };
typedef USBHIDRelativeMouse USBHIDMouse;
