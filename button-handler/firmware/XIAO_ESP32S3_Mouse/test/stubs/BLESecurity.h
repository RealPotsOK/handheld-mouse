#pragma once
#include <cstdint>
#define ESP_LE_AUTH_REQ_SC_BOND 0x09
struct BLESecurity { static void setAuthenticationMode(uint8_t); static void setAuthenticationMode(bool, bool, bool); };
