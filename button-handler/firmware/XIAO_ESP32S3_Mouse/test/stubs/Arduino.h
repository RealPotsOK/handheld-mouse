#pragma once
#include <cstdint>
#include <cstdio>
#include <cstddef>
#include <cstring>
#include <cmath>
#include <cstdlib>
#include <string>
#include <algorithm>
using std::min; using std::max;
#define LOW 0
#define HIGH 1
#define OUTPUT 1
#define INPUT_PULLUP 2
#define ARDUINO_USB_MODE 0
#define ARDUINO_USB_CDC_ON_BOOT 1
inline float radians(float d) { return d * 3.14159265f / 180; }
inline float degrees(float r) { return r * 180 / 3.14159265f; }
template <class T, class L, class H> T constrain(T v, L l, H h) { return v < l ? l : (v > h ? h : v); }
uint32_t millis(); uint32_t micros(); void delay(uint32_t); void delayMicroseconds(uint32_t);
void pinMode(int, int); void digitalWrite(int, int); int digitalRead(int);
class String {
 public:
  std::string s;
  String() {}
  String(const char *c) : s(c) {}
  String(char c) : s(1, c) {}
  String(float v, int d) { char b[32]; snprintf(b, 32, "%.*f", d, v); s = b; }
  size_t length() const { return s.size(); }
  int indexOf(char c) const { auto p = s.find(c); return p == std::string::npos ? -1 : (int)p; }
  int indexOf(const char *c) const { auto p = s.find(c); return p == std::string::npos ? -1 : (int)p; }
  String substring(int a) const { return String(s.substr(a).c_str()); }
  String substring(int a, int b) const { return String(s.substr(a, b - a).c_str()); }
  bool startsWith(const char *p) const { return s.rfind(p, 0) == 0; }
  void trim() {}
  const char *c_str() const { return s.c_str(); }
  char operator[](size_t i) const { return s[i]; }
  String &operator+=(char c) { s += c; return *this; }
  bool operator==(const char *o) const { return s == o; }
  bool operator==(const String &o) const { return s == o.s; }
  bool operator!=(const char *o) const { return s != o; }
  bool operator!=(const String &o) const { return s != o.s; }
  friend String operator+(const String &a, const String &b) { return String((a.s + b.s).c_str()); }
  friend String operator+(const String &a, const char *b) { return String((a.s + b).c_str()); }
  friend String operator+(const String &a, char b) { String r = a; r.s += b; return r; }
};
struct HWCDC {
  void begin(int); int available(); int read(); int availableForWrite();
  void print(const char *); void print(const String &); void print(char);
  void println(const char *); void println(const String &);
  int printf(const char *, ...);
};
extern HWCDC Serial;
struct EspClass { uint64_t getEfuseMac(); };
extern EspClass ESP;
