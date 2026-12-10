#pragma once
#include "../runtime_stubs/Arduino.h"
#include <functional>

// Host-only restart observation; never opens a device or serial port.
inline unsigned hostRestarts = 0;
struct HostEsp {
  unsigned getFreeHeap() const { return 65536; }
  void restart() { ++hostRestarts; }
};
inline HostEsp ESP;
