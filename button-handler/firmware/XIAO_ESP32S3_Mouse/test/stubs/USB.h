#pragma once
#include <Arduino.h>
typedef const char *esp_event_base_t;
extern esp_event_base_t ARDUINO_USB_EVENTS;
enum { ARDUINO_USB_ANY_EVENT = -1, ARDUINO_USB_STARTED_EVENT = 0, ARDUINO_USB_STOPPED_EVENT, ARDUINO_USB_SUSPEND_EVENT, ARDUINO_USB_RESUME_EVENT };
typedef void (*esp_event_handler_t)(void*, esp_event_base_t, int32_t, void*);
struct ESPUSB { void onEvent(esp_event_handler_t); void productName(const char*); void manufacturerName(const char*); bool begin();
  explicit operator bool() const; };  // Started and mounted by a computer, like the real ESPUSB.
extern ESPUSB USB;
