#pragma once
#include "../runtime_stubs/Arduino.h"
#include <functional>

// ESP32 provides strlcpy. Support hosts whose C library omits it.
template<size_t N>
inline size_t strlcpy(char (&out)[N], const char* input, size_t capacity) {
  const size_t length = strlen(input);
  const size_t available = std::min(capacity, N);
  if (available) {
    const size_t copied = std::min(length, available - 1);
    memcpy(out, input, copied);
    out[copied] = 0;
  }
  return length;
}

// Host-only restart observation; never opens a device or serial port.
inline unsigned hostRestarts = 0;
struct HostEsp {
  unsigned getFreeHeap() const { return 65536; }
  void restart() { ++hostRestarts; }
};
inline HostEsp ESP;
