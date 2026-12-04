#pragma once
#include <stdint.h>
#include <vector>
// Register-level MPU transport fixture. The HAL test executes SensorHAL.cpp.
struct HostWire {
  bool mpuPresent = true, shortRead = false;
  uint8_t address = 0, reg = 0;
  unsigned timeoutMs = 0;
  std::vector<uint8_t> motion{0, 0, 0, 0, 0x20, 0, 0, 0}, response;
  size_t cursor = 0;
  void begin(int, int) {}
  void setTimeOut(unsigned value) { timeoutMs = value; }
  void beginTransmission(uint8_t value) { address = value; cursor = 0; }
  size_t write(uint8_t value) { if (cursor++ == 0) reg = value; return 1; }
  uint8_t endTransmission(bool = true) { return address == 0x68 && mpuPresent ? 0 : 2; }
  uint8_t requestFrom(uint8_t, uint8_t count) {
    response = reg == 0x75 ? std::vector<uint8_t>{0x68} : motion;
    if (shortRead && !response.empty()) response.pop_back();
    cursor = 0;
    return static_cast<uint8_t>(std::min<size_t>(count, response.size()));
  }
  int available() { return static_cast<int>(response.size() - cursor); }
  int read() { return cursor < response.size() ? response[cursor++] : -1; }
};
inline HostWire Wire;
