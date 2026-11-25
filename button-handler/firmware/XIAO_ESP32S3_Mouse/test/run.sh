#!/usr/bin/env bash
# Runs the mouse firmware on this computer with a simulated IMU, buttons, USB and Bluetooth
# (no ESP32 needed) and checks what it sends. Needs g++.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
build="$(mktemp -d)"
cp "$here/../XIAO_ESP32S3_Mouse.ino" "$build/sketch.cpp"
cp "$here/sim.cpp" "$build/"
g++ -std=gnu++17 -O1 -Wall -Wno-unused-parameter -Wno-unused-function -I "$here/stubs" -include Arduino.h \
  "$build/sim.cpp" -o "$build/sim"
"$build/sim"
